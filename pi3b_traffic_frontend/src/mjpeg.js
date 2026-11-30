// Incremental parser for the Pi's multipart MJPEG stream. Each part carries
// Content-Length and X-Frame-Id headers; X-Frame-Id ties the image to its JSON metadata.

const CRLF2 = [13, 10, 13, 10];

function headerEnd(buf) {
  for (let i = 0; i + 3 < buf.length; i++) {
    if (buf[i] === CRLF2[0] && buf[i + 1] === CRLF2[1] && buf[i + 2] === CRLF2[2] && buf[i + 3] === CRLF2[3]) return i;
  }
  return -1;
}

export class MjpegParser {
  constructor() {
    this.buf = new Uint8Array(0);
    this.dec = new TextDecoder();
  }

  /** Feed a chunk; returns the complete frames it finished: [{ frameId, jpeg }]. */
  push(chunk) {
    const merged = new Uint8Array(this.buf.length + chunk.length);
    merged.set(this.buf);
    merged.set(chunk, this.buf.length);
    this.buf = merged;

    const out = [];
    for (;;) {
      const h = headerEnd(this.buf);
      if (h < 0) break;
      const head = this.dec.decode(this.buf.subarray(0, h));
      const len = Number(/content-length:\s*(\d+)/i.exec(head)?.[1]);
      const frameId = Number(/x-frame-id:\s*(\d+)/i.exec(head)?.[1]);
      const start = h + 4;
      if (!len) { this.buf = this.buf.subarray(start); continue; }
      if (this.buf.length < start + len) break;
      out.push({ frameId, jpeg: this.buf.slice(start, start + len) });
      this.buf = this.buf.subarray(start + len);
    }
    return out;
  }
}
