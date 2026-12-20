# -*- coding: utf-8 -*-
"""Optional, offline Persian speech-to-text for AI Parking."""
from __future__ import annotations

import array
import importlib.util
import json
import math
import threading
from pathlib import Path

_MODEL_CACHE = {}
_MODEL_LOCK = threading.Lock()


def missing_components(model_dir: Path) -> list[str]:
    """Return optional offline voice components that are not installed."""
    missing = []
    for module, label in (("vosk", "vosk"), ("sounddevice", "sounddevice")):
        if importlib.util.find_spec(module) is None:
            missing.append(label)
    if not Path(model_dir).is_dir():
        missing.append("vosk-model-small-fa-0.42")
    return missing


def list_input_devices() -> list[str]:
    # Return unique physical input labels for the settings selector.
    try:
        import sounddevice as sd
        devices = sd.query_devices()
    except Exception:
        return ["خودکار"]
    names = []
    for device in devices:
        try:
            if int(device.get("max_input_channels", 0) or 0) > 0:
                name = str(device.get("name", "")).strip()
                if name and name not in names:
                    names.append(name)
        except Exception:
            continue
    return ["خودکار", *names]


def _select_input_device(sd, preferred_name="خودکار"):
    # Honor an explicit settings choice. In automatic mode, avoid a silent Iriun virtual mic.
    try:
        devices = list(sd.query_devices())
        default_index = sd.default.device[0]
        try:
            default_index = int(default_index)
        except (TypeError, ValueError):
            default_index = None
    except Exception as exc:
        raise RuntimeError("میکروفون ورودی پیدا نشد یا مجوز دسترسی ندارد.") from exc

    if preferred_name and preferred_name != "خودکار":
        wanted = preferred_name.casefold()
        for index, device in enumerate(devices):
            if (int(device.get("max_input_channels", 0) or 0) > 0
                    and str(device.get("name", "")).strip().casefold() == wanted):
                return index, device

    default_device = (
        devices[default_index]
        if default_index is not None and 0 <= default_index < len(devices)
        else {}
    )
    if "iriun" in str(default_device.get("name", "")).lower():
        for index, candidate in enumerate(devices):
            name = str(candidate.get("name", "")).lower()
            if int(candidate.get("max_input_channels", 0) or 0) > 0 and "microphone array" in name:
                return index, candidate

    if default_index is not None and 0 <= default_index < len(devices):
        if int(default_device.get("max_input_channels", 0) or 0) > 0:
            return default_index, default_device
    try:
        return None, sd.query_devices(kind="input")
    except Exception as exc:
        raise RuntimeError("میکروفون ورودی پیدا نشد یا مجوز دسترسی ندارد.") from exc


def _input_sample_rate(sd, device_index, device):
    try:
        sd.check_input_settings(channels=1, samplerate=16000, dtype="int16", device=device_index)
        return 16000
    except Exception:
        sample_rate = int(device.get("default_samplerate", 16000)) or 16000
        try:
            sd.check_input_settings(channels=1, samplerate=sample_rate, dtype="int16", device=device_index)
        except Exception as exc:
            raise RuntimeError("میکروفون از قالب ضبط لازم پشتیبانی نمی‌کند؛ ورودی را در تنظیمات بررسی کن.") from exc
        return sample_rate


def record_input_level(device_name="خودکار", seconds=2):
    # A short level test, started only when the user presses the settings button.
    import sounddevice as sd
    device_index, device = _select_input_device(sd, device_name)
    sample_rate = _input_sample_rate(sd, device_index, device)
    frames = sample_rate * max(1, min(int(seconds), 5))
    try:
        audio = sd.rec(frames, samplerate=sample_rate, channels=1, dtype="int16",
                       device=device_index, blocking=True)
    except Exception as exc:
        raise RuntimeError(f"ضبط آزمایشی میکروفون شروع نشد: {exc}") from exc
    samples = array.array("h")
    samples.frombytes(audio.tobytes())
    peak = max((abs(sample) for sample in samples), default=0)
    rms = math.sqrt(sum(sample * sample for sample in samples) / len(samples)) if samples else 0.0
    return str(device.get("name", "میکروفون پیش‌فرض")), peak, rms


def record_and_transcribe(model_dir: Path, max_seconds: int = 7, on_listening=None,
                          input_device_name="خودکار") -> str:
    """Record a short phrase in RAM and transcribe locally; never writes or uploads audio."""
    import sounddevice as sd
    import vosk

    model_dir = Path(model_dir)
    if not model_dir.is_dir():
        raise FileNotFoundError(f"Persian Vosk model not found: {model_dir}")

    vosk.SetLogLevel(-1)
    key = str(model_dir.resolve())
    with _MODEL_LOCK:
        model = _MODEL_CACHE.get(key)
        if model is None:
            model = vosk.Model(key)
            _MODEL_CACHE[key] = model

    device_index, device = _select_input_device(sd, input_device_name)
    sample_rate = _input_sample_rate(sd, device_index, device)

    frames = sample_rate * max(1, min(int(max_seconds), 12))
    recognizer = vosk.KaldiRecognizer(model, sample_rate)
    if on_listening is not None:
        on_listening()
    try:
        audio = sd.rec(frames, samplerate=sample_rate, channels=1, dtype="int16",
                       device=device_index, blocking=True)
    except Exception as exc:
        raise RuntimeError(f"ضبط میکروفون شروع نشد: {exc}") from exc

    raw_audio = audio.tobytes()
    samples = array.array("h")
    samples.frombytes(raw_audio)
    if samples:
        peak = max(abs(sample) for sample in samples)
        rms = math.sqrt(sum(sample * sample for sample in samples) / len(samples))
        if peak < 100 and rms < 35:
            raise RuntimeError("NO_AUDIO|" + str(device.get("name", "میکروفون انتخاب‌شده")))
    recognizer.AcceptWaveform(raw_audio)
    result = json.loads(recognizer.FinalResult())
    return str(result.get("text", "")).strip()
