#!/usr/bin/env python3
"""Score the rule detector and the ML detector on recorded flights: detection delay and false alarms.

    PYTHONPATH=src python tools/score_results.py                       # the synthetic set (tools/truth/synthetic)
    PYTHONPATH=src python tools/score_results.py --flights FOLDER      # real recordings + truth files
    PYTHONPATH=src python tools/score_results.py --flights FOLDER --method lof --strict-lofo

Each flight is a truth file ``<name>.truth.json`` plus its recording: ``<name>.csv`` or ``<name>.tlog`` next to
it (a .tlog is converted with the vendored telemetry_reader into ``<out>/converted/``), or the path in the
optional ``"csv"`` field (relative to the truth file). Truth format::

    {"recording": "<name>", "attacks": [{"type": "jump|drift|degrade", "start_s": 120.0, "end_s": 150.0 | null,
                                         "time_ref": "log_start", "params": {...}}]}

``end_s: null`` means the attack is held to the end of the log. ``time_ref: log_start`` = the CSV column
``relative_time_sec``. Normal flights have ``"attacks": []``. Optional ``"derived_from": "<normal flight>"`` marks a
synthetic injection made from that flight.

Metrics
  delay        first alert that opens (state TRIGGERED) inside [start_s, end_s], minus start_s; none = "missed".
  false alarm  an alert that opens outside every attack window (window end + 3 s grace).
  airborne     armed and alt_relative >= 5 m (the detectors' own guard); false alarms per hour use this time.

ML training is leave-one-flight-out: the model for a flight is trained on every NORMAL flight except that flight
(and except the flight it was derived from). Attack flights are never used for training. If that leaves nothing
and the flight was derived from a normal flight, the scorer trains on that flight with the attack window (and a
margin) removed, exactly like ``src/ares_ml/evaluate.py``, and marks the result ``*``; ``--strict-lofo`` turns this
fallback off.

Read-only: reads files, writes ``<out>/scores.csv`` and ``<out>/scores.md``. No MAVLink connection, nothing is sent.
"""
from __future__ import annotations

import argparse
import csv
import json
import math
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

ROOT = Path(__file__).resolve().parents[1]                     # .../UAV-ARES
if str(ROOT / "src") not in sys.path:
    sys.path.insert(0, str(ROOT / "src"))

import numpy as np                                             # noqa: E402

from ares_ml.model import METHODS, MLDetector, train_model     # noqa: E402
from ares_ml.train import airborne_matrix, read_csv            # noqa: E402

DEFAULT_FLIGHTS = ROOT / "tools" / "truth" / "synthetic"
DEFAULT_DETECTOR_SRC = ROOT / "vendor" / "ares_anomaly_detector" / "src"
DEFAULT_OUT = ROOT / "results"
GRACE_S = 3.0                    # alerts opening this long after an attack ends still belong to it
MIN_AIRBORNE_ALT_M = 5.0         # detection.py guard (thresholds/plane.yaml) and ares_ml FeatureExtractor
MAX_GAP_S = 5.0                  # a gap longer than this between frames is not counted as airborne time
MIN_TRAIN_FRAMES = 200           # same floor as ares_ml.train


# --------------------------------------------------------------------------------------------- data model
@dataclass
class Attack:
    type: str
    start_s: float
    end_s: Optional[float]       # None = held to the end of the log
    params: dict = field(default_factory=dict)


@dataclass
class Flight:
    name: str
    csv_path: Path
    attacks: List[Attack]
    derived_from: Optional[str] = None
    rows: List[dict] = field(default_factory=list, repr=False)

    @property
    def is_normal(self) -> bool:
        return not self.attacks

    @property
    def t_end(self) -> float:
        return float(self.rows[-1]["relative_time_sec"])

    def windows(self) -> List[Tuple[float, float]]:
        return [(a.start_s, a.end_s if a.end_s is not None else self.t_end) for a in self.attacks]


