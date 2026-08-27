"""Tests for shared media utilities."""

import subprocess
import tempfile
from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from lib.media_utils import (
    ffprobe_duration,
    ffprobe_media,
    get_system_font,
    parse_fps,
    run_ffmpeg,
    validate_media_file,
)


class TestParseFPS:
    """Test FPS parsing."""
    
    def test_parse_fraction_fps(self):
        """Test parsing fractional FPS."""
        assert parse_fps("30000/1001") == pytest.approx(29.97, rel=0.01)
        assert parse_fps("24000/1001") == pytest.approx(23.98, rel=0.01)
        assert parse_fps("60000/1001") == pytest.approx(59.94, rel=0.01)
    
    def test_parse_decimal_fps(self):
        """Test parsing decimal FPS."""
        assert parse_fps("30.0") == 30.0
        assert parse_fps("24") == 24.0
        assert parse_fps("59.94") == pytest.approx(59.94, rel=0.01)
    
    def test_parse_invalid_fps(self):
        """Test handling invalid FPS."""
        assert parse_fps(None) is None
        assert parse_fps("0/0") is None
        assert parse_fps("invalid") is None
        assert parse_fps("30/0") is None


class TestFFprobeDuration:
    """Test FFprobe duration extraction."""
    
    @patch('subprocess.check_output')
    def test_ffprobe_duration_success(self, mock_check_output):
        """Test successful duration extraction."""
        mock_check_output.return_value = "65.5\n"
        
        duration = ffprobe_duration(Path("test.mp4"))
        
        assert duration == 65.5
        assert mock_check_output.called
    
    @patch('subprocess.check_output')
    def test_ffprobe_duration_timeout(self, mock_check_output):
        """Test FFprobe timeout handling."""
        mock_check_output.side_effect = subprocess.TimeoutExpired(
            cmd=["ffprobe"], timeout=30
        )
        
        with pytest.raises(subprocess.TimeoutExpired):
            ffprobe_duration(Path("test.mp4"), timeout=30)
    
    @patch('subprocess.check_output')
    def test_ffprobe_duration_invalid_output(self, mock_check_output):
        """Test handling invalid FFprobe output."""
        mock_check_output.return_value = "invalid\n"
        
        with pytest.raises(ValueError, match="Could not get duration"):
            ffprobe_duration(Path("test.mp4"))


class TestFFprobeMedia:
    """Test comprehensive media information extraction."""
    
    def test_ffprobe_media_nonexistent_file(self):
        """Test handling nonexistent file."""
        result = ffprobe_media(Path("nonexistent.mp4"))
        
        assert result["path"] == "nonexistent.mp4"
        assert result["exists"] is False
    
    @patch('subprocess.run')
    def test_ffprobe_media_all_fields(self, mock_run):
        """Test extracting all media fields."""
        # Mock responses for different fields
        mock_run.side_effect = [
            # Duration
            MagicMock(returncode=0, stdout="65.5\n"),
            # Width
            MagicMock(returncode=0, stdout="1920\n"),
            # Height
            MagicMock(returncode=0, stdout="1080\n"),
            # FPS (JSON)
            MagicMock(returncode=0, stdout='{"streams":[{"avg_frame_rate":"30000/1001"}]}\n'),
        ]
        
        # Create temp file
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            temp_path = Path(f.name)
        
        try:
            result = ffprobe_media(temp_path)
            
            assert result["duration"] == "65.5"
            assert result["width"] == "1920"
            assert result["height"] == "1080"
            assert result["fps"] == pytest.approx(29.97, rel=0.01)
        finally:
            temp_path.unlink()
    
    @patch('subprocess.run')
    def test_ffprobe_media_field_timeout(self, mock_run):
        """Test handling field extraction timeout."""
        mock_run.side_effect = subprocess.TimeoutExpired(
            cmd=["ffprobe"], timeout=30
        )
        
        # Create temp file
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            temp_path = Path(f.name)
        
        try:
            result = ffprobe_media(temp_path, fields=["duration"], timeout=30)
            
            # Should not raise, just return None for field
            assert result["duration"] is None
        finally:
            temp_path.unlink()


class TestGetSystemFont:
    """Test system font loading."""
    
    def test_get_system_font_default(self):
        """Test getting system font with defaults."""
        font = get_system_font()
        
        assert font is not None
        # Should return some font (system or default)
    
    def test_get_system_font_custom_priority(self):
        """Test custom font priority list."""
        # Use nonexistent fonts to force fallback
        font = get_system_font(
            priority_list=["/nonexistent/font1.ttf", "/nonexistent/font2.ttf"],
            size=48,
        )
        
        assert font is not None
        # Should fall back to default font


