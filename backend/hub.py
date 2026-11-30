"""Fan-out of inference output to browsers: JSON over WebSocket, JPEG frames over MJPEG."""
import asyncio

CLOSING_STATES = ("finished", "stopped", "error")


def _put_latest(q, item):
    while q.full():
        q.get_nowait()
    q.put_nowait(item)


class Hub:
    def __init__(self):
        self._ws = set()
        self._video = set()
        self.loop = None

    def bind(self, loop):
        self.loop = loop

    # JSON metadata must not be skipped (frames are matched to images by id),
    # so each WebSocket gets a deep queue; only a badly stalled client overflows it.
    def subscribe_ws(self):
        q = asyncio.Queue(maxsize=512)
        self._ws.add(q)
        return q

    def unsubscribe_ws(self, q):
        self._ws.discard(q)

    # Video is latest-wins: a slow viewer skips frames instead of lagging behind.
    def subscribe_video(self):
        q = asyncio.Queue(maxsize=1)
        self._video.add(q)
        return q

    def unsubscribe_video(self, q):
        self._video.discard(q)

    @property
    def clients(self):
        return len(self._ws)

    # --- called from worker threads ---
    def publish_frame_threadsafe(self, payload, jpeg):
        self._call(self._frame, payload, jpeg)

    def publish_status_threadsafe(self, status):
        self._call(self._status, status)

    def publish_event_threadsafe(self, event):
        self._call(self._event, event)

    def _call(self, fn, *args):
        if self.loop is not None:
            self.loop.call_soon_threadsafe(fn, *args)

    # --- event-loop side ---
    def _frame(self, payload, jpeg):
        for q in list(self._ws):          # metadata first, so it is there when the image lands
            _put_latest(q, payload)
        for q in list(self._video):
            _put_latest(q, (payload["frame_id"], jpeg))

    def _event(self, event):
        for q in list(self._ws):
            _put_latest(q, event)

    def _status(self, status):
        for q in list(self._ws):
            _put_latest(q, status)
        if status["state"] in CLOSING_STATES:
            for q in list(self._video):
                _put_latest(q, None)      # ends the MJPEG response
