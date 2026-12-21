import os
import decky
import asyncio
import time
from typing import Any, Awaitable, Callable, Iterable
from openrgb import OpenRGBClient
from openrgb.orgb import LED, Device, Zone
from openrgb.utils import OpenRGBDisconnected, RGBColor

SERVER_HOST = "127.0.0.1"
SERVER_PORT = 6742
CLIENT_NAME = "Decky-OpenRGB"
RECONNECT_DELAY = 5
_FAILED = object()
BLACK = RGBColor.fromHEX("#000000")
WHITE = RGBColor.fromHEX("#ffffff")
STEAM_ACCENT = RGBColor.fromHEX("#1a9fff")

Frame = dict[int, list[RGBColor]] # devie id, RGBColor/led
WriteFn = Callable[[Frame], Awaitable[bool]]

def clamp(x: float) -> float:
    return max(0.0, min(1.0, x))

def mix(a: RGBColor, b: RGBColor, t: float) -> RGBColor:
    return RGBColor(
        int(a.red +(b.red -a.red) *t),
        int(a.green +(b.green -a.green) *t),
        int(a.blue +(b.blue -a.blue) *t)
    )

class Layer:
    z = 0
    animated = False

    def __init__(self, devices: Iterable[int] | None = None):
        self.devices = None if devices is None else set(devices)
        self.finished = False

    def start(self, now: float) -> None:
        pass

    def render(self, now: float, frame: Frame) -> None:
        raise NotImplementedError

    def _targets(self, frame: Frame) -> list[int]:
        return [device for device in frame if self.devices is None or device in self.devices]

class BaseLayer(Layer):
    def __init__(self):
        super().__init__()
        self.colors: Frame = {}

    def set_device(self, device_id: int, colors: Iterable[RGBColor]) -> None:
        self.colors[device_id] = [color for color in colors]

    def paint(self, device_id: int, indices: Iterable[int], color: RGBColor) -> None:
        leds = self.colors.get(device_id)
        if leds is None:
            return
        for i in indices:
            if 0 <= i < len(leds):
                leds[i] = color

    def render(self, now: float, frame: Frame) -> None:
        for device, colors in self.colors.items():
            leds = frame.get(device)
            if leds is None:
                continue
            for i in range(min(len(leds), len(colors))):
                leds[i] = colors[i]

class ProgressLayer(Layer):
    z = 10

    def __init__(self, color: RGBColor = STEAM_ACCENT, devices: Iterable[int] | None = None):
        super().__init__(devices)
        self.color = color
        self.progress = 0.0

    def set(self, progress: float) -> None:
        self.progress = clamp(progress)

    def render(self, now: float, frame: Frame) -> None:
        for device in self._targets(frame):
            leds = frame[device]
            n = len(leds)
            if n == 0:
                continue
            filled = self.progress *n
            full = int(filled)
            partial = filled -full

            for i in range(min(full, n)):
                leds[i] = self.color
            if full < n:
                leds[full] = mix(leds[full], self.color, partial)

class FlashLayer(Layer):
    z = 20
    animated = True

    def __init__(
        self,
        attack: float = 0.6,
        decay: float = 1.4,
        color: RGBColor = RGBColor.fromHEX("#ffffff"),
        devices: Iterable[int] | None = None
    ):
        super().__init__(devices)
        self.attack = attack
        self.decay = decay
        self.color = color
        self._t0 = 0.0

    def start(self, now: float) -> None:
        self._t0 = now

    def render(self, now: float, frame: Frame) -> None:
        t = now -self._t0

        if t >= self.attack +self.decay:
            self.finished = True
            return

        alpha = t /self.attack if t < self.attack else 1 -((t -self.attack) /self.decay)

        for device in self._targets(frame):
            leds = frame[device]
            for i in range(len(leds)):
                leds[i] = mix(leds[i], self.color, alpha)

