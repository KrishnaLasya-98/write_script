"""Shared media utilities for FFmpeg operations.

Consolidates duplicate FFprobe, font loading, and media processing functions
to prevent code duplication across the codebase.
"""

from __future__ import annotations

import json
import subprocess
from pathlib import Path
from typing import Any, Optional

from PIL import ImageFont


def ffprobe_duration(path: Path, *, timeout: int = 30) -> float:
    """Get media duration using FFprobe with timeout.
    
    Args:
        path: Path to media file
        timeout: Maximum seconds to wait for FFprobe
        
    Returns:
        Duration in seconds
        
    Raises:
        subprocess.TimeoutExpired: If FFprobe times out
        ValueError: If duration cannot be parsed
    """
    try:
        out = subprocess.check_output(
            [
                "ffprobe",
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=noprint_wrappers=1:nokey=1",
                str(path),
            ],
            text=True,
            timeout=timeout,
        ).strip()
        return float(out)
    except subprocess.TimeoutExpired as e:
        raise subprocess.TimeoutExpired(
            cmd=e.cmd,
            timeout=timeout,
            output=f"FFprobe timed out after {timeout}s for {path}"
        )
    except (ValueError, subprocess.CalledProcessError) as e:
        raise ValueError(f"Could not get duration for {path}: {e}")


def ffprobe_media(
    path: Path,
    *,
    fields: Optional[list[str]] = None,
    timeout: int = 30,
) -> dict[str, Any]:
    """Get comprehensive media information using FFprobe.
    
    Args:
        path: Path to media file
        fields: List of fields to retrieve (duration, width, height, fps, codec)
                If None, returns all available fields
        timeout: Maximum seconds to wait for FFprobe
        
    Returns:
        Dictionary with requested fields
    """
    result: dict[str, Any] = {"path": str(path), "exists": path.is_file()}
    
    if not path.is_file():
        return result
    
    # Default fields if none specified
    if fields is None:
        fields = ["duration", "width", "height", "fps"]
    
    # Build FFprobe commands for each field
    field_commands = {
        "duration": ["-show_entries", "format=duration", "-of", "default=noprint_wrappers=1:nokey=1"],
        "width": ["-select_streams", "v:0", "-show_entries", "stream=width", "-of", "default=noprint_wrappers=1:nokey=1"],
        "height": ["-select_streams", "v:0", "-show_entries", "stream=height", "-of", "default=noprint_wrappers=1:nokey=1"],
        "fps": ["-select_streams", "v:0", "-show_entries", "stream=avg_frame_rate,r_frame_rate", "-of", "json"],
        "codec": ["-select_streams", "v:0", "-show_entries", "stream=codec_name", "-of", "default=noprint_wrappers=1:nokey=1"],
    }
    
    for field in fields:
        if field not in field_commands:
            continue
        
        try:
            proc = subprocess.run(
                ["ffprobe", "-v", "error", *field_commands[field], str(path)],
                capture_output=True,
                text=True,
                timeout=timeout,
            )
            
            if proc.returncode != 0:
                result[field] = None
                continue
            
            # Special handling for FPS (needs JSON parsing)
            if field == "fps":
                try:
                    data = json.loads(proc.stdout)
                    streams = data.get("streams") or [{}]
                    st = streams[0]
                    
                    # Try avg_frame_rate first, then r_frame_rate
                    for fps_field in ("avg_frame_rate", "r_frame_rate"):
                        parsed = parse_fps(st.get(fps_field))
                        if parsed and parsed < 90:  # Sanity check
                            result[field] = parsed
                            break
                    else:
                        result[field] = None
                except (json.JSONDecodeError, KeyError):
                    result[field] = None
            else:
                result[field] = proc.stdout.strip()
        
        except subprocess.TimeoutExpired:
            result[field] = None
    
    return result


