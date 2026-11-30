"""Start the edge server: python run_backend.py [--host 0.0.0.0] [--port 8000]"""
import argparse

import uvicorn

if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--host", default="0.0.0.0")
    p.add_argument("--port", type=int, default=8000)
    a = p.parse_args()
    uvicorn.run("backend.main:app", host=a.host, port=a.port, log_level="info")