class Engine:
    def __init__(self, write: WriteFn, fps: int = 30) -> None:
        self._write = write
        self.fps = fps

        self.sizes: dict[int, int] = {}
        self.base = BaseLayer()
        self._layers: list[Layer] = []
        self._progress: ProgressLayer | None = None

        self._last: Frame = {}
        self._wake = asyncio.Event()
        self._task: asyncio.Task | None = None

    def start(self) -> None:
        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run())

    async def stop(self) -> None:
        if self._task is not None:
            self._task.cancel()
            await asyncio.gather(self._task, return_exceptions=True)
            self._task = None

    def wake(self) -> None:
        self._wake.set()

    def resync(self) -> None:
        self._last.clear()
        self.wake()

    def set_devices(self, sizes: dict[int, int]) -> None:
        self.sizes = sizes
        self.resync()

    def set_base(self, colors: Frame) -> None:
        for device, leds in colors.items():
            self.base.set_device(device, leds)
        self.wake()

    def paint(self, device_id: int, indices: Iterable[int], color: RGBColor) -> None:
        self.base.paint(device_id, indices, color)
        self.wake()

    def export_base(self) -> Frame:
        return { device: colors for device, colors in self.base.colors.items() }

    def add(self, layer: Layer) -> Layer:
        layer.start(time.monotonic())
        self._layers.append(layer)
        self.wake()
        return layer

    def remove(self, layer: Layer) -> None:
        if layer in self._layers:
            self._layers.remove(layer)
            self.wake()

    def flash(self, quick: bool = False, color: RGBColor = WHITE) -> FlashLayer:
        attack, decay = (0.2, 0.5) if quick else (0.6, 1.4)
        return self.add(FlashLayer(attack, decay, color))

    def set_progress(self, active: bool, ratio: float = 0.0) -> None:
        if not active:
            if self._progress is not None:
                self.remove(self._progress)
                self._progress = None

        if self._progress is None or self._progress not in self._layers:
            self._progress = self.add(ProgressLayer())

        self._progress.set(ratio)
        self.wake()

    async def _flush(self, frame: Frame) -> bool:
        changed = { device: leds for device, leds in frame.items() if self._last.get(device) != leds }

        if not changed:
            return True

        if await self._write(changed):
            self._last.update(changed)
            return True

        self._last.clear()
        return False

    def _compose(self, now: float) -> Frame:
        frame: Frame = { device: [BLACK] *leds for device, leds in self.sizes.items() }

        self.base.render(now, frame)
        for layer in sorted(self._layers, key=lambda layer: layer.z):
            layer.render(now, frame)

        return frame

    def _animating(self) -> bool:
        return any(layer.animated and not layer.finished for layer in self._layers)

    async def _run(self) -> None:
        while True:
            await self._wake.wait()
            self._wake.clear()

            while True:
                ok = True

                try:
                    ok = await self._flush(self._compose(time.monotonic()))
                    self._layers = [layer for layer in self._layers if not layer.finished]
                    keep_going = self._animating()
                except:
                    decky.logger.exception("Effects: render failed")
                    keep_going = False

                if not ok:
                    await asyncio.sleep(0.25)
                    keep_going = keep_going or self._animating()
                    if not keep_going:
                        break
                    continue

                if not keep_going:
                    break

                await asyncio.sleep(1 /self.fps)


class Plugin:
    def _set_engine(self) -> None:
        client = self.client
        if client is None:
            return

        self.engine.set_devices({ device.id: len(device.colors) for device in client.ee_devices })
        self.engine.set_base({ device.id: [RGBColor.fromHEX("#ff0000")] *len(device.colors) for device in client.ee_devices })
        decky.logger.info(f"Engine devices: {self.engine.sizes}")

    def _create_client(self) -> OpenRGBClient:
        client = OpenRGBClient(SERVER_HOST, SERVER_PORT, CLIENT_NAME)

        try:
            for device in client.ee_devices:
                device.set_custom_mode()
        except:
            try:
                client.disconnect()
            except:
                pass
            raise

        return client

    async def _connection_loop(self):
        while self.client is None:
            try:
                client = await asyncio.to_thread(self._create_client)
                self.client = client
                decky.logger.info("Connected to OpenRGB SDK server")
                self._set_engine()
                return
            except Exception as e:
                decky.logger.warning(f"OpenRGB server is unavailable: {e}. Retrying in {RECONNECT_DELAY} seconds...")

            await asyncio.sleep(RECONNECT_DELAY)

    def _start_reconnect(self) -> None:
        if self._reconnect_task is not None and not self._reconnect_task.done():
            return

        self._reconnect_task = asyncio.create_task(self._connection_loop())

    def _handle_disconnect(self, dead_client: OpenRGBClient) -> None:
        if self.client is not dead_client:
            return

        self.client = None

        try:
            dead_client.disconnect()
        except:
            pass

        self._start_reconnect()

    async def _try(self, operation: str, fn: Callable[[], Any], default: Any = False) -> Any:
        client = self.client
        if client is None:
            return default

        try:
            return await asyncio.to_thread(fn)
        except OpenRGBDisconnected as e:
            decky.logger.error(f"OpenRGB disconnected during {operation}: {e}. Reconnecting...")
            self._handle_disconnect(client)
            return default
        except Exception as e:
            decky.logger.error(f"OpenRGB operation {operation} failed: {e}")
            return default

    async def _write_frame(self, frame: Frame) -> bool:
        client = self.client
        if client is None:
            return False

        def _write():
            for device in client.ee_devices:
                colors = frame.get(device.id)
                if colors:
                    device.set_colors(colors, fast=True)

        return await self._try("render", _write, default = _FAILED) is not _FAILED

    async def _main(self):
        self.client = None
        self._reconnect_task = None
        self._start_reconnect()

        self.engine = Engine(self._write_frame)
        self.engine.start()

        decky.logger.info("Hello World!")

    async def _unload(self):
        if self._reconnect_task is not None:
            self._reconnect_task.cancel()

        client = self.client
        if client is not None:
            try:
                client.disconnect()
            except:
                pass

            self.client = None

        await self.engine.stop()
        decky.logger.info("Goodnight World!")
        pass

    async def _uninstall(self):
        decky.logger.info("Goodbye World!")
        pass

    async def paint(self, hue: int):
        client = self.client
        if client is None:
            return

        self.engine.paint(0, list(range(len(client.ee_devices[0].colors))), RGBColor.fromHSV(hue, 100, 100))

    async def celebrate(self, quick: bool = False):
        self.engine.flash(quick)

    async def progressBar(self, active: bool, ratio: float):
        self.engine.set_progress(active, ratio)
