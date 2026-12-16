#!/usr/bin/env python3
"""Package recorded test flights into a dataset for the ML (Tamer) and the scorer (Belal).

    python3 package_dataset.py --flights ~/ares_flights --out ~/ares_dataset

For every <name>.tlog + <name>.truth.json in --flights:
  * converts the tlog to <name>.csv with this repo's telemetry_reader (same columns as
    data/processed/normal_flight_01.csv, the format ares_ml.train and score_results read)
  * marks each attack window in an extra column is_attack (0/1), like the injected CSVs
  * checks the flight: rows, airborne time, GPS rate, attack windows inside the log
Writes manifest.json (split: train = normal flights, test = attack/fault flights),
SUMMARY.md, and <out>.zip. Read-only on the inputs; nothing talks to any aircraft.
"""
from __future__ import annotations

import argparse
import csv
import json
import os
import shutil
import statistics
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
# telemetry_reader.py lives in the detector; look in this repo, then in the team's UAV-ARES copy.
READER_DIRS = ([Path(os.environ["ARES_READER_DIR"])] if os.environ.get("ARES_READER_DIR") else []) + [
               HERE.parent / "ares_anomaly_detector" / "src",
               Path.home() / "UAV-ARES" / "vendor" / "ares_anomaly_detector" / "src"]
_reader_dir = next((d for d in READER_DIRS if (d / "telemetry_reader.py").exists()), None)
if _reader_dir is None:
    sys.exit("telemetry_reader.py not found in: " + ", ".join(map(str, READER_DIRS)))
sys.path.insert(0, str(_reader_dir))
from telemetry_reader import TelemetryReader  # noqa: E402

AIRBORNE_ALT_M = 5.0   # same guard as the detector and ares_ml


def num(v, default=0.0):
    try:
        return float(v)
    except (TypeError, ValueError):
        return default


