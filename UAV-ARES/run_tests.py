"""Run every UAV-ARES test suite and print one combined result.

    python run_tests.py            # all suites
    python run_tests.py --quick    # skip the dashboard (Node) tests

The suites run in separate processes because the monitor tests and the backend tests each have their own
`conftest.py` (same module name), so pytest cannot load both in one process. Exit code is 0 only if every suite passes.
Nothing here touches an aircraft or the network.
"""
from __future__ import annotations

import os
import shutil
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PY = sys.executable
SRC = str(ROOT / "src")


def pytest_cmd(*paths: str) -> list[str]:
    return [PY, "-m", "pytest", *paths, "-q", "-p", "no:cacheprovider"]


SUITES = [
    # name, command, extra environment
    ("Detector - original tests (vendor)", pytest_cmd("vendor/ares_anomaly_detector/tests"), {}),
    ("Mission impact - original tests (vendor)", pytest_cmd("vendor/mission_impact/tests"),
     {"PYTHONPATH": str(ROOT / "vendor" / "mission_impact" / "src")}),
    ("Backend, adapter, real detector + impact", pytest_cmd("tests/ares_backend"), {"PYTHONPATH": SRC}),
    ("Course monitor", pytest_cmd(*sorted(str(p.relative_to(ROOT)) for p in (ROOT / "tests").glob("test_*.py"))),
     {"PYTHONPATH": SRC}),
    ("Onboard agent (src/ares_agent)", pytest_cmd("tests/ares_agent"), {"PYTHONPATH": SRC}),
]
ML_SUITE = ("ML anomaly detector (src/ares_ml)", pytest_cmd("tests/ares_ml"), {"PYTHONPATH": SRC})
NODE_SUITE = ("Dashboard (Node)", ["node", "--test", "tests/dashboard_logic.test.js", "tests/live_snapshot.test.js", "tests/system_status.test.js"], {})


def vendor_intact() -> str:
    import hashlib
    vendor = ROOT / "vendor"
    manifest = vendor / "SHA256SUMS.txt"
    if not manifest.is_file():
        return "no manifest"
    bad = []
    for line in manifest.read_text(encoding="utf-8").splitlines():
        digest, name = line.split("  ", 1)
        path = vendor / name
        if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != digest:
            bad.append(name)
    return "ok" if not bad else "MODIFIED: " + ", ".join(bad)


def main() -> int:
    quick = "--quick" in sys.argv
    suites = list(SUITES)
    try:
        import sklearn  # noqa: F401  (ML is optional: pip install -r requirements-ml.txt)
        suites.append(ML_SUITE)
    except ImportError:
        print("note: scikit-learn not installed, ML tests skipped (pip install -r requirements-ml.txt)")
    if not quick:
        if shutil.which("node"):
            suites.append(NODE_SUITE)
        else:
            print("note: node not found, dashboard tests skipped")
    results = []
    for name, cmd, extra in suites:
        env = {**os.environ, "PYTHONDONTWRITEBYTECODE": "1", **extra}
        started = time.time()
        proc = subprocess.run(cmd, cwd=ROOT, env=env, capture_output=True, text=True,
                              encoding="utf-8", errors="replace")
        tail = [ln for ln in (proc.stdout + proc.stderr).splitlines() if ln.strip()]
        if cmd[0] == "node":
            summary = " ".join(ln.strip("ℹ ").strip() for ln in tail if ln.startswith("ℹ") and any(
                k in ln for k in ("tests", "pass", "fail")))
        else:
            summary = tail[-1] if tail else "(no output)"
        results.append((name, proc.returncode == 0, summary, time.time() - started))
    width = max(len(r[0]) for r in results)
    print()
    for name, ok, summary, secs in results:
        print(f"{'PASS' if ok else 'FAIL'}  {name:<{width}}  {summary}  ({secs:.1f}s)")
    integrity = vendor_intact()
    print(f"{'PASS' if integrity == 'ok' else 'FAIL'}  {'Vendored code unchanged (SHA-256)':<{width}}  {integrity}")
    passed = all(r[1] for r in results) and integrity == "ok"
    print("\nALL SUITES PASSED" if passed else "\nSOME SUITES FAILED")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
