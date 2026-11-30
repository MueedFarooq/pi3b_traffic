import { useEffect, useRef, useState } from "react";

const KEEP_FRAMES = 400;
const KEEP_LOGS = 20; // oldest toll logs are dropped beyond this (images are large)

/**
 * WebSocket link to the Pi (auto-reconnect).
 *  conn   : "connecting" | "connected" | "offline"
 *  status : last status message from the Pi (state, job, counts, summary ...)
 *  tollLogs: newest-first gate events (vehicle photo + plate text) of the current job
 *  metaRef: Map frame_id -> metadata of the current job (kept in a ref; no re-render per frame)
 */
export function useBackend() {
  const [conn, setConn] = useState("connecting");
  const [status, setStatus] = useState(null);
  const [tollLogs, setTollLogs] = useState([]);
  const metaRef = useRef(new Map());
  const jobRef = useRef(null);

  useEffect(() => {
    let ws, timer, closed = false;
    const proto = location.protocol === "https:" ? "wss:" : "ws:";
    const url = `${proto}//${location.host}/ws/traffic`;

    const connect = () => {
      setConn("connecting");
      ws = new WebSocket(url);
      ws.onopen = () => setConn("connected");
      ws.onmessage = (ev) => {
        let msg;
        try { msg = JSON.parse(ev.data); } catch { return; }
        if (msg.type === "status") {
          if (msg.job !== jobRef.current) {
            jobRef.current = msg.job;
            metaRef.current.clear();
            setTollLogs([]);
          }
          setStatus(msg);
        } else if (msg.type === "gate_events") {   // replay for a late joiner (oldest first)
          jobRef.current = msg.job;
          setTollLogs(msg.events.slice().reverse().slice(0, KEEP_LOGS));
        } else if (msg.type === "gate_event") {
          if (msg.job !== jobRef.current) return;
          setTollLogs((logs) =>
            logs.some((l) => l.id === msg.id) ? logs : [msg, ...logs].slice(0, KEEP_LOGS));
        } else if (msg.type === "frame") {
          if (msg.job !== jobRef.current) return;
          const m = metaRef.current;
          m.set(msg.frame_id, msg);
          if (m.size > KEEP_FRAMES) m.delete(m.keys().next().value);
        }
      };
      ws.onclose = () => {
        if (closed) return;
        setConn("offline");
        timer = setTimeout(connect, 1500);
      };
      ws.onerror = () => ws.close();
    };

    connect();
    return () => { closed = true; clearTimeout(timer); ws?.close(); };
  }, []);

  return { conn, status, tollLogs, metaRef };
}
