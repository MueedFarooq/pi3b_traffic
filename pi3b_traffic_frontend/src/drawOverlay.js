const COLORS = {
  car: "#ff00ff",
  heavy_vehicle: "#ffff00",
  motorbike: "#ffa500",
};
const CLASSES = ["car", "heavy_vehicle", "motorbike"];

/**
 * Draws one metadata frame. `r` is the rectangle (canvas px) the video image occupies,
 * so boxes are projected from native video coordinates into exactly that rectangle.
 */
export function drawOverlay(ctx, r, frame) {
  const sx = r.w / frame.frame_size.width;
  const sy = r.h / frame.frame_size.height;
  const u = Math.max(0.6, r.h / 1080);

  ctx.save();
  ctx.beginPath();
  ctx.rect(r.x, r.y, r.w, r.h);
  ctx.clip();
  ctx.translate(r.x, r.y);
  ctx.textBaseline = "alphabetic";

  // tripwire
  const ly = frame.line.y * sy;
  ctx.save();
  ctx.strokeStyle = "#22d3ee";
  ctx.lineWidth = Math.max(2, 3 * u);
  ctx.setLineDash([16 * u, 10 * u]);
  ctx.lineDashOffset = -((performance.now() / 40) % (26 * u));
  ctx.beginPath();
  ctx.moveTo(0, ly);
  ctx.lineTo(r.w, ly);
  ctx.stroke();
  ctx.restore();

  // tracks
  ctx.lineWidth = Math.max(1.5, 2 * u);
  ctx.font = `600 ${Math.round(14 * u)}px system-ui, sans-serif`;
  for (const t of frame.tracks) {
    const [x1, y1, x2, y2] = t.bbox;
    const color = COLORS[t.class] ?? "#ffffff";
    const x = x1 * sx, y = y1 * sy, w = (x2 - x1) * sx, h = (y2 - y1) * sy;
    ctx.strokeStyle = color;
    ctx.strokeRect(x, y, w, h);

    const label = `${t.class} #${t.id}${t.counted ? " ✓" : ""}`;
    const tw = ctx.measureText(label).width + 8 * u;
    const th = 20 * u;
    const ty = Math.max(y, th);
    ctx.fillStyle = color;
    ctx.fillRect(x, ty - th, tw, th);
    ctx.fillStyle = "#000";
    ctx.fillText(label, x + 4 * u, ty - 6 * u);

    ctx.fillStyle = color;
    ctx.beginPath();
    ctx.arc(t.centroid[0] * sx, t.centroid[1] * sy, 4 * u, 0, Math.PI * 2);
    ctx.fill();
  }

  // dashboard
  const rows = [
    ["EDGE TRAFFIC COUNTER", "#ffffff"],
    ...CLASSES.map((c) => [`${c.toUpperCase()}: ${frame.counts[c] ?? 0}`, COLORS[c]]),
    [`TOTAL: ${frame.total}`, "#ffffff"],
    [`SEATBELT VIOLATIONS: ${frame.violations ?? 0}`, (frame.violations ?? 0) > 0 ? "#f87171" : "#4ade80"],
    [`PI FPS: ${frame.fps.toFixed(1)}  ·  ${frame.inference_ms.toFixed(0)} ms`, "#9aa4ae"],
  ];
  const fs = Math.round(18 * u), lh = 28 * u, pad = 12 * u;
  ctx.font = `700 ${fs}px system-ui, sans-serif`;
  const bw = Math.max(...rows.map(([s]) => ctx.measureText(s).width)) + pad * 2;
  ctx.fillStyle = "rgba(20,20,20,0.88)";
  ctx.fillRect(0, 0, bw, lh * rows.length + pad);
  rows.forEach(([s, c], i) => {
    ctx.fillStyle = c;
    ctx.fillText(s, pad, pad + lh * i + fs);
  });

  ctx.restore();
}