@dataclass
class Opened:
    """One alert that opened (state TRIGGERED)."""
    t: float
    rule: str


# --------------------------------------------------------------------------------------------- loading
def _truthy(v) -> bool:
    return str(v).strip().lower() in ("1", "true", "yes")


def convert_tlog(tlog: Path, out_dir: Path) -> Path:
    """Convert a .tlog with the vendored telemetry_reader (needs pymavlink). Output goes to out_dir, not next to the log."""
    from telemetry_reader import TelemetryReader               # vendored, imported only when a .tlog is used
    out = out_dir / f"{tlog.stem}.csv"
    if not out.is_file() or out.stat().st_mtime < tlog.stat().st_mtime:
        out.parent.mkdir(parents=True, exist_ok=True)
        TelemetryReader(str(tlog)).extract_to_csv(str(out), filter_unlocked_gps=True)
    return out


def load_flight(truth_path: Path, convert_dir: Path) -> Flight:
    truth = json.loads(truth_path.read_text(encoding="utf-8"))
    name = truth.get("recording") or truth_path.name[: -len(".truth.json")]
    if truth.get("csv"):
        rec = (truth_path.parent / truth["csv"]).resolve()
    else:
        base = truth_path.parent / truth_path.name[: -len(".truth.json")]
        rec = next((p for p in (base.with_suffix(".csv"), base.with_suffix(".tlog")) if p.is_file()), base.with_suffix(".csv"))
    if not rec.is_file():
        raise FileNotFoundError(f"{truth_path.name}: recording not found ({rec})")
    if rec.suffix.lower() == ".tlog":
        rec = convert_tlog(rec, convert_dir)

    attacks = []
    for i, a in enumerate(truth.get("attacks") or []):
        ref = a.get("time_ref", "log_start")
        if ref != "log_start":
            raise ValueError(f"{truth_path.name}: attack {i}: time_ref {ref!r} not supported (only 'log_start')")
        end = a.get("end_s")
        attacks.append(Attack(type=str(a.get("type", "?")), start_s=float(a["start_s"]),
                              end_s=None if end is None else float(end), params=a.get("params") or {}))
    flight = Flight(name=name, csv_path=rec, attacks=attacks, derived_from=truth.get("derived_from"))
    flight.rows = read_csv(rec)
    if not flight.rows:
        raise ValueError(f"{rec}: no rows")
    for w0, w1 in flight.windows():
        if w1 < w0:
            raise ValueError(f"{truth_path.name}: attack ends ({w1}) before it starts ({w0})")
    return flight


def load_flights(folder: Path, convert_dir: Path) -> List[Flight]:
    truths = sorted(folder.glob("*.truth.json"))
    if not truths:
        raise FileNotFoundError(f"no *.truth.json files in {folder}")
    flights = [load_flight(p, convert_dir) for p in truths]
    names = [f.name for f in flights]
    dup = {n for n in names if names.count(n) > 1}
    if dup:
        raise ValueError(f"duplicate recording names: {sorted(dup)}")
    return flights


# --------------------------------------------------------------------------------------------- detectors
def airborne_seconds(rows: Sequence[dict]) -> float:
    """Time spent armed and >= 5 m above home. Gaps over MAX_GAP_S are not counted."""
    total, prev = 0.0, None
    for r in rows:
        try:
            t, alt = float(r["relative_time_sec"]), float(r.get("alt_relative") or 0.0)
        except (TypeError, ValueError):
            continue
        up = _truthy(r.get("is_armed")) and alt >= MIN_AIRBORNE_ALT_M
        if prev is not None and up and prev[1]:
            dt = t - prev[0]
            if 0.0 < dt <= MAX_GAP_S:
                total += dt
        prev = (t, up)
    return total


