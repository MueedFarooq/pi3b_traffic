import { useEffect, useRef, useState } from "react";
import Screen from "./Screen.jsx";
import TollLog from "./TollLog.jsx";
import { useBackend } from "./useBackend.js";

const CLASSES = ["car", "heavy_vehicle", "motorbike"];

function headline(conn, status) {
  if (conn !== "connected") {
    return conn === "offline"
      ? ["PI UNREACHABLE", "Retrying… is the server running on the Pi?"]
      : ["CONNECTING TO PI…", null];
  }
  switch (status?.state) {
    case "loading": return ["CONNECTED - LOADING MODEL", "The Pi is loading the NCNN model…"];
    case "idle": return ["CONNECTED - AWAITING PI EXECUTION", "On the Pi run:  python run_demo.py --video video/<file>.mp4"];
    case "starting": return ["CONNECTING TO SOURCE…", "Opening the video / camera on the Pi"];
    case "running": return ["STARTING STREAM…", null];
    case "error": return ["PI ERROR", status.error];
    default: return ["CONNECTED", null];
  }
}

function Summary({ status }) {
  const s = status.summary ?? {};
  const counts = s.counts ?? status.counts;
  return (
    <div className="summary">
      <h2>{status.state === "stopped" ? "RUN STOPPED" : "VIDEO COMPLETE"} — FINAL TALLIES</h2>
      <div className="grid">
        {CLASSES.map((c) => (
          <div key={c} className={`tile ${c}`}>
            <span>{c.replace("_", " ")}</span>
            <b>{counts?.[c] ?? 0}</b>
          </div>
        ))}
        <div className="tile total"><span>total</span><b>{s.total ?? status.total}</b></div>
      </div>
      <p>
        {s.video} · {s.resolution} · {s.frames_processed} frames processed
        ({s.frames_dropped} skipped) · {s.duration_s}s
      </p>
      <p className="hint">Run the CLI again on the Pi to process another video.</p>
    </div>
  );
}

export default function App() {
  const { conn, status, tollLogs, metaRef } = useBackend();
  const hasFrameRef = useRef(false);
  const state = conn === "connected" ? status?.state : null;
  const running = state === "running";
  const done = state === "finished" || state === "stopped";

  // `hasFrameRef` is written by the render loop; poll it to hide the "starting" message
  const [hasFrame, setHasFrame] = useState(false);
  useEffect(() => {
    const id = setInterval(() => setHasFrame((v) => (v === hasFrameRef.current ? v : hasFrameRef.current)), 100);
    return () => clearInterval(id);
  }, []);

  const [title, sub] = headline(conn, status);
  const showMessage = !(running && hasFrame) && !(done && hasFrame);
  const live = running && hasFrame;

  return (
    <div className="app">
      <Screen job={status?.job} running={running} metaRef={metaRef} hasFrameRef={hasFrameRef} />

      <div className={`pill ${conn === "connected" ? (live ? "live" : "ok") : conn === "offline" ? "off" : "wait"}`}>
        {live ? `LIVE · JOB ${status.job}` : conn.toUpperCase()}
      </div>

      {live && status.total_frames > 0 && (
        <div className="progress"><i style={{ width: `${Math.min(100, (100 * status.source_frame) / status.total_frames)}%` }} /></div>
      )}

      <TollLog logs={tollLogs} />

      {done && <div className="summary-wrap"><Summary status={status} /></div>}

      {showMessage && !done && (
        <div className="message">
          <h1>{title}</h1>
          {sub && <p>{sub}</p>}
        </div>
      )}
    </div>
  );
}
