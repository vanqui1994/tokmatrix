"""Công thức edit Forensic Breakdown (Phương án A) cho kênh Dashcam Đức.

Tự động:
  - Nhận 1 hoặc 2 video nguồn (nối 2 video kèm Hook chuyển tiếp khi video đơn chưa đủ min_total >= 60s cho kênh BKT).
  - Tự phát hiện dải ảnh 16:9 thật trong khung dọc (cắt sạch watermark RLP Dashcam, badge góc trên, dải tốc độ đáy).
  - Tự phát hiện điểm cao trào (motion + flash spike) & tâm hành động cho khung Dual-Cam (WIDE + ZOOM 2.5x).
  - Tự thêm chuyển động zoom-pan nhẹ ở các cảnh rộng + lệch tông màu lạnh/editorial để tối ưu điểm nguyên tác TikTok.
  - Giọng đọc Edge TTS tiếng Đức bám phụ đề/tiêu đề nguồn + nhạc nền dark pulse ducking -9dB + SFX + Kinetic Captions RGBA.
"""
from __future__ import annotations

import asyncio
import json
import os
import re
import subprocess
import tempfile
import wave
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

W, H, FPS = 1080, 1920, 30
SR = 48000

BG = (9, 12, 18)
CARD_BG = (15, 20, 30, 240)
BORDER = (62, 76, 102, 225)
RED = (255, 59, 48, 255)
AMBER = (245, 184, 46, 255)
BLUE = (72, 168, 255, 255)
WHITE = (246, 249, 253, 255)
MUTED = (182, 194, 212, 255)

HOT_WORDS = {
    "links", "rechts", "blaulicht", "ampel", "bremslichter", "volle", "pulle",
    "achtung", "crash", "unfall", "radfahrer", "vollbremsung", "gefährlicher",
    "kommentare", "warte", "fall", "knapper", "krasser", "vorfahrt", "abstand",
    "überholt", "polizei", "rettungswagen", "sekunden", "schock",
    # EN/UK forensic highlight words
    "left", "right", "sirens", "lights", "red", "brakes", "watch", "collision",
    "cyclist", "emergency", "dangerous", "comments", "wait", "case", "close",
    "overtake", "police", "ambulance", "seconds", "shock", "fault", "lane", "roundabout",
}


def _lang_of(country: str) -> str:
    return "en" if str(country or "").strip().upper() in ("GB", "UK", "US", "AU", "CA", "NZ", "IE") else "de"


