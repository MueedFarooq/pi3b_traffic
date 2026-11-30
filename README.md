# Pi3B edge traffic counter

Pi (headless): NCNN YOLO + ByteTrack + tripwire, served by FastAPI.
Browser (Mac/PC): draws the Pi's MJPEG frames + metadata on one canvas.

## Workflow
1. **Pi – start the server**
   `python run_backend.py` (or `uvicorn main:app --host 0.0.0.0 --port 8000`)
2. **Mac – open** `http://<pi_ip>:8000` → "CONNECTED - AWAITING PI EXECUTION"
3. **Pi – second terminal, run a video**
   `python run_demo.py --video video/traffic_demo1.mp4`
4. The dashboard shows the live stream with overlays; when the video ends the stream
   stops (no looping) and the final tallies stay on screen. Run step 3 again for another video.

## Endpoints
`GET /video_feed` (MJPEG, `X-Frame-Id` per frame) · `WS /ws/traffic` (status + per-frame JSON) ·
`POST /api/start|stop` (loopback only) · `GET /api/status` · `/health` · `/config`

## Dashboard
Built app is served from `../pi3b_traffic_frontend/dist` (or `./frontend_dist`, or `TRAFFIC_FRONTEND_DIR`).
Build with `npm run build` in the frontend repo and copy `dist/` to the Pi if it is built elsewhere.
Dev: `npm run dev` there, with `VITE_PROXY_TARGET=http://<pi_ip>:8000`.
