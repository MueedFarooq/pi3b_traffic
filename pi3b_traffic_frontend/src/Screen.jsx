import { useEffect, useRef } from "react";
import { MjpegParser } from "./mjpeg.js";
import { drawOverlay } from "./drawOverlay.js";

const META_WAIT_MS = 250; // show an image without overlay if its metadata never arrives

/**
 * One canvas: the MJPEG frame is drawn letterboxed, then the overlay for the *same* frame id
 * is projected into that rectangle. Nothing plays on its own, so nothing can drift.
 */
export default function Screen({ job, running, metaRef, hasFrameRef }) {
  const canvasRef = useRef(null);
  const wrapRef = useRef(null);
  const pending = useRef(null); // newest decoded image waiting for its metadata
  const shown = useRef(null);   // { bitmap, meta } currently on screen

  // new job: drop the previous picture
  useEffect(() => {
    pending.current?.bitmap.close();
    shown.current?.bitmap.close();
    pending.current = shown.current = null;
    hasFrameRef.current = false;
  }, [job, hasFrameRef]);

  // canvas pixel size follows its box (crisp on retina / 4K)
  useEffect(() => {
    const wrap = wrapRef.current, c = canvasRef.current;
    const fit = () => {
      const dpr = window.devicePixelRatio || 1;
      c.width = Math.max(1, Math.round(wrap.clientWidth * dpr));
      c.height = Math.max(1, Math.round(wrap.clientHeight * dpr));
    };
    fit();
    const ro = new ResizeObserver(fit);
    ro.observe(wrap);
    return () => ro.disconnect();
  }, []);

  // MJPEG reader, one per running job
  useEffect(() => {
    if (!running) return;
    const ac = new AbortController();
    (async () => {
      try {
        const res = await fetch("/video_feed", { signal: ac.signal });
        const reader = res.body.getReader();
        const parser = new MjpegParser();
        for (;;) {
          const { done, value } = await reader.read();
          if (done) break;
          for (const f of parser.push(value)) {
            const bitmap = await createImageBitmap(new Blob([f.jpeg], { type: "image/jpeg" }));
            pending.current?.bitmap.close();
            pending.current = { bitmap, frameId: f.frameId, t: performance.now() };
          }
        }
      } catch (e) {
        if (e.name !== "AbortError") console.warn("video stream ended:", e);
      }
    })();
    return () => ac.abort();
  }, [running, job]);

  // render loop
  useEffect(() => {
    let raf;
    const tick = () => {
      raf = requestAnimationFrame(tick);
      const c = canvasRef.current;
      const ctx = c.getContext("2d");

      const p = pending.current;
      if (p) {
        const meta = metaRef.current.get(p.frameId);
        if (meta || performance.now() - p.t > META_WAIT_MS) {
          shown.current?.bitmap.close();
          shown.current = { bitmap: p.bitmap, meta };
          pending.current = null;
          hasFrameRef.current = true;
        }
      }

      ctx.fillStyle = "#000";
      ctx.fillRect(0, 0, c.width, c.height);
      const s = shown.current;
      if (!s) return;
      const { width: iw, height: ih } = s.bitmap;
      const k = Math.min(c.width / iw, c.height / ih);
      const r = { w: iw * k, h: ih * k };
      r.x = (c.width - r.w) / 2;
      r.y = (c.height - r.h) / 2;
      ctx.drawImage(s.bitmap, r.x, r.y, r.w, r.h);
      if (s.meta) drawOverlay(ctx, r, s.meta);
    };
    raf = requestAnimationFrame(tick);
    return () => cancelAnimationFrame(raf);
  }, [metaRef, hasFrameRef]);

  return (
    <div className="screen" ref={wrapRef}>
      <canvas ref={canvasRef} />
    </div>
  );
}