def _venc() -> List[str]:
    if os.environ.get("TOKMATRIX_RENDER_ENCODER") == "qsv":
        return ["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "20", "-pix_fmt", "nv12"]
    return ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"]


def _fthreads() -> List[str]:
    nt = os.environ.get("TOKMATRIX_FFMPEG_THREADS", "").strip()
    return ["-filter_complex_threads", nt, "-threads", nt] if nt.isdigit() else []


def _bin(name: str) -> str:
    for p in (f"/usr/local/bin/{name}", f"/opt/homebrew/bin/{name}", f"/usr/bin/{name}"):
        if Path(p).is_file():
            return p
    return name


def _run(cmd: List[str], timeout: int = 600) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(f"cmd failed ({cmd[0]}): {r.stderr[-1500:]}")
    return r.stdout


def probe_video(path: str) -> Tuple[int, int, float]:
    out = _run([
        _bin("ffprobe"), "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height", "-show_entries", "format=duration",
        "-of", "json", str(path),
    ], timeout=30)
    d = json.loads(out)
    st = (d.get("streams") or [{}])[0]
    w, h = int(st.get("width") or 1080), int(st.get("height") or 1920)
    dur = float((d.get("format") or {}).get("duration") or 0.0)
    return w, h, dur


def _pick_font(heavy: bool = True) -> str:
    cands = (
        [
            "C:/Windows/Fonts/ariblk.ttf",
            "C:/Windows/Fonts/arialbd.ttf",
            "/System/Library/Fonts/Supplemental/Arial Black.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
        if heavy
        else [
            "C:/Windows/Fonts/arialbd.ttf",
            "C:/Windows/Fonts/segoeuib.ttf",
            "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ]
    )
    for c in cands:
        if Path(c).is_file():
            return c
    return ""


_FONT_HEAVY = _pick_font(True)
_FONT_BOLD = _pick_font(False)


def _font(heavy: bool, size: int) -> ImageFont.FreeTypeFont:
    fp = _FONT_HEAVY if heavy else _FONT_BOLD
    return ImageFont.truetype(fp, size) if fp else ImageFont.load_default()


def _even(n: float, lo: int = 2) -> int:
    return max(lo, (int(round(n)) // 2) * 2)


# ---------------------------------------------------------------------------
# 1. Tự phân tích nguồn: tách scene, crop sạch theo từng scene, vision/CV cao trào
# ---------------------------------------------------------------------------

def detect_scenes(src: str, tmp: Path) -> List[Tuple[float, float]]:
    """Tách các cảnh liền mạch [(s0, s1), ...] theo scene-cut vùng giữa khung để không bao giờ cắt vắt ngang cảnh khác."""
    sw, sh, dur = probe_video(src)
    if dur <= 4.0:
        return [(0.0, dur)]
    vf = (
        "crop=iw:ih*0.38:0:ih*0.31,scale=320:-2,select='gt(scene,0.28)',showinfo"
        if sh > sw else "scale=320:-2,select='gt(scene,0.28)',showinfo"
    )
    try:
        r = subprocess.run(
            [_bin("ffmpeg"), "-hide_banner", "-i", src, "-vf", vf, "-an", "-f", "null", "-"],
            capture_output=True, text=True, timeout=60,
        )
        raw_cuts = [float(x) for x in re.findall(r"pts_time:([0-9.]+)", r.stderr)]
    except Exception:
        raw_cuts = []

    cuts: List[float] = []
    for c in sorted(raw_cuts):
        if 1.2 < c < dur - 1.2 and (not cuts or c - cuts[-1] > 0.8):
            cuts.append(round(c, 2))
    bounds = [0.0] + cuts + [dur]
    scenes = [(bounds[i], bounds[i + 1]) for i in range(len(bounds) - 1) if bounds[i + 1] - bounds[i] >= 3.0]
    return scenes or [(0.0, dur)]


def detect_clean_crop(
    src: str, tmp: Path, t_start: float = 0.0, t_end: Optional[float] = None,
) -> Tuple[int, int, int, int]:
    """Trả (cx, cy, cw, ch) cắt sạch title box, thanh blur, badge góc trên và watermark/tốc độ đáy trong [t_start, t_end]."""
    sw, sh, dur = probe_video(src)
    s0 = max(0.0, min(t_start, max(0.0, dur - 0.5)))
    s1 = dur if t_end is None else max(s0 + 0.5, min(dur, t_end))
    if sh <= sw:
        cx, cy = _even(sw * 0.03), _even(sh * 0.10)
        cw, ch = _even(sw * 0.94), _even(sh * 0.74)
        return cx, cy, min(cw, sw - cx), min(ch, sh - cy)

    # Video dọc (9:16 Shorts): lấy mẫu đúng trong scene [s0, s1], chỉ tìm mép trên dưới vùng title box (>= 28% chiều cao)
    dy_acc = np.zeros(sh - 1, dtype=np.float64)
    samples = 0
    for frac in (0.18, 0.42, 0.66, 0.86):
        jpg = tmp / f"crop_probe_{samples}.jpg"
        try:
            _run([_bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{s0 + (s1 - s0) * frac:.2f}", "-i", src,
                  "-frames:v", "1", "-q:v", "4", str(jpg)], timeout=30)
            arr = np.asarray(Image.open(jpg).convert("RGB"), dtype=np.float64)
            if arr.shape[0] == sh:
                dy_acc += np.abs(np.diff(arr, axis=0)).mean(axis=(1, 2))
                samples += 1
        except Exception:
            pass
    if samples > 0:
        dy = dy_acc / samples
        t_lo, t_hi = int(sh * 0.28), int(sh * 0.47)
        b_lo, b_hi = int(sh * 0.54), int(sh * 0.80)
        med = float(np.median(dy[t_lo:b_hi])) + 1e-6
        # Lấy mép mạnh NGOÀI CÙNG (trên cùng & dưới cùng) để không bị chữ watermark RLP Dashcam bên trong đánh lừa mất nửa mặt đường
        top_cands = np.where(dy[t_lo:t_hi] > max(med * 3.0, float(dy[t_lo:t_hi].max()) * 0.25))[0]
        bot_cands = np.where(dy[b_lo:b_hi] > max(med * 3.0, float(dy[b_lo:b_hi].max()) * 0.35))[0]
        y_top = (int(top_cands[0]) + t_lo) if len(top_cands) else (int(np.argmax(dy[t_lo:t_hi])) + t_lo)
        y_bot = (int(bot_cands[-1]) + b_lo) if len(bot_cands) else (int(np.argmax(dy[b_lo:b_hi])) + b_lo)
        band_h = y_bot - y_top
        if band_h >= int(sh * 0.22) and dy[y_top] > med * 2.0 and dy[y_bot] > med * 2.0:
            # Cắt lẹm 13% trên (sạch badge góc trên & bớt nền trời trắng), 16% dưới (sạch logo RLP Dashcam & giữ nguyên thân xe/mặt đường)
            cy = _even(y_top + band_h * 0.13)
            y2 = _even(y_bot - band_h * 0.16)
            ch = _even(max(200, y2 - cy))
            cx = _even(sw * 0.02)
            cw = _even(sw * 0.94)
            return cx, cy, min(cw, sw - cx), min(ch, sh - cy)

    cx, cy = _even(sw * 0.04), _even(sh * 0.14)
    cw, ch = _even(sw * 0.92), _even(sh * 0.68)
    return cx, cy, min(cw, sw - cx), min(ch, sh - cy)


def _audio_rms_profile(src: str, s0: float, s1: float, tmp: Path) -> np.ndarray:
    """Đo năng lượng âm thanh (còi/va chạm/phanh) theo bước 0.5s trong [s0, s1]."""
    wav = tmp / "a_probe.wav"
    try:
        _run([
            _bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{s0:.2f}", "-t", f"{max(0.5, s1 - s0):.2f}",
            "-i", src, "-ac", "1", "-ar", "16000", str(wav),
        ], timeout=30)
        with wave.open(str(wav), "rb") as wf:
            a = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        step = 8000
        if len(a) < step:
            return np.zeros(1, dtype=np.float32)
        rms = np.array([float(np.sqrt(np.mean(a[i:i + step] ** 2))) for i in range(0, len(a) - step + 1, step)], dtype=np.float32)
        mx = float(rms.max()) if len(rms) else 0.0
        return rms / mx if mx > 1e-4 else np.zeros_like(rms)
    except Exception:
        return np.zeros(1, dtype=np.float32)


def detect_climax_detail(
    src: str, crop: Tuple[int, int, int, int], tmp: Path,
    t_start: float = 0.0, t_end: Optional[float] = None,
) -> Dict[str, Any]:
    """Phân tích CV chi tiết trong [t_start, t_end]: tách zoom-cut nội bộ, tìm điểm cao trào thật trên mặt đường & quỹ đạo zoom (start -> end)."""
    cx, cy, cw, ch = crop
    _, _, dur = probe_video(src)
    s0 = max(0.0, t_start)
    s1 = dur if t_end is None else min(dur, t_end)
    span = max(0.6, s1 - s0)
    d_dir = tmp / "motion_probe"
    d_dir.mkdir(parents=True, exist_ok=True)
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{s0:.2f}", "-t", f"{span:.2f}", "-i", src,
        "-vf", f"fps=2,crop={cw}:{ch}:{cx}:{cy},scale=160:90",
        "-q:v", "4", str(d_dir / "m_%04d.jpg"),
    ], timeout=60)
    files = sorted(d_dir.glob("m_*.jpg"))
    if len(files) < 4:
        tc = round(s0 + span * 0.6, 2)
        return {
            "t_climax": tc, "ax": 0.50, "ay": 0.68, "ax0": 0.50, "ay0": 0.68, "ax1": 0.50, "ay1": 0.68,
            "radar_xy": (0.50, 0.68), "zoom_factor": 1.80, "conf": 0.0, "sub_cuts": [],
        }

    rgbs = [np.asarray(Image.open(f).convert("RGB"), dtype=np.float32) for f in files]
    grs = [a.mean(axis=2) for a in rgbs]
    n = len(rgbs)
    rms = _audio_rms_profile(src, s0, s1, tmp)

    # Phát hiện zoom-cut / chuyển góc cam nội bộ (p25 toàn khung đổi > 9 hoặc median > 14 -> chỉ báo khi cả khung nhảy tỉ lệ, không nhầm đèn pha đêm)
    med_full = [0.0] + [float(np.median(np.abs(grs[i] - grs[i - 1]))) for i in range(1, n)]
    p25_full = [0.0] + [float(np.percentile(np.abs(grs[i] - grs[i - 1]), 25)) for i in range(1, n)]
    sub_cut_idxs = [i for i in range(1, n) if p25_full[i] > 8.5 or med_full[i] > 14.0]
    sub_cuts = [round(s0 + i / 2.0, 2) for i in sub_cut_idxs]
    near_sub = {j for i in sub_cut_idxs for j in range(max(0, i - 1), min(n, i + 2))}

    i_lo = max(1, int(n * (0.34 if span >= 10.0 else 0.25)))
    i_hi = min(n - 1, max(i_lo + 1, int(n * 0.88)))
    # Chỉ chấm vùng MẶT ĐƯỜNG (y = 48%..96% của crop) -> loại hoàn toàn bầu trời & tán cây
    r0, r1 = int(90 * 0.48), int(90 * 0.96)
    edge_w = np.ones((r1 - r0, 160), dtype=np.float32)
    edge_w[:, :22] *= 0.30
    edge_w[:, -22:] *= 0.30

    emaps: List[np.ndarray] = [np.zeros((r1 - r0, 160), dtype=np.float32)]
    sc_by_t: List[Tuple[float, float]] = []
    best_idx, best_score = (i_lo + i_hi) // 2, -1e9
    for i in range(1, n):
        diff = np.abs(grs[i][r0:r1] - grs[i - 1][r0:r1])
        loc = np.maximum(0.0, diff - np.median(diff, axis=1, keepdims=True) * 1.40)
        # Chỉ thưởng loé sáng MỚI xuất hiện (từ tối <185 -> chói >205) để không bám nhầm đèn tĩnh lướt ngang về sau
        d_flare = np.maximum(0.0, grs[i][r0:r1] - grs[i - 1][r0:r1]) * (grs[i][r0:r1] > 205.0) * (grs[i - 1][r0:r1] < 185.0) * 1.8
        rb_now = np.maximum(rgbs[i][r0:r1, :, 0] - rgbs[i][r0:r1, :, 1], rgbs[i][r0:r1, :, 2] - rgbs[i][r0:r1, :, 0])
        rb_prv = np.maximum(rgbs[i - 1][r0:r1, :, 0] - rgbs[i - 1][r0:r1, :, 1], rgbs[i - 1][r0:r1, :, 2] - rgbs[i - 1][r0:r1, :, 0])
        d_rb = np.maximum(0.0, rb_now - rb_prv) * (rb_now > 38.0) * 0.85
        emap = (loc + d_flare + d_rb) * edge_w
        emaps.append(emap)

        if i < i_lo or i >= i_hi or i in near_sub:
            continue
        # Loại nhiễu viền nhỏ hẹp (1 cột đèn/đèn pha lướt sát mép trái): sự cố thật luôn có độ rộng hoạt động >= 8% mặt đường
        w_tmp = np.maximum(0.0, emap - float(np.percentile(emap, 92)))
        nz_x = np.where(w_tmp > w_tmp.max() * 0.25)[1] / 160.0 if w_tmp.max() > 0 else np.array([0.5])
        sp_x = float(np.percentile(nz_x, 85) - np.percentile(nz_x, 15)) if len(nz_x) >= 4 else 0.0
        sp_bonus = 1.0 if sp_x >= 0.08 else 0.55
        a_boost = 1.0 + 0.55 * (float(rms[min(i, len(rms) - 1)]) if len(rms) else 0.0)
        sc = (float(np.percentile(emap, 98.5)) + float(np.percentile(emap, 95)) * 0.5 - med_full[i] * 3.0) * a_boost * sp_bonus
        sc_by_t.append((round(s0 + i / 2.0, 2), max(0.0, float(sc))))
        if sc > best_score:
            best_score = sc
            best_idx = i

    t_climax = max(s0 + 0.8, min(s1 - 0.6, s0 + best_idx / 2.0))

    def _window_box(a_idx: int, b_idx: int) -> Tuple[float, float, float, float]:
        # Chỉ gộp các frame cùng phía (không vượt qua zoom-cut nội bộ)
        lo_cut = max([0] + [c for c in sub_cut_idxs if c <= best_idx])
        hi_cut = min([n] + [c for c in sub_cut_idxs if c > best_idx])
        idxs = [j for j in range(max(1, lo_cut + 1, a_idx), min(n, hi_cut, b_idx + 1)) if j not in near_sub]
        if not idxs:
            idxs = [best_idx]
        comb = np.mean([emaps[j] for j in idxs], axis=0)
        wmap = np.maximum(0.0, comb - float(np.percentile(comb, 89))) ** 2
        s_w = float(wmap.sum())
        if s_w <= 1e-3:
            return 0.50, 0.68, 0.25, 0.0
        ys, xs = np.indices(wmap.shape)
        # Dùng trung điểm [p10..p90] của vùng năng lượng mạnh để không bị 1 xe to hơn (vd xe cứu thương) kéo lệch bỏ rơi xe đâm ở bên cạnh
        hot = wmap > (float(wmap.max()) * 0.14)
        hx = xs[hot] / 160.0 if hot.any() else np.array([0.5])
        hy = (r0 + ys[hot]) / 90.0 if hot.any() else np.array([0.68])
        x_lo, x_hi = float(np.percentile(hx, 10)), float(np.percentile(hx, 90))
        ax_mid = (x_lo + x_hi) * 0.5
        ay_mid = float((ys * wmap).sum() / s_w)
        ay_mid = (r0 + ay_mid) / 90.0
        spread = max(0.15, x_hi - x_lo)
        near = ((np.abs(xs / 160.0 - ax_mid) <= max(0.25, spread * 0.6)) & (np.abs((r0 + ys) / 90.0 - ay_mid) <= 0.24))
        conf = float(wmap[near].sum() / s_w)
        return max(0.22, min(0.78, ax_mid)), max(0.52, min(0.82, ay_mid)), spread, conf

    ax0, ay0, sp0, _ = _window_box(best_idx - 2, best_idx)
    ax, ay, sp, conf = _window_box(best_idx - 1, best_idx + 1)
    ax1, ay1, sp1, _ = _window_box(best_idx, best_idx + 2)
    # Tự chọn độ phóng vừa khít để chứa TRỌN cả hai xe tương tác (không bao giờ cắt mất xe đâm ra ngoài rìa!)
    need_w = max(sp0, sp, sp1) + 0.16
    z_fac = round(max(1.55, min(2.10, 0.92 / max(0.42, need_w))), 2)
    peak_sc = max((v for _, v in sc_by_t), default=1.0) or 1.0
    return {
        "t_climax": round(t_climax, 2),
        "ax": round(ax, 3), "ay": round(ay, 3),
        "ax0": round(ax0, 3), "ay0": round(ay0, 3),
        "ax1": round(ax1, 3), "ay1": round(ay1, 3),
        "radar_xy": (round(ax0, 3), round(ay0, 3)),
        "zoom_factor": z_fac,
        "conf": round(conf, 3),
        "sub_cuts": sub_cuts,
        "timeline_scores": [(t, round(v / peak_sc, 3)) for t, v in sc_by_t],
    }


def detect_climax(
    src: str, crop: Tuple[int, int, int, int], tmp: Path,
    t_start: float = 0.0, t_end: Optional[float] = None,
) -> Tuple[float, float, float, float]:
    """Wrapper giữ tương thích trả (t_climax, ax, ay, conf)."""
    d = detect_climax_detail(src, crop, tmp, t_start, t_end)
    return d["t_climax"], d["ax"], d["ay"], d["conf"]


def _zoom_box(crop: Tuple[int, int, int, int], ax: float, ay: float, factor: float = 2.05) -> Tuple[int, int, int, int]:
    """Tính khung zoom khớp đúng tỉ lệ 5:3 (1000x600) của ô ZOOM để khung ngắm [ ] trên WIDE CAM và ảnh ZOOM trùng khít từng pixel."""
    cx, cy, cw, ch = crop
    zw = _even(min(cw, max(240, cw / factor)))
    zh = _even(zw * 600.0 / 1000.0)
    if zh > ch:
        zh = _even(ch)
        zw = _even(min(cw, zh * 1000.0 / 600.0))
    zx = int(round(cx + ax * cw - zw / 2))
    zy = int(round(cy + ay * ch - zh / 2))
    zx = max(cx, min(cx + cw - zw, zx))
    zy = max(cy, min(cy + ch - zh, zy))
    return zx, zy, zw, zh


def _map_crop_point(
    crop: Tuple[int, int, int, int], box: Tuple[int, int, int, int], ax: float, ay: float,
) -> Tuple[int, int]:
    """Đổi toạ độ chuẩn hoá (ax, ay) trong crop sang toạ độ pixel chính xác trên box sau scale+center-crop của FFmpeg."""
    _, _, cw, ch = crop
    bx, by, bw, bh = box
    sc = max(bw / max(1, cw), bh / max(1, ch))
    sw, sh = cw * sc, ch * sc
    ox, oy = (sw - bw) / 2.0, (sh - bh) / 2.0
    px = int(round(bx + ax * sw - ox))
    py = int(round(by + ay * sh - oy))
    return max(bx + 24, min(bx + bw - 24, px)), max(by + 24, min(by + bh - 24, py))


def _map_crop_rect(
    wide_crop: Tuple[int, int, int, int], zoom_crop: Tuple[int, int, int, int], box: Tuple[int, int, int, int],
) -> Tuple[int, int, int, int]:
    """Đổi khung zoom_crop thành toạ độ hình chữ nhật tương ứng trên WIDE CAM box để người xem thấy rõ vùng đang phóng."""
    wcx, wcy, wcw, wch = wide_crop
    zcx, zcy, zcw, zch = zoom_crop
    bx, by, bw, bh = box
    sc = max(bw / max(1, wcw), bh / max(1, wch))
    sw, sh = wcw * sc, wch * sc
    ox, oy = (sw - bw) / 2.0, (sh - bh) / 2.0
    x1 = int(round(bx + (zcx - wcx) * sc - ox))
    y1 = int(round(by + (zcy - wcy) * sc - oy))
    x2 = int(round(bx + (zcx + zcw - wcx) * sc - ox))
    y2 = int(round(by + (zcy + zch - wcy) * sc - oy))
    x1, x2 = max(bx + 6, min(bx + bw - 20, x1)), max(bx + 20, min(bx + bw - 6, x2))
    y1, y2 = max(by + 6, min(by + bh - 20, y1)), max(by + 20, min(by + bh - 6, y2))
    return x1, y1, max(x1 + 24, x2), max(y1 + 24, y2)


# ---------------------------------------------------------------------------
# 2. Sinh nội dung chữ & lời đọc tiếng Đức đồng bộ theo scene + Vision Gemini
# ---------------------------------------------------------------------------

def _clean_title(raw: str) -> str:
    s = re.sub(r"\|.*$", "", str(raw or ""))
    s = re.sub(r"#\S+", "", s)
    s = re.sub(r"[^\w\sÄÖÜäöüß.,!?-]", " ", s)
    s = re.sub(r"\s+", " ", s).strip(" -.,")
    return s[:48]


def _pick_stvo_rule(text: str, lang: str = "de") -> Tuple[str, str, str]:
    low = (text or "").lower()
    if lang == "en":
        if re.search(r"siren|blue light|ambulance|police|fire|emergency|999", low):
            return "RULE 219  •  EMERGENCY", "Give way to emergency vehicles immediately.", "One glance in the mirror can save lives!"
        if re.search(r"red light|traffic light|signal|junction|zebra|crossing", low):
            return "RULE 175  •  RED LIGHT", "You MUST stop behind the white line on red.", "One distracted second is all it takes!"
        if re.search(r"roundabout|cyclist|bike|bicycle|give way|priority|yield|pull out", low):
            return "RULE 185  •  GIVE WAY", "Always give priority to traffic on the right.", "Zero mirror or shoulder check here!"
        if re.search(r"tailgat|brake|stopping|distance|queue|rear.?end|slam", low):
            return "RULE 126  •  SAFE GAP", "Leave at least a two-second stopping gap.", "At this speed there is zero reaction time!"
        if re.search(r"overtak|lane|motorway|undertak|lorry|truck|hgv|scooter|moped|swerve", low):
            return "RULE 163  •  OVERTAKING", "Only overtake when the road ahead is clear.", "A reckless move with zero margin left!"
        return "RULE 144  •  CAREFUL DRIVING", "Drive with due care and constant attention.", "Every single second behind the wheel counts!"
    if re.search(r"blaulicht|rtw|rettung|einsatz|polizei|feuerwehr", low):
        return "§ 38 StVO  •  BLAULICHT", "Einsatzfahrzeuge haben sofort freie Bahn.", "Aufmerksamkeit rettet im Ernstfall Leben!"
    if re.search(r"ampel|rotlicht|bei rot|kreuzung", low):
        return "§ 37 StVO  •  LICHTZEICHEN", "An der Ampel gilt höchste Bremsbereitschaft.", "Ein kurzer Moment Unachtsamkeit reicht!"
    if re.search(r"kreisverkehr|radfahr|radler|fahrrad|vorfahrt", low):
        return "§ 8 StVO  •  VORFAHRT", "Wer einfährt oder quert, muss warten.", "Hier fehlte jeder Schulterblick!"
    if re.search(r"abstand|drängel|auffahr|stau|brems", low):
        return "§ 4 StVO  •  ABSTAND", "Abstand ist die einzige Lebensversicherung.", "Bei diesem Tempo bleibt null Reaktionszeit!"
    if re.search(r"überhol|spur|autobahn|rechts|links|lkw|roller", low):
        return "§ 5 StVO  •  ÜBERHOLEN", "Überholen nur bei völlig freier Sicht.", "Ein riskantes Manöver mit Ansage!"
    return "§ 1 StVO  •  RÜCKSICHT", "Ständige Vorsicht und Rücksicht im Verkehr.", "Jede Sekunde Unaufmerksamkeit zählt!"


def _parse_vtt_cues(transcript: str) -> List[Tuple[float, str]]:
    cues: List[Tuple[float, str]] = []
    for line in (transcript or "").splitlines():
        m = re.match(r"\[(\d+(?:\.\d+)?)\]\s*(.+)", line.strip())
        if m:
            txt = m.group(2).strip()
            if txt:
                cues.append((float(m.group(1)), txt))
    return cues


def _is_asr_noise(sentence: str) -> bool:
    if re.search(r"censored|\*\*\*|arbeitslose|unter dem motto", sentence, re.I):
        return True
    # Câu tự cắt cụt từ cuối kiểu "nicht verg."
    if re.search(r"\b[a-zäöüß]{1,4}\.$", sentence) and len(sentence.split()) >= 5 and not re.search(r"\b(ort|rot|gut|weg|los|vor|hin|aus|ein|mit|hat|war|ist|rtw)\.$", sentence, re.I):
        return True
    return False


def _extract_scene_sentences(
    transcript: str, s0: float = 0.0, s1: float = 9999.0, dur: float = 0.0,
) -> List[Tuple[float, str]]:
    """Tách câu có mốc thời gian [(t_sec, sentence)] chỉ nằm trong scene [s0, s1], loại bỏ câu rác ASR và scene khác."""
    cues = _parse_vtt_cues(transcript)
    if not cues:
        raw = re.sub(r"\s+", " ", (transcript or "")).strip()
        sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+", raw) if len(s.strip()) >= 12 and not _is_asr_noise(s)]
        return [(s0, s) for s in sents]

    # Chỉ lấy cue thuộc scene [s0-1.0, s1+0.5]; nếu clip ngắn (<18s) mà phần lời dẫn nằm ở đầu clip trước góc cam chính thì dùng toàn clip
    scoped = [(t, tx) for t, tx in cues if (s0 - 1.0) <= t <= (s1 + 0.5)]
    if not scoped and dur <= 18.5:
        scoped = cues
    if not scoped:
        return []

    out: List[Tuple[float, str]] = []
    buf: List[str] = []
    buf_t = scoped[0][0]
    for t, tx in scoped:
        if not buf:
            buf_t = t
        buf.append(tx)
        joined = re.sub(r"\s+", " ", " ".join(buf)).strip()
        parts = re.split(r"(?<=[.!?])\s+", joined)
        if len(parts) > 1 or re.search(r"[.!?]$", joined):
            tail = "" if re.search(r"[.!?]$", joined) else parts.pop()
            for p in parts:
                p = p.strip()
                if len(p) >= 12 and not _is_asr_noise(p):
                    out.append((buf_t, p))
            buf = [tail] if tail else []
            buf_t = t
    if buf:
        rem = re.sub(r"\s+", " ", " ".join(buf)).strip()
        if len(rem) >= 12 and not _is_asr_noise(rem):
            out.append((buf_t, rem))
    return out


def _short_words(text: str, max_words: int = 18) -> str:
    w = text.split()
    if len(w) <= max_words:
        return text
    # Nếu câu chỉ dài hơn tối đa 3 từ thì giữ trọn câu để không cụt nghĩa (vd "...für Leute mit Verstand.")
    if len(w) <= max_words + 3:
        return text
    kept = w[:max_words]
    while len(kept) > 4 and kept[-1].lower().strip(".,;!?-:") in _DANGLING_DE:
        kept.pop()
    return " ".join(kept).rstrip(",;:") + "."


_DANGLING_DE = {
    "in", "die", "der", "das", "den", "dem", "des", "mit", "auf", "an", "bei", "und", "im", "am", "zu", "von", "für", "ein", "eine", "einen",
    "on", "at", "to", "for", "of", "the", "a", "an", "and", "or", "with", "from", "by", "as", "into",
}


def _cut_words(text: str, max_chars: int) -> str:
    s = (text or "").strip()
    if len(s) <= max_chars:
        return s
    cut = s[:max_chars].rsplit(" ", 1)[0].strip(" -.,:")
    words = cut.split()
    while len(words) > 2 and words[-1].lower().strip(".,!?-:") in _DANGLING_DE:
        words.pop()
    return " ".join(words) or cut or s[:max_chars]


_EN_TITLE_RE = re.compile(
    r"\b(the|this|that|car|driver|guy|crash|crashed|accident|almost|total|loss|saves|day|other|thing|good|bad|what|when|why|wrong|almost|hits|nearly|overtakes|truck|cyclist|brake)\b",
    re.I,
)
_DE_TITLE_RE = re.compile(r"[äöüßÄÖÜ]|\b(der|die|das|ein|eine|und|nicht|mit|auf|kracht|ampel|überhol|vorfahrt|abstand|brems|unfall|knapp|roller|radler|polizei|rtw)\b", re.I)


def _is_english_title(text: str) -> bool:
    """Nhận diện tiêu đề YouTube bị tự động dịch sang tiếng Anh (khi quét qua VPN Mỹ) để không đưa chữ Anh vào giọng đọc Đức."""
    if not text or _DE_TITLE_RE.search(text):
        return False
    return len(_EN_TITLE_RE.findall(text)) >= 2


def build_case_copy(
    title: str, transcript: str, case_num: int,
    scene: Tuple[float, float] = (0.0, 9999.0), t_climax: float = 0.0, dur: float = 0.0,
    lang: str = "de",
) -> Dict[str, Any]:
    raw_ct = _clean_title(title)
    ct = raw_ct if lang == "en" else ("" if _is_english_title(raw_ct) else raw_ct)
    timed = _extract_scene_sentences(transcript, scene[0], scene[1], dur=dur)
    scene_text = " ".join(s for _, s in timed)
    rule_badge, rule_l1, rule_l2 = _pick_stvo_rule(f"{raw_ct} {scene_text}", lang=lang)

    before = [s for t, s in timed if t_climax <= 0.0 or t < t_climax + 0.5]
    after = [s for t, s in timed if t_climax > 0.0 and t >= t_climax + 0.5]

    if len(before) >= 2:
        setup_say = _short_words(before[0], 17)
        replay_say = _short_words(" ".join(before[1:3]), 16)
    elif len(before) == 1:
        setup_say = _short_words(before[0], 17)
        replay_say = (
            "In slow motion you can clearly see just how razor close this move really was."
            if lang == "en"
            else "In der Zeitlupe sieht man genau, wie extrem knapp dieses Manöver wirklich war."
        )
    else:
        if lang == "en":
            lead = f"{ct}." if ct and len(ct) >= 8 else "On a busy UK road the situation escalates in a split second."
            setup_say = _short_words(f"Case {case_num}: {lead} Watch the movement right ahead.", 17)
            replay_say = "In slow motion you see immediately how dangerously close this really gets."
        else:
            lead = f"{ct}." if ct and len(ct) >= 8 else "Auf einer deutschen Straße spitzt sich die Lage plötzlich zu."
            setup_say = _short_words(f"Fall {case_num}: {lead} Achte genau auf die Bewegung vorn.", 17)
            replay_say = "In der Zeitlupe sieht man sofort, wie knapp diese Situation wirklich wird."

    if after:
        after_say = _short_words(after[0], 16)
    elif len(before) >= 3 and not t_climax:
        after_say = _short_words(before[2], 16)
    else:
        prefix = "Zero margin for error." if lang == "en" else "Kein Spielraum für Fehler."
        after_say = _short_words(f"{prefix} {rule_l2}", 16)

    default_hl = f"CLOSE CALL • CASE 0{case_num}" if lang == "en" else f"KRITISCHE SZENE • FALL 0{case_num}"
    headline = _cut_words(ct.upper(), 28) if len(ct) >= 6 else default_hl
    return {
        "headline": headline,
        "setup_say": setup_say,
        "replay_say": replay_say,
        "after_say": after_say,
        "rule_badge": rule_badge,
        "rule_l1": rule_l1,
        "rule_l2": rule_l2,
    }


def _build_vision_grid(
    src: str, scenes: List[Tuple[float, float]], crops: List[Tuple[int, int, int, int]], out_jpg: Path, tmp: Path,
    cv_hint: Optional[Tuple[int, float]] = None,
) -> Path:
    """Ghép lưới 5x4 (20 khung) đã crop sạch kèm mốc giây + lưới toạ độ %, ưu tiên lấy dày 0.5s quanh điểm đỉnh CV."""
    cell_w, cell_h = 384, 192
    total_dur = sum(max(0.5, b - a) for a, b in scenes)
    samples: List[Tuple[int, float, Tuple[int, int, int, int]]] = []
    if cv_hint is not None and 0 <= cv_hint[0] < len(scenes):
        h_si, h_tc = cv_hint
        hs0, hs1 = scenes[h_si]
        h_cr = crops[h_si]
        # 6 khung dày 0.5s quanh đỉnh vật lý + 14 khung phủ đều toàn video
        dense_ts = [round(max(hs0 + 0.2, min(hs1 - 0.2, h_tc + dt)), 2) for dt in (-1.5, -1.0, -0.5, 0.0, 0.5, 1.0)]
        for t in sorted(set(dense_ts)):
            samples.append((h_si, t, h_cr))
        rem = 20 - len(samples)
        for si, ((s0, s1), cr) in enumerate(zip(scenes, crops)):
            n_sc = max(2, min(rem, int(round(rem * (s1 - s0) / max(0.5, total_dur)))))
            for k in range(n_sc):
                t = round(s0 + (s1 - s0) * (0.06 + 0.88 * (k / max(1, n_sc - 1))), 2)
                if not any(asi == si and abs(at - t) < 0.35 for asi, at, _ in samples):
                    samples.append((si, t, cr))
        samples.sort(key=lambda x: (x[0], x[1]))
    else:
        for si, ((s0, s1), cr) in enumerate(zip(scenes, crops)):
            n_sc = max(3, min(14, int(round(20 * (s1 - s0) / max(0.5, total_dur)))))
            for k in range(n_sc):
                frac = 0.06 + 0.88 * (k / max(1, n_sc - 1))
                samples.append((si, s0 + (s1 - s0) * frac, cr))
    samples = samples[:20]
    cols = 4
    rows = max(1, (len(samples) + cols - 1) // cols)
    canvas = Image.new("RGB", (cols * cell_w, rows * cell_h), (12, 14, 20))
    dr = ImageDraw.Draw(canvas)
    f_ts = _font(True, 17)
    f_ax = _font(False, 12)

    for idx, (si, t, (cx, cy, cw, ch)) in enumerate(samples):
        jp = tmp / f"vg_{idx:02d}.jpg"
        _run([
            _bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", src,
            "-frames:v", "1", "-vf", f"crop={cw}:{ch}:{cx}:{cy},scale={cell_w}:{cell_h}", "-q:v", "3", str(jp),
        ], timeout=30)
        im = Image.open(jp).convert("RGB")
        ox, oy = (idx % cols) * cell_w, (idx // cols) * cell_h
        canvas.paste(im, (ox, oy))
        for p in (20, 40, 60, 80):
            gx, gy = ox + int(cell_w * p / 100), oy + int(cell_h * p / 100)
            dr.line([(gx, oy), (gx, oy + cell_h)], fill=(255, 65, 65), width=1)
            dr.line([(ox, gy), (ox + cell_w, gy)], fill=(255, 65, 65), width=1)
            dr.text((gx + 2, oy + cell_h - 15), str(p), font=f_ax, fill=(255, 110, 110))
            dr.text((ox + 3, gy + 2), str(p), font=f_ax, fill=(255, 110, 110))
        lbl = f"S{si} t={t:.1f}s"
        dr.rectangle([ox + 4, oy + 4, ox + 118, oy + 26], fill=(0, 0, 0))
        dr.text((ox + 7, oy + 5), lbl, font=f_ts, fill=(255, 225, 40))
    canvas.save(out_jpg, quality=88)
    return out_jpg


def _parse_focus_box(box: Any, fallback_xy: Tuple[float, float]) -> Tuple[float, float, float]:
    """Đọc [x1%, y1%, x2%, y2%] hoặc [x%, y%] từ Gemini -> trả (ax, ay, width_frac)."""
    if isinstance(box, (list, tuple)) and len(box) == 4:
        x1, y1, x2, y2 = [float(v) / 100.0 for v in box]
        if x2 < x1:
            x1, x2 = x2, x1
        if y2 < y1:
            y1, y2 = y2, y1
        ax = max(0.18, min(0.82, (x1 + x2) * 0.5))
        ay = max(0.46, min(0.84, (y1 + y2) * 0.5))
        return ax, ay, max(0.20, min(0.75, x2 - x1))
    if isinstance(box, (list, tuple)) and len(box) >= 2:
        ax = max(0.18, min(0.82, float(box[0]) / 100.0))
        ay = max(0.46, min(0.84, float(box[1]) / 100.0))
        return ax, ay, 0.36
    return fallback_xy[0], fallback_xy[1], 0.36


def _plan_case_with_gemini(
    src: str, scenes: List[Tuple[float, float]], crops: List[Tuple[int, int, int, int]],
    title: str, transcript: str, case_num: int, tmp: Path,
    cv_hint: Optional[Tuple[int, float]] = None,
    lang: str = "de",
) -> Optional[Dict[str, Any]]:
    """Dùng Gemini Vision (trên Xeon) nhìn thẳng lưới 5x4 có toạ độ % để chấm chuẩn khung zoom đầu/cuối (tracking), radar và lời đọc."""
    if os.environ.get("TOKMATRIX_FORENSIC_VISION", "1") == "0":
        return None
    llms = [x.strip() for x in os.environ.get("TOKMATRIX_TRANSFORM_LLM", "").split(",") if x.strip()]
    if "gemini" not in llms:
        return None
    try:
        from bkt_web import chatgpt_web, transform_script
        if not any(chatgpt_web._reachable(chatgpt_web.PROVIDERS[n]["cdp"]) for n in chatgpt_web.GEMINI_NAMES):
            return None
        grid_jpg = _build_vision_grid(src, scenes, crops, tmp / "forensic_grid.jpg", tmp, cv_hint=cv_hint)
        sc_desc = ", ".join(f"S{i}=[{a:.1f}s..{b:.1f}s]" for i, (a, b) in enumerate(scenes))
        tr_snip = (transcript or "").strip()[:1800]
        hint_line = (
            f"Physical motion/audio impact peak detected around S{cv_hint[0]} t={cv_hint[1]:.1f}s — verify visually from the frames! "
            "NEVER pick climax_at from transcript timestamps alone because narrators often speak 4-6s BEFORE the crash actually happens on video!\n"
            if cv_hint else ""
        )
        is_en = lang == "en"
        role_lbl = "British UK" if is_en else "German"
        lang_lbl = "British English" if is_en else "German"
        tr_lbl = "English" if is_en else "German"
        rule_ex = "RULE 185  •  GIVE WAY" if is_en else "§ 38 StVO  •  BLAULICHT"
        prompt = (
            f"You are a {role_lbl} dashcam forensic video editor analyzing Clip #{case_num}.\n"
            f"Source title: {title or 'n/a'}\n"
            f"Detected continuous scenes (NEVER cross between different scenes): {sc_desc}\n"
            f"{hint_line}"
            f"Source {tr_lbl} transcript ([sec] text, ignore ASR errors or lines from other scenes):\n{tr_snip or '(none)'}\n\n"
            "LOOK AT the attached 5x4 grid. Each cell is cleanly cropped to the dashcam footage, labeled 'S<scene_idx> t=<sec>s', "
            "with a red 20/40/60/80 % coordinate grid (x=0 left..100 right, y=0 top..100 bottom).\n"
            "CRITICAL ZOOM RULES:\n"
            "1. Pick the ONE single scene_idx with the clearest crash, collision, or reckless near-miss.\n"
            "2. Identify climax_at (exact second of impact or closest danger), replay_start (~1.2s before impact), "
            "replay_end (~1.0s after impact — STOP BEFORE any camera zoom-out jump!), setup_start, and after_end — ALL strictly inside that one scene.\n"
            "3. Focus strictly on the ACTUAL CRASHING/OFFENDING VEHICLE AND IMPACT (e.g. bright headlight crash into pole/car, reckless overtaker + scooter), "
            "NOT empty sky/trees or just a bystander vehicle entering a corner edge! If two vehicles interact, include BOTH in the box:\n"
            "   - focus_box_start: [x1%, y1%, x2%, y2%] framing the danger at replay_start..climax_at\n"
            "   - focus_box_end:   [x1%, y1%, x2%, y2%] framing the SAME moving vehicle/incident at climax_at..replay_end (so the zoom camera pans smoothly with it!)\n"
            "   - radar_xy:        [x%, y%] exact center of the offending/crashing car right BEFORE climax_at (on the road, NEVER in sky)\n"
            f"4. Write natural {lang_lbl} narration (no emojis, no hashtags, <=16 words each) matching ONLY what is visible in THIS scene:\n"
            f"   - headline (<=26 chars, ALL CAPS {tr_lbl}, complete words)\n"
            "   - setup_say, replay_say, after_say\n"
            f"   - rule_badge (e.g. '{rule_ex}'), rule_l1 (<=42 chars), rule_l2 (<=44 chars)\n\n"
            'Return ONLY valid JSON: {"scene_idx":0,"climax_at":11.5,"replay_start":10.3,"replay_end":12.5,"setup_start":5.0,"after_end":18.0,'
            '"focus_box_start":[24,52,72,92],"focus_box_end":[20,52,68,92],"radar_xy":[38,72],'
            '"headline":"...","setup_say":"...","replay_say":"...","after_say":"...",'
            '"rule_badge":"...","rule_l1":"...","rule_l2":"..."}'
        )
        ans = transform_script.ask_gemini(prompt, [str(grid_jpg)])
        if not isinstance(ans, dict) or "climax_at" not in ans or not any(k in ans for k in ("focus_box_start", "focus_xy")):
            print(f"[dashcam_forensic] Gemini thiếu khóa bắt buộc ({list(ans.keys()) if isinstance(ans, dict) else type(ans).__name__}) -> fallback CV", flush=True)
            return None
        si = int(ans.get("scene_idx", 0))
        if not (0 <= si < len(scenes)):
            si = 0
        s0, s1 = scenes[si]
        pad0, pad1 = min(s0 + 0.25, s1 - 0.5), max(s0 + 0.5, s1 - 0.25)
        tc = max(pad0 + 0.8, min(pad1 - 0.5, float(ans["climax_at"])))
        base_xy = _parse_focus_box(ans.get("focus_xy"), (0.50, 0.68))[:2]
        ax0, ay0, w0 = _parse_focus_box(ans.get("focus_box_start") or ans.get("focus_xy"), base_xy)
        ax1, ay1, w1 = _parse_focus_box(ans.get("focus_box_end") or ans.get("focus_box_start") or ans.get("focus_xy"), (ax0, ay0))
        rx, ry = _parse_focus_box(ans.get("radar_xy"), (ax0, ay0))[:2]
        ax, ay = round((ax0 + ax1) * 0.5, 3), round((ay0 + ay1) * 0.5, 3)
        z_fac = round(max(1.55, min(2.15, 0.90 / max(0.42, max(w0, w1) + 0.12))), 2)

        rep_s0 = float(ans.get("replay_start", tc - 1.25))
        rep_e = float(ans.get("replay_end", tc + 1.05))
        setup_s0 = max(pad0, min(tc - 1.4, float(ans.get("setup_start", max(pad0, tc - 6.5)))))
        after_e = max(min(pad1, tc + 1.2), min(pad1, float(ans.get("after_end", min(pad1, tc + 5.0)))))
        rb, rl1, rl2 = _pick_stvo_rule(f"{title} {ans.get('setup_say', '')} {ans.get('replay_say', '')}", lang=lang)
        copy = {
            "headline": _cut_words(str(ans.get("headline") or _clean_title(title)).upper(), 28),
            "setup_say": _short_words(str(ans.get("setup_say") or "").strip(), 17),
            "replay_say": _short_words(str(ans.get("replay_say") or "").strip(), 16),
            "after_say": _short_words(str(ans.get("after_say") or "").strip(), 16),
            "rule_badge": _cut_words(str(ans.get("rule_badge") or rb).strip(), 28),
            "rule_l1": _cut_words(str(ans.get("rule_l1") or rl1).strip(), 44),
            "rule_l2": _cut_words(str(ans.get("rule_l2") or rl2).strip(), 46),
        }
        if not (copy["setup_say"] and copy["replay_say"] and copy["after_say"]):
            return None
        return {
            "scene_idx": si, "scene": (pad0, pad1), "crop": crops[si],
            "t_climax": round(tc, 2), "replay_start": round(rep_s0, 2), "replay_end": round(rep_e, 2),
            "ax": ax, "ay": ay, "ax0": round(ax0, 3), "ay0": round(ay0, 3), "ax1": round(ax1, 3), "ay1": round(ay1, 3),
            "radar_xy": (round(rx, 3), round(ry, 3)),
            "setup_s0": round(setup_s0, 2), "after_e": round(after_e, 2),
            "zoom_factor": z_fac, "show_radar": True, "copy": copy, "planner": "gemini",
        }
    except Exception as e:
        print(f"[dashcam_forensic] Gemini vision fallback sang CV: {str(e)[:140]}", flush=True)
        return None


def analyze_source_case(src: str, title: str, transcript: str, case_num: int, tmp: Path, lang: str = "de") -> Dict[str, Any]:
    """Phân tích 1 nguồn: tách scene -> crop sạch + dò đỉnh vật lý CV trước -> nhờ Gemini Vision tinh chỉnh khung zoom & lời đọc (có chống ảo giác mốc giây)."""
    _, _, dur = probe_video(src)
    scenes = detect_scenes(src, tmp)
    crops = []
    cv_dets: List[Tuple[Tuple[float, float], Dict[str, Any]]] = []
    best_si, best_rank = 0, -1.0
    for si, (a, b) in enumerate(scenes):
        cdir = tmp / f"cr_{si}"
        cdir.mkdir(exist_ok=True)
        cr = detect_clean_crop(src, cdir, a, b)
        crops.append(cr)
        pad0, pad1 = min(a + 0.25, b - 0.5), max(a + 0.5, b - 0.25)
        mdir = tmp / f"sc_{si}"
        mdir.mkdir(exist_ok=True)
        det = detect_climax_detail(src, cr, mdir, pad0, pad1)
        cv_dets.append(((pad0, pad1), det))
        rank = min(max(0.5, pad1 - pad0), 16.0) * (0.7 + det["conf"])
        if rank > best_rank:
            best_rank, best_si = rank, si

    best_det = cv_dets[best_si][1]
    plan = _plan_case_with_gemini(
        src, scenes, crops, title, transcript, case_num, tmp,
        cv_hint=(best_si, best_det["t_climax"]), lang=lang,
    )
    if plan:
        si = plan["scene_idx"]
        pad_sc, det = cv_dets[si]
        plan["sub_cuts"] = det.get("sub_cuts") or []
        plan["path"] = src
        plan["dur"] = dur
        # Kiểm chứng mốc giây Gemini chọn bằng năng lượng vật lý CV trong ±1.0s: nếu Gemini bị voiceover dẫn lệch sang đoạn đường trống (<40% đỉnh), giữ lời đọc Gemini nhưng neo zoom vào đỉnh CV!
        t_scores = det.get("timeline_scores") or []
        near_energy = max((v for t, v in t_scores if abs(t - plan["t_climax"]) <= 1.0), default=1.0)
        if t_scores and near_energy < 0.40:
            print(
                f"[dashcam_forensic] Gemini tc={plan['t_climax']}s rơi vào vùng tĩnh (energy={near_energy:.2f}) -> neo zoom theo đỉnh CV {det['t_climax']}s",
                flush=True,
            )
            plan["t_climax"] = det["t_climax"]
            plan["replay_start"] = det["t_climax"] - 1.30
            plan["replay_end"] = det["t_climax"] + 1.00
            plan["ax"], plan["ay"] = det["ax"], det["ay"]
            plan["ax0"], plan["ay0"] = det["ax0"], det["ay0"]
            plan["ax1"], plan["ay1"] = det["ax1"], det["ay1"]
            plan["radar_xy"] = det["radar_xy"]
            plan["zoom_factor"] = det["zoom_factor"]
            plan["planner"] = "gemini+cv_anchor"
        z_fac = plan["zoom_factor"]
        plan["zbox"] = _zoom_box(plan["crop"], plan["ax"], plan["ay"], factor=z_fac)
        plan["zbox_start"] = _zoom_box(plan["crop"], plan["ax0"], plan["ay0"], factor=z_fac)
        plan["zbox_end"] = _zoom_box(plan["crop"], plan["ax1"], plan["ay1"], factor=z_fac)
        return plan

    (pad0, pad1), det = cv_dets[best_si]
    cr = crops[best_si]
    tc, z_fac = det["t_climax"], det["zoom_factor"]
    zbox = _zoom_box(cr, det["ax"], det["ay"], factor=z_fac)
    zbox_start = _zoom_box(cr, det["ax0"], det["ay0"], factor=z_fac)
    zbox_end = _zoom_box(cr, det["ax1"], det["ay1"], factor=z_fac)
    copy = build_case_copy(title, transcript, case_num, scene=(pad0, pad1), t_climax=tc, dur=dur, lang=lang)
    return {
        "path": src, "dur": dur, "scene_idx": best_si, "scene": (pad0, pad1), "crop": cr,
        "zbox": zbox, "zbox_start": zbox_start, "zbox_end": zbox_end,
        "t_climax": tc, "ax": det["ax"], "ay": det["ay"],
        "ax0": det["ax0"], "ay0": det["ay0"], "ax1": det["ax1"], "ay1": det["ay1"],
        "radar_xy": det["radar_xy"], "sub_cuts": det["sub_cuts"],
        "setup_s0": round(max(pad0, tc - 6.8), 2),
        "after_e": round(min(pad1, tc + 5.5), 2),
        "zoom_factor": z_fac, "show_radar": det["conf"] >= 0.40,
        "copy": copy, "planner": "cv",
    }


# ---------------------------------------------------------------------------
# 3. Edge TTS + Nhạc nền Forensic Dark Pulse + SFX (48kHz stereo numpy)
# ---------------------------------------------------------------------------

def _tts_all(items: List[Tuple[str, str]], voice: str, tmp: Path) -> Dict[str, Dict[str, Any]]:
    import edge_tts

    async def _run_async():
        res: Dict[str, Dict[str, Any]] = {}
        for key, text in items:
            mp3 = tmp / f"tts_{key}.mp3"
            wav = tmp / f"tts_{key}.wav"
            words: List[Dict[str, Any]] = []
            async def _fetch_one():
                words.clear()
                comm = edge_tts.Communicate(text, voice=voice, rate="+8%", pitch="-2Hz")
                with open(mp3, "wb") as f:
                    async for ch in comm.stream():
                        if ch["type"] == "audio":
                            f.write(ch["data"])
                        elif ch["type"] == "WordBoundary":
                            words.append({"t": ch["offset"] / 1e7, "d": ch["duration"] / 1e7, "w": ch["text"]})
            last_err: Optional[Exception] = None
            for _att in range(3):
                try:
                    await asyncio.wait_for(_fetch_one(), timeout=35)
                    last_err = None
                    break
                except Exception as exc:
                    last_err = exc
                    await asyncio.sleep(1.0)
            if last_err is not None:
                raise last_err
            _run([
                _bin("ffmpeg"), "-v", "error", "-y", "-i", str(mp3),
                "-af", "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB",
                "-ar", str(SR), "-ac", "2", str(wav),
            ], timeout=60)
            _, _, dur = probe_video(str(wav)) if False else (0, 0, float(
                _run([_bin("ffprobe"), "-v", "error", "-show_entries", "format=duration",
                      "-of", "csv=p=0", str(wav)], timeout=20).strip() or 0.0
            ))
            res[key] = {"wav": str(wav), "dur": dur, "words": words, "text": text}
        return res

    return asyncio.run(_run_async())


def _write_wav(path: Path, stereo: np.ndarray) -> None:
    pcm = (np.clip(stereo, -0.98, 0.98) * 32767.0).astype(np.int16)
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def _read_wav(path: Path) -> np.ndarray:
    with wave.open(str(path), "rb") as wf:
        raw = np.frombuffer(wf.readframes(wf.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0
        ch = wf.getnchannels()
        return np.column_stack([raw, raw]) if ch == 1 else raw.reshape(-1, ch)[:, :2]


def _sfx_riser(dur: float, seed: int) -> np.ndarray:
    n = max(1, int(dur * SR))
    t = np.linspace(0, dur, n, endpoint=False)
    rng = np.random.default_rng(seed)
    freq = 90.0 * (6.2 ** (t / max(dur, 0.1)))
    sig = np.sin(2 * np.pi * np.cumsum(freq) / SR) * (t / max(dur, 0.1)) ** 2.2 * 0.22
    sig += rng.standard_normal(n) * (t / max(dur, 0.1)) ** 3.0 * 0.14
    return np.column_stack([sig, sig])


def _sfx_impact(dur: float = 0.90, seed: int = 13) -> np.ndarray:
    n = max(1, int(dur * SR))
    t = np.linspace(0, dur, n, endpoint=False)
    rng = np.random.default_rng(seed)
    freq = 32.0 + 92.0 * np.exp(-t * 14.0)
    sub = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 4.2) * 0.82
    crack = rng.standard_normal(n) * np.exp(-t * 36.0) * 0.50
    sig = np.tanh((sub + crack) * 1.35) * 0.82
    return np.column_stack([sig, sig])


def _sfx_rewind(dur: float = 0.42) -> np.ndarray:
    n = max(1, int(dur * SR))
    t = np.linspace(0, dur, n, endpoint=False)
    freq = 420.0 + 920.0 * (t / max(dur, 0.1)) + 160.0 * np.sin(2 * np.pi * 24.0 * t)
    sig = np.sin(2 * np.pi * np.cumsum(freq) / SR) * (np.sin(np.pi * t / max(dur, 0.1)) ** 0.7) * 0.22
    return np.column_stack([sig, sig])


def _sfx_whoosh(dur: float = 0.34, seed: int = 29) -> np.ndarray:
    n = max(1, int(dur * SR))
    t = np.linspace(0, dur, n, endpoint=False)
    rng = np.random.default_rng(seed)
    k = np.hanning(19)
    k /= k.sum()
    sig = np.convolve(rng.standard_normal(n), k, mode="same") * (np.sin(np.pi * t / max(dur, 0.1)) ** 1.4) * 0.62
    return np.column_stack([sig * 0.95, sig * 1.05])


def _make_bed(total_dur: float, seed: int, hook_t0: float = -1.0, hook_t1: float = -1.0) -> np.ndarray:
    n = max(1, int(total_dur * SR))
    t = np.linspace(0, total_dur, n, endpoint=False)
    bpm = 110.0 + (seed % 9)
    step = 30.0 / bpm
    rng = np.random.default_rng(100 + seed)
    notes = [73.42, 73.42, 87.31, 65.41, 73.42, 73.42, 55.00, 65.41]
    out_l = np.zeros(n, dtype=np.float32)
    out_r = np.zeros(n, dtype=np.float32)

    for i in range(int(total_dur / step) + 1):
        st = i * step
        idx0 = int(st * SR)
        seg_n = min(int(step * SR), n - idx0)
        if seg_n <= 0:
            break
        lt = np.linspace(0, seg_n / SR, seg_n, endpoint=False)
        note = notes[(i // 4) % len(notes)]
        in_hook = hook_t0 <= st <= hook_t1
        accent = 1.0 if (i % 2 == 0) else 0.55
        if in_hook:
            note *= 1.25
        bass = (np.sin(2 * np.pi * note * lt) + 0.32 * np.sin(4 * np.pi * note * lt))
        bass *= np.exp(-lt * 7.8) * 0.13 * accent
        if i % 4 == 0:
            kf = 48.0 + 68.0 * np.exp(-lt * 22.0)
            bass += np.sin(2 * np.pi * np.cumsum(kf) / SR) * np.exp(-lt * 11.0) * (0.24 if in_hook else 0.20)
        if i % 2 == 1:
            hh = rng.standard_normal(seg_n) * np.exp(-lt * 55.0) * 0.032
            out_l[idx0:idx0 + seg_n] += hh * 0.85
            out_r[idx0:idx0 + seg_n] += hh * 1.15
        out_l[idx0:idx0 + seg_n] += bass
        out_r[idx0:idx0 + seg_n] += bass

    pad = (
        np.sin(2 * np.pi * 146.83 * t) * 0.028
        + np.sin(2 * np.pi * 220.00 * t) * 0.020
        + np.sin(2 * np.pi * 174.61 * t) * 0.015 * (0.5 + 0.5 * np.sin(2 * np.pi * 0.18 * t))
    )
    out_l += pad
    out_r += pad * 0.96
    fi, fo = min(int(0.4 * SR), n), min(int(0.8 * SR), n)
    out_l[:fi] *= np.linspace(0, 1, fi)
    out_r[:fi] *= np.linspace(0, 1, fi)
    out_l[-fo:] *= np.linspace(1, 0, fo)
    out_r[-fo:] *= np.linspace(1, 0, fo)
    return np.column_stack([out_l, out_r])


def _mix_in(buf: np.ndarray, clip: np.ndarray, t_sec: float, gain: float = 1.0) -> None:
    i0 = max(0, int(t_sec * SR))
    i1 = min(len(buf), i0 + len(clip))
    if i1 > i0:
        buf[i0:i1] += clip[:i1 - i0] * gain


# ---------------------------------------------------------------------------
# 4. Vẽ HUD Editorial Dark + Kinetic Captions RGBA (Pillow)
# ---------------------------------------------------------------------------

def _dark_canvas(cutouts: List[Tuple[int, int, int, int]]) -> Tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (W, H), (*BG, 226))
    dr = ImageDraw.Draw(img)
    for x1, y1, x2, y2 in cutouts:
        dr.rectangle([x1, y1, x2, y2], fill=(0, 0, 0, 0))
    return img, dr


def _pill(dr, x, y, text, fnt, bg, fg=WHITE, px=22, py=11, r=12, border=None):
    bb = dr.textbbox((0, 0), text, font=fnt)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    w, h = tw + px * 2, th + py * 2
    dr.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=bg, outline=border, width=2 if border else 0)
    dr.text((x + px - bb[0], y + py - bb[1]), text, font=fnt, fill=fg)
    return w, h


def _dot_pill(dr, x, y, dot_col, text, fnt, bg, fg=WHITE, px=20, py=11, r=12, border=None):
    bb = dr.textbbox((0, 0), text, font=fnt)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    dr_r, gap = 7, 14
    w, h = px * 2 + dr_r * 2 + gap + tw, py * 2 + th
    dr.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=bg, outline=border, width=2 if border else 0)
    cy, cx = y + h // 2, x + px + dr_r
    dr.ellipse([cx - dr_r, cy - dr_r, cx + dr_r, cy + dr_r], fill=dot_col)
    dr.text((cx + dr_r + gap - bb[0], y + py - bb[1]), text, font=fnt, fill=fg)
    return w, h


def _center_text(dr, cx, y, text, fnt, fill=WHITE):
    bb = dr.textbbox((0, 0), text, font=fnt)
    tw = bb[2] - bb[0]
    tx, ty = cx - tw // 2 - bb[0], y - bb[1]
    dr.text((tx + 3, ty + 4), text, font=fnt, fill=(0, 0, 0, 210))
    dr.text((tx, ty), text, font=fnt, fill=fill)
    return tw, bb[3] - bb[1]


def _fit_font(text: str, max_w: int, max_size: int, heavy: bool = True) -> ImageFont.FreeTypeFont:
    tmp = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    for sz in range(max_size, 24, -2):
        f = _font(heavy, sz)
        bb = tmp.textbbox((0, 0), text, font=f)
        if (bb[2] - bb[0]) <= max_w:
            return f
    return _font(heavy, 24)


def _rewind_badge(dr, cx, y):
    fnt = _font(True, 34)
    bb = dr.textbbox((0, 0), "REWIND", font=fnt)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    w, h = 56 + 42 + 16 + tw, th + 26
    x = cx - w // 2
    dr.rounded_rectangle([x, y, x + w, y + h], radius=14, fill=RED)
    cy, ix = y + h // 2, x + 28
    dr.polygon([(ix, cy), (ix + 18, cy - 12), (ix + 18, cy + 12)], fill=WHITE)
    dr.polygon([(ix + 20, cy), (ix + 38, cy - 12), (ix + 38, cy + 12)], fill=WHITE)
    dr.text((ix + 58 - bb[0], y + 13 - bb[1]), "REWIND", font=fnt, fill=WHITE)


CARD_BOX = (40, 585, 1000, 575)

_HUD_UI = {
    "de": {
        "cold_pill": "DASHCAM ANALYSE  •  DE",
        "cold_h1": "SCHAU GENAU HIN!",
        "cold_sub": "Was passiert in den nächsten 2 Sekunden?",
        "cold_frz1": "3 SEKUNDEN VORHER...",
        "cold_frz2": "WAS IST HIER PASSIERT?",
        "setup_pill": "FALL 0{n}  •  DASHCAM DE",
        "setup_sub0": "Achte auf die nächste Bewegung...",
        "setup_sub1": "ACHTUNG: Gefahrensituation entsteht!",
        "radar_tag": "ACHTUNG!",
        "setup_msg0": "Original-Situation im Straßenverkehr • Analyse läuft",
        "setup_msg1": "GENAU HINSCHAUEN: Gleich wird es richtig knapp!",
        "rep_pill": "FALL 0{n}  •  0.45x SLOW-MO",
        "rep_st_hi": "MOMENT!",
        "rep_st_lo": "ANALYSE",
        "rep_steps": {1: "AUSGANGSLAGE IM BLICK", 2: "ENTSCHEIDENDER FEHLER", 3: "KRITISCHER MOMENT!"},
        "rep_zoom": "ZOOM {z:.1f}x • NAHAUFNAHME",
        "rule_pill": "FALL 0{n}  •  STVO CHECK",
        "rule_h1": "WER HAT HIER SCHULD?",
        "rule_sub": "Regelcheck nach deutscher StVO",
        "tr_pill": "FALL 01 WAR ERST DER ANFANG",
        "tr_h1": "ABER WARTE AUF FALL 2!",
        "tr_sub": "NOCH KNAPPER  •  NOCH KRASSER",
        "tr_prev": "VORSCHAU: {hl}",
        "tr_frz1": "JETZT KOMMT FALL 2...",
        "tr_frz2": "WER MACHT DEN GRÖSSEREN FEHLER?",
        "out_pill": "DEIN URTEIL  •  STVO",
        "out_c1": "1  •  FALL 01",
        "out_c2": "2  •  FALL 02",
        "out_2h1": "WAS WAR GEFÄHRLICHER?",
        "out_2sub": "FALL 1   vs   FALL 2",
        "out_2cta": "SCHREIB  1  ODER  2",
        "out_1h1": "WER HAT HIER SCHULD?",
        "out_1sub": "DEINE MEINUNG ZÄHLT",
        "out_1cta": "WER IST SCHULD?",
        "out_bot": "IN DIE KOMMENTARE!",
        "tts_hook": "Drei Sekunden vorher. Schau genau hin, was gleich passiert.",
        "tts_trans": "Doch das war erst Fall eins. Warte ab, was jetzt in Fall zwei passiert. Noch knapper!",
        "tts_out2": "Fall eins oder Fall zwei. Was war gefährlicher? Schreib deine Nummer in die Kommentare.",
        "tts_out1": "Wer hat hier deiner Meinung nach Schuld? Schreib es in die Kommentare.",
    },
    "en": {
        "cold_pill": "DASHCAM ANALYSIS  •  UK",
        "cold_h1": "WATCH CLOSELY!",
        "cold_sub": "What happens in the next 2 seconds?",
        "cold_frz1": "3 SECONDS EARLIER...",
        "cold_frz2": "WHAT JUST HAPPENED HERE?",
        "setup_pill": "CASE 0{n}  •  DASHCAM UK",
        "setup_sub0": "Watch the next move closely...",
        "setup_sub1": "WARNING: Danger unfolding ahead!",
        "radar_tag": "WARNING!",
        "setup_msg0": "Real road footage • Forensic breakdown",
        "setup_msg1": "LOOK CLOSELY: It gets razor close next!",
        "rep_pill": "CASE 0{n}  •  0.45x SLOW-MO",
        "rep_st_hi": "IMPACT!",
        "rep_st_lo": "ANALYSIS",
        "rep_steps": {1: "INITIAL POSITION IN VIEW", 2: "CRITICAL MISTAKE MADE", 3: "CLOSEST DANGER MOMENT!"},
        "rep_zoom": "ZOOM {z:.1f}x • CLOSE-UP",
        "rule_pill": "CASE 0{n}  •  HIGHWAY CODE",
        "rule_h1": "WHO IS AT FAULT HERE?",
        "rule_sub": "UK Highway Code rule check",
        "tr_pill": "CASE 01 WAS JUST THE START",
        "tr_h1": "WAIT FOR CASE 2 NEXT!",
        "tr_sub": "EVEN CLOSER  •  EVEN WILDER",
        "tr_prev": "PREVIEW: {hl}",
        "tr_frz1": "UP NEXT: CASE 2...",
        "tr_frz2": "WHO MAKES THE WORSE MISTAKE?",
        "out_pill": "YOUR VERDICT  •  UK",
        "out_c1": "1  •  CASE 01",
        "out_c2": "2  •  CASE 02",
        "out_2h1": "WHICH WAS MORE DANGEROUS?",
        "out_2sub": "CASE 1   vs   CASE 2",
        "out_2cta": "COMMENT  1  OR  2",
        "out_1h1": "WHO IS AT FAULT HERE?",
        "out_1sub": "YOUR VERDICT COUNTS",
        "out_1cta": "WHO IS AT FAULT?",
        "out_bot": "DROP IT IN THE COMMENTS!",
        "tts_hook": "Three seconds earlier. Watch closely what is about to happen.",
        "tts_trans": "That was only case one. Wait until you see case two next. Even closer!",
        "tts_out2": "Case one or case two. Which one was more dangerous? Drop your number in the comments.",
        "tts_out1": "Who do you think is at fault here? Drop your verdict in the comments.",
    },
}


def _ov_cold_open(path: Path, is_freeze: bool, headline: str, lang: str = "de"):
    ui = _HUD_UI.get(lang, _HUD_UI["de"])
    hl = _cut_words(headline, 28)
    img, dr = _dark_canvas([(40, 490, 1040, 1270)])
    _dot_pill(dr, 54, 195, AMBER, ui["cold_pill"], _font(False, 28), (18, 24, 36, 245), AMBER, border=(245, 184, 46, 175))
    dr.rounded_rectangle([38, 488, 1042, 1272], radius=20, outline=RED if is_freeze else (80, 96, 125, 220), width=4 if is_freeze else 3)
    if not is_freeze:
        _center_text(dr, W // 2, 305, ui["cold_h1"], _font(True, 56), WHITE)
        _center_text(dr, W // 2, 382, ui["cold_sub"], _font(False, 32), MUTED)
        dr.rounded_rectangle([54, 1320, W - 54, 1430], radius=18, fill=(24, 14, 18, 240), outline=(255, 59, 48, 200), width=2)
        _center_text(dr, W // 2, 1354, hl, _fit_font(hl, 920, 38), RED)
    else:
        dr.rectangle([40, 700, 1040, 1110], fill=(8, 11, 18, 195))
        dr.line([(90, 700), (W - 90, 700)], fill=RED, width=4)
        dr.line([(90, 1110), (W - 90, 1110)], fill=RED, width=4)
        _center_text(dr, W // 2, 760, ui["cold_frz1"], _font(True, 62), WHITE)
        _center_text(dr, W // 2, 875, ui["cold_frz2"], _font(False, 42), AMBER)
        _rewind_badge(dr, W // 2, 975)
    img.save(path)


def _ov_setup(
    path: Path, case_num: int, headline: str,
    crop: Tuple[int, int, int, int], ax: float, ay: float, show_radar: bool,
    lang: str = "de",
):
    ui = _HUD_UI.get(lang, _HUD_UI["de"])
    bx, by, bw, bh = CARD_BOX
    hl = _cut_words(headline, 28)
    img, dr = _dark_canvas([(bx, by, bx + bw, by + bh)])
    _pill(dr, 54, 195, ui["setup_pill"].format(n=case_num), _font(False, 28), (18, 24, 36, 245), WHITE, border=(80, 96, 125, 200))
    _dot_pill(dr, W - 215, 195, WHITE, "LIVE", _font(True, 28), (225, 45, 40, 240), WHITE)
    _center_text(dr, W // 2, 315, hl, _fit_font(hl, 960, 48), WHITE)
    _center_text(dr, W // 2, 395, ui["setup_sub1"] if show_radar else ui["setup_sub0"], _font(False, 32), AMBER if show_radar else BLUE)
    dr.rounded_rectangle([bx - 2, by - 2, bx + bw + 2, by + bh + 2], radius=22, outline=RED if show_radar else (76, 92, 120, 220), width=3)
    if show_radar:
        cx, cy = _map_crop_point(crop, CARD_BOX, ax, ay)
        cx, cy = max(bx + 76, min(bx + bw - 76, cx)), max(by + 84, min(by + bh - 68, cy))
        dr.ellipse([cx - 66, cy - 66, cx + 66, cy + 66], outline=RED, width=5)
        dr.ellipse([cx - 90, cy - 90, cx + 90, cy + 90], outline=(255, 59, 48, 130), width=2)
        tag_x = 65 if cx > 480 else 690
        dr.line([(cx, cy - 66), (tag_x + 140, by + 76), (tag_x + 140, by + 54)], fill=RED, width=4)
        _pill(dr, tag_x, by + 18, ui["radar_tag"], _font(True, 28), (255, 59, 48, 245), WHITE)
    dr.rounded_rectangle([54, 1220, W - 54, 1340], radius=18, fill=CARD_BG, outline=(245, 184, 46, 170) if show_radar else BORDER, width=2)
    msg = ui["setup_msg1"] if show_radar else ui["setup_msg0"]
    _center_text(dr, W // 2, 1263, msg, _font(False, 30), AMBER if show_radar else MUTED)
    img.save(path)


def _ov_dual_replay(
    path: Path, case_num: int, step: int,
    wide_crop: Tuple[int, int, int, int], zoom_crop: Tuple[int, int, int, int], zoom_factor: float = 2.1,
    lang: str = "de",
):
    ui = _HUD_UI.get(lang, _HUD_UI["de"])
    wide_box = (40, 310, 1000, 430)
    img, dr = _dark_canvas([(40, 310, 1040, 740), (40, 845, 1040, 1445)])
    _dot_pill(dr, 54, 188, AMBER, ui["rep_pill"].format(n=case_num), _font(False, 28), (18, 24, 36, 245), AMBER, border=(245, 184, 46, 175))
    status_txt, status_col = (ui["rep_st_hi"], RED) if step >= 3 else (ui["rep_st_lo"], BLUE)
    _dot_pill(dr, W - 265, 188, WHITE, status_txt, _font(True, 28), status_col, WHITE)

    dr.rounded_rectangle([38, 308, 1042, 742], radius=18, outline=(75, 90, 118, 220), width=3)
    _pill(dr, 58, 326, "WIDE CAM", _font(False, 24), (10, 14, 22, 225), MUTED, px=14, py=6, r=8)
    # Vẽ khung ngắm trùng khớp 1:1 lên WIDE CAM để thấy rõ vùng đang phóng ở khung ZOOM bên dưới
    rx1, ry1, rx2, ry2 = _map_crop_rect(wide_crop, zoom_crop, wide_box)
    vf_col = RED if step >= 3 else AMBER
    dr.rectangle([rx1, ry1, rx2, ry2], outline=(*vf_col[:3], 150), width=2)
    blen = max(16, min(32, (rx2 - rx1) // 5))
    for cx0, cy0, sx, sy in [(rx1, ry1, 1, 1), (rx2, ry1, -1, 1), (rx1, ry2, 1, -1), (rx2, ry2, -1, -1)]:
        dr.line([(cx0, cy0), (cx0 + sx * blen, cy0)], fill=vf_col, width=5)
        dr.line([(cx0, cy0), (cx0, cy0 + sy * blen)], fill=vf_col, width=5)

    dr.rounded_rectangle([40, 760, 1040, 826], radius=14, fill=(16, 20, 30, 248), outline=(255, 59, 48, 210) if step >= 3 else BORDER, width=2)
    step_cols = {1: ("01 / 03", BLUE), 2: ("02 / 03", AMBER), 3: ("03 / 03", RED)}
    badge, col = step_cols[step]
    desc = ui["rep_steps"][step]
    _pill(dr, 54, 770, badge, _font(True, 26), col, WHITE, px=16, py=7, r=8)
    dr.text((225, 776), desc, font=_font(True, 30), fill=WHITE)

    dr.rounded_rectangle([38, 843, 1042, 1447], radius=18, outline=RED if step >= 3 else AMBER, width=4)
    _pill(dr, 58, 864, ui["rep_zoom"].format(z=zoom_factor), _font(False, 24), (10, 14, 22, 225), RED if step >= 3 else AMBER, px=14, py=6, r=8)
    if step == 3:
        cx, cy = 540, 1145
        for dx, dy in [(-1, -1), (1, -1), (-1, 1), (1, 1)]:
            dr.line([(cx + dx * 115, cy + dy * 88), (cx + dx * 68, cy + dy * 88)], fill=RED, width=5)
            dr.line([(cx + dx * 115, cy + dy * 88), (cx + dx * 115, cy + dy * 46)], fill=RED, width=5)
    img.save(path)


def _ov_rule_card(path: Path, case_num: int, rule_badge: str, l1: str, l2: str, lang: str = "de"):
    ui = _HUD_UI.get(lang, _HUD_UI["de"])
    bx, by, bw, bh = CARD_BOX
    img, dr = _dark_canvas([(bx, by, bx + bw, by + bh)])
    _dot_pill(dr, 54, 195, BLUE, ui["rule_pill"].format(n=case_num), _font(False, 28), (18, 28, 46, 245), BLUE, border=(72, 168, 255, 200))
    _center_text(dr, W // 2, 315, ui["rule_h1"], _font(True, 54), WHITE)
    _center_text(dr, W // 2, 395, ui["rule_sub"], _font(False, 32), BLUE)
    dr.rounded_rectangle([bx - 2, by - 2, bx + bw + 2, by + bh + 2], radius=22, outline=(72, 168, 255, 225), width=3)

    dr.rounded_rectangle([54, 1210, W - 54, 1405], radius=18, fill=(20, 16, 22, 245), outline=(255, 59, 48, 210), width=2)
    _pill(dr, 80, 1228, rule_badge, _font(True, 28), RED, WHITE, px=18, py=8, r=10)
    dr.text((80, 1295), _cut_words(l1, 46), font=_font(False, 31), fill=WHITE)
    dr.text((80, 1344), _cut_words(l2, 48), font=_font(False, 27), fill=AMBER)
    img.save(path)


def _ov_transition_hook(path: Path, is_freeze: bool, next_headline: str, lang: str = "de"):
    """Hook chuyển tiếp giữa Video 1 và Video 2 (giữ người xem vượt mốc 60s BKT!)."""
    ui = _HUD_UI.get(lang, _HUD_UI["de"])
    hl = _cut_words(next_headline, 24)
    img, dr = _dark_canvas([(40, 490, 1040, 1270)])
    _dot_pill(dr, 54, 195, RED, ui["tr_pill"], _font(True, 28), (36, 16, 20, 245), RED, border=(255, 59, 48, 200))
    dr.rounded_rectangle([38, 488, 1042, 1272], radius=20, outline=AMBER if not is_freeze else RED, width=4)
    if not is_freeze:
        _center_text(dr, W // 2, 300, ui["tr_h1"], _font(True, 56), AMBER)
        _center_text(dr, W // 2, 378, ui["tr_sub"], _font(True, 34), WHITE)
        dr.rounded_rectangle([54, 1320, W - 54, 1430], radius=18, fill=(22, 20, 12, 240), outline=(245, 184, 46, 210), width=2)
        prev_txt = ui["tr_prev"].format(hl=hl)
        _center_text(dr, W // 2, 1354, prev_txt, _fit_font(prev_txt, 920, 36), AMBER)
    else:
        dr.rectangle([40, 700, 1040, 1110], fill=(8, 11, 18, 200))
        dr.line([(90, 700), (W - 90, 700)], fill=AMBER, width=4)
        dr.line([(90, 1110), (W - 90, 1110)], fill=AMBER, width=4)
        _center_text(dr, W // 2, 760, ui["tr_frz1"], _font(True, 60), WHITE)
        _center_text(dr, W // 2, 875, ui["tr_frz2"], _fit_font(ui["tr_frz2"], 920, 38), AMBER)
        _rewind_badge(dr, W // 2, 975)
    img.save(path)


def _make_outro_card(
    path: Path, f1_jpg: Path, c1: Tuple[int, int, int, int],
    f2_jpg: Optional[Path], c2: Optional[Tuple[int, int, int, int]],
    lang: str = "de",
):
    ui = _HUD_UI.get(lang, _HUD_UI["de"])
    img = Image.new("RGBA", (W, H), (*BG, 255))
    dr = ImageDraw.Draw(img)
    _pill(dr, W // 2 - 175, 210, ui["out_pill"], _font(False, 28), (22, 28, 40, 245), AMBER, border=(245, 184, 46, 170))

    if f2_jpg and c2:
        im1 = ImageOps.fit(Image.open(f1_jpg).crop((c1[0], c1[1], c1[0] + c1[2], c1[1] + c1[3])), (480, 560), method=Image.Resampling.LANCZOS)
        im2 = ImageOps.fit(Image.open(f2_jpg).crop((c2[0], c2[1], c2[0] + c2[2], c2[1] + c2[3])), (480, 560), method=Image.Resampling.LANCZOS)
        img.paste(im1, (48, 490))
        img.paste(im2, (552, 490))
        dr.rounded_rectangle([46, 488, 530, 1052], radius=18, outline=RED, width=4)
        dr.rounded_rectangle([550, 488, 1034, 1052], radius=18, outline=AMBER, width=4)
        dr.rectangle([48, 955, 528, 1050], fill=(10, 13, 19, 225))
        dr.rectangle([552, 955, 1032, 1050], fill=(10, 13, 19, 225))
        _center_text(dr, 288, 982, ui["out_c1"], _font(True, 36), RED)
        _center_text(dr, 792, 982, ui["out_c2"], _font(True, 36), AMBER)
        _center_text(dr, W // 2, 305, ui["out_2h1"], _fit_font(ui["out_2h1"], 980, 54), WHITE)
        _center_text(dr, W // 2, 385, ui["out_2sub"], _font(True, 42), MUTED)
        cta_top = ui["out_2cta"]
    else:
        im1 = ImageOps.fit(Image.open(f1_jpg).crop((c1[0], c1[1], c1[0] + c1[2], c1[1] + c1[3])), (960, 540), method=Image.Resampling.LANCZOS)
        img.paste(im1, (60, 490))
        dr.rounded_rectangle([58, 488, 1022, 1032], radius=18, outline=RED, width=4)
        _center_text(dr, W // 2, 305, ui["out_1h1"], _font(True, 54), WHITE)
        _center_text(dr, W // 2, 385, ui["out_1sub"], _font(True, 40), MUTED)
        cta_top = ui["out_1cta"]

    dr.rounded_rectangle([64, 1125, W - 64, 1320], radius=22, fill=(18, 24, 38, 248), outline=(245, 184, 46, 200), width=3)
    _center_text(dr, W // 2, 1162, cta_top, _font(True, 54), AMBER)
    _center_text(dr, W // 2, 1242, ui["out_bot"], _fit_font(ui["out_bot"], 920, 44), WHITE)
    img.convert("RGB").save(path, quality=94)


def _render_caption_track(voice_placements, total_dur: float, tmp: Path) -> Path:
    cap_dir = tmp / "caps"
    cap_dir.mkdir(exist_ok=True)
    fnt = _font(True, 42)
    items: List[Tuple[float, float, Path]] = []

    for offset, info in voice_placements:
        words = list(info.get("words") or [])
        if not words and info.get("text"):
            toks = info["text"].split()
            wts = [max(2, len(t.strip(".,!?:;"))) + (3.5 if t.endswith((".", "!", "?")) else (1.5 if t.endswith((",", ":")) else 0.0)) for t in toks]
            tot_w = sum(wts) or 1.0
            cur_t, usable = 0.0, max(0.3, float(info["dur"]) - 0.10)
            for tok, wt in zip(toks, wts):
                dt = usable * (wt / tot_w)
                words.append({"t": cur_t, "d": dt, "w": tok})
                cur_t += dt
        i = 0
        while i < len(words):
            chunk = words[i:i + 4]
            for k, wobj in enumerate(chunk):
                if wobj["w"].endswith((".", "!", "?", ":")):
                    chunk = chunk[:k + 1]
                    break
            t0 = max(0.0, offset + chunk[0]["t"])
            t1 = min(total_dur, offset + chunk[-1]["t"] + max(chunk[-1]["d"], 0.25))
            if t1 <= t0:
                i += len(chunk)
                continue
            probe_dr = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
            while len(chunk) > 1:
                bb = probe_dr.textbbox((0, 0), " ".join(w["w"].upper() for w in chunk), font=fnt)
                if (bb[2] - bb[0]) <= 900:
                    break
                chunk = chunk[:-1]
                t1 = min(total_dur, offset + chunk[-1]["t"] + max(chunk[-1]["d"], 0.25))

            png_p = cap_dir / f"c_{len(items):03d}.png"
            strip = Image.new("RGBA", (W, 110), (0, 0, 0, 0))
            dr = ImageDraw.Draw(strip)
            tokens = [w["w"].upper() for w in chunk]
            sp_w = dr.textbbox((0, 0), " ", font=fnt)[2]
            ws = [dr.textbbox((0, 0), tk, font=fnt)[2] - dr.textbbox((0, 0), tk, font=fnt)[0] for tk in tokens]
            tw = sum(ws) + sp_w * max(0, len(tokens) - 1)
            ref_bb = dr.textbbox((0, 0), "ÄG", font=fnt)
            th = ref_bb[3] - ref_bb[1]
            px, py = 26, 15
            bx0, by0 = (W - tw) // 2 - px, (110 - th) // 2 - py
            dr.rounded_rectangle([bx0, by0, bx0 + tw + px * 2, by0 + th + py * 2],
                                 radius=16, fill=(8, 11, 18, 215), outline=(72, 86, 112, 160), width=2)
            cur_x, ty = (W - tw) // 2, (110 - th) // 2 - ref_bb[1]
            for tk, wpx in zip(tokens, ws):
                col = AMBER if tk.strip(".,!?:;").lower() in HOT_WORDS else WHITE
                dr.text((cur_x + 2, ty + 3), tk, font=fnt, fill=(0, 0, 0, 210))
                dr.text((cur_x, ty), tk, font=fnt, fill=col)
                cur_x += wpx + sp_w
            strip.save(png_p)
            items.append((t0, t1, png_p))
            i += len(chunk)

    for j in range(len(items) - 1):
        if items[j][1] > items[j + 1][0]:
            items[j] = (items[j][0], max(items[j][0] + 0.05, items[j + 1][0] - 0.02), items[j][2])

    blank = cap_dir / "blank.png"
    Image.new("RGBA", (W, 110), (0, 0, 0, 0)).save(blank)
    lines, cur = [], 0.0
    for t0, t1, p in items:
        if t0 > cur + 0.01:
            lines.append(f"file '{str(blank).replace(chr(92), '/')}'\nduration {t0 - cur:.4f}\n")
        lines.append(f"file '{str(p).replace(chr(92), '/')}'\nduration {max(0.04, t1 - t0):.4f}\n")
        cur = t1
    if total_dur > cur + 0.01:
        lines.append(f"file '{str(blank).replace(chr(92), '/')}'\nduration {total_dur - cur:.4f}\n")
    lines.append(f"file '{str(blank).replace(chr(92), '/')}'\n")
    lst = cap_dir / "caps.txt"
    lst.write_text("".join(lines), encoding="utf-8")
    out_mov = tmp / "captions_rgba.mov"
    _run([_bin("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
          "-r", str(FPS), "-c:v", "png", "-pix_fmt", "rgba", str(out_mov)], timeout=180)
    return out_mov


# ---------------------------------------------------------------------------
# 5. Dựng từng segment FFmpeg (có smooth zoom-pan nhẹ + color grade chống trùng)
# ---------------------------------------------------------------------------

def _seg_card(
    src: str, out: Path, ss: float, t_src: float, crop: Tuple[int, int, int, int],
    ov_png: Path, dur_target: float,
    box: Tuple[int, int, int, int] = (40, 560, 1000, 680),
    pan_zoom: bool = False,
    grade: str = "eq=contrast=1.10:brightness=0.01:saturation=1.12,colorbalance=rs=-0.04:bs=0.05",
):
    bx, by, bw, bh = box
    cx, cy, cw, ch = crop
    t_src = max(0.35, t_src)
    speed = max(0.15, min(2.2, t_src / max(0.35, dur_target)))
    bg = (
        f"[0:v]trim=start={ss:.3f}:duration={t_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{speed:.4f},"
        f"crop={cw}:{ch}:{cx}:{cy},scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        f"gblur=sigma=10,scale={W}:{H}:flags=bilinear,eq=brightness=-0.22:saturation=0.55[bg]"
    )
    if pan_zoom:
        # Phóng lớn nhẹ 1.0 -> 1.12x theo thời gian để phá tĩnh khung hình (chống Deep Vision AI)
        fg = (
            f"[0:v]trim=start={ss:.3f}:duration={t_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{speed:.4f},"
            f"crop={cw}:{ch}:{cx}:{cy},scale={int(bw*1.16)}:{int(bh*1.16)}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={bw}:{bh}:'(iw-ow)/2+sin(t*0.6)*18':'(ih-oh)/2',unsharp=5:5:0.7:3:3:0.0,{grade}[fg]"
        )
    else:
        fg = (
            f"[0:v]trim=start={ss:.3f}:duration={t_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{speed:.4f},"
            f"crop={cw}:{ch}:{cx}:{cy},scale={bw}:{bh}:force_original_aspect_ratio=increase:flags=lanczos,"
            f"crop={bw}:{bh},unsharp=5:5:0.75:3:3:0.0,{grade}[fg]"
        )
    fc = (
        f"{bg};{fg};[bg][fg]overlay={bx}:{by}:shortest=1[v1];"
        f"[v1][1:v]overlay=0:0:shortest=1,fps={FPS},trim=duration={dur_target:.3f},setpts=PTS-STARTPTS[vout]"
    )
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
        "-i", src, "-loop", "1", "-i", str(ov_png),
        "-filter_complex", fc, "-map", "[vout]", "-an", *_venc(), "-r", str(FPS), str(out),
    ])


def _seg_freeze(
    src: str, out: Path, t_frame: float, crop: Tuple[int, int, int, int],
    ov_png: Path, dur_target: float,
    box: Tuple[int, int, int, int] = (40, 560, 1000, 680),
    bw_fx: bool = False, shake: bool = False,
):
    bx, by, bw, bh = box
    cx, cy, cw, ch = crop
    fr = out.with_suffix(".jpg")
    _run([_bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{t_frame:.3f}", "-i", src, "-frames:v", "1", "-q:v", "2", str(fr)], timeout=30)
    bg = (
        f"[0:v]crop={cw}:{ch}:{cx}:{cy},scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        f"gblur=sigma=10,scale={W}:{H}:flags=bilinear,eq=brightness=-0.25:saturation=0.45[bg]"
    )
    fx = "hue=s=0,eq=contrast=1.28:brightness=-0.05" if bw_fx else "eq=contrast=1.10:saturation=1.08"
    flash = ",fade=t=in:st=0:d=0.10:color=white" if shake else ""
    fg = (
        f"[0:v]crop={cw}:{ch}:{cx}:{cy},scale={bw}:{bh}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={bw}:{bh},unsharp=5:5:0.8:3:3:0.0,{fx}{flash}[fg]"
    )
    ox = f"{bx}+if(lt(t,0.18),sin(t*140)*10,0)" if shake else str(bx)
    oy = f"{by}+if(lt(t,0.18),cos(t*120)*8,0)" if shake else str(by)
    fc = f"{bg};{fg};[bg][fg]overlay='{ox}':'{oy}'[v1];[v1][1:v]overlay=0:0,fps={FPS},trim=duration={dur_target:.3f},setpts=PTS-STARTPTS[vout]"
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
        "-loop", "1", "-i", str(fr), "-loop", "1", "-i", str(ov_png),
        "-filter_complex", fc, "-map", "[vout]", "-an", *_venc(), "-r", str(FPS), str(out),
    ])
    return fr


def _seg_rewind(src: str, out: Path, t_from: float, t_to: float, crop: Tuple[int, int, int, int], dur_target: float = 0.42):
    cx, cy, cw, ch = crop
    span = max(0.8, min(7.0, t_to - t_from))
    speed = span / dur_target
    fc = (
        f"[0:v]trim=start={max(0.0, t_to - span):.3f}:duration={span:.3f},setpts=PTS-STARTPTS,"
        f"crop={cw}:{ch}:{cx}:{cy},scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
        f"reverse,setpts=PTS/{speed:.3f},eq=contrast=1.18:saturation=0.35:brightness=-0.12,"
        f"fps={FPS},trim=duration={dur_target:.3f},setpts=PTS-STARTPTS[vout]"
    )
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
        "-i", src, "-filter_complex", fc, "-map", "[vout]", "-an", *_venc(), "-r", str(FPS), str(out),
    ])


def _seg_dual_replay(
    src: str, out: Path, ss: float, t_src: float,
    wide_crop: Tuple[int, int, int, int], zoom_start: Tuple[int, int, int, int],
    dur_target: float, ov_paths: List[Path],
    zoom_end: Optional[Tuple[int, int, int, int]] = None,
):
    wcx, wcy, wcw, wch = wide_crop
    zx0, zy0, zcw, zch = zoom_start
    zx1, zy1 = (zoom_end[0], zoom_end[1]) if zoom_end else (zx0, zy0)
    speed = max(0.15, t_src / max(1.0, dur_target))
    t1, t2 = dur_target * 0.34, dur_target * 0.66
    bg = (
        f"[0:v]trim=start={ss:.3f}:duration={t_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{speed:.4f},"
        f"crop={wcw}:{wch}:{wcx}:{wcy},scale=270:480:force_original_aspect_ratio=increase,crop=270:480,"
        f"gblur=sigma=10,scale={W}:{H}:flags=bilinear,eq=brightness=-0.28:saturation=0.45[bg]"
    )
    wide = (
        f"[0:v]trim=start={ss:.3f}:duration={t_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{speed:.4f},"
        f"crop={wcw}:{wch}:{wcx}:{wcy},scale=1000:430:force_original_aspect_ratio=increase:flags=lanczos,crop=1000:430,"
        f"unsharp=5:5:0.7:3:3:0.0,eq=contrast=1.10:saturation=1.10,colorbalance=rs=-0.03:bs=0.04[wide]"
    )
    # Pan mượt khung zoom theo chuyển động xe từ (zx0,zy0) -> (zx1,zy1) để không bao giờ zoom trượt sang cây trống
    if abs(zx1 - zx0) >= 6 or abs(zy1 - zy0) >= 6:
        crop_z = f"crop={zcw}:{zch}:'{zx0}+({zx1 - zx0})*min(1,t/{dur_target:.3f})':'{zy0}+({zy1 - zy0})*min(1,t/{dur_target:.3f})'"
    else:
        crop_z = f"crop={zcw}:{zch}:{zx0}:{zy0}"
    zoom = (
        f"[0:v]trim=start={ss:.3f}:duration={t_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{speed:.4f},"
        f"{crop_z},scale=1000:600:force_original_aspect_ratio=increase:flags=lanczos,crop=1000:600,"
        f"unsharp=5:5:0.95:3:3:0.0,eq=contrast=1.14:brightness=0.02:saturation=1.14[zoom]"
    )
    fc = (
        f"{bg};{wide};{zoom};"
        f"[bg][wide]overlay=40:310:shortest=1[v1];"
        f"[v1][zoom]overlay=40:845:shortest=1[v2];"
        f"[v2][1:v]overlay=0:0:enable='lt(t,{t1:.3f})'[v3];"
        f"[v3][2:v]overlay=0:0:enable='between(t,{t1:.3f},{t2:.3f})'[v4];"
        f"[v4][3:v]overlay=0:0:enable='gte(t,{t2:.3f})',"
        f"fps={FPS},trim=duration={dur_target:.3f},setpts=PTS-STARTPTS[vout]"
    )
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
        "-i", src, "-loop", "1", "-i", str(ov_paths[0]), "-loop", "1", "-i", str(ov_paths[1]), "-loop", "1", "-i", str(ov_paths[2]),
        "-filter_complex", fc, "-map", "[vout]", "-an", *_venc(), "-r", str(FPS), str(out),
    ])


def _seg_outro(card_jpg: Path, out: Path, dur_target: float):
    frames = max(30, int(dur_target * FPS))
    fc = (
        f"[0:v]zoompan=z='1+0.04*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
        f"fade=t=in:st=0:d=0.25[vout]"
    )
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
        "-i", str(card_jpg), "-filter_complex", fc, "-map", "[vout]", "-an", *_venc(), "-r", str(FPS), str(out),
    ])


# ---------------------------------------------------------------------------
# 6. Public Entry: dựng 1 video hoặc nối 2 video có Hook chuyển tiếp
# ---------------------------------------------------------------------------

def make_forensic(
    sources: List[Dict[str, Any]],
    out: str,
    country: str = "DE",
    channel_id: int = 0,
    min_total: float = 0.0,
    seed: int = 1,
) -> Dict[str, Any]:
    """Dựng video Forensic Breakdown từ 1–2 nguồn [{'path', 'title', 'transcript'}].

    Khi len(sources) >= 2 (dùng khi video 1 chưa đủ 60s cho kênh BKT): tự động chèn
    Hook chuyển tiếp (teaser zoom cao trào video 2 + freeze chuyển hồi + rewind) và Outro so sánh 1 vs 2.
    """
    from bkt_web import transform_script

    valid_sources = [s for s in (sources or []) if s.get("path") and Path(str(s["path"])).is_file()][:2]
    if not valid_sources:
        raise ValueError("Thiếu file video nguồn hợp lệ cho dashcam_forensic")
    if min_total >= 61:
        min_total = max(float(min_total), 62.0)

    lang = _lang_of(country or "DE")
    ui = _HUD_UI[lang]
    voice = transform_script.voice_for(country or "DE", channel_id or 0)
    two_clips = len(valid_sources) >= 2

    with tempfile.TemporaryDirectory(prefix="forensic_") as td:
        tmp = Path(td)
        # 1) Phân tích từng nguồn (tách scene -> crop sạch từng scene -> ưu tiên Gemini Vision, dự phòng CV bám mặt đường)
        analyzed = []
        for idx, s in enumerate(valid_sources, 1):
            p = str(s["path"])
            sub_tmp = tmp / f"an_{idx}"
            sub_tmp.mkdir(exist_ok=True)
            an = analyze_source_case(p, str(s.get("title") or ""), str(s.get("transcript") or ""), idx, sub_tmp, lang=lang)
            analyzed.append(an)
            print(
                f"[dashcam_forensic] Fall/Case {idx} ({lang}/{an['planner']}): scene={an['scene']} tc={an['t_climax']}s "
                f"xy=({an['ax']},{an['ay']}) crop={an['crop']} zbox={an['zbox']} hl={an['copy']['headline']!r}",
                flush=True,
            )

        # 2) Chuẩn bị toàn bộ lời đọc TTS
        c1 = analyzed[0]["copy"]
        voice_items: List[Tuple[str, str]] = [
            ("c1_hook",   ui["tts_hook"]),
            ("c1_setup",  c1["setup_say"]),
            ("c1_replay", c1["replay_say"]),
            ("c1_after",  c1["after_say"]),
        ]
        if two_clips:
            c2 = analyzed[1]["copy"]
            voice_items += [
                ("trans_hook", ui["tts_trans"]),
                ("c2_setup",   c2["setup_say"]),
                ("c2_replay",  c2["replay_say"]),
                ("c2_after",   c2["after_say"]),
                ("outro",      ui["tts_out2"]),
            ]
        else:
            voice_items.append(("outro", ui["tts_out1"]))

        tts = _tts_all(voice_items, voice, tmp)

        # 3) Lập thời lượng cho từng hồi + tự mở rộng nhẹ nếu cần vượt min_total (BKT >= 62s)
        def _case_timings(an, pfx: str, is_first: bool) -> Dict[str, float]:
            setup_d = max(6.2, tts[f"{pfx}_setup"]["dur"] + 0.45)
            replay_d = max(5.8, tts[f"{pfx}_replay"]["dur"] + 0.45)
            after_d = max(5.2, tts[f"{pfx}_after"]["dur"] + 0.45)
            t = {
                "setup_a": round(setup_d * 0.55, 2),
                "setup_b": round(setup_d * 0.45, 2),
                "replay": round(replay_d, 2),
                "after": round(after_d, 2),
            }
            if is_first:
                t["hook_act"] = 1.95
                t["hook_frz"] = round(max(1.45, tts["c1_hook"]["dur"] - 1.95 + 0.40), 2)
                t["rewind"] = 0.42
            else:
                t["trans_act"] = 1.85
                t["trans_frz"] = round(max(2.15, tts["trans_hook"]["dur"] - 1.85 + 0.45), 2)
                t["rewind"] = 0.40
            return t

        tm1 = _case_timings(analyzed[0], "c1", is_first=True)
        tm2 = _case_timings(analyzed[1], "c2", is_first=False) if two_clips else None
        outro_d = round(max(4.8, tts["outro"]["dur"] + 0.50), 2)

        est_total = sum(tm1.values()) + (sum(tm2.values()) if tm2 else 0.0) + outro_d
        if min_total > 0 and est_total < min_total + 2.0:
            deficit = (min_total + 2.5) - est_total
            # Phân bổ nhẹ thời lượng thiếu vào các đoạn chính & outro (giữ tốc độ tự nhiên)
            slots = [tm1] + ([tm2] if tm2 else [])
            per_slot = deficit / (len(slots) * 3 + 1)
            for sl in slots:
                sl["setup_a"] = round(sl["setup_a"] + per_slot, 2)
                sl["replay"] = round(sl["replay"] + per_slot, 2)
                sl["after"] = round(sl["after"] + per_slot, 2)
            outro_d = round(outro_d + per_slot, 2)

        # 4) Vẽ HUD & render từng cảnh
        segs: List[Path] = []
        events: Dict[str, Any] = {"voices": [], "sfx": []}
        cur_t = 0.0

        def _add_seg(p: Path) -> Tuple[float, float]:
            nonlocal cur_t
            _, _, d_real = probe_video(str(p))
            s0 = cur_t
            cur_t += d_real
            segs.append(p)
            return s0, d_real

        def _render_case(an, tm, pfx: str, case_num: int):
            p_src, crop, zbox, tc, cp = an["path"], an["crop"], an["zbox"], an["t_climax"], an["copy"]
            zb0 = an.get("zbox_start") or zbox
            zb1 = an.get("zbox_end") or zbox
            rx, ry = an.get("radar_xy") or (an["ax"], an["ay"])
            s0, s1 = an["scene"]
            # Khoá replay vào đúng 1 shot liên tục: không vắt qua scene-cut lẫn zoom-cut nội bộ (sub_cuts)
            sub_cuts = [c for c in (an.get("sub_cuts") or []) if s0 < c < s1]
            shot_lo = max([s0] + [c + 0.25 for c in sub_cuts if c <= tc - 0.5])
            shot_hi = min([s1] + [c - 0.25 for c in sub_cuts if c >= tc + 0.35])
            if shot_hi - shot_lo < 1.3:
                shot_lo, shot_hi = s0, s1

            rep_s0_req = an.get("replay_start", tc - 1.30)
            rep_e_req = an.get("replay_end", tc + 1.00)
            climax_s0 = max(shot_lo, min(tc - 0.45, rep_s0_req))
            climax_e = min(shot_hi, max(climax_s0 + 1.05, rep_e_req))
            climax_span = max(0.85, climax_e - climax_s0)

            setup_s0 = max(s0, min(an.get("setup_s0", tc - 6.8), tc - 1.4))
            setup_e = max(setup_s0 + 1.2, min(shot_hi, max(climax_s0 + 0.35, tc - 0.45)))
            setup_span = max(1.0, setup_e - setup_s0)

            after_s0 = max(s0, min(s1 - 1.0, climax_e - 0.15))
            after_e = min(s1, max(after_s0 + 0.9, an.get("after_e", tc + 5.5)))
            after_span = max(0.85, after_e - after_s0)

            if case_num == 1:
                ov_h1, ov_h2 = tmp / f"{pfx}_h1.png", tmp / f"{pfx}_h2.png"
                _ov_cold_open(ov_h1, False, cp["headline"], lang=lang)
                _ov_cold_open(ov_h2, True, cp["headline"], lang=lang)
                p1a = tmp / f"{pfx}_1a.mp4"
                _seg_card(p_src, p1a, climax_s0, min(1.35, climax_span), zbox, ov_h1, tm["hook_act"], box=(40, 490, 1000, 780))
                s_h1, _ = _add_seg(p1a)
                events["voices"].append((s_h1 + 0.12, tts["c1_hook"]))

                p1b = tmp / f"{pfx}_1b.mp4"
                fr_climax = _seg_freeze(p_src, p1b, tc, zbox, ov_h2, tm["hook_frz"], box=(40, 490, 1000, 780), bw_fx=True, shake=True)
                s_h2, _ = _add_seg(p1b)
                events["sfx"].append(("riser", max(0.0, s_h2 - 1.5), 1.5, 0.58))
                events["sfx"].append(("impact", s_h2 - 0.02, 0.90, 0.72))

                p_rw = tmp / f"{pfx}_rw.mp4"
                _seg_rewind(p_src, p_rw, setup_s0, tc, crop, tm["rewind"])
                s_rw, d_rw = _add_seg(p_rw)
                events["sfx"].append(("rewind", s_rw, d_rw, 0.58))
            else:
                # Hook chuyển tiếp từ Fall 1 -> Fall 2!
                ov_t1, ov_t2 = tmp / f"{pfx}_t1.png", tmp / f"{pfx}_t2.png"
                _ov_transition_hook(ov_t1, False, cp["headline"], lang=lang)
                _ov_transition_hook(ov_t2, True, cp["headline"], lang=lang)
                p_ta = tmp / f"{pfx}_ta.mp4"
                _seg_card(p_src, p_ta, climax_s0, min(1.35, climax_span), zbox, ov_t1, tm["trans_act"], box=(40, 490, 1000, 780))
                s_ta, _ = _add_seg(p_ta)
                events["trans_t0"] = s_ta
                events["sfx"].append(("whoosh", max(0.0, s_ta - 0.12), 0.34, 0.72))
                events["voices"].append((s_ta + 0.12, tts["trans_hook"]))

                p_tb = tmp / f"{pfx}_tb.mp4"
                fr_climax = _seg_freeze(p_src, p_tb, tc, zbox, ov_t2, tm["trans_frz"], box=(40, 490, 1000, 780), bw_fx=True, shake=True)
                s_tb, _ = _add_seg(p_tb)
                events["sfx"].append(("impact", s_tb - 0.02, 0.85, 0.72))

                p_rw = tmp / f"{pfx}_rw.mp4"
                _seg_rewind(p_src, p_rw, setup_s0, tc, crop, tm["rewind"])
                s_rw, d_rw = _add_seg(p_rw)
                events["trans_t1"] = s_rw + d_rw
                events["sfx"].append(("rewind", s_rw, d_rw, 0.56))

            # Setup A (zoom-pan chống trùng) + Setup B (radar đỏ đúng tâm radar_xy trước va chạm)
            ov_s1, ov_s2 = tmp / f"{pfx}_s1.png", tmp / f"{pfx}_s2.png"
            _ov_setup(ov_s1, case_num, cp["headline"], crop, rx, ry, False, lang=lang)
            _ov_setup(ov_s2, case_num, cp["headline"], crop, rx, ry, bool(an.get("show_radar", True)), lang=lang)
            p_sa, p_sb = tmp / f"{pfx}_sa.mp4", tmp / f"{pfx}_sb.mp4"
            half_span = setup_span * 0.55
            _seg_card(p_src, p_sa, setup_s0, half_span, crop, ov_s1, tm["setup_a"], box=CARD_BOX, pan_zoom=True)
            _seg_card(p_src, p_sb, setup_s0 + half_span, max(0.6, setup_span - half_span), crop, ov_s2, tm["setup_b"], box=CARD_BOX, pan_zoom=False)
            s_sa, _ = _add_seg(p_sa)
            _add_seg(p_sb)
            events["voices"].append((s_sa + 0.12, tts[f"{pfx}_setup"]))

            # Dual-Cam Slow-Mo Replay (WIDE kèm khung ngắm chạy đồng bộ + ZOOM pan mượt zb0 -> zb1)
            ov_r = [tmp / f"{pfx}_r{k}.png" for k in (1, 2, 3)]
            for k, frac in ((1, 0.17), (2, 0.50), (3, 0.83)):
                zb_k = (
                    int(round(zb0[0] + (zb1[0] - zb0[0]) * frac)),
                    int(round(zb0[1] + (zb1[1] - zb0[1]) * frac)),
                    zb0[2], zb0[3],
                )
                _ov_dual_replay(ov_r[k - 1], case_num, k, crop, zb_k, zoom_factor=float(an.get("zoom_factor", 2.0)), lang=lang)
            p_rep = tmp / f"{pfx}_rep.mp4"
            _seg_dual_replay(p_src, p_rep, climax_s0, climax_span, crop, zb0, tm["replay"], ov_r, zoom_end=zb1)
            s_rep, d_rep = _add_seg(p_rep)
            events["voices"].append((s_rep + 0.12, tts[f"{pfx}_replay"]))
            hit_t = s_rep + d_rep * 0.64
            events["sfx"].append(("riser", max(0.0, hit_t - 1.25), 1.25, 0.45))
            events["sfx"].append(("impact", hit_t - 0.02, 0.90, 0.68))

            # Aftermath + Rule Card (zoom-pan mượt, luôn nằm trọn trong scene [s0, s1])
            ov_af = tmp / f"{pfx}_af.png"
            _ov_rule_card(ov_af, case_num, cp["rule_badge"], cp["rule_l1"], cp["rule_l2"], lang=lang)
            p_af = tmp / f"{pfx}_af.mp4"
            _seg_card(p_src, p_af, after_s0, after_span, crop, ov_af, tm["after"], box=CARD_BOX, pan_zoom=True)
            s_af, _ = _add_seg(p_af)
            events["voices"].append((s_af + 0.12, tts[f"{pfx}_after"]))
            return fr_climax

        fr1 = _render_case(analyzed[0], tm1, "c1", 1)
        fr2 = _render_case(analyzed[1], tm2, "c2", 2) if two_clips else None

        # 5) Outro Verdict
        outro_jpg = tmp / "outro_card.jpg"
        _make_outro_card(outro_jpg, fr1, analyzed[0]["zbox"], fr2, analyzed[1]["zbox"] if two_clips else None, lang=lang)
        p_out = tmp / "seg_outro.mp4"
        _seg_outro(outro_jpg, p_out, outro_d)
        s_out, _ = _add_seg(p_out)
        events["sfx"].append(("whoosh", max(0.0, s_out - 0.10), 0.30, 0.55))
        events["voices"].append((s_out + 0.18, tts["outro"]))

        total_dur = cur_t
        lst = tmp / "concat.txt"
        lst.write_text("".join(f"file '{str(s).replace(chr(92), '/')}'\n" for s in segs), encoding="utf-8")
        merged = tmp / "merged.mp4"
        _run([_bin("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(merged)])

        # 6) Mix âm thanh chuẩn -14 LUFS + Kinetic Captions RGBA
        n_tot = int((total_dur + 0.35) * SR)
        voice_buf = np.zeros((n_tot, 2), dtype=np.float32)
        duck = np.ones(n_tot, dtype=np.float32)
        for off, info in events["voices"]:
            clip = _read_wav(Path(info["wav"]))
            _mix_in(voice_buf, clip, off, gain=1.08)
            i0 = max(0, int((off - 0.08) * SR))
            i1 = min(n_tot, int((off + len(clip) / SR + 0.12) * SR))
            duck[i0:i1] = 0.32
        k_d = np.ones(int(0.08 * SR), dtype=np.float32)
        k_d /= k_d.sum()
        bed = _make_bed(n_tot / SR, seed, events.get("trans_t0", -1.0), events.get("trans_t1", -1.0))
        m_len = min(n_tot, len(bed))
        bed = bed[:m_len] * (np.convolve(duck, k_d, mode="same")[:m_len, None] * 0.60)

        sfx_buf = np.zeros((n_tot, 2), dtype=np.float32)
        for idx_s, (kind, ts, d_s, g) in enumerate(events["sfx"]):
            if kind == "riser":
                _mix_in(sfx_buf, _sfx_riser(d_s, seed + idx_s), ts, gain=g)
            elif kind == "impact":
                _mix_in(sfx_buf, _sfx_impact(d_s, seed + idx_s), ts, gain=g)
            elif kind == "rewind":
                _mix_in(sfx_buf, _sfx_rewind(d_s), ts, gain=g)
            elif kind == "whoosh":
                _mix_in(sfx_buf, _sfx_whoosh(d_s, seed + idx_s), ts, gain=g)

        mix_wav = tmp / "mix.wav"
        _write_wav(mix_wav, voice_buf[:m_len] + bed + sfx_buf[:m_len])

        cap_mov = _render_caption_track(events["voices"], total_dur, tmp)
        out_p = Path(out)
        out_p.parent.mkdir(parents=True, exist_ok=True)
        v_fc = (
            f"[0:v][1:v]overlay=0:1510:shortest=1,"
            f"drawbox=x=0:y=0:w={W}:h=7:color=0x1c2333@0.85:t=fill,"
            f"drawbox=x=0:y=0:w='min({W},max(2,{W}*t/{total_dur:.3f}))':h=7:color=0xff3b30@1.0:t=fill[vout]"
        )
        _run([
            _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
            "-i", str(merged), "-i", str(cap_mov), "-i", str(mix_wav),
            "-filter_complex", v_fc, "-map", "[vout]", "-map", "2:a",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=9",
            *_venc(), "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", str(SR),
            "-movflags", "+faststart", "-shortest", str(out_p),
        ])

    _, _, final_dur = probe_video(str(out))
    if min_total and final_dur < min_total:
        Path(out).unlink(missing_ok=True)
        raise ValueError(f"video forensic dựng {final_dur:.1f}s ngắn hơn yêu cầu {min_total:.0f}s")
    return {
        "genre": "dashcam_forensic",
        "duration": final_dur,
        "segments": len(segs),
        "sources_used": len(valid_sources),
        "voice": voice,
    }
