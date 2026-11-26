"""ARES backend: the glue between the telemetry monitor, the anomaly detector, the
mission-impact step and the dashboard API.

    course monitor  --(telemetry_feed_*.jsonl, alerts_*.jsonl)-->  Pipeline
    Pipeline: detector -> mission impact -> state store -> FastAPI (HTTP + WebSocket)

Read-only: nothing here sends a command to the aircraft.
"""

__all__ = ["config", "tail", "adapters", "store", "pipeline", "app"]
