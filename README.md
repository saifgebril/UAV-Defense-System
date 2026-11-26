# UAV-Defense-Ubuntu

## Demo telemetry pipeline

The ground-side telemetry stage of the first demo lives in `simulation/test1Gather/`: a read-only monitor that reads live MAVLink or replays a saved `.tlog`, checks the aircraft against the planned course, and writes a unified telemetry feed and alert events for the detector, the API and the dashboard. See [`simulation/test1Gather/DEMO_PIPELINE.md`](simulation/test1Gather/DEMO_PIPELINE.md) for how to run it, the file formats and the two-VM setup.

## ARES backend (glue and API)

`src/ares_backend/` connects the telemetry monitor, the anomaly detector and the mission-impact step, and serves the result to the dashboard over HTTP and WebSocket. See [`src/ares_backend/README.md`](src/ares_backend/README.md). One-command demo: `PYTHONPATH=src python -m ares_backend.demo --tlog flight.tlog --gps-jump 140 155`.