class TestRunFFmpeg:
    """Test FFmpeg execution wrapper."""
    
    @patch('subprocess.run')
    def test_run_ffmpeg_success(self, mock_run):
        """Test successful FFmpeg execution."""
        mock_run.return_value = MagicMock(
            returncode=0,
            stdout="",
            stderr="",
        )
        
        result = run_ffmpeg(["-i", "input.mp4", "output.mp4"])
        
        assert result.returncode == 0
        assert mock_run.called
    
    @patch('subprocess.run')
    def test_run_ffmpeg_timeout(self, mock_run):
        """Test FFmpeg timeout handling."""
        mock_run.side_effect = subprocess.TimeoutExpired(
            cmd=["ffmpeg"], timeout=120
        )
        
        with pytest.raises(subprocess.TimeoutExpired):
            run_ffmpeg(["-i", "input.mp4", "output.mp4"], timeout=120)
    
    @patch('subprocess.run')
    def test_run_ffmpeg_error(self, mock_run):
        """Test FFmpeg error handling."""
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="",
            stderr="Error: Invalid input\n",
        )
        
        with pytest.raises(subprocess.CalledProcessError):
            run_ffmpeg(["-i", "invalid.mp4", "output.mp4"], check=True)
    
    @patch('subprocess.run')
    def test_run_ffmpeg_no_check(self, mock_run):
        """Test FFmpeg without error checking."""
        mock_run.return_value = MagicMock(
            returncode=1,
            stdout="",
            stderr="Error: Invalid input\n",
        )
        
        # Should not raise even with error
        result = run_ffmpeg(["-i", "invalid.mp4", "output.mp4"], check=False)
        assert result.returncode == 1


class TestValidateMediaFile:
    """Test media file validation."""
    
    def test_validate_nonexistent_file(self):
        """Test validating nonexistent file."""
        is_valid, errors = validate_media_file(Path("nonexistent.mp4"))
        
        assert not is_valid
        assert len(errors) == 1
        assert "does not exist" in errors[0]
    
    @patch('lib.media_utils.ffprobe_media')
    def test_validate_duration(self, mock_ffprobe):
        """Test duration validation."""
        mock_ffprobe.return_value = {
            "duration": "5.0",
        }
        
        # Create temp file
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            temp_path = Path(f.name)
        
        try:
            # Should fail (5s < 10s minimum)
            is_valid, errors = validate_media_file(temp_path, min_duration=10.0)
            
            assert not is_valid
            assert len(errors) == 1
            assert "Duration" in errors[0]
        finally:
            temp_path.unlink()
    
    @patch('lib.media_utils.ffprobe_media')
    def test_validate_dimensions(self, mock_ffprobe):
        """Test dimension validation."""
        mock_ffprobe.return_value = {
            "width": "1280",
            "height": "720",
        }
        
        # Create temp file
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            temp_path = Path(f.name)
        
        try:
            # Should fail (expecting 1920x1080)
            is_valid, errors = validate_media_file(
                temp_path,
                expected_width=1920,
                expected_height=1080,
            )
            
            assert not is_valid
            assert len(errors) == 2  # Width and height mismatch
        finally:
            temp_path.unlink()
    
    @patch('lib.media_utils.ffprobe_media')
    def test_validate_fps(self, mock_ffprobe):
        """Test FPS validation."""
        mock_ffprobe.return_value = {
            "fps": 24.0,
        }
        
        # Create temp file
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            temp_path = Path(f.name)
        
        try:
            # Should pass (24.0 within 1.0 of 24.0)
            is_valid, errors = validate_media_file(temp_path, expected_fps=24.0)
            assert is_valid
            assert len(errors) == 0
            
            # Should fail (24.0 not within 1.0 of 30.0)
            is_valid, errors = validate_media_file(temp_path, expected_fps=30.0)
            assert not is_valid
            assert len(errors) == 1
            assert "FPS" in errors[0]
        finally:
            temp_path.unlink()
    
    @patch('lib.media_utils.ffprobe_media')
    def test_validate_all_checks_pass(self, mock_ffprobe):
        """Test successful validation with all checks."""
        mock_ffprobe.return_value = {
            "duration": "65.5",
            "width": "1920",
            "height": "1080",
            "fps": 30.0,
        }
        
        # Create temp file
        with tempfile.NamedTemporaryFile(suffix=".mp4", delete=False) as f:
            temp_path = Path(f.name)
        
        try:
            is_valid, errors = validate_media_file(
                temp_path,
                min_duration=60.0,
                expected_width=1920,
                expected_height=1080,
                expected_fps=30.0,
            )
            
            assert is_valid
            assert len(errors) == 0
        finally:
            temp_path.unlink()
