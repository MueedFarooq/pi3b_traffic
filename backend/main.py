"""FastAPI service for the Pi edge node.

  GET  /                the dashboard (built React app), if found
  GET  /health          system + pipeline status
  GET  /config          active pipeline parameters
  POST /api/start       {"video": "<file|rtsp url|camera index>", "line_ratio": 0.75} (loopback only by default)
  POST /api/stop        stop the running job
  GET  /api/status      live job status
  GET  /video_feed      MJPEG stream of the frames being processed
  WS   /ws/traffic      status events + one JSON metadata message per processed frame
                        + one "gate_event" (vehicle photo, plate text) per line crossing
"""
import asyncio
import logging
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from . import system
from .config import BASE_DIR, Settings
from .hub import Hub
from .pipeline import BusyError, Pipeline

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s: %(message)s")
log = logging.getLogger("api")



class _QuietStatusPolling(logging.Filter):
    """The CLI polls /api/status twice a second; keep that out of the access log."""
    def filter(self, record):
        return "/api/status" not in record.getMessage()


logging.getLogger("uvicorn.access").addFilter(_QuietStatusPolling())

settings = Settings()
hub = Hub()
pipeline = Pipeline(settings, hub.publish_frame_threadsafe, hub.publish_status_threadsafe,
                    hub.publish_event_threadsafe)

LOOPBACK = {"127.0.0.1", "::1", "localhost"}


def _frontend_dir():
    candidates = [settings.frontend_dir] if settings.frontend_dir else [
        BASE_DIR / "frontend_dist",
        BASE_DIR.parent / "pi3b_traffic_frontend" / "dist",
    ]
    for c in candidates:
        if c and (Path(c) / "index.html").is_file():
            return Path(c)
    return None


@asynccontextmanager
async def lifespan(app: FastAPI):
    loop = asyncio.get_running_loop()
    hub.bind(loop)
    loader = loop.run_in_executor(None, pipeline.load)   # server is reachable while the model loads
    try:
        yield
    finally:
        await loader
        await asyncio.to_thread(pipeline.shutdown)


app = FastAPI(title="Pi3B Traffic Edge Service", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


@app.get("/health")
def health():
    st = pipeline.status()
    return {
        "status": "error" if st["state"] == "error" else "ok",
        "pipeline": st,
        "cpu_temp_c": system.cpu_temp_c(),
        "memory_mb": system.memory_mb(),
        "ws_clients": hub.clients,
    }


@app.get("/config")
def config():
    return settings.public()


class StartRequest(BaseModel):
    video: str                           # file path on the Pi, rtsp://… / http://… URL, or camera index
    line_ratio: float | None = None      # tripwire height (0-1); default from /config


@app.post("/api/start")
def start(req: StartRequest, request: Request):
    host = request.client.host if request.client else ""
    if not settings.allow_remote_start and host not in LOOPBACK:
        raise HTTPException(403, "processing can only be started from the Pi itself")
    try:
        return pipeline.start_job(req.video, req.line_ratio)
    except BusyError as e:
        raise HTTPException(409, str(e))
    except FileNotFoundError as e:
        raise HTTPException(404, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/stop")
def stop(request: Request):
    host = request.client.host if request.client else ""
    if not settings.allow_remote_start and host not in LOOPBACK:
        raise HTTPException(403, "processing can only be stopped from the Pi itself")
    return {"stopped": pipeline.stop_job()}


@app.get("/api/status")
def status():
    return pipeline.status()


@app.get("/video_feed")
async def video_feed():
    q = hub.subscribe_video()

    async def gen():
        try:
            while True:
                item = await q.get()
                if item is None:       # job ended: close the stream gracefully
                    break
                frame_id, jpeg = item
                head = (b"--frame\r\nContent-Type: image/jpeg\r\n"
                        b"Content-Length: %d\r\nX-Frame-Id: %d\r\n\r\n" % (len(jpeg), frame_id))
                yield head + jpeg + b"\r\n"
        finally:
            hub.unsubscribe_video(q)

    return StreamingResponse(gen(), media_type="multipart/x-mixed-replace; boundary=frame",
                             headers={"Cache-Control": "no-store"})


@app.websocket("/ws/traffic")
async def traffic_ws(ws: WebSocket):
    await ws.accept()
    q = hub.subscribe_ws()

    async def reader():  # client may send "ping"; also detects disconnects
        while True:
            msg = await ws.receive_text()
            if msg.strip().lower() == "ping":
                await ws.send_json({"type": "pong"})

    reader_task = asyncio.create_task(reader())
    try:
        await ws.send_json(pipeline.status())          # tells a late joiner what is going on
        if pipeline.plates.recent:                     # gate events of the current job, oldest first
            await ws.send_json({"type": "gate_events", "job": pipeline.job,
                                "events": list(pipeline.plates.recent)})
        if pipeline.state == "running" and pipeline.latest is not None:
            await ws.send_json(pipeline.latest)
        while not reader_task.done():
            getter = asyncio.create_task(q.get())
            done, _ = await asyncio.wait({getter, reader_task}, return_when=asyncio.FIRST_COMPLETED)
            if getter in done:
                await ws.send_json(getter.result())
            else:
                getter.cancel()
    except (WebSocketDisconnect, RuntimeError):
        pass
    finally:
        reader_task.cancel()
        hub.unsubscribe_ws(q)


_dist = _frontend_dir()
if _dist is not None:
    log.info("serving dashboard from %s", _dist)
    app.mount("/", StaticFiles(directory=_dist, html=True), name="dashboard")
else:
    @app.get("/")
    def index():
        return {"message": "dashboard not built; run `npm run build` in pi3b_traffic_frontend "
                           "or set TRAFFIC_FRONTEND_DIR", "docs": "/docs"}
