"""Khử vân tay metadata container/stream của file MP4 trước khi nạp vào TikTok Studio.

Mọi video xuất từ Compare Studio / HyperFrames mặc định chứa các tag:
  - format.tags.hyperframes_renderer = "hyperframes"
  - format.tags.hyperframes_version  = "0.8.152"
  - format.tags.encoder              = "Lavf60.16.100"
  - stream.tags.encoder              = "Lavc60.31.102 libx264"

Module này:
1. Kiểm tra các tag lộ dấu vết công cụ render tự động (`has_automation_fingerprint`).
2. Tạo bản sao MP4 sạch (`sanitize_mp4_for_channel`) bằng `-c copy` (không nén lại,
   mất < 0.2s, giữ nguyên 100% chất lượng hình/tiếng), xoá sạch `hyperframes_*` và `Lavf/Lavc`,
   đặt `creation_time` hợp lý theo từng kênh và đổi tên file tải lên sang dạng camera/mobile
   tự nhiên (`IMG_xxxx.mp4` / `VID_YYYYMMDD_HHMMSS.mp4`).
"""
from __future__ import annotations

import datetime as dt
import hashlib
import json
import os
import shutil
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

AUTOMATION_TAG_PATTERNS = (
    "hyperframes",
    "remotion",
    "lavf",
    "lavc",
    "headless",
    "puppeteer",
    "playwright",
    "ffmpeg",
)


def inspect_metadata_tags(video_path: str | Path) -> Dict[str, str]:
    """Đọc toàn bộ format_tags và stream_tags của file MP4 qua ffprobe."""
    path = str(video_path)
    try:
        proc = subprocess.run(
            [
                "ffprobe",
                "-v", "error",
                "-show_entries", "format_tags:stream_tags",
                "-of", "json",
                path,
            ],
            capture_output=True,
            text=True,
            timeout=15,
            check=True,
        )
        data = json.loads(proc.stdout or "{}")
    except Exception:
        return {}

    tags: Dict[str, str] = {}
    fmt_tags = (data.get("format") or {}).get("tags") or {}
    if isinstance(fmt_tags, dict):
        for k, v in fmt_tags.items():
            tags[f"format.{k}"] = str(v)
    for idx, stream in enumerate(data.get("streams") or []):
        st_tags = (stream or {}).get("tags") or {}
        if isinstance(st_tags, dict):
            for k, v in st_tags.items():
                tags[f"stream.{idx}.{k}"] = str(v)
    return tags


def has_automation_fingerprint(video_path: str | Path) -> Tuple[bool, List[str]]:
    """Trả về `(True, danh_sách_tag_lộ)` nếu MP4 còn chứa dấu vết tool render/ffmpeg."""
    tags = inspect_metadata_tags(video_path)
    matched: List[str] = []
    for k, v in tags.items():
        haystack = f"{k}={v}".lower()
        if any(pat in haystack for pat in AUTOMATION_TAG_PATTERNS):
            matched.append(f"{k}={v}")
    return (bool(matched), matched)


def _channel_seed(channel_id: int, video_path: str | Path) -> bytes:
    raw = f"mp4-clean:{int(channel_id or 0)}:{Path(video_path).name}".encode("utf-8")
    return hashlib.sha256(raw).digest()


