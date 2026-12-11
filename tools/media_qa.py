"""Media Creative QA Tool with ffprobe/ffmpeg probing & zero-dep fallback."""
import shutil
import subprocess
import json
import os
from pathlib import Path
from typing import Any

def inspect_media(
    path: Path,
    check_black: bool = False,
    contact_sheet: Path | None = None,
    cols: int = 4,
    rows: int = 3
) -> dict[str, Any]:
    """Inspect video/audio files via ffprobe/ffmpeg or return graceful UNAVAILABLE_DEPENDENCY."""
    target = Path(path)
    if not target.exists():
        raise FileNotFoundError(f"Media file not found: {target}")

    ffprobe_bin = shutil.which("ffprobe")
    ffmpeg_bin = shutil.which("ffmpeg")

    basic_info = {
        "file_name": target.name,
        "size_bytes": target.stat().st_size,
        "suffix": target.suffix
    }

    if not ffprobe_bin or not ffmpeg_bin:
        return {
            "status": "UNAVAILABLE_DEPENDENCY",
            "ffmpeg_available": ffmpeg_bin is not None,
            "ffprobe_available": ffprobe_bin is not None,
            "basic_file_info": basic_info,
            "message": "ffmpeg or ffprobe binary not found on PATH. Gracefully returning basic file metadata."
        }

    # Run ffprobe json
    probe_data = {}
    try:
        cmd = [
            ffprobe_bin,
            "-v", "quiet",
            "-print_format", "json",
            "-show_format",
            "-show_streams",
            str(target)
        ]
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        if res.returncode == 0:
            probe_data = json.loads(res.stdout)
    except Exception as e:
        probe_data = {"error": str(e)}

    diagnostics: list[str] = []

    # Optional blackdetect
    if check_black and ffmpeg_bin:
        try:
            bcmd = [
                ffmpeg_bin,
                "-threads", "1",
                "-i", str(target),
                "-vf", "blackdetect=d=2:pix_th=0.1",
                "-f", "null",
                "-"
            ]
            bres = subprocess.run(bcmd, capture_output=True, text=True, timeout=30)
            black_output = bres.stderr + bres.stdout
            if "black_start" in black_output:
                diagnostics.append("Black segments detected in video stream.")
        except Exception as e:
            diagnostics.append(f"Blackdetect error: {e}")

    # Optional contact sheet generation
    if contact_sheet and ffmpeg_bin:
        try:
            cs_path = Path(contact_sheet)
            cs_path.parent.mkdir(parents=True, exist_ok=True)
            # Tile filter
            filter_str = f"fps=1/5,scale=160:-1,tile={cols}x{rows}"
            ccmd = [
                ffmpeg_bin,
                "-threads", "1",
                "-i", str(target),
                "-vf", filter_str,
                "-frames:v", "1",
                str(cs_path),
                "-y"
            ]
            cres = subprocess.run(ccmd, capture_output=True, text=True, timeout=30)
            if cres.returncode == 0 and cs_path.exists():
                diagnostics.append(f"Contact sheet successfully rendered to {cs_path}")
        except Exception as e:
            diagnostics.append(f"Contact sheet generation error: {e}")

    return {
        "status": "SUCCESS",
        "ffmpeg_available": True,
        "ffprobe_available": True,
        "basic_file_info": basic_info,
        "probe_data": probe_data,
        "diagnostics": diagnostics
    }