def run_rules(rows: Sequence[dict], detector_src: Path) -> List[Opened]:
    if str(detector_src) not in sys.path:
        sys.path.insert(0, str(detector_src))
    from detection import AnomalyDetector                     # vendored rule detector (Yassin)
    det = AnomalyDetector("plane")
    return [Opened(float(al.flight_time_s), al.rule_id) for r in rows for al in det.process_frame(r)
            if al.state == "TRIGGERED"]


def run_ml(rows: Sequence[dict], bundle) -> List[Opened]:
    det = MLDetector(bundle)
    return [Opened(float(al["flight_time_s"]), al["rule_id"]) for r in rows for al in det.process_frame(r)
            if al["state"] == "TRIGGERED"]


@dataclass
class TrainingPlan:
    frames: Optional[np.ndarray]                              # None = ML not scored
    flights: List[str]
    note: str = ""                                             # "" = clean leave-one-flight-out
    fallback: bool = False


def ml_training(flight: Flight, all_flights: Sequence[Flight], strict: bool) -> TrainingPlan:
    """Leave-one-flight-out over the normal flights (see module docstring)."""
    exclude = {flight.name}
    if flight.derived_from:
        exclude.add(flight.derived_from)
    train = [f for f in all_flights if f.is_normal and f.name not in exclude]
    if train:
        X = np.vstack([airborne_matrix(f.rows) for f in train])
        if len(X) < MIN_TRAIN_FRAMES:
            return TrainingPlan(None, [f.name for f in train], f"only {len(X)} airborne training frames")
        return TrainingPlan(X, [f.name for f in train])

    source = next((f for f in all_flights if f.is_normal and f.name == flight.derived_from), None)
    if strict or source is None or not flight.attacks:
        return TrainingPlan(None, [], "no other normal flight to train on")
    # Fallback (= ares_ml.evaluate): the source flight minus the attack window and a margin, so the model has not
    # seen the clean version of the attacked frames. Only the first window is removed, as evaluate.py does.
    w0, w1 = flight.windows()[0]
    margin_end = w0 + min(w1 - w0, 60.0)
    X = airborne_matrix(source.rows, exclude=(w0 - 5.0, margin_end + 10.0))
    note = f"{source.name} minus {w0 - 5.0:.0f}-{margin_end + 10.0:.0f} s"
    return TrainingPlan(X, [source.name], note, fallback=True)


# --------------------------------------------------------------------------------------------- scoring
def first_in(opened: Sequence[Opened], w0: float, w1: float) -> Optional[Tuple[float, str]]:
    inside = [o for o in opened if w0 <= o.t <= w1]
    if not inside:
        return None
    t = min(o.t for o in inside)
    rules = sorted({o.rule for o in inside if o.t == t})
    return t, "+".join(rules)


def false_alarms(opened: Sequence[Opened], windows: Sequence[Tuple[float, float]], grace: float = GRACE_S) -> List[Opened]:
    return [o for o in opened if not any(w0 <= o.t <= w1 + grace for w0, w1 in windows)]


@dataclass
class DetectorScore:
    opened: List[Opened]
    false: List[Opened]
    first: List[Optional[Tuple[float, str]]]                  # one per attack


@dataclass
class FlightScore:
    flight: Flight
    airborne_s: float
    rules: DetectorScore
    ml: Optional[DetectorScore]
    training: TrainingPlan


def score_detector(opened: List[Opened], flight: Flight) -> DetectorScore:
    wins = flight.windows()
    return DetectorScore(opened, false_alarms(opened, wins), [first_in(opened, w0, w1) for w0, w1 in wins])


def score_flights(flights: Sequence[Flight], detector_src: Path = DEFAULT_DETECTOR_SRC, method: str = "knn",
                  strict_lofo: bool = False) -> List[FlightScore]:
    out = []
    for f in flights:
        rules = score_detector(run_rules(f.rows, detector_src), f)
        plan = ml_training(f, flights, strict_lofo)
        ml = None
        if plan.frames is not None:
            ml = score_detector(run_ml(f.rows, train_model(plan.frames, method=method)), f)
        out.append(FlightScore(f, airborne_seconds(f.rows), rules, ml, plan))
    return out


