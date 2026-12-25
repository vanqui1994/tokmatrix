"""Luma-only local tone-mapping anti-dup filter (inspired by @violinlover27).

Preserves full frame (no crop/zoom/flip), original speed (1.0x), original color
hue (Cb/Cr untouched), and original audio (clean AAC re-encode, -1.5 dB), while
applying a zero-padded blurred-luma adaptive gamma curve via FFmpeg ``lut2`` to
break perceptual hashes (dHash/aHash) fast on Intel QSV or libx264.
"""
from __future__ import annotations

import json
import os
import subprocess
from pathlib import Path
from typing import Dict, Tuple

DEFAULT_K = 4.2
DEFAULT_C = 0.46
DEFAULT_AUDIO_DB = -1.5


def _probe(src: Path) -> Tuple[int, int, bool, float]:
    """Return post-rotation even (width, height, has_audio, duration_s)."""
    cmd = [
        "ffprobe", "-v", "error", "-print_format", "json",
        "-show_streams", "-show_format", str(src),
    ]
    out = subprocess.check_output(cmd, timeout=30)
    data = json.loads(out.decode("utf-8", errors="replace"))
    w, h, has_audio = 0, 0, False
    for st in data.get("streams") or []:
        ct = st.get("codec_type")
        if ct == "video" and not w:
            vw = int(st.get("width") or 0)
            vh = int(st.get("height") or 0)
            rot = 0
            tags = st.get("tags") or {}
            if "rotate" in tags:
                try:
                    rot = int(float(tags["rotate"]))
                except Exception:
                    rot = 0
            for sd in st.get("side_data_list") or []:
                if "rotation" in sd:
                    try:
                        rot = int(float(sd["rotation"]))
                    except Exception:
                        pass
            if abs(rot) % 180 == 90:
                vw, vh = vh, vw
            w, h = vw, vh
        elif ct == "audio":
            has_audio = True
    dur = float((data.get("format") or {}).get("duration") or 0.0)
    if w < 16 or h < 16:
        raise ValueError(f"kích thước video nguồn không hợp lệ: {w}x{h}")
    return w - (w % 2), h - (h % 2), has_audio, dur


def build_filter_complex(w: int, h: int, k: float = DEFAULT_K, c: float = DEFAULT_C) -> str:
    """Build fast Y-only adaptive-gamma lut2 filtergraph scaling blur to resolution."""
    w = max(16, int(w) - (int(w) % 2))
    h = max(16, int(h) - (int(h) % 2))
    sw = max(16, (w // 4) - ((w // 4) % 2))
    sh = max(16, (h // 4) - ((h // 4) % 2))
    # Matches sigma=6.0, pad=20 on 1080p (~2.2% of short side at full res)
    sigma = round(max(2.0, min(w, h) / 180.0), 2)
    pad = max(8, int(round(sigma * 3.33)))
    expr = f"clip(255*pow(max(x/255\\,0.002)\\,pow(2\\,{k:.3f}*(y/255-{c:.3f})))\\,0\\,255)"
    return (
        f"[0:v]scale={w}:{h}:flags=lanczos,setsar=1,format=yuv420p,split=2[orig][forb];"
        f"[orig]extractplanes=y+u+v[yo][uo][vo];"
        f"[forb]extractplanes=y,scale={sw}:{sh}:flags=bilinear,"
        f"pad=iw+{2 * pad}:ih+{2 * pad}:{pad}:{pad}:color=black,"
        f"gblur=sigma={sigma},"
        f"crop=iw-{2 * pad}:ih-{2 * pad}:{pad}:{pad},"
        f"scale={w}:{h}:flags=bilinear[yb];"
        f"[yo][yb]lut2=c0='{expr}'[ye];"
        f"[ye][uo][vo]mergeplanes=0x001020:yuv420p,format=yuv420p[vout]"
    )


def _video_encoder_args(use_qsv: bool) -> list[str]:
    if use_qsv:
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "25", "-maxrate", "4000k", "-bufsize", "8000k", "-pix_fmt", "nv12"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "24", "-maxrate", "4000k", "-bufsize", "8000k", "-pix_fmt", "yuv420p"]


def apply(
    src_path: str | Path,
    out_path: str | Path,
    *,
    k: float | None = None,
    c: float = DEFAULT_C,
    audio_db: float = DEFAULT_AUDIO_DB,
    max_duration_s: float = 0.0,
    timeout_s: int = 300,
) -> Dict[str, object]:
    """Render ``src_path`` -> ``out_path`` with Luma HDR anti-dup filter."""
    src = Path(src_path)
    out = Path(out_path)
    out.parent.mkdir(parents=True, exist_ok=True)
    if k is None:
        try:
            k = float(os.environ.get("TOKMATRIX_LUMA_HDR_K", str(DEFAULT_K)) or DEFAULT_K)
        except ValueError:
            k = DEFAULT_K

    w, h, has_audio, dur = _probe(src)
    fc = build_filter_complex(w, h, k=k, c=c)
    threads = os.environ.get("TOKMATRIX_FFMPEG_THREADS", "2").strip() or "2"
    want_qsv = os.environ.get("TOKMATRIX_RENDER_ENCODER", "").strip().lower() == "qsv"
    tmp = out.with_name(f".{out.stem}_lh_{os.getpid()}.mp4")

    def _run(use_qsv: bool) -> None:
        cmd = [
            "ffmpeg", "-y", "-v", "error", "-threads", threads,
            "-filter_complex_threads", threads,
            "-i", str(src),
            "-filter_complex", fc,
            "-map", "[vout]",
            "-r", "30",
            *_video_encoder_args(use_qsv),
            "-threads", threads,
        ]
        if has_audio:
            cmd += ["-map", "0:a:0", "-af", f"volume={audio_db:.1f}dB", "-c:a", "aac", "-b:a", "128k", "-ar", "44100"]
        else:
            cmd += ["-an"]
        if max_duration_s and max_duration_s > 0 and dur > max_duration_s:
            cmd += ["-t", f"{max_duration_s:.1f}"]
        cmd += ["-map_metadata", "-1", "-movflags", "+faststart", str(tmp)]
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout_s)
        if proc.returncode != 0 or not tmp.is_file() or tmp.stat().st_size < 1024:
            err = (proc.stderr or proc.stdout or "").strip()[-400:]
            raise RuntimeError(f"ffmpeg luma_hdr failed (qsv={use_qsv}, rc={proc.returncode}): {err}")

    encoder_used = "h264_qsv" if want_qsv else "libx264"
    try:
        try:
            _run(want_qsv)
        except Exception:
            if not want_qsv:
                raise
            tmp.unlink(missing_ok=True)
            encoder_used = "libx264"
            _run(False)
        tmp.replace(out)
    finally:
        tmp.unlink(missing_ok=True)

    return {"width": w, "height": h, "duration": dur, "k": k, "encoder": encoder_used, "size": out.stat().st_size}
