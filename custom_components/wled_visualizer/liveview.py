"""Read-only, shared WLED streaming core; callers own the aiohttp session."""
import asyncio
from dataclasses import dataclass
import logging
import re
from typing import Callable
from urllib.parse import urlsplit
import aiohttp
from .decoder import Geometry, Frame, decode_frame

_LOG = logging.getLogger(__name__)


@dataclass(frozen=True, slots=True)
class Controller:
    base_url: str
    mac: str
    geometry: Geometry

    def __post_init__(self):
        p = urlsplit(self.base_url)
        if p.scheme != 'http' or not p.hostname or p.username or p.password or p.path not in ('', '/') or p.query or p.fragment:
            raise ValueError('Expected configured WLED HTTP origin')
        mac = self.mac.replace(':', '').replace('-', '').lower()
        if not re.fullmatch('[0-9a-f]{12}', mac):
            raise ValueError('Invalid controller MAC')
        object.__setattr__(self, 'mac', mac)
        object.__setattr__(self, 'base_url', self.base_url.rstrip('/'))


@dataclass(frozen=True, slots=True)
class Event:
    mode: str
    frame: Frame | None = None
    reason: str = ''


@dataclass(slots=True)
class _Listener:
    callback: Callable[[Event], None]
    fps: int
    last: float = float('-inf')


class LiveView:
    """One stream per controller, no dependency on playback or light state."""
    def __init__(self, session: aiohttp.ClientSession, controller: Controller, *, frame_timeout=5.0, retry_min=1.0, retry_max=30.0):
        if not 0 < frame_timeout or not 0 < retry_min <= retry_max:
            raise ValueError('Invalid timeout or backoff')
        self.session, self.controller = session, controller
        self.frame_timeout, self.retry_min, self.retry_max = frame_timeout, retry_min, retry_max
        self._listeners: dict[object, _Listener] = {}
        self._task: asyncio.Task | None = None
        self._closed = False

    def subscribe(self, callback: Callable[[Event], None], fps: int = 15) -> Callable[[], None]:
        if self._closed:
            raise RuntimeError('Stream closed')
        if type(fps) is not int or not 1 <= fps <= 15 or not callable(callback):
            raise ValueError('Expected callback and integer FPS 1–15')
        token = object()
        self._listeners[token] = _Listener(callback, fps)
        if self._task is None or self._task.done():
            self._start()
        def unsubscribe():
            self._listeners.pop(token, None)
            if not self._listeners and self._task and not self._task.done() and self._task is not asyncio.current_task():
                self._task.cancel()
        return unsubscribe

    def _start(self):
        task = asyncio.create_task(self._run())
        self._task = task
        task.add_done_callback(self._finished)

    def _finished(self, task):
        if not task.cancelled():
            exc = task.exception()
            if exc:
                _LOG.error('Unexpected preview failure: %s', exc)
        if self._task is task:
            self._task = None
            # A new subscriber may have arrived while cancellation was unwinding.
            if self._listeners and not self._closed:
                self._start()

    def _emit(self, event: Event):
        now = asyncio.get_running_loop().time()
        for token, listener in list(self._listeners.items()):
            if token not in self._listeners:
                continue
            if event.mode == 'live' and now - listener.last < 1 / listener.fps:
                continue
            try:
                listener.callback(event)
                if event.mode == 'live':
                    listener.last = now
            except Exception:
                _LOG.exception('Preview subscriber failed')
                self._listeners.pop(token, None)

    async def _verify(self):
        async with self.session.get(self.controller.base_url + '/json/info', timeout=aiohttp.ClientTimeout(total=5), allow_redirects=False) as response:
            if response.status != 200:
                raise ValueError('Controller info unavailable')
            info = await response.json(content_type=None)
        if not isinstance(info, dict) or str(info.get('mac', '')).replace(':', '').replace('-', '').lower() != self.controller.mac:
            raise ValueError('Controller identity mismatch')
        leds = info.get('leds')
        g = self.controller.geometry
        if not isinstance(leds, dict) or leds.get('count') != g.count:
            raise ValueError('Controller LED count mismatch')
        matrix = leds.get('matrix')
        if g.matrix:
            if not isinstance(matrix, dict) or (matrix.get('w'), matrix.get('h')) != (g.width, g.height):
                raise ValueError('Controller matrix geometry mismatch')
        elif matrix:
            raise ValueError('Controller is configured as a matrix')

    async def _run(self):
        loop = asyncio.get_running_loop()
        delay = self.retry_min
        while self._listeners and not self._closed:
            try:
                self._emit(Event('waiting', reason='Connecting'))
                if not self._listeners:
                    return
                await self._verify()
                async with self.session.ws_connect(self.controller.base_url + '/ws', heartbeat=15, max_msg_size=65536, timeout=aiohttp.ClientWSTimeout(ws_receive=None, ws_close=2)) as ws:
                    # Sole application-level command: request Peek pixels. No lighting writes.
                    await ws.send_json({'lv': True})
                    last_frame = loop.time()
                    while self._listeners and not self._closed:
                        remaining = self.frame_timeout - (loop.time() - last_frame)
                        if remaining <= 0:
                            raise TimeoutError('No full-resolution pixel frame')
                        msg = await asyncio.wait_for(ws.receive(), timeout=remaining)
                        if msg.type not in (aiohttp.WSMsgType.TEXT, aiohttp.WSMsgType.BINARY):
                            raise ConnectionError('WLED stream closed')
                        frame = decode_frame(msg.data, self.controller.geometry)
                        if frame is None:
                            continue
                        last_frame = loop.time()
                        delay = self.retry_min
                        self._emit(Event('live', frame))
            except (aiohttp.ClientError, TimeoutError, ConnectionError, ValueError, TypeError, KeyError) as exc:
                if not self._listeners or self._closed:
                    break
                self._emit(Event('waiting', reason=str(exc) or 'Frame timeout'))
                if self._listeners:
                    await asyncio.sleep(delay)
                delay = min(self.retry_max, delay * 2)

    async def close(self):
        self._closed = True
        self._listeners.clear()
        task = self._task
        if task is not None:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


class StreamPool:
    """All consumers in one process share one stream per verified MAC."""
    def __init__(self, session):
        self.session = session
        self._streams: dict[str, LiveView] = {}
        self._closed = False

    def get(self, controller: Controller) -> LiveView:
        if self._closed:
            raise RuntimeError('Pool closed')
        existing = self._streams.get(controller.mac)
        if existing:
            if existing.controller != controller:
                raise ValueError('Conflicting controller configuration for MAC')
            return existing
        stream = LiveView(self.session, controller)
        self._streams[controller.mac] = stream
        return stream

    async def close(self):
        self._closed = True
        await asyncio.gather(*(s.close() for s in self._streams.values()))
        self._streams.clear()
