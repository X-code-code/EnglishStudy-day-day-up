from __future__ import annotations

import ctypes
import hashlib
import os
import re
import subprocess
import sys
import threading
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from urllib.parse import quote

import requests
from PySide6.QtCore import QObject, Signal

from .config import PROJECT_ROOT


AUDIO_CACHE_DIR = PROJECT_ROOT / "data" / "audio"
_SAFE_FILE_RE = re.compile(r"[^a-zA-Z0-9_-]+")
_MCI_ALIAS = "vocab_study_audio"


def get_cached_audio_path(text: str, accent: str = "us") -> Path | None:
    clean = text.strip().lower()
    if not clean or len(clean) > 180:
        return None
    acc = "uk" if accent == "uk" else "us"
    safe = _SAFE_FILE_RE.sub("_", clean).strip("_")[:80]
    if not safe:
        return None
    if len(clean) > 24:
        h = hashlib.md5(clean.encode("utf-8")).hexdigest()[:8]
        safe = f"{safe[:48]}_{h}"
    target_dir = AUDIO_CACHE_DIR / acc
    target_dir.mkdir(parents=True, exist_ok=True)
    return target_dir / f"{safe}.mp3"


def fetch_or_cache_audio(text: str, accent: str = "us") -> Path | None:
    target = get_cached_audio_path(text, accent)
    if target is None:
        return None
    if target.exists() and target.stat().st_size > 400:
        return target

    acc = "uk" if accent == "uk" else "us"
    voice_type = "1" if acc == "uk" else "2"
    url = f"https://dict.youdao.com/dictvoice?audio={quote(text.strip())}&type={voice_type}"
    try:
        resp = requests.get(url, timeout=6, headers={"User-Agent": "Mozilla/5.0"})
        if resp.ok and len(resp.content) > 400:
            tmp = target.with_suffix(".mp3.tmp")
            tmp.write_bytes(resp.content)
            os.replace(tmp, target)
            return target
    except Exception:
        pass
    return None


def _play_mp3_winmm(path: Path) -> bool:
    """Play local MP3 asynchronously using built-in Windows winmm.dll MCI (zero dependencies)."""
    if sys.platform != "win32":
        return False
    try:
        mci = ctypes.windll.winmm.mciSendStringW
        mci(f"close {_MCI_ALIAS}", None, 0, 0)
        escaped = str(path.resolve()).replace('"', "")
        err = mci(f'open "{escaped}" type mpegvideo alias {_MCI_ALIAS}', None, 0, 0)
        if err != 0:
            return False
        err2 = mci(f"play {_MCI_ALIAS}", None, 0, 0)
        return err2 == 0
    except Exception:
        return False


def _stop_mp3_winmm() -> None:
    if sys.platform != "win32":
        return
    try:
        ctypes.windll.winmm.mciSendStringW(f"close {_MCI_ALIAS}", None, 0, 0)
    except Exception:
        pass


def speak_offline_sapi(text: str) -> None:
    """Zero-dependency Windows offline SAPI5 speech fallback for uncached / offline audio."""
    clean = text.strip()
    if not clean or sys.platform != "win32":
        return

    def _run() -> None:
        ps_safe = clean.replace("'", "''")
        cmd = (
            "Add-Type -AssemblyName System.Speech; "
            "$s = New-Object System.Speech.Synthesis.SpeechSynthesizer; "
            "$s.Rate = 0; "
            f"$s.Speak('{ps_safe}')"
        )
        try:
            creation_flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
            subprocess.run(
                ["powershell", "-NoProfile", "-WindowStyle", "Hidden", "-Command", cmd],
                capture_output=True,
                timeout=10,
                creationflags=creation_flags,
            )
        except Exception:
            pass

    threading.Thread(target=_run, daemon=True).start()


class NativeAudioPlayer(QObject):
    """Low-latency native Windows MP3 player (winmm MCI) + background prefetch + offline SAPI TTS."""

    _ready_to_play = Signal(str, str, int)

    def __init__(self, parent: QObject | None = None) -> None:
        super().__init__(parent)
        self._executor = ThreadPoolExecutor(max_workers=3, thread_name_prefix="audio-prefetch")
        self._play_seq = 0
        self._ready_to_play.connect(self._on_file_ready)

    def prefetch_words(self, words: list[str], accent: str = "us") -> None:
        """Warm MP3 cache for an entire 10-word study group in background."""
        for w in words:
            clean = w.strip()
            if clean:
                cached = get_cached_audio_path(clean, accent)
                if cached and cached.exists() and cached.stat().st_size > 400:
                    continue
                self._executor.submit(fetch_or_cache_audio, clean, accent)

    def play(self, text: str, accent: str = "us") -> None:
        clean = text.strip()
        if not clean:
            return
        self._play_seq += 1
        seq = self._play_seq
        _stop_mp3_winmm()

        # Fast path: play immediately on cached MP3 without blocking UI
        cached = get_cached_audio_path(clean, accent)
        if cached and cached.exists() and cached.stat().st_size > 400:
            if not _play_mp3_winmm(cached):
                speak_offline_sapi(clean)
            return

        # Slow path: fetch MP3 in background, then play on UI thread (or offline SAPI fallback)
        def _bg() -> None:
            path = fetch_or_cache_audio(clean, accent)
            self._ready_to_play.emit(str(path) if path else "", clean, seq)

        self._executor.submit(_bg)

    def _on_file_ready(self, file_path: str, fallback_text: str, seq: int) -> None:
        if seq != self._play_seq:
            return
        if file_path and Path(file_path).exists():
            if not _play_mp3_winmm(Path(file_path)):
                speak_offline_sapi(fallback_text)
        else:
            speak_offline_sapi(fallback_text)

    def shutdown(self) -> None:
        _stop_mp3_winmm()
        self._executor.shutdown(wait=False, cancel_futures=True)
