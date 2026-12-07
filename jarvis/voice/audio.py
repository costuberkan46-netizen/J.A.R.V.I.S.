"""Mikrofon und Lautsprecher über sounddevice (PortAudio, Windows MME/WASAPI).

Datenschutz: Mikrofon-Audio wird nur im Arbeitsspeicher verarbeitet und nie auf die Festplatte
geschrieben. Ist das Mikrofon abgeschaltet, ist der Audiostrom geschlossen – Windows zeigt dann auch
kein Mikrofonsymbol mehr in der Taskleiste.
"""

from __future__ import annotations

import asyncio
import math
import threading
from typing import Any

import numpy as np

RATE = 16000
FRAME = 1280  # 80 ms


def resample(audio: np.ndarray, sr_from: int, sr_to: int) -> np.ndarray:
    if sr_from == sr_to or len(audio) == 0:
        return audio.astype(np.float32, copy=False)
    from scipy.signal import resample_poly

    g = math.gcd(sr_from, sr_to)
    return resample_poly(audio.astype(np.float32), sr_to // g, sr_from // g).astype(np.float32)


# ---------------------------------------------------------------------- Geräte
def list_devices(all_apis: bool = False) -> list[dict[str, Any]]:
    import sounddevice as sd

    default_api = sd.default.hostapi
    apis = sd.query_hostapis()
    din, dout = sd.default.device
    out = []
    for i, d in enumerate(sd.query_devices()):
        if not all_apis and d["hostapi"] != default_api:
            continue
        out.append({"index": i, "name": d["name"], "api": apis[d["hostapi"]]["name"],
                    "inputs": d["max_input_channels"], "outputs": d["max_output_channels"],
                    "default_input": i == din, "default_output": i == dout,
                    "samplerate": int(d["default_samplerate"])})
    return out


def resolve_device(spec: str, kind: str) -> int | None:
    """Gerät aus Einstellung: leer = Standard, Zahl = Index, sonst Teil des Namens (z. B. „ISY“)."""
    spec = (spec or "").strip()
    if not spec:
        return None
    if spec.isdigit():
        return int(spec)
    key = "inputs" if kind == "input" else "outputs"
    for d in list_devices(all_apis=False) + list_devices(all_apis=True):
        if d[key] > 0 and spec.lower() in d["name"].lower():
            return d["index"]
    raise ValueError(f"Kein {'Eingabe' if kind == 'input' else 'Ausgabe'}gerät mit „{spec}“ im Namen gefunden "
                     "(`jarvis voice devices` zeigt alle)")


def device_name(index: int | None, kind: str) -> str:
    import sounddevice as sd

    if index is None:
        index = sd.default.device[0 if kind == "input" else 1]
    try:
        return str(sd.query_devices(index)["name"])
    except Exception:
        return f"Gerät {index}"


# ---------------------------------------------------------------------- Mikrofon
class Microphone:
    """Liefert 80-ms-Blöcke (int16, 16 kHz, mono) als asyncio-Warteschlange."""

    def __init__(self, device: int | None = None, max_queue: int = 250):
        self.device = device
        self.max_queue = max_queue
        self.queue: asyncio.Queue[np.ndarray] = asyncio.Queue(maxsize=max_queue)
        self.stream = None
        self.native_rate = RATE
        self.level_db = -120.0
        self.dropped = 0
        self._loop: asyncio.AbstractEventLoop | None = None
        self._rest = np.zeros(0, dtype=np.int16)

    @property
    def is_open(self) -> bool:
        return self.stream is not None

    def open(self) -> None:
        import sounddevice as sd

        if self.stream is not None:
            return
        self._loop = asyncio.get_running_loop()
        self._rest = np.zeros(0, dtype=np.int16)
        try:
            self.native_rate = RATE
            stream = sd.InputStream(samplerate=RATE, channels=1, dtype="int16", blocksize=FRAME,
                                    device=self.device, callback=self._callback)
        except Exception:
            # Gerät kann kein 16 kHz → in eigener Rate aufnehmen und umrechnen
            rate = int(sd.query_devices(self.device, "input")["default_samplerate"])
            self.native_rate = rate
            stream = sd.InputStream(samplerate=rate, channels=1, dtype="int16",
                                    blocksize=round(FRAME * rate / RATE), device=self.device, callback=self._callback)
        stream.start()
        self.stream = stream

    def close(self) -> None:
        if self.stream is not None:
            try:
                self.stream.stop()
                self.stream.close()
            finally:
                self.stream = None
        while not self.queue.empty():
            self.queue.get_nowait()

    def _callback(self, indata, frames, time_info, status) -> None:  # PortAudio-Thread
        block = indata[:, 0].copy()
        if self.native_rate != RATE:
            block = np.clip(resample(block.astype(np.float32), self.native_rate, RATE), -32768, 32767).astype(np.int16)
        rms = float(np.sqrt(np.mean(block.astype(np.float32) ** 2))) if len(block) else 0.0
        self.level_db = 20 * math.log10(max(rms, 1.0) / 32768.0)
        if self._loop is not None:
            self._loop.call_soon_threadsafe(self._put, block)

    def _put(self, block: np.ndarray) -> None:
        data = np.concatenate([self._rest, block]) if len(self._rest) else block
        n = len(data) // FRAME
        for i in range(n):
            frame = data[i * FRAME:(i + 1) * FRAME]
            if self.queue.full():
                self.queue.get_nowait()
                self.dropped += 1
            self.queue.put_nowait(frame)
        self._rest = data[n * FRAME:]

    async def read(self, timeout: float | None = None) -> np.ndarray | None:
        try:
            return await asyncio.wait_for(self.queue.get(), timeout)
        except asyncio.TimeoutError:
            return None


# ---------------------------------------------------------------------- Lautsprecher
class Speaker:
    """Unterbrechbare Wiedergabe. `abort()` stoppt sofort (Barge-in, Stopp-Knopf)."""

    BLOCK = 1024

    def __init__(self, device: int | None = None):
        self.device = device
        self._abort = threading.Event()
        self._stream = None
        self._rate = 0
        self.playing = False

    def _open(self, rate: int):
        import sounddevice as sd

        if self._stream is not None and self._rate == rate:
            return self._stream
        self._close(drain=True)
        self._stream = sd.OutputStream(samplerate=rate, channels=1, dtype="float32", device=self.device)
        self._stream.start()
        self._rate = rate
        return self._stream

    def _close(self, drain: bool) -> None:
        if self._stream is None:
            return
        try:
            (self._stream.stop if drain else self._stream.abort)()
            self._stream.close()
        except Exception:
            pass
        self._stream = None

    def _play_blocking(self, audio: np.ndarray, rate: int) -> bool:
        stream = self._open(rate)
        self.playing = True
        try:
            for i in range(0, len(audio), self.BLOCK):
                if self._abort.is_set():
                    self._close(drain=False)
                    return False
                stream.write(np.ascontiguousarray(audio[i:i + self.BLOCK], dtype=np.float32).reshape(-1, 1))
            return not self._abort.is_set()
        finally:
            self.playing = False

    async def play(self, audio: np.ndarray, rate: int) -> bool:
        """True = vollständig abgespielt, False = abgebrochen."""
        if self._abort.is_set():
            return False
        return await asyncio.to_thread(self._play_blocking, audio, rate)

    async def finish(self) -> None:
        """Wartet, bis der Puffer ausgespielt ist, und gibt das Gerät frei."""
        await asyncio.to_thread(self._close, not self._abort.is_set())

    def abort(self) -> None:
        self._abort.set()

    def reset(self) -> None:
        self._abort.clear()


def earcon(kind: str, rate: int = 22050) -> np.ndarray:
    """Kurze Hinweistöne: „listen“ (Wake Word erkannt), „standby“ (hört nicht mehr zu), „alert“."""
    tones = {"listen": [(660, 0.07), (990, 0.09)], "standby": [(660, 0.07), (440, 0.1)],
             "alert": [(880, 0.08), (0, 0.05), (880, 0.08)]}[kind]
    parts = []
    for freq, dur in tones:
        t = np.arange(int(rate * dur)) / rate
        tone = np.sin(2 * np.pi * freq * t) if freq else np.zeros_like(t)
        fade = np.minimum(1.0, np.minimum(t, dur - t) / 0.01)
        parts.append((0.22 * tone * fade).astype(np.float32))
    return np.concatenate(parts)
