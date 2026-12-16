from __future__ import annotations

import asyncio
import contextlib
import time
from typing import Any

from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse

from .config import BackendConfig
from .dashboard import DASHBOARD_HTML
from .pipeline import Pipeline


def create_app(
    config: BackendConfig,
    pipeline: Pipeline | None = None,
    *,
    start_pipeline: bool = True,
    gui_adapter: Any = None,
) -> FastAPI:
    """Build the API. ``pipeline`` may be injected (tests); otherwise one is created.

    ``gui_adapter`` (gui_api.GuiAdapter) adds the dashboard's /api/v1 routes when given.
    """
    pipe = pipeline or Pipeline(config)

    @contextlib.asynccontextmanager
    async def lifespan(_app: FastAPI):
        if start_pipeline:
            pipe.start()
        try:
            yield
        finally:
            pipe.stop()

    app = FastAPI(title="ARES backend", version="1.0", lifespan=lifespan)
    app.state.pipeline = pipe
    app.add_middleware(
        CORSMiddleware,
        allow_origins=list(config.api.cors_origins),
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    store = pipe.store

    def telemetry_payload() -> dict[str, Any]:
        record, age, seq = store.telemetry()
        return {"available": record is not None, "age_s": None if age is None else round(age, 2),
                "seq": seq, "data": record}

    def alerts_payload(active: bool | None = None, limit: int | None = None) -> dict[str, Any]:
        alerts = store.alerts(active=active, limit=limit)
        return {"count": len(alerts), "active_count": store.active_count(), "alerts": alerts}

    def mission_payload() -> dict[str, Any]:
        waypoints = pipe.impact.mission() if pipe.impact is not None and pipe.impact.loaded else []
        return {"loaded": bool(waypoints), "waypoints": waypoints}

    @app.get("/", response_class=HTMLResponse, include_in_schema=False)
    def dashboard() -> str:
        return DASHBOARD_HTML

    @app.get("/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @app.get("/api/status")
    def status() -> dict[str, Any]:
        return {"server_time": time.time(), **pipe.status()}

    @app.get("/api/telemetry/latest")
    def telemetry_latest() -> dict[str, Any]:
        return telemetry_payload()

    @app.get("/api/alerts")
    def alerts(
        active: bool | None = Query(None, description="true = only active alerts, false = only resolved"),
        limit: int | None = Query(None, ge=1, le=1000),
    ) -> dict[str, Any]:
        return alerts_payload(active, limit)

    @app.get("/api/events")
    def events(since_seq: int = Query(0, ge=0), limit: int = Query(200, ge=1, le=1000)) -> dict[str, Any]:
        items = store.events_since(since_seq, limit)
        return {"count": len(items), "last_seq": items[-1]["seq"] if items else since_seq, "events": items}

    @app.get("/api/track")
    def track(limit: int = Query(500, ge=1, le=5000)) -> dict[str, Any]:
        points = store.track(limit)
        return {"count": len(points), "points": points}

    @app.get("/api/mission")
    def mission() -> dict[str, Any]:
        return mission_payload()

    @app.post("/api/reset")
    def reset(request: Request) -> dict[str, str]:
        """Clear the dashboard state for a new rehearsal. Does not touch the aircraft.

        Protected against other websites (audit B-05): the caller must send the header
        ``X-ARES-Confirm: reset`` (a web page on another site cannot add it without a CORS preflight), and a
        browser ``Origin`` header, if present, must be this server. Example:
        ``curl -X POST -H 'X-ARES-Confirm: reset' http://127.0.0.1:8000/api/reset``
        """
        if request.headers.get("x-ares-confirm", "").strip().lower() != "reset":
            raise HTTPException(status_code=403, detail="Reset needs the header 'X-ARES-Confirm: reset'.")
        origin = request.headers.get("origin")
        if origin and urlsplit(origin).netloc.lower() != request.headers.get("host", "").lower():
            raise HTTPException(status_code=403, detail="Reset is only accepted from this server's own pages.")
        pipe.reset()
        return {"status": "reset"}

    @app.websocket("/ws")
    async def websocket(ws: WebSocket) -> None:
        origin = ws.headers.get("origin")
        if origin and urlsplit(origin).netloc.lower() != ws.headers.get("host", "").lower():
            await ws.close(code=1008)
            return
        await ws.accept()
        interval = config.api.ws_interval_s
        try:
            last_tel, last_evt, last_run = store.telemetry_seq, store.event_seq, store.run_id
            await ws.send_json({
                "type": "snapshot",
                "telemetry": telemetry_payload(),
                "alerts": alerts_payload(),
                "mission": mission_payload(),
                "track": store.track(500),
                "status": {"server_time": time.time(), **pipe.status()},
            })
            last_status = time.monotonic()
            while True:
                await asyncio.sleep(interval)
                if store.run_id != last_run:  # reset / new run: send everything again
                    last_run, last_tel, last_evt = store.run_id, store.telemetry_seq, store.event_seq
                    await ws.send_json({
                        "type": "snapshot", "telemetry": telemetry_payload(), "alerts": alerts_payload(),
                        "mission": mission_payload(), "track": store.track(500),
                        "status": {"server_time": time.time(), **pipe.status()},
                    })
                    continue
                if store.telemetry_seq != last_tel:
                    last_tel = store.telemetry_seq
                    await ws.send_json({"type": "telemetry", **telemetry_payload()})
                if store.event_seq != last_evt:
                    for event in store.events_since(last_evt):
                        last_evt = event["seq"]
                        await ws.send_json({
                            "type": "alert", "event": event,
                            "episode": store.episode(str(event.get("alert_id"))),
                            "active_count": store.active_count(),
                        })
                if time.monotonic() - last_status >= 2.0:
                    last_status = time.monotonic()
                    await ws.send_json({"type": "status", "status": {"server_time": time.time(), **pipe.status()}})
        except WebSocketDisconnect:
            return

    if gui_adapter is not None:
        from .gui_api import register_gui_routes
        register_gui_routes(app, gui_adapter)

    return app
