"""Stages 2 and 3 for vehicles that have just crossed the line: licence-plate detection + OCR,
then seatbelt classification of the same vehicle crop.

Runs on its own worker thread so a slow plate model / OCR never stalls tracking. Each crossing
becomes one "gate event" (vehicle photo, plate text, timestamp) handed to `on_event`."""
import base64
import logging
import os
import queue
import re
import threading
import time
import warnings
from collections import deque
from itertools import count
from pathlib import Path

import cv2

from .config import Settings

log = logging.getLogger("plates")

# Harmless notices from inside EasyOCR / PyTorch that read like failures in the server log.
warnings.filterwarnings("ignore", message=r"torch\.quantize_per_tensor.*deprecated", category=UserWarning)
warnings.filterwarnings("ignore", message=r"'pin_memory' argument is set as true", category=UserWarning)

# classes of the seatbelt classifier that mean "no belt" (names are normalised first)
NO_BELT_PREFIXES = ("no", "not", "without")
SEATBELT_VEHICLES = ("car", "heavy_vehicle")   # motorbikes have no seatbelt to check

PLATE_RE = re.compile(r"[^A-Z0-9 ]")
VEHICLE_PAD = 0.05     # extra margin around the vehicle bbox, as a fraction of its size
PLATE_PAD = 0.10
EVENT_WIDTH = 480      # vehicle photo is downscaled to this width before encoding


def _data_url(img, quality, max_w):
    if img.shape[1] > max_w:
        h = int(round(img.shape[0] * max_w / img.shape[1]))
        img = cv2.resize(img, (max_w, h), interpolation=cv2.INTER_AREA)
    ok, jpg = cv2.imencode(".jpg", img, [cv2.IMWRITE_JPEG_QUALITY, quality])
    if not ok:
        return None
    return "data:image/jpeg;base64," + base64.b64encode(jpg.tobytes()).decode("ascii")


def _crop(frame, box, pad):
    h, w = frame.shape[:2]
    x1, y1, x2, y2 = box
    px, py = (x2 - x1) * pad, (y2 - y1) * pad
    x1, y1 = max(0, int(x1 - px)), max(0, int(y1 - py))
    x2, y2 = min(w, int(x2 + px)), min(h, int(y2 + py))
    if x2 - x1 < 2 or y2 - y1 < 2:
        return None
    return frame[y1:y2, x1:x2]


