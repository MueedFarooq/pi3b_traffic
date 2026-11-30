"""Tell the running edge server to process a video / camera, and follow its progress.

    python run_demo.py --video video/traffic_demo1.mp4
    python run_demo.py --video "rtsp://user:pass@192.168.1.108:554/stream1" --line-ratio 0.75
    python run_demo.py --video 0            # USB / CSI camera index
Live sources run until you press Ctrl+C.
"""
import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path


def call(base, path, body=None):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(base + path, data=data, method="POST" if body is not None else "GET",
                                 headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as r:
        return json.load(r)


def main():
    p = argparse.ArgumentParser(description="Start a traffic-counting run on the edge server")
    p.add_argument("--video", required=True,
                   help="video file on this machine, a stream URL (rtsp://, http://) or a camera index")
    p.add_argument("--line-ratio", type=float, default=None, metavar="R",
                   help="tripwire height as a fraction of frame height, 0-1 (default: server setting)")
    p.add_argument("--server", default="http://127.0.0.1:8000")
    p.add_argument("--detach", action="store_true", help="start the run and exit immediately")
    a = p.parse_args()

    live = "://" in a.video or a.video.isdigit()
    if live:
        video = a.video
    else:
        path = Path(a.video).expanduser().resolve()
        if not path.is_file():
            sys.exit(f"ERROR: video not found: {path}")
        video = str(path)
    if a.line_ratio is not None and not 0 < a.line_ratio < 1:
        sys.exit("ERROR: --line-ratio must be between 0 and 1")

    try:
        st0 = call(a.server, "/api/start", {"video": video, "line_ratio": a.line_ratio})
    except urllib.error.HTTPError as e:
        sys.exit(f"ERROR: {json.load(e).get('detail', e)}")
    except TimeoutError:
        sys.exit("ERROR: timed out waiting for the server (camera unreachable?)")
    except urllib.error.URLError as e:
        sys.exit(f"ERROR: cannot reach the server at {a.server} ({e.reason}). "
                 "Start it first: python run_backend.py")
    print(f"Processing {st0.get('video')} (tripwire at {st0.get('line_ratio')}) ... Ctrl+C to stop")
    if a.detach:
        return

    try:
        while True:
            st = call(a.server, "/api/status")
            if st["state"] != "running":
                break
            total = st["total_frames"] or "?"
            print(f"\r  frame {st['source_frame']}/{total}  {st['fps']:5.1f} fps  "
                  f"counted {st['total']:>4}  dropped {st['frames_dropped']}", end="", flush=True)
            time.sleep(0.5)
    except KeyboardInterrupt:
        print("\nStopping...")
        call(a.server, "/api/stop", {})
        time.sleep(1)
        st = call(a.server, "/api/status")

    print()
    s = st.get("summary") or {}
    if st["state"] == "error":
        sys.exit(f"ERROR: {st['error']}")
    print(f"===== TRAFFIC SUMMARY ({st['state']}) =====")
    print(f"Video resolution       : {s.get('resolution')}")
    print(f"Total frames processed : {s.get('frames_processed')}  (dropped {s.get('frames_dropped')})")
    for c, n in (s.get("counts") or {}).items():
        print(f"{c:<23}: {n}")
    print(f"{'Total vehicles':<23}: {s.get('total')}")


if __name__ == "__main__":
    main()
