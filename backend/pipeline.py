"""Headless edge pipeline. One job = one video file: producer thread -> bounded queue ->
NCNN YOLO + ByteTrack + tripwire. Jobs are started on demand (CLI / POST /api/start)."""
import logging
import os
import re
import threading
import time
from pathlib import Path

import cv2

from .config import CLASSES, Settings
from .frame_queue import DropOldestQueue
from .plates import PlateReader

log = logging.getLogger("pipeline")

# RTSP over TCP: UDP loses packets on Wi-Fi and corrupts frames. Ignored for plain files.
os.environ.setdefault("OPENCV_FFMPEG_CAPTURE_OPTIONS", "rtsp_transport;tcp")
OPEN_TIMEOUT_MS = READ_TIMEOUT_MS = 8000


def is_live_source(src: str) -> bool:
    """rtsp://, http://, ... or a camera index such as "0" (anything that is not a file)."""
    return "://" in src or src.isdigit()


def mask_source(src: str) -> str:
    """Never expose camera credentials in logs, status or the WebSocket."""
    if src.isdigit():
        return f"camera {src}"
    return re.sub(r"//[^/@]*@", "//", src)


class BusyError(RuntimeError):
    pass


class Pipeline:
    def __init__(self, settings: Settings, on_frame, on_status, on_event=lambda event: None):
        self.s = settings
        self.on_frame = on_frame        # (payload: dict, jpeg: bytes) from the worker thread
        self.on_status = on_status      # (status: dict)
        self._on_event = on_event
        self.plates = PlateReader(settings, self._gate_event, lambda: self.job)   # stages 2-3
        self.model = None
        self.state = "loading"          # loading | idle | starting | running | finished | stopped | error
        self.error = None
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._threads = []
        self.queue = None
        self.job = 0
        self.video_name = None
        self.live = False
        self.line_ratio = settings.line_ratio
        self.width = self.height = 0
        self.src_fps = 0.0
        self.total_frames = 0
        self.source_frame = 0
        self.fps = 0.0
        self.frames_processed = 0
        self.counts = {c: 0 for c in CLASSES}
        self.violations = 0             # vehicles whose seatbelt check came back NO_SEATBELT
        self.summary = None
        self.latest = None

    def _gate_event(self, event):
        """Worker-thread callback: tally seatbelt violations, then forward to the hub."""
        if event["seatbelt_status"] == "NO_SEATBELT" and event["job"] == self.job:
            with self._lock:
                self.violations += 1
        self._on_event(event)

    # ---- model ----------------------------------------------------------
    def load(self):
        try:
            if not Path(self.s.model).is_dir():
                raise FileNotFoundError(f"model directory not found: {self.s.model}")
            if not Path(self.s.tracker).is_file():
                raise FileNotFoundError(f"tracker config not found: {self.s.tracker}")
            from ultralytics import YOLO  # heavy import, deferred
            self.model = YOLO(self.s.model, task="detect")
            import numpy as np  # warm-up so the first real frame is not a ~1 s stall
            self.model.predict(np.zeros((self.s.imgsz, self.s.imgsz, 3), np.uint8),
                               imgsz=self.s.imgsz, verbose=False)
            self._limit_threads()
            self.plates.load()          # optional: a missing plate model only disables stage 2
            self.state = "idle"
            log.info("model loaded; waiting for a job")
        except Exception as e:  # noqa: BLE001
            log.exception("model load failed")
            self.error, self.state = str(e), "error"
        self._emit()

    def _limit_threads(self):
        """Ultralytics leaves NCNN at its default (every core). Cap it so the OS, FastAPI,
        the video decoder and the WebSocket tasks keep some CPU."""
        n = max(1, self.s.threads)
        try:
            import ncnn
            ncnn.set_omp_num_threads(n)
            net = self.model.predictor.model.backend.net   # ultralytics AutoBackend -> NCNNBackend
            net.opt.num_threads = n
            applied = net.opt.num_threads
        except Exception as e:  # noqa: BLE001
            applied = f"not applied ({e})"
        try:
            import torch
            torch.set_num_threads(n)                       # letterbox / NMS / tensor ops
        except Exception:  # noqa: BLE001
            pass
        cv2.setNumThreads(n)
        log.info("threads requested=%d, NCNN net=%s", n, applied)

    # ---- jobs -----------------------------------------------------------
    def _open(self, video: str, live: bool):
        if not live:
            path = Path(video).expanduser()
            if not path.is_file():
                raise FileNotFoundError(f"video not found: {path}")
            return cv2.VideoCapture(str(path)), path.name
        if video.isdigit():
            return cv2.VideoCapture(int(video)), mask_source(video)
        try:  # bounded open/read so an unreachable camera fails fast instead of hanging
            cap = cv2.VideoCapture(video, cv2.CAP_FFMPEG, [
                cv2.CAP_PROP_OPEN_TIMEOUT_MSEC, OPEN_TIMEOUT_MS,
                cv2.CAP_PROP_READ_TIMEOUT_MSEC, READ_TIMEOUT_MS])
        except Exception:  # noqa: BLE001  (older OpenCV without the params overload)
            cap = cv2.VideoCapture(video)
        return cap, mask_source(video)

    def start_job(self, video, line_ratio=None):
        video = str(video).strip()
        live = is_live_source(video)
        ratio = self.s.line_ratio if line_ratio is None else float(line_ratio)
        if not 0.0 < ratio < 1.0:
            raise ValueError("line_ratio must be between 0 and 1 (exclusive)")

        with self._lock:
            if self.state in ("loading", "running", "starting"):
                raise BusyError({"loading": "model is still loading",
                                 "starting": "another source is still connecting"}.get(
                                     self.state, "a source is already being processed"))
            if self.model is None:
                raise BusyError(f"pipeline unavailable: {self.error}")
            prev, self.state = self.state, "starting"
        self._emit()   # lets the dashboard show "connecting" while a camera is being opened

        try:   # may block for seconds (network camera): done outside the lock
            cap, name = self._open(video, live)
            w = int(cap.get(cv2.CAP_PROP_FRAME_WIDTH))
            h = int(cap.get(cv2.CAP_PROP_FRAME_HEIGHT))
            if not cap.isOpened() or w <= 0 or h <= 0:
                cap.release()
                raise ValueError(f"cannot open or decode source: {name}")
        except Exception:
            with self._lock:
                self.state = prev
            self._emit()
            raise

        with self._lock:
            fps = cap.get(cv2.CAP_PROP_FPS) or 0.0
            self.job += 1
            self.video_name = name
            self.live = live
            self.line_ratio = ratio
            self.width, self.height = w, h
            self.src_fps = fps if 1.0 <= fps <= 240.0 else 25.0   # streams often report 0 / 90000
            self.total_frames = 0 if live else max(0, int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0))
            self.source_frame = self.frames_processed = 0
            self.fps = 0.0
            self.counts = {c: 0 for c in CLASSES}
            self.violations = 0
            self.summary = self.latest = self.error = None
            self.plates.clear()
            self.queue = DropOldestQueue(self.s.queue_size)
            self._stop = threading.Event()
            # fresh tracker (ids restart, no stale tracks from the previous source)
            for tr in getattr(getattr(self.model, "predictor", None), "trackers", None) or []:
                tr.reset()
            self.state = "running"
            self._t_start = time.time()
            self._threads = [
                threading.Thread(target=self._produce, args=(cap, self.queue, self._stop, live),
                                 name="producer", daemon=True),
                threading.Thread(target=self._infer, args=(self.queue, self._stop, self.job, ratio),
                                 name="inference", daemon=True),
            ]
            for t in self._threads:
                t.start()
        log.info("job %d started: %s (%dx%d @ %.1f fps, line %.2f%s)", self.job, name, w, h,
                 self.src_fps, ratio, ", live" if live else "")
        self._emit()
        return self.status()

    def stop_job(self):
        if self.state != "running":
            return False
        self._stop.set()
        self.queue.close()
        for t in self._threads:
            t.join(timeout=10)
        return True

    def shutdown(self):
        self.stop_job()

    # ---- producer --------------------------------------------------------
    def _produce(self, cap, queue, stop, live):
        interval = 1.0 / self.src_fps
        index = 0
        deadline = time.perf_counter()
        try:
            while not stop.is_set():
                ok, frame = cap.read()
                if not ok:
                    break                           # end of video / lost stream: no looping
                queue.put((index, index / self.src_fps, frame))
                index += 1
                if self.s.realtime and not live:    # files: play at source speed (a camera paces itself)
                    deadline += interval
                    delay = deadline - time.perf_counter()
                    if delay > 0:
                        stop.wait(delay)
                    else:
                        deadline = time.perf_counter()
        except Exception as e:  # noqa: BLE001
            log.exception("producer failed")
            self.error = str(e)
        finally:
            cap.release()
            queue.close()

    # ---- inference worker ------------------------------------------------
    def _infer(self, queue, stop, job, line_ratio):
        s = self.s
        line_y = int(line_ratio * self.height)
        counted_ids, start_side, last_seen = set(), {}, {}
        t_prev, seq = time.perf_counter(), 0
        enc = [cv2.IMWRITE_JPEG_QUALITY, s.jpeg_quality]
        sw = min(s.stream_width, self.width)
        sh = int(round(self.height * sw / self.width))
        try:
            while not stop.is_set():
                item = queue.get(timeout=0.5)
                if item is None:
                    if queue.closed:
                        break
                    continue
                index, pts, frame = item

                t0 = time.perf_counter()
                result = self.model.track(frame, imgsz=s.imgsz, conf=s.track_conf, iou=s.iou,
                                          persist=True, tracker=s.tracker, verbose=False)[0]
                infer_ms = (time.perf_counter() - t0) * 1000
                seq += 1

                tracks = []
                boxes = result.boxes
                if boxes is not None and boxes.id is not None:
                    xyxy = boxes.xyxy.cpu().numpy()   # native-resolution pixels
                    ids = boxes.id.int().cpu().tolist()
                    cls_ids = boxes.cls.int().cpu().tolist()
                    confs = boxes.conf.cpu().tolist()
                    for (x1, y1, x2, y2), tid, cid, conf in zip(xyxy, ids, cls_ids, confs):
                        name = self.model.names.get(cid, str(cid))
                        cx, cy = (x1 + x2) / 2, (y1 + y2) / 2
                        below = cy >= line_y
                        start_side.setdefault(tid, below)   # tracked at any confidence
                        last_seen[tid] = seq
                        if conf < s.count_conf:
                            continue
                        if below != start_side[tid] and tid not in counted_ids and name in self.counts:
                            counted_ids.add(tid)
                            with self._lock:
                                self.counts[name] += 1
                            # crossing event: stage 2 runs once per vehicle, off this thread
                            self.plates.submit(job, frame, (x1, y1, x2, y2), tid, name, pts)
                        tracks.append({
                            "id": tid, "class": name,
                            "bbox": [round(float(v), 1) for v in (x1, y1, x2, y2)],
                            "centroid": [round(float(cx), 1), round(float(cy), 1)],
                            "confidence": round(conf, 3),
                            "counted": tid in counted_ids,
                        })

                now = time.perf_counter()
                inst = 1.0 / max(now - t_prev, 1e-6)
                t_prev = now
                self.fps = inst if seq == 1 else 0.9 * self.fps + 0.1 * inst
                self.frames_processed, self.source_frame = seq, index

                if seq % s.prune_every == 0:
                    for t in [t for t, f in last_seen.items() if seq - f > s.prune_after]:
                        del last_seen[t]
                        start_side.pop(t, None)
                        counted_ids.discard(t)

                # The image the browser shows is this very frame; the metadata carries the same
                # frame_id, so overlay and picture can never drift apart.
                small = cv2.resize(frame, (sw, sh), interpolation=cv2.INTER_AREA) if sw < self.width else frame
                ok, jpg = cv2.imencode(".jpg", small, enc)
                if not ok:
                    continue

                with self._lock:
                    counts = dict(self.counts)
                    violations = self.violations
                payload = {
                    "type": "frame", "job": job,
                    "frame_id": seq,
                    "source_frame": index,
                    "total_frames": self.total_frames,
                    "video_time": round(pts, 3),
                    "timestamp": round(time.time(), 3),
                    "fps": round(self.fps, 2),
                    "inference_ms": round(infer_ms, 1),
                    "frame_size": {"width": self.width, "height": self.height},
                    "line": {"ratio": line_ratio, "y": line_y},
                    "counts": counts,
                    "total": sum(counts.values()),
                    "violations": violations,
                    "tracks": tracks,
                }
                self.latest = payload
                try:
                    self.on_frame(payload, jpg.tobytes())
                except Exception:  # noqa: BLE001
                    log.exception("frame callback failed")
        except Exception as e:  # noqa: BLE001
            log.exception("inference worker failed")
            self.error = str(e)
        finally:
            self._finish(job, stop)

    def _finish(self, job, stop):
        with self._lock:
            counts = dict(self.counts)
            self.summary = {
                "video": self.video_name,
                "line_ratio": self.line_ratio,
                "resolution": f"{self.width}x{self.height}",
                "frames_processed": self.frames_processed,
                "frames_dropped": self.queue.dropped if self.queue is not None else 0,
                "duration_s": round(time.time() - self._t_start, 1),
                "counts": counts,
                "total": sum(counts.values()),
                "violations": self.violations,
            }
            self.state = "error" if self.error else ("stopped" if stop.is_set() else "finished")
        log.info("job %d %s: %s", job, self.state, self.summary)
        self._emit()

    # ---- reporting -------------------------------------------------------
    def status(self):
        with self._lock:
            counts = dict(self.counts)
        return {
            "type": "status", "state": self.state, "error": self.error, "job": self.job,
            "video": self.video_name,
            "live": self.live,
            "line_ratio": self.line_ratio,
            "frame_size": {"width": self.width, "height": self.height},
            "source_fps": round(self.src_fps, 2),
            "total_frames": self.total_frames,
            "source_frame": self.source_frame,
            "fps": round(self.fps, 2),
            "frames_processed": self.frames_processed,
            "frames_dropped": self.queue.dropped if self.queue is not None else 0,
            "queue_depth": len(self.queue) if self.queue is not None else 0,
            "counts": counts, "total": sum(counts.values()),
            "violations": self.violations,
            "summary": self.summary,
        }

    def _emit(self):
        try:
            self.on_status(self.status())
        except Exception:  # noqa: BLE001
            log.exception("status callback failed")