class PlateReader:
    def __init__(self, settings: Settings, on_event, current_job):
        self.s = settings
        self.on_event = on_event            # (event: dict) from the worker thread
        self.current_job = current_job      # () -> int; events of an older job are discarded
        self.model = None
        self.ocr = None
        self.belt_model = None
        self.belt_no_idx = []
        self.recent = deque(maxlen=settings.gate_keep)
        self._ids = count(1)
        self._q = queue.Queue(maxsize=settings.plate_queue)
        self._thread = None

    # ---- lifecycle -------------------------------------------------------
    def load(self):
        """Load models and start the worker. A missing plate model disables stage 2 only."""
        if self.s.plate_model and Path(self.s.plate_model).is_file():
            try:
                import numpy as np
                from ultralytics import YOLO
                self.model = YOLO(self.s.plate_model)
                self.model.predict(np.zeros((self.s.plate_imgsz, self.s.plate_imgsz, 3), np.uint8),
                                   imgsz=self.s.plate_imgsz, verbose=False)
                log.info("plate model loaded: %s", Path(self.s.plate_model).name)
            except Exception:  # noqa: BLE001
                log.exception("plate model failed to load; gate events will have no plate")
                self.model = None
        else:
            log.warning("plate model not found (%s); gate events will have no plate", self.s.plate_model)

        if self.model is not None and self.s.ocr:
            try:
                try:   # python.org builds on macOS ship no CA bundle; EasyOCR downloads weights once
                    import certifi
                    os.environ.setdefault("SSL_CERT_FILE", certifi.where())
                except ImportError:
                    pass
                import easyocr
                import torch
                # Some builds (macOS arm64) start with no quantization engine selected. EasyOCR then
                # fails to quantize and silently keeps the float model, so select one first.
                engines = torch.backends.quantized.supported_engines
                if torch.backends.quantized.engine == "none" and "qnnpack" in engines:
                    torch.backends.quantized.engine = "qnnpack"
                self.ocr = easyocr.Reader(["en"], gpu=False, verbose=False)
                int8 = any(".quantized." in type(m).__module__ for m in self.ocr.recognizer.modules())
                log.info("OCR ready (EasyOCR, recognizer %s, engine %s)",
                         "int8" if int8 else "float32", torch.backends.quantized.engine)
            except Exception as e:  # noqa: BLE001
                log.warning("OCR unavailable (%s); plates will be photographed but not read", e)

        self._load_seatbelt()
        self._thread = threading.Thread(target=self._run, name="plates", daemon=True)
        self._thread.start()

    def _load_seatbelt(self):
        path = self.s.seatbelt_model
        if not (path and Path(path).is_file()):
            log.warning("seatbelt model not found (%s); compliance will not be checked", path)
            return
        try:
            import numpy as np
            from ultralytics import YOLO
            model = YOLO(path)
            names = model.names
            no_idx = [i for i, n in names.items()
                      if re.sub(r"[^a-z]+", "_", str(n).lower()).strip("_").startswith(NO_BELT_PREFIXES)]
            if not no_idx or len(no_idx) == len(names):
                raise ValueError(f"cannot tell which class means 'no seatbelt': {names}")
            model.predict(np.zeros((self.s.seatbelt_imgsz,) * 2 + (3,), np.uint8),
                          imgsz=self.s.seatbelt_imgsz, verbose=False)
            self.belt_model, self.belt_no_idx = model, no_idx
            log.info("seatbelt model loaded: classes=%s, no-belt=%s", names, [names[i] for i in no_idx])
        except Exception:  # noqa: BLE001
            log.exception("seatbelt model failed to load; compliance will not be checked")

    def clear(self):
        self.recent.clear()
        try:
            while True:
                self._q.get_nowait()
        except queue.Empty:
            pass

    # ---- called from the inference thread --------------------------------
    def submit(self, job, frame, box, track_id, vehicle_class, video_time):
        """Crop the vehicle (cheap) and queue it. Never blocks the tracker."""
        crop = _crop(frame, box, VEHICLE_PAD)
        if crop is None:
            return
        item = (job, crop.copy(), track_id, vehicle_class, video_time, time.time())
        try:
            self._q.put_nowait(item)
        except queue.Full:   # plate stage is saturated: still log the crossing, just unread
            self._emit(*item, plate=None, belt=None)

    # ---- worker ----------------------------------------------------------
    def _run(self):
        while True:
            item = self._q.get()
            try:
                self._emit(*item, plate=self._read_plate(item[1]),
                           belt=self._classify_seatbelt(item[1], item[3]))
            except Exception:  # noqa: BLE001
                log.exception("gate event failed")

    def _read_plate(self, vehicle):
        if self.model is None:
            return None
        res = self.model.predict(vehicle, imgsz=self.s.plate_imgsz, conf=self.s.plate_conf,
                                 verbose=False)[0]
        boxes = res.boxes
        if boxes is None or len(boxes) == 0:
            return None
        best = int(boxes.conf.argmax())
        plate_img = _crop(vehicle, boxes.xyxy[best].cpu().numpy().tolist(), PLATE_PAD)
        if plate_img is None:
            return None
        return {"image": plate_img, "conf": float(boxes.conf[best]), "text": self._ocr(plate_img)}

    def _classify_seatbelt(self, vehicle, vehicle_class):
        """-> (status, confidence) or None. Violation when P(no belt) >= threshold."""
        if self.belt_model is None or vehicle_class not in SEATBELT_VEHICLES:
            return None
        probs = self.belt_model.predict(vehicle, imgsz=self.s.seatbelt_imgsz, verbose=False)[0].probs
        if probs is None:
            return None
        data = probs.data.cpu().numpy()
        p_no = float(sum(data[i] for i in self.belt_no_idx))
        if p_no >= self.s.seatbelt_thresh:
            return "NO_SEATBELT", p_no
        return "SEATBELT_ON", 1.0 - p_no

    def _ocr(self, plate_img):
        if self.ocr is None:
            return None
        gray = cv2.cvtColor(plate_img, cv2.COLOR_BGR2GRAY)
        if gray.shape[1] < 200:    # OCR is far more accurate on larger text
            k = 200 / gray.shape[1]
            gray = cv2.resize(gray, None, fx=k, fy=k, interpolation=cv2.INTER_CUBIC)
        parts = self.ocr.readtext(gray, detail=0, paragraph=False,
                                  allowlist="ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789 ")
        text = " ".join(" ".join(parts).upper().split())
        text = PLATE_RE.sub("", text).strip()
        return text or None

    def _emit(self, job, vehicle, track_id, vehicle_class, video_time, ts, plate, belt):
        if job != self.current_job():
            return
        text = plate["text"] if plate else None
        event = {
            "type": "gate_event",
            "id": next(self._ids),
            "job": job,
            "track_id": track_id,
            "vehicle_class": vehicle_class,
            "timestamp": round(ts, 3),
            "video_time": round(video_time, 3),
            "plate_text": text,
            "plate_conf": round(plate["conf"], 3) if plate else None,
            "status": "TOLL LOGGED" if text else ("PLATE UNREAD" if plate else "NO PLATE"),
            "image": _data_url(vehicle, 80, EVENT_WIDTH),
            "plate_image": _data_url(plate["image"], 85, 240) if plate else None,
            "seatbelt_status": belt[0] if belt else None,
            "seatbelt_conf": round(belt[1], 3) if belt else None,
        }
        self.recent.append(event)
        self.on_event(event)