# --------------------------------------------------------------------------------------------- output
COLUMNS = ["Flight", "Attack", "Starts", "Rules first alert (rule)", "Rules delay", "ML first alert", "ML delay",
           "False alarms (rules)", "False alarms (ML)", "Airborne", "FA/h rules", "FA/h ML", "ML trained on"]


def _s(v: Optional[float]) -> str:
    return "-" if v is None else f"{v:.2f} s"


def _per_hour(n: int, secs: float) -> str:
    return "-" if secs <= 0 else f"{n / (secs / 3600.0):.1f}"


def _trained_on(fs: FlightScore) -> str:
    p = fs.training
    if p.frames is None:
        return f"not scored ({p.note})"
    star = "*" if p.fallback else ""
    return (p.note if p.note else ", ".join(p.flights)) + star


def table_rows(scores: Sequence[FlightScore]) -> List[Dict[str, str]]:
    rows = []
    for fs in scores:
        f = fs.flight
        attacks = f.attacks or [None]
        for i, a in enumerate(attacks):
            first_row = i == 0
            row = {c: "" for c in COLUMNS}
            row["Flight"] = f.name if first_row else ""
            row["Attack"] = a.type if a else "none"
            row["Starts"] = _s(a.start_s) if a else "-"
            for key, det in (("Rules", fs.rules), ("ML", fs.ml)):
                if det is None:
                    first = delay = "n/a"
                elif a is None:
                    first = delay = "-"
                else:
                    hit = det.first[i]
                    if hit is None:
                        first, delay = "missed", "missed"
                    else:
                        first = f"{hit[0]:.2f} s" + (f" ({hit[1]})" if key == "Rules" else "")
                        delay = _s(hit[0] - a.start_s)
                row["Rules first alert (rule)" if key == "Rules" else "ML first alert"] = first
                row[f"{key} delay"] = delay
            if first_row:
                row["False alarms (rules)"] = str(len(fs.rules.false))
                row["False alarms (ML)"] = "n/a" if fs.ml is None else str(len(fs.ml.false))
                row["Airborne"] = f"{fs.airborne_s:.0f} s"
                if f.is_normal:
                    row["FA/h rules"] = _per_hour(len(fs.rules.false), fs.airborne_s)
                    row["FA/h ML"] = "n/a" if fs.ml is None else _per_hour(len(fs.ml.false), fs.airborne_s)
                row["ML trained on"] = _trained_on(fs)
            rows.append(row)
    return rows


def totals(scores: Sequence[FlightScore]) -> Dict[str, str]:
    normal = [s for s in scores if s.flight.is_normal]
    secs = sum(s.airborne_s for s in normal)
    fa_r = sum(len(s.rules.false) for s in normal)
    ml_scored = [s for s in normal if s.ml is not None]
    ml_secs = sum(s.airborne_s for s in ml_scored)
    fa_m = sum(len(s.ml.false) for s in ml_scored)
    return {"normal_flights": str(len(normal)), "airborne_s": f"{secs:.0f}",
            "rules": f"{fa_r} in {secs / 3600:.2f} h = {_per_hour(fa_r, secs)}/h",
            "ml": (f"{fa_m} in {ml_secs / 3600:.2f} h = {_per_hour(fa_m, ml_secs)}/h ({len(ml_scored)} flight(s) scored)"
                   if ml_scored else "n/a (needs at least two normal flights)")}


def false_alarm_details(scores: Sequence[FlightScore]) -> List[str]:
    out = []
    for fs in scores:
        for key, det in (("rules", fs.rules), ("ML", fs.ml)):
            if det and det.false:
                out.append(f"{fs.flight.name} ({key}): " + ", ".join(f"{o.t:.2f} s {o.rule}" for o in det.false))
    return out


