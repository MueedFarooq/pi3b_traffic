# Pi3B Edge Traffic Monitor

Vehicle detection, tracking and counting on a headless edge device, with licence-plate reading, a seatbelt check and a live browser dashboard.

The edge device (a Raspberry Pi, or any machine with Python) does all the inference. The browser only draws the frames and metadata it receives.

![Live dashboard on a daytime highway video](docs/images/live-day.jpg)

## Contents

- [Features](#features)
- [How it works](#how-it-works)
- [Screenshots](#screenshots)
- [Requirements](#requirements)
- [Installation](#installation)
- [Usage](#usage)
- [Configuration](#configuration)
- [API](#api)
- [Project structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [Known limitations](#known-limitations)
- [License](#license)

## Features

**Detection and counting**
- Custom-trained YOLO26n detector (NCNN, 16-bit, 416 px input) with three classes: `car`, `heavy_vehicle`, `motorbike`
- ByteTrack multi-object tracking with persistent track IDs
- Virtual tripwire: each tracked vehicle is counted once when its centre crosses the line, in either direction

**Per-vehicle analysis** (runs once per line crossing, on a separate thread so tracking is not stalled)
- Licence-plate detection (YOLO)
- Plate text recognition (EasyOCR, int8-quantized recognizer where PyTorch supports it)
- Seatbelt classification for cars and heavy vehicles (see [Known limitations](#known-limitations))

**Live dashboard** (React)
- Video stream with bounding boxes, track IDs, centroids and the tripwire, matched frame by frame
- Running totals per class, seatbelt violation count, FPS and inference time
- Toll gate log with the 20 most recent crossings: vehicle photo, plate, status, time and seatbelt result
- Final tallies when a video ends
- Automatic reconnect; a browser that joins late receives the current state

**Inputs**
- Video files, RTSP / HTTP streams, and USB / CSI camera indexes

**Built for constrained hardware**
- Bounded frame queue that drops the oldest frame, so latency does not build up
- Configurable CPU thread limit
- Plate and seatbelt stages are optional and can be turned off
- Start and stop are restricted to the device itself by default

## How it works

```mermaid
flowchart LR
    SRC[Video file / camera / stream] --> Q[Bounded frame queue]
    Q --> DET[YOLO detector - NCNN]
    DET --> TRK[ByteTrack]
    TRK --> LINE[Tripwire counter]
    LINE -- crossing --> PLATE[Plate detection + OCR]
    PLATE --> BELT[Seatbelt classifier]
    LINE --> API[FastAPI]
    BELT --> API
    API -- MJPEG frames --> UI[Browser dashboard]
    API -- WebSocket JSON --> UI
```

Each MJPEG frame carries an `X-Frame-Id` header that matches the `frame_id` in the WebSocket metadata, so overlays cannot drift from the picture.

## Screenshots

> The FPS values shown in these screenshots are not Raspberry Pi 3B benchmarks.

| Waiting for a job | Final tallies |
|---|---|
| ![Idle dashboard](docs/images/dashboard-idle.jpg) | ![Daytime final tallies](docs/images/summary-day.jpg) |

| Night traffic | Busy night traffic |
|---|---|
| ![Live night view](docs/images/live-night.jpg) | ![Busy live night view](docs/images/live-night-busy.jpg) |

![Night video final tallies](docs/images/summary-night.jpg)

## Requirements

| Component | Notes |
|---|---|
| Python | 3.10 or newer. Tested with 3.14 on macOS (Apple Silicon). |
| Node.js | 20.19+ or 22.12+, only to build the dashboard |
| Browser | Any current browser |
| Raspberry Pi | A 64-bit OS is recommended. Performance and memory use on a Pi 3B have not been measured for this README. |

Python packages are listed in [requirements.txt](requirements.txt).

## Installation

### 1. Clone and install

```bash
git clone https://github.com/MueedFarooq/pi3b_traffic.git
cd pi3b_traffic

python3 -m venv .venv
source .venv/bin/activate        # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Add the model weights

Weights and videos are **not stored in this repository**. Copy your own into these paths:

| File | Purpose | Required |
|---|---|---|
| `best_ncnn_model/model.ncnn.bin` | Vehicle detector weights (the other NCNN files are in the repo) | Yes |
| `licence_plat_model/best.pt` | Licence-plate detector | No. Without it there is no plate reading. |
| `seat-belt-classification_model/best.pt` | Seatbelt classifier | No. Without it there is no seatbelt check. |
| `video/*.mp4` | Test videos | Only for file input |

The folder name `licence_plat_model` is spelled that way in the code.

On first start, EasyOCR downloads its own weights to `~/.EasyOCR/`, so an internet connection is needed once.

### 3. Build the dashboard

```bash
cd pi3b_traffic_frontend
npm install
npm run build -- --outDir ../frontend_dist --emptyOutDir
cd ..
```

The server serves the dashboard from `frontend_dist/`. If you build on another computer, copy that folder to the Pi.

## Usage

### 1. Start the server

```bash
python run_backend.py                      # listens on 0.0.0.0:8000
python run_backend.py --port 9000          # another port
```

`uvicorn main:app --host 0.0.0.0 --port 8000` also works. Wait for this line:

```
pipeline: model loaded; waiting for a job
```

### 2. Open the dashboard

Go to `http://<device_ip>:8000` (or `http://localhost:8000` on the same machine). It shows **CONNECTED - AWAITING PI EXECUTION**.

### 3. Run a source

In a second terminal **on the same device**, with the virtual environment active:

```bash
# video file
python run_demo.py --video video/traffic_demo1.mp4

# network camera
python run_demo.py --video "rtsp://user:password@192.168.1.108:554/stream1"

# USB / CSI camera
python run_demo.py --video 0

# move the tripwire (fraction of frame height from the top)
python run_demo.py --video video/traffic_demo1.mp4 --line-ratio 0.6
```

| Option | Description | Default |
|---|---|---|
| `--video` | File path, stream URL or camera index | required |
| `--line-ratio` | Tripwire height, between 0 and 1 | `0.75` |
| `--server` | Server address | `http://127.0.0.1:8000` |
| `--detach` | Start the job and exit | off |

Press `Ctrl+C` to stop a running job. Video files play once at their own frame rate. Live sources run until stopped.

Set the tripwire so vehicles actually cross it in your camera view; vehicles that never cross it are not counted.

### Dashboard development

```bash
cd pi3b_traffic_frontend
VITE_PROXY_TARGET=http://<device_ip>:8000 npm run dev    # http://localhost:5173
```

## Configuration

Set any of these as environment variables before starting the server:

```bash
TRAFFIC_LINE_RATIO=0.6 TRAFFIC_OCR=0 python run_backend.py
```

| Variable | Default | Description |
|---|---|---|
| `TRAFFIC_MODEL` | `best_ncnn_model` | Vehicle detector directory |
| `TRAFFIC_TRACKER` | `bytetrack.yaml` | Tracker configuration |
| `TRAFFIC_IMGSZ` | `416` | Detector input size |
| `TRAFFIC_THREADS` | `3` | CPU threads for inference and OpenCV |
| `TRAFFIC_TRACK_CONF` | `0.10` | Lowest confidence passed to the tracker |
| `TRAFFIC_COUNT_CONF` | `0.35` | Lowest confidence shown and counted |
| `TRAFFIC_IOU` | `0.50` | NMS IoU threshold |
| `TRAFFIC_LINE_RATIO` | `0.75` | Default tripwire height |
| `TRAFFIC_QUEUE_SIZE` | `2` | Frames buffered before the oldest is dropped |
| `TRAFFIC_REALTIME` | `1` | Play files at source FPS; `0` reads as fast as possible, which can drop frames |
| `TRAFFIC_STREAM_WIDTH` | `960` | Maximum width of the dashboard stream |
| `TRAFFIC_JPEG_QUALITY` | `75` | Stream JPEG quality |
| `TRAFFIC_PLATE_MODEL` | `licence_plat_model/best.pt` | Plate detector; empty to disable |
| `TRAFFIC_PLATE_IMGSZ` | `640` | Plate detector input size |
| `TRAFFIC_PLATE_CONF` | `0.25` | Plate confidence threshold |
| `TRAFFIC_PLATE_QUEUE` | `8` | Crossings that can wait for analysis |
| `TRAFFIC_OCR` | `1` | `0` photographs plates without reading them |
| `TRAFFIC_GATE_KEEP` | `20` | Gate events replayed to a new browser |
| `TRAFFIC_SEATBELT_MODEL` | `seat-belt-classification_model/best.pt` | Seatbelt classifier; empty to disable |
| `TRAFFIC_SEATBELT_IMGSZ` | `224` | Classifier input size |
| `TRAFFIC_SEATBELT_THRESH` | `0.5` | Probability of "no seatbelt" that counts as a violation |
| `TRAFFIC_FRONTEND_DIR` | `frontend_dist` | Built dashboard directory |
| `TRAFFIC_ALLOW_REMOTE_START` | `0` | `1` lets other machines start and stop jobs |

On low-memory hardware, try `TRAFFIC_OCR=0`, or disable the plate and seatbelt models.

## API

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | Dashboard |
| `GET` | `/health` | Pipeline state, CPU temperature, memory, connected clients |
| `GET` | `/config` | Active settings |
| `GET` | `/api/status` | Job state and counts |
| `POST` | `/api/start` | Body: `{"video": "...", "line_ratio": 0.75}` |
| `POST` | `/api/stop` | Stop the running job |
| `GET` | `/video_feed` | MJPEG stream |
| `WS` | `/ws/traffic` | `status`, `frame`, `gate_event` and `gate_events` messages |

Interactive API documentation is at `/docs`.

### Security

There is no authentication. Anyone who can reach the port can view the video, plates and vehicle photos, so run it only on a trusted network. Do not enable `TRAFFIC_ALLOW_REMOTE_START` on an untrusted network.

Licence plates and images of drivers are personal data in many places. Check the rules that apply before recording real traffic.

## Project structure

```
pi3b_traffic/
├── backend/
│   ├── main.py            # FastAPI routes
│   ├── pipeline.py        # capture, detection, tracking, counting
│   ├── plates.py          # plate detection, OCR, seatbelt check
│   ├── hub.py             # fan-out to browsers
│   ├── frame_queue.py     # drop-oldest queue
│   ├── config.py          # settings
│   └── system.py          # CPU temperature and memory
├── pi3b_traffic_frontend/ # React + Vite dashboard
├── best_ncnn_model/       # vehicle detector
├── docs/images/           # screenshots
├── bytetrack.yaml         # tracker settings
├── run_backend.py         # start the server
├── run_demo.py            # start a job from the command line
├── main.py                # uvicorn entry point
└── requirements.txt
```

## Troubleshooting

| Problem | What to do |
|---|---|
| `/` returns "dashboard not built" | Run the build command in step 3, then restart the server. |
| `cannot reach the server` | Start `run_backend.py` first, and check `--server` and the port. |
| `403` on start | Run `run_demo.py` on the server device, or set `TRAFFIC_ALLOW_REMOTE_START=1`. |
| `a source is already being processed` | Stop the current job with `Ctrl+C` or `POST /api/stop`. |
| `model load failed` | Check that `best_ncnn_model/model.ncnn.bin` exists. |
| Every card says `NO PLATE` | The plate is probably too small or blurred. Use higher-resolution video with a closer view. |
| `OCR unavailable` in the log | Check that `easyocr` is installed and that the first-run download succeeded. |
| `qnnpack incorrectly ignores reduce_range` | A PyTorch notice; OCR still runs. |

The startup log reports which OCR mode is active, for example `recognizer int8, engine qnnpack`.

## Known limitations

- **Seatbelt results are not reliable.** The classifier receives the whole vehicle crop, not the driver area. In testing it reported "seatbelt on" at 100% for vehicles seen from behind, where no driver is visible, and flagged every vehicle in another clip. Do not use it for enforcement.
- **Plate reading is weak** on small, distant or blurred plates, and can misread characters on clear ones.
- **Counting depends on tracking.** Missed detections, occlusion or ID switches can cause under- or over-counting. Counting accuracy has not been measured against ground truth.
- **One source at a time.**
- **Nothing is saved.** Counts and gate events are held in memory and cleared when a new job starts or the server stops.

## License

This repository does not yet include a license file. The vehicle detector's metadata lists the Ultralytics **AGPL-3.0** license, which has obligations if you distribute this project or offer it as a network service.
