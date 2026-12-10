#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
TRASHMIC — уебанский микрофон для Discord.

Микрофон -> телефонный фильтр -> биткраш -> дистошн -> вой/шум/провисания
        -> виртуальный кабель (VB-Cable / VoiceMeeter) -> Discord выбирает кабель как микрофон.

Запуск:
    python trashmic.py --list
    python trashmic.py --preset trash
    python trashmic.py --preset alien --input fifine
"""

from __future__ import annotations

import argparse
import math
import sys
import time
import wave
from pathlib import Path

import numpy as np
import sounddevice as sd

for _stream in (sys.stdout, sys.stderr):
    try:
        _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass


PRESETS = {
    # Полный ужас: телефон + 5 бит + дистошн + вой + шум + провисания.
    "trash": dict(
        bits=5, crush_hz=6000, drive=8.0, telephone=True,
        wobble_ms=5.0, wobble_rate=1.2, noise=0.018, hum=0.008,
        dropout=0.03, clicks=0.06, volume=1.0,
    ),
    # Мягкий: разборчиво, лёгкий дешёвый созвон, тише по громкости.
    "mild": dict(
        bits=10, crush_hz=12000, drive=2.2, telephone=True,
        wobble_ms=1.2, wobble_rate=0.5, noise=0.004, hum=0.002,
        dropout=0.004, clicks=0.008, volume=0.8,
    ),
    # Малолетка: питч вверх на 5 полутонов, без телефона, почти чисто.
    "kid": dict(
        bits=12, crush_hz=16000, drive=1.2, telephone=False,
        wobble_ms=0.0, wobble_rate=0.0, noise=0.002, hum=0.0,
        dropout=0.0, clicks=0.0, volume=0.9, pitch=5.0, lowpass_hz=7500.0,
    ),
    # Девушка: питч выше, чуть ярче и мягче.
    "girl": dict(
        bits=14, crush_hz=20000, drive=1.1, telephone=False,
        wobble_ms=0.0, wobble_rate=0.0, noise=0.0025, hum=0.0,
        dropout=0.0, clicks=0.0, volume=0.85, pitch=4.0, lowpass_hz=9000.0,
    ),
    # Мужик: питч ниже, темнее, лёгкий «грудной» перегруз.
    "man": dict(
        bits=14, crush_hz=20000, drive=1.6, telephone=False,
        wobble_ms=0.0, wobble_rate=0.0, noise=0.002, hum=0.0,
        dropout=0.0, clicks=0.0, volume=0.9, pitch=-3.5, lowpass_hz=5500.0,
    ),
    # Рация из 90-х: узкая полоса, лёгкий дистошн, без воя.
    "radio": dict(
        bits=8, crush_hz=8000, drive=3.0, telephone=True,
        wobble_ms=0.0, wobble_rate=0.0, noise=0.010, hum=0.004,
        dropout=0.0, clicks=0.0, volume=0.9,
    ),
    # Пришелец: сильный вой, мало бит, глубже краш.
    "alien": dict(
        bits=4, crush_hz=4000, drive=12.0, telephone=True,
        wobble_ms=12.0, wobble_rate=0.7, noise=0.03, hum=0.01,
        dropout=0.04, clicks=0.02, volume=0.65,
    ),
    # Убитый микрофон за 100 рублей: треск, шипение, просадки, без телефона.
    "badmic": dict(
        bits=7, crush_hz=9000, drive=4.0, telephone=False,
        wobble_ms=1.5, wobble_rate=0.4, noise=0.03, hum=0.012,
        dropout=0.02, clicks=0.08, volume=0.8,
    ),
}


class OnePole:
    """Простой однополюсный фильтр (телефонная полоса)."""

    def __init__(self, samplerate: int, cutoff: float, highpass: bool = False):
        self.highpass = highpass
        dt = 1.0 / samplerate
        rc = 1.0 / (2.0 * math.pi * cutoff)
        self.a = (rc / (rc + dt)) if highpass else (dt / (rc + dt))
        self.prev_x = 0.0
        self.prev_y = 0.0

    def process(self, x: np.ndarray) -> np.ndarray:
        a = self.a
        y = np.empty_like(x)
        if self.highpass:
            px, py = self.prev_x, self.prev_y
            for i in range(len(x)):
                v = a * (py + x[i] - px)
                px = float(x[i])
                py = v
                y[i] = v
            self.prev_x, self.prev_y = px, py
        else:
            py = self.prev_y
            for i in range(len(x)):
                py += a * (float(x[i]) - py)
                y[i] = py
            self.prev_y = py
        return y


class Vibrato:
    """Вой/дрожание: модулированная задержка (питч-вобл)."""

    def __init__(self, samplerate: int, depth_ms: float, rate_hz: float):
        self.sr = samplerate
        self.rate = max(0.0, rate_hz)
        self.base = int(samplerate * 0.012) + 2  # базовая задержка ~12 мс
        depth = int(samplerate * max(0.0, depth_ms) / 1000.0)
        size = 1
        while size < (self.base + depth + 16) * 2:
            size *= 2
        self.size = max(size, 1024)
        self.depth = min(depth, self.size // 2 - self.base - 2)
        self.buf = np.zeros(self.size, dtype=np.float32)
        self.w = 0
        self.phase = 0.0

    def process(self, x: np.ndarray) -> np.ndarray:
        if self.depth <= 0:
            return x
        n = len(x)
        ph = self.phase + 2.0 * math.pi * self.rate * np.arange(n) / self.sr
        delays = self.base + self.depth * np.sin(ph)
        wpos = (self.w + np.arange(n)) % self.size
        self.buf[wpos] = x
        rpos = (self.w + np.arange(n) - delays) % self.size
        i0 = np.floor(rpos).astype(np.int64)
        frac = (rpos - i0).astype(np.float32)
        i1 = (i0 + 1) % self.size
        y = self.buf[i0] * (1.0 - frac) + self.buf[i1] * frac
        self.w = (self.w + n) % self.size
        self.phase = (self.phase + 2.0 * math.pi * self.rate * n / self.sr) % (2.0 * math.pi)
        return y.astype(np.float32)


class SampleHold:
    """Снижение частоты дискретизации «в лоб» — грязные алиасы."""

    def __init__(self, samplerate: int, hold_hz: float):
        self.k = max(1, int(round(samplerate / max(50.0, hold_hz))))
        self.count = 0
        self.last_id = -(10 ** 15)
        self.last = 0.0

    def process(self, x: np.ndarray) -> np.ndarray:
        n = len(x)
        ids = (self.count + np.arange(n)) // self.k
        changed = np.empty(n, dtype=bool)
        changed[0] = ids[0] != self.last_id
        if n > 1:
            changed[1:] = ids[1:] != ids[:-1]
        out = np.empty_like(x)
        if changed.any():
            idx = np.where(changed, np.arange(n), 0)
            np.maximum.accumulate(idx, out=idx)
            out[:] = x[idx]
            first = int(np.argmax(changed))
            if first > 0:
                out[:first] = self.last
        else:
            out[:] = self.last
        self.count += n
        self.last = float(out[-1])
        self.last_id = int(ids[-1])
        return out


class PitchShifter:
    """Питч-шифт без изменения скорости: две читающие головки + кроссфейд."""

    def __init__(self, samplerate: int, semitones: float, window_ms: float = 35.0):
        semitones = max(-12.0, min(12.0, float(semitones)))
        self.ratio = float(2.0 ** (semitones / 12.0))
        self.D = max(128, int(samplerate * window_ms / 1000.0))
        size = 1
        while size < self.D * 3:
            size *= 2
        self.size = size
        self.buf = np.zeros(size, dtype=np.float32)
        self.w = 0
        self.step = self.ratio - 1.0
        self.d1 = 0.0 if self.step < 0 else float(self.D)
        self.d2 = float(self.D) / 2.0
        self.enabled = abs(self.step) > 1e-4

    def process(self, x: np.ndarray) -> np.ndarray:
        if not self.enabled:
            return x
        buf = self.buf
        size = self.size
        D = float(self.D)
        step = self.step
        y = np.empty_like(x)
        w, d1, d2 = self.w, self.d1, self.d2
        for i in range(len(x)):
            buf[w] = x[i]

            r1 = w - d1
            f1 = math.floor(r1)
            i1 = int(f1) % size
            fr1 = r1 - f1
            v1 = buf[i1] * (1.0 - fr1) + buf[(i1 + 1) % size] * fr1

            r2 = w - d2
            f2 = math.floor(r2)
            i2 = int(f2) % size
            fr2 = r2 - f2
            v2 = buf[i2] * (1.0 - fr2) + buf[(i2 + 1) % size] * fr2

            s = math.sin(math.pi * d1 / D)
            g1 = s * s
            y[i] = v1 * g1 + v2 * (1.0 - g1)

            w += 1
            if w >= size:
                w = 0
            d1 -= step
            d2 -= step
            if step > 0.0:
                if d1 <= 0.0:
                    d1 += D
                if d2 <= 0.0:
                    d2 += D
            else:
                if d1 >= D:
                    d1 -= D
                if d2 >= D:
                    d2 -= D
        self.w, self.d1, self.d2 = w, d1, d2
        return y


class TrashMic:
    """Цепочка эффектов, превращающая голос в уебанский."""

    def __init__(
        self,
        samplerate: int = 48000,
        bits: int = 5,
        crush_hz: float = 6000.0,
        drive: float = 8.0,
        telephone: bool = True,
        wobble_ms: float = 5.0,
        wobble_rate: float = 1.2,
        noise: float = 0.018,
        hum: float = 0.008,
        dropout: float = 0.03,
        clicks: float = 0.06,
        gain: float = 1.0,
        volume: float = 1.0,
        pitch: float = 0.0,
        lowpass_hz: float = 0.0,
    ):
        self.sr = samplerate
        self.gain = float(gain)
        self.volume = min(2.0, max(0.0, float(volume)))
        self.pitch_shift = PitchShifter(samplerate, pitch) if abs(pitch) > 0.01 else None
        self.smooth = OnePole(samplerate, lowpass_hz) if lowpass_hz > 0 else None
        self.bits = max(1, min(16, int(bits)))
        self.levels = float(max(2, 2 ** (self.bits - 1)))
        self.drive = max(0.0, float(drive))
        self.noise = max(0.0, float(noise))
        self.hum = max(0.0, float(hum))
        self.dropout_prob = max(0.0, float(dropout))
        self.click_prob = max(0.0, float(clicks))
        self.rng = np.random.default_rng(1337)
        self.agc = 1.0  # автоусиление, чтобы биткраш не сожрал тихий микрофон

        self.hp = OnePole(samplerate, 320.0, highpass=True) if telephone else None
        self.lp = OnePole(samplerate, 3400.0) if telephone else None
        self.vibrato = Vibrato(samplerate, wobble_ms, wobble_rate) if wobble_ms > 0 else None
        self.hold = SampleHold(samplerate, crush_hz) if 0 < crush_hz < samplerate / 2 else None

        self.hum_phase = 0.0
        self.drop_left = 0

    def process(self, x: np.ndarray) -> np.ndarray:
        x = np.asarray(x, dtype=np.float32).reshape(-1)
        n = x.size
        if n == 0:
            return x

        # Грубое автоусиление: тихий микрофон подтягиваем, громкий придушиваем.
        rms = float(np.sqrt(np.mean(np.square(x)) + 1e-12))
        wanted = min(30.0, max(0.5, 0.22 / max(rms, 1e-6)))
        self.agc += 0.25 * (wanted - self.agc)

        y = x * (self.gain * self.agc)
        if self.pitch_shift is not None:
            y = self.pitch_shift.process(y)
        if self.smooth is not None:
            y = self.smooth.process(y)
        if self.hp is not None:
            y = self.hp.process(y)
        if self.lp is not None:
            y = self.lp.process(y)
        if self.vibrato is not None:
            y = self.vibrato.process(y)
        if self.hold is not None:
            y = self.hold.process(y)
        if self.bits < 16:
            y = np.round(np.clip(y, -1.0, 1.0) * self.levels) / self.levels
        if self.drive > 0:
            y = np.tanh(y * self.drive) / max(0.2, math.tanh(self.drive * 0.5))

        # Наводка 50 Гц + вторая гармоника.
        t = self.hum_phase + 2.0 * math.pi * 50.0 * np.arange(n) / self.sr
        y = y + self.hum * (np.sin(t) + 0.45 * np.sin(2.0 * t))
        self.hum_phase = float((self.hum_phase + 2.0 * math.pi * 50.0 * n / self.sr) % (2.0 * math.pi))

        # Шипение.
        if self.noise > 0:
            y = y + self.noise * self.rng.standard_normal(n).astype(np.float32)

        # Провисания/пропадания.
        if self.dropout_prob > 0:
            if self.drop_left > 0:
                self.drop_left -= 1
                y *= 0.05
            elif self.rng.random() < self.dropout_prob:
                self.drop_left = int(self.rng.integers(1, 4))
                y *= 0.05

        # Треск/щелчки.
        if self.click_prob > 0 and self.rng.random() < self.click_prob * (n / 256.0):
            k = int(self.rng.integers(0, n))
            y[k] += float(self.rng.choice([-1.0, 1.0])) * float(self.rng.uniform(0.35, 0.9))

        y *= self.volume
        np.clip(y, -1.0, 1.0, out=y)
        return y.astype(np.float32, copy=False)


# ----------------------------- устройства -----------------------------

def list_devices() -> None:
    devs = sd.query_devices()
    apis = sd.query_hostapis()
    default_in, default_out = sd.default.device

    print("=== Микрофоны (вход) ===")
    for i, d in enumerate(devs):
        if d["max_input_channels"] > 0:
            mark = " *" if i == default_in else ""
            print(f"  {i:2d}{mark}  {d['name']}  [{apis[d['hostapi']]['name']}]")

    print("\n=== Выходы (куда отдавать обработанный звук) ===")
    for i, d in enumerate(devs):
        if d["max_output_channels"] > 0:
            mark = " *" if i == default_out else ""
            print(f"  {i:2d}{mark}  {d['name']}  [{apis[d['hostapi']]['name']}]")

    print("\n* — по умолчанию. В Discord нужно выбирать CABLE Output (вход),")
    print("  а программа играет в CABLE Input (выход). Это два конца одного кабеля.")
    print("Если кабеля нет — установи VB-Cable: https://vb-audio.com/Cable/")


def _matching(devs, arg: str, need_input: bool) -> list[int]:
    if arg.isdigit():
        i = int(arg)
        if 0 <= i < len(devs):
            ok = devs[i]["max_input_channels"] > 0 if need_input else devs[i]["max_output_channels"] > 0
            if ok:
                return [i]
        sys.exit(f"Устройство #{i} не подходит. Посмотри список: --list")

    need = "max_input_channels" if need_input else "max_output_channels"
    return [
        i for i, d in enumerate(devs)
        if arg.lower() in d["name"].lower() and d[need] > 0
    ]


def _prefer_wasapi(cands: list[int], devs) -> int:
    apis = sd.query_hostapis()
    wasapi = {k for k, h in enumerate(apis) if "wasapi" in h["name"].lower()}
    for i in cands:
        if devs[i]["hostapi"] in wasapi:
            return i
    return cands[0]


VIRTUAL_MARKERS = ("cable", "voicemeeter", "virtual", "stereo mix", "what u hear", "loopback", "steam streaming")


def _is_virtual(name: str) -> bool:
    low = name.lower()
    return any(marker in low for marker in VIRTUAL_MARKERS)


def _real_inputs(devs) -> list[int]:
    return [
        i for i, d in enumerate(devs)
        if d["max_input_channels"] > 0 and not _is_virtual(d["name"])
    ]


def _app_dir() -> Path:
    """Папка программы: рядом с exe в сборке, рядом со скриптом при запуске из Python."""
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent


def _configured_input() -> str | None:
    """mic.txt рядом со скриптом/exe: первая непустая строка — часть имени микрофона."""
    path = _app_dir() / "mic.txt"
    try:
        if path.exists():
            for line in path.read_text(encoding="utf-8-sig").splitlines():
                line = line.strip()
                if line and not line.startswith("#"):
                    return line
    except OSError:
        pass
    return None


def resolve_pair(input_arg: str | None, output_arg: str | None) -> tuple[int, int]:
    devs = sd.query_devices()
    apis = sd.query_hostapis()
    wasapi = {k for k, h in enumerate(apis) if "wasapi" in h["name"].lower()}

    if input_arg is None:
        input_arg = _configured_input()

    if input_arg:
        in_cands = _matching(devs, input_arg, need_input=True)
        if not in_cands:
            sys.exit(f"Не нашёл микрофон по запросу '{input_arg}'. Запусти с --list.")
    else:
        default_in = sd.default.device[0]
        if (
            default_in is not None
            and default_in >= 0
            and not _is_virtual(devs[int(default_in)]["name"])
        ):
            in_cands = [int(default_in)]
        else:
            # Windows мог сделать кабель устройством ввода по умолчанию —
            # тогда берём первый живой микрофон, а не петлю.
            in_cands = _real_inputs(devs)
            if not in_cands:
                sys.exit("Не нашёл обычного микрофона. Укажи --input или посмотри --list.")

    if output_arg:
        out_cands = _matching(devs, output_arg, need_input=False)
        if not out_cands:
            sys.exit(f"Не нашёл выход по запросу '{output_arg}'. Запусти с --list.")
    else:
        out_cands = [
            i for i, d in enumerate(devs)
            if "cable input" in d["name"].lower() and d["max_output_channels"] > 0
        ]
        if not out_cands:
            sys.exit(
                "VB-Cable не найден.\n"
                "  1. Скачай https://vb-audio.com/Cable/\n"
                "  2. Распакуй и запусти VBCABLE_Setup_x64.exe от администратора\n"
                "  3. Перезагрузи ПК (или хотя бы перезапусти Discord)\n"
                "  4. Проверь: python trashmic.py --list\n"
                "Либо укажи другой виртуальный выход: --output \"VoiceMeeter Input\""
            )

    pairs = [
        (ii, oi)
        for oi in out_cands
        for ii in in_cands
        if devs[ii]["hostapi"] == devs[oi]["hostapi"]
    ]
    if not pairs:
        sys.exit(
            "Микрофон и виртуальный кабель оказались в разных host API.\n"
            "Попробуй указать микрофон вручную (например: --input fifine) или другой кабель."
        )

    for ii, oi in pairs:
        if devs[ii]["hostapi"] in wasapi:
            return ii, oi
    return pairs[0]


def resolve_input_only(input_arg: str | None) -> int:
    devs = sd.query_devices()
    if input_arg is None:
        input_arg = _configured_input()
    if input_arg:
        cands = _matching(devs, input_arg, need_input=True)
        if not cands:
            sys.exit(f"Не нашёл микрофон по запросу '{input_arg}'. Запусти с --list.")
        return _prefer_wasapi(cands, devs)
    default_in = sd.default.device[0]
    if default_in is not None and default_in >= 0 and not _is_virtual(devs[int(default_in)]["name"]):
        return int(default_in)
    real = _real_inputs(devs)
    if not real:
        sys.exit("Не нашёл обычного микрофона. Укажи --input или посмотри --list.")
    return _prefer_wasapi(real, devs)


# ----------------------------- запуск -----------------------------

def make_mic(args, samplerate: int) -> tuple[TrashMic, dict]:
    cfg = dict(PRESETS[args.preset])
    overrides = {
        "bits": args.bits,
        "crush_hz": args.crush_hz,
        "drive": args.drive,
        "wobble_ms": args.wobble_ms,
        "wobble_rate": args.wobble_rate,
        "noise": args.noise,
        "hum": args.hum,
        "dropout": args.dropout,
        "clicks": args.clicks,
        "gain": args.gain,
        "volume": args.volume,
        "pitch": args.pitch,
        "lowpass_hz": args.lowpass_hz,
    }
    for key, value in overrides.items():
        if value is not None:
            cfg[key] = value
    if args.telephone is not None:
        cfg["telephone"] = args.telephone == "on"
    return TrashMic(samplerate=samplerate, **cfg), cfg


def run_stream(args) -> None:
    sr = args.samplerate
    in_idx, out_idx = resolve_pair(args.input, args.output)
    mic, cfg = make_mic(args, sr)
    devs = sd.query_devices()
    apis = sd.query_hostapis()

    def hname(i: int) -> str:
        return apis[devs[i]["hostapi"]]["name"]

    print(f"Микрофон : {devs[in_idx]['name']}  [{hname(in_idx)}]")
    print(f"В кабель : {devs[out_idx]['name']}  [{hname(out_idx)}]")
    print(
        f"Пресет   : {args.preset}  "
        f"(bits={cfg['bits']}, crush={cfg['crush_hz']:g} Hz, drive={cfg['drive']:g}, "
        f"telephone={'on' if cfg['telephone'] else 'off'}, pitch={cfg.get('pitch', 0):g})"
    )
    print("Discord  : Настройки → Голос и видео → Устройство ввода = CABLE Output (VB-Audio Virtual Cable)")
    print("           НЕ 'VB-Audio Point' и НЕ 'CABLE In 16ch' — это другая пара.")
    print("           Устройство вывода = твои наушники, НЕ кабель.")
    print("           Подавление шума (Krisp), эхо и автоусиление — ВЫКЛ.")
    print("           Если Discord не видит кабель — перезапусти Discord.")
    print("Проверка : закрой это и запусти beep.bat — в тесте микрофона Discord должна прыгать полоска.")
    print("Ctrl+C — выключить.\n")

    def callback(indata, outdata, frames, t, status):
        if status:
            print(f"[audio] {status}", file=sys.stderr)
        mono = indata[:, 0] if indata.ndim > 1 else indata
        y = mic.process(mono)
        outdata[:] = y.reshape(-1, 1)

    try:
        with sd.Stream(
            device=(in_idx, out_idx),
            samplerate=sr,
            blocksize=args.blocksize,
            channels=(1, 1),
            dtype="float32",
            latency="low",
            callback=callback,
        ):
            while True:
                time.sleep(0.2)
    except KeyboardInterrupt:
        print("\nВыключено.")
    except sd.PortAudioError as exc:
        sys.exit(
            f"Не удалось открыть поток: {exc}\n"
            "Попробуй --samplerate 44100, другой --blocksize или другие устройства из --list."
        )


def resolve_output_only(output_arg: str | None) -> int:
    devs = sd.query_devices()
    if output_arg:
        cands = _matching(devs, output_arg, need_input=False)
        if not cands:
            sys.exit(f"Не нашёл выход по запросу '{output_arg}'. Запусти с --list.")
        return _prefer_wasapi(cands, devs)
    cands = [
        i for i, d in enumerate(devs)
        if "cable input" in d["name"].lower() and d["max_output_channels"] > 0
    ]
    if not cands:
        sys.exit("VB-Cable не найден. Установи драйвер: https://vb-audio.com/Cable/")
    return _prefer_wasapi(cands, devs)


def run_beep(args) -> None:
    """Пищим в кабель: проверка, что Discord реально слышит CABLE Output."""
    out_idx = resolve_output_only(args.output)
    devs = sd.query_devices()
    apis = sd.query_hostapis()
    print(f"Пищу в: {devs[out_idx]['name']} [{apis[devs[out_idx]['hostapi']]['name']}]")
    print("Открой Discord → Настройки → Голос и видео → Проверить микрофон.")
    print("Если полоска прыгает — кабель и Discord настроены верно.\n")

    sr = 48000
    seconds = max(0.5, float(args.beep))
    n = int(sr * seconds)
    tone = np.zeros(n, dtype=np.float32)
    t = np.arange(n) / sr
    tone[:] = 0.35 * np.sin(2.0 * np.pi * 660.0 * t)
    # раз в секунду меняем частоту, чтобы было слышно, что это тест
    for k in range(1, int(seconds) + 1):
        a, b = int((k - 1) * sr), min(n, int(k * sr))
        tone[a:b] *= 1.0 if k % 2 else 0.5
    sd.play(tone, samplerate=sr, device=out_idx, blocking=True)
    print("Готово.")


def run_demo(args) -> None:
    sr = args.samplerate
    in_idx = resolve_input_only(args.input)
    print(f"Микрофон: {sd.query_devices(in_idx)['name']}. Пишу {args.demo:g} сек...")
    frames = max(1, int(sr * args.demo))
    rec = sd.rec(frames, samplerate=sr, channels=1, dtype="float32", device=in_idx)
    sd.wait()

    mic, cfg = make_mic(args, sr)
    x = rec[:, 0].astype(np.float32)
    out = np.empty_like(x)
    bs = args.blocksize
    for start in range(0, len(x), bs):
        out[start:start + bs] = mic.process(x[start:start + bs])

    path = Path(args.demo_file)
    with wave.open(str(path), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sr)
        w.writeframes((np.clip(out, -1.0, 1.0) * 32767.0).astype(np.int16).tobytes())
    print(f"Готово: {path.resolve()}  (пресет {args.preset})")


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        description="Уебанский микрофон для Discord: эффекты + виртуальный кабель.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    p.add_argument("--list", action="store_true", help="показать аудиоустройства и выйти")
    p.add_argument("--input", help="микрофон: часть названия или индекс из --list (по умолчанию системный)")
    p.add_argument("--output", help="виртуальный выход (по умолчанию ищется 'CABLE Input')")
    p.add_argument("--preset", choices=sorted(PRESETS), default="mild", help="готовый набор эффектов")
    p.add_argument("--bits", type=int, help="битность биткраша, 1..16")
    p.add_argument("--crush", dest="crush_hz", type=float, help="частота сэмпл-холда, Гц")
    p.add_argument("--drive", type=float, help="сила дистошна")
    p.add_argument("--wobble", dest="wobble_ms", type=float, help="глубина воя, мс")
    p.add_argument("--wobble-rate", dest="wobble_rate", type=float, help="частота воя, Гц")
    p.add_argument("--noise", type=float, help="уровень шипения")
    p.add_argument("--hum", type=float, help="уровень наводки 50 Гц")
    p.add_argument("--dropout", type=float, help="вероятность провисаний за блок")
    p.add_argument("--clicks", type=float, help="вероятность треска за блок")
    p.add_argument("--gain", type=float, help="входное усиление")
    p.add_argument("--volume", type=float, help="громкость на выходе, 0..2 (1 = как есть)")
    p.add_argument("--pitch", type=float, help="питч в полутонах (5 = выше, как малолетка; 0 = выкл)")
    p.add_argument("--lowpass", dest="lowpass_hz", type=float, help="сглаживающий ФНЧ после питча, Гц (0 = выкл)")
    p.add_argument("--telephone", choices=["on", "off"], help="телефонная полоса 320–3400 Гц")
    p.add_argument("--samplerate", type=int, default=48000, help="частота дискретизации")
    p.add_argument("--blocksize", type=int, default=256, help="размер блока (меньше = меньше задержка)")
    p.add_argument("--demo", type=float, metavar="SEC", help="записать демо в WAV вместо стрима в кабель")
    p.add_argument("--demo-file", default="demo.wav", help="куда сохранить демо")
    p.add_argument("--beep", type=float, metavar="SEC", nargs="?", const=4.0, help="пищать в кабель для проверки Discord")
    return p


def main() -> None:
    args = build_parser().parse_args()
    if args.list:
        list_devices()
        return
    if args.beep:
        run_beep(args)
    elif args.demo:
        run_demo(args)
    else:
        run_stream(args)


if __name__ == "__main__":
    main()