def device_metadata_for_channel(
    channel_id: int,
    video_path: str | Path = "",
    *,
    now: Optional[float] = None,
) -> Dict[str, str]:
    """Sinh bộ metadata container & tên file ổn định theo từng kênh."""
    now_ts = time.time() if now is None else float(now)
    digest = _channel_seed(channel_id, video_path)
    # Thời điểm xuất video: cách thời điểm đăng 8..75 phút để khớp hành vi người dùng thật
    offset_sec = 480 + (int.from_bytes(digest[:2], "big") % 4020)
    created_dt = dt.datetime.fromtimestamp(max(0.0, now_ts - offset_sec), tz=dt.timezone.utc)
    creation_iso = created_dt.strftime("%Y-%m-%dT%H:%M:%SZ")

    # Phân nửa kênh dùng quy ước tên file iOS/QuickTime (IMG_xxxx.MP4), phân nửa dùng CapCut/Mobile (lv_0_... / VID_...)
    style = digest[2] % 3
    num = 1000 + (int.from_bytes(digest[3:5], "big") % 8999)
    stamp = created_dt.strftime("%Y%m%d_%H%M%S")
    if style == 0:
        filename = f"IMG_{num}.mp4"
        video_handler = "CoreMedia Video"
        audio_handler = "CoreMedia Audio"
    elif style == 1:
        filename = f"VID_{stamp}.mp4"
        video_handler = "VideoHandle"
        audio_handler = "SoundHandle"
    else:
        filename = f"lv_0_{stamp}.mp4"
        video_handler = "VideoHandler"
        audio_handler = "SoundHandler"

    return {
        "filename": filename,
        "creation_time": creation_iso,
        "video_handler": video_handler,
        "audio_handler": audio_handler,
    }


def sanitize_mp4_for_channel(
    video_path: str | Path,
    channel_id: int = 0,
    *,
    output_dir: Optional[str | Path] = None,
    now: Optional[float] = None,
) -> Path:
    """Tạo file MP4 đã xoá sạch tag `hyperframes_*`/`Lavf` bằng stream copy (`-c copy`).

    Nếu `ffmpeg` lỗi hoặc file đầu vào là file giả trong unit test, trả lại nguyên `Path(video_path)`.
    """
    src = Path(video_path)
    if not src.is_file():
        return src

    meta = device_metadata_for_channel(channel_id, src, now=now)
    tmp_dir = Path(output_dir) if output_dir else Path(
        tempfile.mkdtemp(prefix=f"tokmatrix_mp4_ch{int(channel_id or 0)}_")
    )
    tmp_dir.mkdir(parents=True, exist_ok=True)
    dst = tmp_dir / meta["filename"]

    cmd = [
        "ffmpeg",
        "-y",
        "-v", "error",
        "-i", str(src),
        "-map", "0:v:0",
        "-map", "0:a?",
        "-map_metadata", "-1",
        "-map_chapters", "-1",
        "-fflags", "+bitexact",
        "-flags:v", "+bitexact",
        "-flags:a", "+bitexact",
        "-c", "copy",
        "-movflags", "+faststart",
        "-metadata", f"creation_time={meta['creation_time']}",
        "-metadata", "encoder=",
        "-metadata:s:v:0", "encoder=",
        "-metadata:s:v:0", f"handler_name={meta['video_handler']}",
        "-metadata:s:a:0", "encoder=",
        "-metadata:s:a:0", f"handler_name={meta['audio_handler']}",
        str(dst),
    ]
    try:
        subprocess.run(cmd, capture_output=True, text=True, timeout=45, check=True)
        if dst.is_file() and dst.stat().st_size > 0:
            return dst
    except Exception:
        pass

    # Dọn thư mục tạm nếu tạo thất bại (vd unit test truyền file 1KB giả)
    if output_dir is None:
        shutil.rmtree(tmp_dir, ignore_errors=True)
    return src


def cleanup_sanitized_mp4(sanitized_path: Optional[str | Path], original_path: str | Path) -> None:
    """Xoá file MP4 tạm và thư mục `tokmatrix_mp4_ch*` sau khi phiên đăng kết thúc."""
    if not sanitized_path:
        return
    try:
        clean_p = Path(sanitized_path).resolve()
        orig_p = Path(original_path).resolve()
        if clean_p == orig_p:
            return
        if clean_p.is_file():
            clean_p.unlink(missing_ok=True)
        parent = clean_p.parent
        if parent.name.startswith("tokmatrix_mp4_ch") and parent.is_dir():
            shutil.rmtree(parent, ignore_errors=True)
    except Exception:
        pass
