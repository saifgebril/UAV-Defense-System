# Vendored components

Real teammate code, copied **unchanged**. Do not edit these files here. Fix problems in the owner's branch and re-vendor.

| Component | Owner (per SRS) | Source repository | Branch | Commit | Commit date | Author handle |
|---|---|---|---|---|---|---|
| `ares_anomaly_detector/` | Yassin Walid | `saifgebril/UAV-Defense-System` (formerly `UAV-Defense-Ubuntu`) | `willix_7` | `90e4f43` | 2026-11-25 | `willix-7` |
| `mission_impact/` | Belal Ashraf | same | `Belal-Ashraf` | `ec83508` | 2026-11-25 | `Beloman-bolobol999` |

Obtained on 2026-11-27 as read-only GitHub archives of those exact commits (no clone, no git write). Handle-to-person links are inferred
from the SRS (Appendix A and B).

## What was copied, and from where

`ares_anomaly_detector/` (from `ares_anomaly_detector/` in `willix_7`):
`src/`, `thresholds/`, `tests/`, `docs/`, `README.md`, `requirements.txt`, `data/processed/` (CSV fixtures and reference alert JSON).

`mission_impact/` (from `mission_impact_code/` in `Belal-Ashraf`): `src/shared/mission_impact/` and `tests/`, with the **same layout as the
original** (his tests import `shared.mission_impact`). The backend setting is `mission_impact.src_path: ../vendor/mission_impact/src/shared`.

## What was deliberately left out

`data/raw/` (a 9 MB raw log and parameter files), `data/processed/*.png`, `verify_env.py`, the rest of the `willix_7` tree
(vendored ArduPilot test headers, `ArduPlane/logs`, project skeleton), caches and `__pycache__`.

## Integrity

`SHA256SUMS.txt` lists the SHA-256 of every vendored file as copied. To check for edits:

```
python -c "import hashlib,pathlib;v=pathlib.Path('vendor');bad=[l for l in v.joinpath('SHA256SUMS.txt').read_text().splitlines() if hashlib.sha256((v/l.split('  ',1)[1]).read_bytes()).hexdigest()!=l.split('  ',1)[0]];print('modified files:',bad or 'none')"
```

## How the backend uses them

`configs/backend.yaml` points `detector.src_path` and `mission_impact.src_path` here. `src/ares_backend/adapters.py` adds those folders to
`sys.path` and imports `detection` (class `AnomalyDetector`) and `mission_impact` (`assess_mission_impact`, `load_mission_waypoints`).
Nothing is copied into the backend and no detection logic exists outside `vendor/`.

## Original tests (run from this folder)

```
python -m pytest vendor/ares_anomaly_detector/tests -q          # 16 tests
python -m pytest vendor/mission_impact/tests -q                 # 15 tests
python run_tests.py                                             # everything, plus the checksum check
```

To update a component: take the new commit from its owner's branch, replace the folder, regenerate `SHA256SUMS.txt`, update the table above and rerun `python run_tests.py`.

Dependencies: PyYAML (detector). The detector's tooling scripts also use pymavlink and matplotlib; the backend does not import those scripts.