def to_markdown(rows: Sequence[Dict[str, str]], scores: Sequence[FlightScore], method: str) -> str:
    t = totals(scores)
    lines = [f"# Detection results: rules vs ML ({method})", "",
             "| " + " | ".join(COLUMNS) + " |", "|" + "---|" * len(COLUMNS)]
    lines += ["| " + " | ".join(r[c] for c in COLUMNS) + " |" for r in rows]
    lines += ["", f"Normal flights: {t['normal_flights']}, airborne {t['airborne_s']} s. "
                  f"False alarms on normal flights: rules {t['rules']}; ML {t['ml']}.", ""]
    det = false_alarm_details(scores)
    if det:
        lines += ["False alarms (time, rule):", ""] + [f"- {d}" for d in det] + [""]
    lines += ["Definitions: delay = first alert opening inside [start, end] minus start (none = missed). "
              f"False alarm = an alert opening outside every attack window + {GRACE_S:.0f} s. "
              f"Airborne = armed and >= {MIN_AIRBORNE_ALT_M:.0f} m above home; false alarms per hour (FA/h) use airborne time.",
              "",
              "ML is trained leave-one-flight-out on normal flights only (never the scored flight, never an attack flight, "
              "never the flight an injection was made from). `*` = no such flight existed, so the model was trained on the "
              "source flight with the attack window removed (as `src/ares_ml/evaluate.py` does): that result is optimistic."]
    return "\n".join(lines) + "\n"


def print_table(rows: Sequence[Dict[str, str]], scores: Sequence[FlightScore], method: str) -> None:
    width = {c: max(len(c), *(len(r[c]) for r in rows)) for c in COLUMNS}
    print(f"RULES vs ML ({method})")
    print("  ".join(c.ljust(width[c]) for c in COLUMNS))
    print("  ".join("-" * width[c] for c in COLUMNS))
    for r in rows:
        print("  ".join(r[c].ljust(width[c]) for c in COLUMNS))
    t = totals(scores)
    print(f"\nNormal flights: {t['normal_flights']}, airborne {t['airborne_s']} s. False alarms: rules {t['rules']}; ML {t['ml']}")
    for d in false_alarm_details(scores):
        print(f"  false alarm: {d}")
    if any(s.training.fallback for s in scores):
        print("  * ML trained on the source flight minus the attack window (no other normal flight): optimistic.")


def write_outputs(rows: Sequence[Dict[str, str]], scores: Sequence[FlightScore], out_dir: Path, method: str) -> Tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    csv_path, md_path = out_dir / "scores.csv", out_dir / "scores.md"
    with open(csv_path, "w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=COLUMNS)
        w.writeheader()
        w.writerows(rows)
    md_path.write_text(to_markdown(rows, scores, method), encoding="utf-8")
    return csv_path, md_path


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flights", default=str(DEFAULT_FLIGHTS), help="folder with <name>.truth.json files")
    ap.add_argument("--detector-src", default=str(DEFAULT_DETECTOR_SRC), help="ares_anomaly_detector/src")
    ap.add_argument("--method", choices=METHODS, default="knn", help="ML model (default knn)")
    ap.add_argument("--out", default=str(DEFAULT_OUT), help="where scores.csv / scores.md go")
    ap.add_argument("--strict-lofo", action="store_true",
                    help="never train the ML on the flight an injection was made from")
    a = ap.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(errors="replace")               # Windows consoles: non-ASCII paths must not crash
    out = Path(a.out)
    det_src = Path(a.detector_src)
    if str(det_src) not in sys.path:
        sys.path.insert(0, str(det_src))                      # telemetry_reader for .tlog input
    flights = load_flights(Path(a.flights), out / "converted")
    scores = score_flights(flights, det_src, a.method, a.strict_lofo)
    rows = table_rows(scores)
    print_table(rows, scores, a.method)
    csv_path, md_path = write_outputs(rows, scores, out, a.method)
    print(f"\nwrote {csv_path}\nwrote {md_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