def parse_fps(fps_str: str | None) -> float | None:
    """Parse FPS from FFprobe output (handles fraction format).
    
    Args:
        fps_str: FPS string in "num/den" or decimal format
        
    Returns:
        FPS as float, or None if invalid
    """
    if not fps_str or fps_str == "0/0":
        return None
    
    # Handle fraction format (e.g., "30000/1001")
    if "/" in fps_str:
        try:
            num, den = fps_str.split("/", 1)
            return float(num) / float(den)
        except (ValueError, ZeroDivisionError):
            return None
    
    # Handle decimal format
    try:
        return float(fps_str)
    except ValueError:
        return None


def get_system_font(
    priority_list: Optional[list[str]] = None,
    size: int = 32,
) -> ImageFont.ImageFont:
    """Get system font with fallback.
    
    Args:
        priority_list: List of font paths to try in order
        size: Font size in points
        
    Returns:
        PIL ImageFont object
    """
    if priority_list is None:
        # Default font priority list
        priority_list = [
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/arial.ttf",
            "C:/Windows/Fonts/segoeui.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/System/Library/Fonts/Supplemental/Arial.ttf",
        ]
    
    for font_path in priority_list:
        if Path(font_path).is_file():
            try:
                return ImageFont.truetype(font_path, size=size)
            except (OSError, IOError):
                continue
    
    # Final fallback to default
    return ImageFont.load_default()


def run_ffmpeg(
    args: list[str],
    *,
    timeout: Optional[int] = 120,
    check: bool = True,
) -> subprocess.CompletedProcess:
    """Run FFmpeg command with timeout and error handling.
    
    Args:
        args: FFmpeg arguments (excluding "ffmpeg" command itself)
        timeout: Maximum seconds to wait (None for no timeout)
        check: Whether to raise on non-zero exit
        
    Returns:
        CompletedProcess object
        
    Raises:
        subprocess.TimeoutExpired: If FFmpeg times out
        subprocess.CalledProcessError: If check=True and FFmpeg fails
    """
    proc = subprocess.run(
        ["ffmpeg", "-y", *args],
        capture_output=True,
        text=True,
        timeout=timeout,
    )
    
    if check and proc.returncode != 0:
        error_msg = proc.stderr[-2500:] if proc.stderr else "FFmpeg failed"
        raise subprocess.CalledProcessError(
            returncode=proc.returncode,
            cmd=["ffmpeg", "-y", *args],
            output=proc.stdout,
            stderr=error_msg,
        )
    
    return proc


def validate_media_file(
    path: Path,
    *,
    min_duration: Optional[float] = None,
    expected_width: Optional[int] = None,
    expected_height: Optional[int] = None,
    expected_fps: Optional[float] = None,
) -> tuple[bool, list[str]]:
    """Validate media file meets requirements.
    
    Args:
        path: Path to media file
        min_duration: Minimum required duration in seconds
        expected_width: Expected video width
        expected_height: Expected video height
        expected_fps: Expected framerate (with 1.0 tolerance)
        
    Returns:
        Tuple of (is_valid, list_of_errors)
    """
    errors = []
    
    if not path.is_file():
        return False, [f"File does not exist: {path}"]
    
    try:
        info = ffprobe_media(path, timeout=30)
        
        if min_duration is not None:
            duration = float(info.get("duration") or 0)
            if duration < min_duration:
                errors.append(f"Duration {duration:.2f}s < minimum {min_duration:.2f}s")
        
        if expected_width is not None:
            width = int(info.get("width") or 0)
            if width != expected_width:
                errors.append(f"Width {width} != expected {expected_width}")
        
        if expected_height is not None:
            height = int(info.get("height") or 0)
            if height != expected_height:
                errors.append(f"Height {height} != expected {expected_height}")
        
        if expected_fps is not None:
            fps = info.get("fps")
            if fps is not None:
                if abs(fps - expected_fps) > 1.0:
                    errors.append(f"FPS {fps:.2f} != expected {expected_fps:.2f}")
    
    except Exception as e:
        errors.append(f"Validation error: {e}")
    
    return len(errors) == 0, errors
