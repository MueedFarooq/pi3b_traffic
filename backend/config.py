"""Pipeline settings. Every value can be overridden with a TRAFFIC_* environment variable."""
import os
from dataclasses import dataclass
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
CLASSES = ("car", "heavy_vehicle", "motorbike")


def _env(name, default, cast=str):
    raw = os.environ.get(f"TRAFFIC_{name}")
    return default if raw is None else cast(raw)


def _bool(raw):
    return str(raw).lower() in ("1", "true", "yes", "on")


@dataclass(frozen=True)
class Settings:
    model: str = _env("MODEL", str(BASE_DIR / "best_ncnn_model"))
    tracker: str = _env("TRACKER", str(BASE_DIR / "bytetrack.yaml"))
    imgsz: int = _env("IMGSZ", 416, int)
    threads: int = _env("THREADS", 3, int)                # NCNN/torch/OpenCV threads; leave a core free
    track_conf: float = _env("TRACK_CONF", 0.10, float)   # low, so ByteTrack's second pass can use it
    count_conf: float = _env("COUNT_CONF", 0.35, float)   # cutoff for reporting and counting
    iou: float = _env("IOU", 0.50, float)
    line_ratio: float = _env("LINE_RATIO", 0.75, float)
    queue_size: int = _env("QUEUE_SIZE", 2, int)          # bounded ingestion queue (2-3 frames)
    realtime: bool = _env("REALTIME", True, _bool)        # pace file reads at the source FPS
    stream_width: int = _env("STREAM_WIDTH", 960, int)    # MJPEG frames are downscaled to this width
    jpeg_quality: int = _env("JPEG_QUALITY", 75, int)
    frontend_dir: str = _env("FRONTEND_DIR", "")          # built React app served at "/"
    allow_remote_start: bool = _env("ALLOW_REMOTE_START", False, _bool)  # /api/start from non-loopback
    plate_model: str = _env("PLATE_MODEL", str(BASE_DIR / "licence_plat_model" / "best.pt"))
    plate_imgsz: int = _env("PLATE_IMGSZ", 640, int)
    plate_conf: float = _env("PLATE_CONF", 0.25, float)
    ocr: bool = _env("OCR", True, _bool)                  # EasyOCR on the plate crop (skipped if not installed)
    plate_queue: int = _env("PLATE_QUEUE", 8, int)        # crossings waiting for the plate stage
    gate_keep: int = _env("GATE_KEEP", 20, int)           # recent gate events replayed to late joiners
    seatbelt_model: str = _env("SEATBELT_MODEL", str(BASE_DIR / "seat-belt-classification_model" / "best.pt"))
    seatbelt_imgsz: int = _env("SEATBELT_IMGSZ", 224, int)
    seatbelt_thresh: float = _env("SEATBELT_THRESH", 0.5, float)  # P(no seatbelt) at/above this = violation
    prune_every: int = 100
    prune_after: int = 300

    def public(self):
        return {
            "model": Path(self.model).name, "tracker": Path(self.tracker).name,
            "imgsz": self.imgsz, "threads": self.threads, "track_low_thresh": self.track_conf, "track_buffer": 30,
            "count_conf": self.count_conf, "iou": self.iou, "line_ratio": self.line_ratio,
            "queue_size": self.queue_size, "realtime": self.realtime,
            "stream_width": self.stream_width, "jpeg_quality": self.jpeg_quality,
            "plate_model": Path(self.plate_model).name, "plate_conf": self.plate_conf, "ocr": self.ocr,
            "seatbelt_model": Path(self.seatbelt_model).name, "seatbelt_thresh": self.seatbelt_thresh,
            "classes": list(CLASSES),
        }
