"""Local offline TTS for educational chapter (no paid API required).

Preference order (matches OpenMontage offline path):
1. Piper via ``tools.audio.piper_tts.PiperTTS`` (same CLI as the registry tool)
2. Windows SAPI (System.Speech) — text via UTF-8 file (safe escaping)

Set ``PIPER_MODEL`` to override the default voice (``en_US-lessac-medium``).
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path


def _piper_cmd() -> list[str] | None:
    """Resolve Piper executable the same way OpenMontage ``piper_tts`` does."""
    exe = shutil.which("piper")
    if exe:
        return [exe]
    # pip install piper-tts sometimes exposes a module but not PATH on Windows
    try:
        import piper  # noqa: F401

        return [sys.executable, "-m", "piper"]
    except Exception:
        return None


def local_tts_available() -> bool:
    if _piper_cmd():
        return True
    try:
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-Command",
                "Add-Type -AssemblyName System.Speech; 'ok'",
            ],
            capture_output=True,
            text=True,
            timeout=30,
        )
        return proc.returncode == 0 and "ok" in (proc.stdout or "")
    except Exception:
        return False


def piper_available() -> bool:
    return _piper_cmd() is not None


def _normalize_speech_text(text: str) -> str:
    """Strip characters that break shells / confuse TTS."""
    t = text or ""
    # Fancy quotes / dashes from PDF extract
    repl = {
        "\u2018": "'",
        "\u2019": "'",
        "\u201c": '"',
        "\u201d": '"',
        "\u2013": "-",
        "\u2014": "-",
        "\u2026": "...",
        "\u00a0": " ",
        "\t": " ",
    }
    for a, b in repl.items():
        t = t.replace(a, b)
    t = re.sub(r"\s+", " ", t).strip()
    return t[:2500] if t else "Pause."


def synthesize_local_wav(text: str, output_path: Path, *, rate: int = -1) -> dict:
    """Write narration WAV. Returns {provider, path, ...}."""
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    clean = _normalize_speech_text(text)

    if _piper_cmd():
        try:
            return _piper_tts(clean, output_path)
        except Exception as piper_err:
            # Prefer SAPI over failing the whole section when voice model missing
            try:
                info = _windows_sapi_tts(clean, output_path, rate=rate)
                info["warning"] = f"Piper failed ({piper_err}); used Windows SAPI"
                return info
            except Exception:
                raise piper_err
    return _windows_sapi_tts(clean, output_path, rate=rate)


def _piper_model() -> str:
    return (
        os.environ.get("PIPER_MODEL")
        or os.environ.get("EDUCATIONAL_PIPER_MODEL")
        or "en_US-lessac-medium"
    ).strip()


def _ensure_piper_voice(model: str) -> None:
    """Download voice once if Piper cannot resolve it."""
    try:
        from piper.download_voices import download_voice

        download_voice(model)
    except Exception:
        try:
            subprocess.run(
                [sys.executable, "-m", "piper.download_voices", model],
                capture_output=True,
                text=True,
                timeout=300,
            )
        except Exception:
            pass


def _piper_tts(text: str, output_path: Path) -> dict:
    """Use OpenMontage ``PiperTTS`` tool when possible; else shell out like the tool."""
    model = _piper_model()
    try:
        from tools.audio.piper_tts import PiperTTS
        from tools.base_tool import ToolStatus

        tool = PiperTTS()
        if tool.get_status() == ToolStatus.AVAILABLE:
            result = tool.execute(
                {
                    "text": text,
                    "model": model,
                    "output_path": str(output_path),
                    "length_scale": float(os.environ.get("PIPER_LENGTH_SCALE", "1.0")),
                    "sentence_silence": float(
                        os.environ.get("PIPER_SENTENCE_SILENCE", "0.3")
                    ),
                }
            )
            if result.success and output_path.is_file():
                return {
                    "provider": "piper",
                    "path": str(output_path),
                    "model": model,
                    "via": "piper_tts_tool",
                }
            err = (result.error or "").lower()
            if "unable to find voice" in err or "download_voices" in err:
                _ensure_piper_voice(model)
                result = tool.execute(
                    {
                        "text": text,
                        "model": model,
                        "output_path": str(output_path),
                        "length_scale": float(os.environ.get("PIPER_LENGTH_SCALE", "1.0")),
                        "sentence_silence": float(
                            os.environ.get("PIPER_SENTENCE_SILENCE", "0.3")
                        ),
                    }
                )
                if result.success and output_path.is_file():
                    return {
                        "provider": "piper",
                        "path": str(output_path),
                        "model": model,
                        "via": "piper_tts_tool_after_download",
                    }
            if not _piper_cmd():
                raise RuntimeError(result.error or "piper_tts tool failed")
    except ImportError:
        pass

    cmd = _piper_cmd()
    if not cmd:
        raise RuntimeError("Piper executable not found on PATH")

    def _run() -> subprocess.CompletedProcess[str]:
        return subprocess.run(
            [
                *cmd,
                "--model",
                model,
                "--speaker",
                "0",
                "--length-scale",
                os.environ.get("PIPER_LENGTH_SCALE", "1.0"),
                "--sentence-silence",
                os.environ.get("PIPER_SENTENCE_SILENCE", "0.3"),
                "--output_file",
                str(output_path),
            ],
            input=text,
            text=True,
            capture_output=True,
            timeout=300,
        )

    proc = _run()
    if proc.returncode != 0 and "Unable to find voice" in (proc.stderr or ""):
        _ensure_piper_voice(model)
        proc = _run()
    if proc.returncode != 0 or not output_path.is_file():
        raise RuntimeError((proc.stderr or proc.stdout or "piper TTS failed")[-1500:])
    return {
        "provider": "piper",
        "path": str(output_path),
        "model": model,
        "via": "piper_cli",
    }


def _windows_sapi_tts(text: str, output_path: Path, *, rate: int = -1) -> dict:
    """Use Windows built-in speech synthesis (offline).

    Text is written to a UTF-8 file and read in PowerShell so apostrophes,
    quotes, and PDF punctuation cannot break the script.
    """
    wav = output_path.resolve()
    with tempfile.TemporaryDirectory() as td:
        td_path = Path(td)
        text_file = td_path / "narration.txt"
        ps1 = td_path / "speak.ps1"
        text_file.write_text(text, encoding="utf-8")
        # PowerShell paths: use single-quoted literals with '' escape
        text_ps = str(text_file).replace("'", "''")
        wav_ps = str(wav).replace("'", "''")
        ps1.write_text(
            "\n".join(
                [
                    "Add-Type -AssemblyName System.Speech",
                    f"$text = Get-Content -LiteralPath '{text_ps}' -Raw -Encoding UTF8",
                    "$synth = New-Object System.Speech.Synthesis.SpeechSynthesizer",
                    f"$synth.Rate = {int(rate)}",
                    "$synth.Volume = 100",
                    f"$synth.SetOutputToWaveFile('{wav_ps}')",
                    "$synth.Speak($text)",
                    "$synth.Dispose()",
                ]
            ),
            encoding="utf-8",
        )
        proc = subprocess.run(
            [
                "powershell",
                "-NoProfile",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(ps1),
            ],
            capture_output=True,
            text=True,
            timeout=300,
        )
    if proc.returncode != 0 or not output_path.is_file() or output_path.stat().st_size < 1000:
        raise RuntimeError(
            (proc.stderr or proc.stdout or "Windows SAPI TTS failed")[-1500:]
        )
    return {"provider": "windows_sapi", "path": str(output_path), "model": "System.Speech"}