def check_flight(csv_path: Path, truth: dict) -> dict:
    with open(csv_path, newline="", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    t = [num(r["relative_time_sec"]) for r in rows]
    airborne = [num(r["alt_relative"]) >= AIRBORNE_ALT_M and str(r["is_armed"]).lower() in ("true", "1") for r in rows]
    air_s = sum(t[i] - t[i - 1] for i in range(1, len(t)) if airborne[i] and airborne[i - 1] and t[i] - t[i - 1] < 5.0)
    dts = [t[i] - t[i - 1] for i in range(1, len(t)) if 0 < t[i] - t[i - 1] < 5.0]
    sats = sorted({int(num(r["satellites_visible"])) for r in rows})
    problems = []
    if len(rows) < 200:
        problems.append(f"only {len(rows)} rows (ares_ml needs >= 200 airborne frames)")
    if dts and statistics.median(dts) > 0.5:
        problems.append(f"slow feed: median frame gap {statistics.median(dts):.2f} s (expected ~0.2 s)")
    gaps = [(round(t[i - 1], 1), round(t[i] - t[i - 1], 1)) for i in range(1, len(t)) if t[i] - t[i - 1] >= 2.0]
    backwards = [round(t[i], 2) for i in range(1, len(t)) if t[i] < t[i - 1]]
    if backwards:
        problems.append(f"time goes backwards {len(backwards)}x (first at {backwards[0]} s): clock step in recording")
    for a in truth["attacks"]:
        if t and not (t[0] <= a["start_s"] <= t[-1]):
            problems.append(f"attack {a['type']} start {a['start_s']} s outside the log")
    return {
        "rows": len(rows),
        "duration_s": round(t[-1] - t[0], 1) if t else 0.0,
        "airborne_s": round(air_s, 1),
        "median_frame_dt_s": round(statistics.median(dts), 3) if dts else None,
        "gaps_over_2s": gaps[:10],
        "satellites_seen": sats,
        "problems": problems,
    }


def add_attack_column(csv_path: Path, attacks: list) -> int:
    with open(csv_path, newline="", encoding="utf-8") as f:
        reader = csv.DictReader(f)
        fields = list(reader.fieldnames) + ["is_attack"]
        rows = list(reader)
    marked = 0
    for r in rows:
        tt = num(r["relative_time_sec"])
        hit = any(a["start_s"] <= tt <= (a["end_s"] if a["end_s"] is not None else 1e12) for a in attacks)
        r["is_attack"] = 1 if hit else 0
        marked += hit
    with open(csv_path, "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows(rows)
    return marked


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--flights", default=str(Path.home() / "ares_flights"))
    ap.add_argument("--out", default=str(Path.home() / "ares_dataset"))
    a = ap.parse_args()
    src, out = Path(a.flights).expanduser(), Path(a.out).expanduser()
    out.mkdir(parents=True, exist_ok=True)

    manifest = {"description": "UAV-ARES ArduPlane SITL test flights (simulation only)",
                "csv_format": "ares_anomaly_detector telemetry_reader columns + is_attack",
                "time_ref": "relative_time_sec = seconds since the first message in the tlog",
                "flights": []}
    for truth_path in sorted(src.glob("*.truth.json")):
        truth = json.loads(truth_path.read_text(encoding="utf-8"))
        name = truth["recording"]
        tlog = src / f"{name}.tlog"
        if not tlog.exists():
            print(f"skip {name}: no tlog")
            continue
        csv_path = out / f"{name}.csv"
        TelemetryReader(str(tlog)).extract_to_csv(str(csv_path), filter_unlocked_gps=True)
        marked = add_attack_column(csv_path, truth["attacks"])
        for ext in (".tlog", ".truth.json", ".events.jsonl"):
            p = src / f"{name}{ext}"
            if p.exists():
                shutil.copy2(p, out / p.name)
        info = check_flight(csv_path, truth)
        split = "train" if truth.get("category") == "normal" and not truth["attacks"] else "test"
        manifest["flights"].append({"name": name, "split": split, "category": truth.get("category"),
                                    "purpose": truth.get("purpose"), "sitl_conditions": truth.get("sitl_conditions"),
                                    "attacks": truth["attacks"], "attack_rows": marked,
                                    "firmware": truth.get("firmware"), **info})
        flag = "OK " if not info["problems"] else "CHECK"
        print(f"{flag} {name:34s} {split:5s} rows={info['rows']:5d} airborne={info['airborne_s']:6.1f}s "
              f"attack_rows={marked} {'; '.join(info['problems'])}")

    (out / "manifest.json").write_text(json.dumps(manifest, indent=1), encoding="utf-8")
    lines = ["# UAV-ARES test-flight dataset", "",
             "Simulation only (ArduPlane SITL). `train` = normal flights for the ML; `test` = flights with attack/fault windows.",
             "", "| flight | split | airborne s | rows | satellites | attacks | problems |", "|---|---|---|---|---|---|---|"]
    for f in manifest["flights"]:
        att = ", ".join(f"{x['type']} {x['start_s']}-{x['end_s']} s" for x in f["attacks"]) or "-"
        lines.append(f"| {f['name']} | {f['split']} | {f['airborne_s']} | {f['rows']} | "
                     f"{f['satellites_seen']} | {att} | {'; '.join(f['problems']) or '-'} |")
    train_s = sum(f["airborne_s"] for f in manifest["flights"] if f["split"] == "train")
    lines += ["", f"Normal (train) airborne time: {train_s / 60:.1f} min.", "",
              "Note: telemetry_reader drops rows whose GPS fix is below 3D, so GPS outages appear as gaps in the CSV;",
              "the .tlog files keep every message."]
    (out / "SUMMARY.md").write_text("\n".join(lines) + "\n", encoding="utf-8")
    zip_path = shutil.make_archive(str(out), "zip", root_dir=out)
    print(f"\nwrote {out}/manifest.json, SUMMARY.md and {zip_path}")


if __name__ == "__main__":
    main()
