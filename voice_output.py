# -*- coding: utf-8 -*-
"""Local Persian text-to-speech for AI Parking using Piper."""
from __future__ import annotations

import importlib.util
import re
import threading
from pathlib import Path


_TICK = chr(96)
_URL_RE = re.compile(r"https?://\S+", re.IGNORECASE)
_LINK_RE = re.compile(r"\[([^\]]+)\]\([^)]+\)")
_CODE_BLOCK_RE = re.compile(_TICK * 3 + r".*?" + _TICK * 3, re.DOTALL)
_INLINE_CODE_RE = re.compile(_TICK + r"([^" + _TICK + r"]*)" + _TICK)
_MARKUP_RE = re.compile(r"(?m)^\s{0,3}(?:#{1,6}\s*|>\s*|[-*+]\s+|\d+[.)]\s+)")
_SPACE_RE = re.compile(r"[ \t\r\f\v]+")


def missing_components(model_path: Path) -> list[str]:
    missing = []
    if importlib.util.find_spec("piper") is None:
        missing.append("piper-tts")
    if importlib.util.find_spec("sounddevice") is None:
        missing.append("sounddevice")
    model_path = Path(model_path)
    if not model_path.is_file():
        missing.append(model_path.name)
    if not Path(str(model_path) + ".json").is_file():
        missing.append(model_path.name + ".json")
    return missing


def prepare_speech_text(text: str) -> str:
    """Remove markup and code that a Persian voice should not read literally."""
    text = _CODE_BLOCK_RE.sub(" کد در متن چت نمایش داده شده است. ", str(text or ""))
    text = _LINK_RE.sub(r"\1", text)
    text = _URL_RE.sub(" ", text)
    text = _INLINE_CODE_RE.sub(r"\1", text)
    text = _MARKUP_RE.sub("", text)
    text = re.sub(r"[*_~]{1,3}", "", text)
    text = re.sub(r"[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]", "", text)
    text = _SPACE_RE.sub(" ", text)
    return text.strip()


class PersianVoiceOutput:
    """Load one Piper voice and play generated PCM locally without writing audio files."""

    def __init__(self, model_path: Path):
        self.model_path = Path(model_path)
        self._voice = None
        self._voice_lock = threading.Lock()
        self._stream_lock = threading.Lock()
        self._stream = None

    def _load_voice(self):
        if self._voice is not None:
            return self._voice
        with self._voice_lock:
            if self._voice is None:
                missing = missing_components(self.model_path)
                if missing:
                    raise RuntimeError("مدل گفتار فارسی نصب نیست: " + ", ".join(missing))
                from piper import PiperVoice
                self._voice = PiperVoice.load(str(self.model_path), use_cuda=False)
        return self._voice

    def speak(self, text: str, stop_event: threading.Event | None = None) -> None:
        import sounddevice as sd

        spoken_text = prepare_speech_text(text)
        if not spoken_text or not any("\u0600" <= char <= "\u06ff" for char in spoken_text):
            return
        voice = self._load_voice()
        sample_rate = int(voice.config.sample_rate)
        try:
            sd.check_output_settings(channels=1, samplerate=sample_rate, dtype="int16")
        except Exception as exc:
            raise RuntimeError("خروجی صدای Windows از نرخ این مدل پشتیبانی نمی‌کند.") from exc

        stream = sd.RawOutputStream(samplerate=sample_rate, channels=1, dtype="int16")
        with stream:
            with self._stream_lock:
                self._stream = stream
            try:
                for chunk in voice.synthesize(spoken_text):
                    if stop_event is not None and stop_event.is_set():
                        break
                    if chunk.audio_int16_bytes:
                        stream.write(chunk.audio_int16_bytes)
            finally:
                with self._stream_lock:
                    if self._stream is stream:
                        self._stream = None

    def stop(self) -> None:
        with self._stream_lock:
            stream = self._stream
        if stream is not None:
            try:
                stream.abort(ignore_errors=True)
            except Exception:
                pass
