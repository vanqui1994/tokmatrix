"""Công thức edit Doku Editorial Magazine (Tạp Chí Báo Chí Châu Âu — Economist / DIE ZEIT / Vox) cho kênh DOKU_DE & DOKU_GB.

Khác biệt 100% về thị giác so với Police (Bodycam tối) & Auto (Cockpit carbon):
  - Nền giấy tạp chí sáng + chữ Serif (Georgia Bold) + đường kẻ tóc báo chí (hairline rules) + ảnh vuông góc đổ bóng khối print.
  - 10 bảng màu tạp chí riêng theo `channel_id` (mỗi acc 1 màu đồng nhất, không đụng hàng nhau).
  - Pull-Quote phóng lớn số chương Serif (`01 / 02 / 03`) + số liệu thật trích từ nguồn (không bịa số).
  - Tự động cắt sạch phụ đề vàng cháy sẵn & logo mép phải (ARTE/ZDF/BR24) trên clip dọc full-bleed.
  - Phụ đề chữ kiểu Editorial Marker đồng bộ màu tạp chí + nhạc nền documentary trầm ấm (-14 LUFS).
"""
from __future__ import annotations

import base64
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from bkt_web import dashcam_forensic as df

W, H, FPS, SR = df.W, df.H, df.FPS, df.SR
MEDIA_BOX = (56, 496, 968, 636)
HOOK_BOX = (56, 476, 968, 676)

# 10 bảng màu Editorial Magazine riêng theo từng channel_id (mỗi acc 1 màu đồng nhất)
DOKU_THEMES: List[Dict[str, Any]] = [
    {"name": "economist_ivory", "paper": (245, 240, 230), "card": (255, 253, 248, 255), "ink": (22, 20, 18, 255), "mut": (102, 96, 88, 255), "accent": (200, 29, 37, 255), "shadow": (200, 29, 37, 255), "rule": (32, 30, 28, 220), "cap_bg": (22, 20, 18, 244), "cap_fg": (255, 253, 248, 255), "cap_hi": (253, 224, 71, 255), "pub": "FAKTEN JOURNAL"},
    {"name": "zeit_cobalt", "paper": (242, 245, 250), "card": (255, 255, 255, 255), "ink": (17, 24, 39, 255), "mut": (88, 100, 118, 255), "accent": (29, 78, 216, 255), "shadow": (29, 78, 216, 255), "rule": (30, 41, 59, 210), "cap_bg": (17, 24, 39, 244), "cap_fg": (255, 255, 255, 255), "cap_hi": (147, 197, 253, 255), "pub": "ZEIT CHRONIK"},
    {"name": "natgeo_sand", "paper": (246, 241, 227), "card": (255, 253, 246, 255), "ink": (28, 23, 18, 255), "mut": (112, 100, 86, 255), "accent": (217, 119, 6, 255), "shadow": (28, 23, 18, 255), "rule": (46, 38, 28, 215), "cap_bg": (28, 23, 18, 244), "cap_fg": (255, 253, 246, 255), "cap_hi": (252, 211, 77, 255), "pub": "WELT REPORT"},
    {"name": "lemonde_sage", "paper": (237, 243, 238), "card": (252, 255, 252, 255), "ink": (16, 32, 24, 255), "mut": (84, 108, 96, 255), "accent": (15, 118, 110, 255), "shadow": (15, 118, 110, 255), "rule": (24, 52, 40, 210), "cap_bg": (16, 32, 24, 244), "cap_fg": (252, 255, 252, 255), "cap_hi": (94, 234, 212, 255), "pub": "DOKU EDITION"},
    {"name": "spiegel_snow", "paper": (250, 249, 246), "card": (255, 255, 255, 255), "ink": (18, 18, 20, 255), "mut": (104, 104, 110, 255), "accent": (225, 45, 57, 255), "shadow": (18, 18, 20, 255), "rule": (24, 24, 28, 220), "cap_bg": (225, 45, 57, 245), "cap_fg": (255, 255, 255, 255), "cap_hi": (254, 240, 138, 255), "pub": "WISSEN KOMPAKT"},
    {"name": "arte_plum", "paper": (240, 242, 247), "card": (254, 254, 255, 255), "ink": (20, 22, 34, 255), "mut": (96, 100, 120, 255), "accent": (157, 23, 77, 255), "shadow": (157, 23, 77, 255), "rule": (34, 36, 54, 210), "cap_bg": (20, 22, 34, 244), "cap_fg": (255, 255, 255, 255), "cap_hi": (249, 168, 212, 255), "pub": "KULTUR ARCHIV"},
    {"name": "vox_butter", "paper": (251, 246, 227), "card": (255, 253, 244, 255), "ink": (28, 25, 23, 255), "mut": (114, 104, 92, 255), "accent": (194, 65, 12, 255), "shadow": (194, 65, 12, 255), "rule": (42, 36, 30, 215), "cap_bg": (28, 25, 23, 244), "cap_fg": (255, 253, 244, 255), "cap_hi": (253, 186, 116, 255), "pub": "KLARTEXT BRIEF"},
    {"name": "focus_stone", "paper": (239, 236, 230), "card": (253, 252, 249, 255), "ink": (24, 24, 27, 255), "mut": (106, 102, 98, 255), "accent": (67, 56, 202, 255), "shadow": (67, 56, 202, 255), "rule": (38, 38, 44, 210), "cap_bg": (24, 24, 27, 244), "cap_fg": (255, 255, 255, 255), "cap_hi": (165, 180, 252, 255), "pub": "HINTERGRUND DE"},
    {"name": "geo_mint", "paper": (236, 245, 243), "card": (252, 255, 254, 255), "ink": (14, 34, 33, 255), "mut": (82, 110, 108, 255), "accent": (180, 83, 9, 255), "shadow": (14, 34, 33, 255), "rule": (20, 48, 46, 210), "cap_bg": (14, 34, 33, 244), "cap_fg": (252, 255, 254, 255), "cap_hi": (252, 211, 77, 255), "pub": "GLOBUS DOKU"},
    {"name": "arte_evening", "paper": (20, 25, 35), "card": (28, 34, 48, 255), "ink": (246, 244, 238, 255), "mut": (168, 176, 192, 255), "accent": (234, 179, 8, 255), "shadow": (234, 179, 8, 255), "rule": (100, 112, 134, 210), "cap_bg": (246, 244, 238, 248), "cap_fg": (18, 22, 30, 255), "cap_hi": (180, 83, 9, 255), "pub": "NACHT EDITION"},
]


def pick_theme(channel_id: int = 0) -> Dict[str, Any]:
    return DOKU_THEMES[abs(int(channel_id or 0)) % len(DOKU_THEMES)]


def _serif_font(size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    cands = (
        [
            "C:/Windows/Fonts/georgiab.ttf",
            "C:/Windows/Fonts/timesbd.ttf",
            "/System/Library/Fonts/Supplemental/Georgia Bold.ttf",
            "/System/Library/Fonts/Supplemental/Times New Roman Bold.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Bold.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        ]
        if bold
        else [
            "C:/Windows/Fonts/georgia.ttf",
            "C:/Windows/Fonts/times.ttf",
            "/System/Library/Fonts/Supplemental/Georgia.ttf",
            "/usr/share/fonts/truetype/liberation/LiberationSerif-Regular.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        ]
    )
    for p in cands:
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return df._font(bold, size)


def _fit_serif(text: str, max_w: int, max_size: int, bold: bool = True) -> ImageFont.FreeTypeFont:
    dr = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    for sz in range(max_size, 20, -2):
        f = _serif_font(sz, bold=bold)
        bb = dr.textbbox((0, 0), text, font=f)
        if (bb[2] - bb[0]) <= max_w:
            return f
    return _serif_font(20, bold=bold)


_UI = {
    ("de", "doku"): {
        "issue_fmt": "AUSGABE #{ch:03d}  •  DOKU",
        "hook_sub": "Was kaum jemand darüber weiß",
        "chapters": ("I. FAKT", "II. HINTERGRUND", "III. FAZIT"),
        "stat_lbl": "SCHLÜSSELFAKT",
        "out_pill": "KURZ ERKLÄRT  •  ARCHIV",
        "out_h1": "Hättest du das gewusst?",
        "out_sub": "30-SEKUNDEN FAKTEN-CHECK",
        "out_cta": "SPEICHERN & TEILEN",
        "out_bot": "Schreib deine Meinung in die Kommentare",
        "tts_out": "Hättest du das gewusst? Speicher das Video und schreib deine Meinung in die Kommentare.",
    },
    ("en", "doku"): {
        "issue_fmt": "ISSUE #{ch:03d}  •  DOC BRIEF",
        "hook_sub": "What almost nobody knows about this",
        "chapters": ("I. FACT", "II. CONTEXT", "III. TAKEAWAY"),
        "stat_lbl": "KEY FACT",
        "out_pill": "EXPLAINED  •  ARCHIVE",
        "out_h1": "Did you know this?",
        "out_sub": "30-SECOND FACT BRIEF",
        "out_cta": "SAVE & SHARE",
        "out_bot": "Drop your thoughts in the comments",
        "tts_out": "Did you know this? Save this video and drop your thoughts in the comments.",
    },
}


def _mode_of(topic_group: str) -> str:
    return "auto" if "AUTO" in str(topic_group or "").upper() else "doku"


def _extract_real_stat(text: str, lang: str, mode: str) -> str:
    """Rút đúng 1 con số/đơn vị có thật trong tiêu đề/phụ đề (vd '350 PS', '2012', '100.000'); không có thì trả nhãn gọn."""
    blob = str(text or "")
    for pat in (
        r"\b\d+[.,]?\d*\s?(?:%|PS|HP|kW|km/h|mph|Mio\.?|Mrd\.?|Euro|€|\$|£|Jahre|Years|x)\b",
        r"\b(?:19|20)\d{2}\b",
        r"\b\d+[.,]?\d*\s?(?:mal|fach|Liter|Zylinder|Sekunden|Minuten)\b",
    ):
        m = re.search(pat, blob, re.I)
        if m:
            return m.group(0).strip().upper()[:16]
    if mode == "auto":
        return "DETAIL CHECK" if lang == "en" else "TECHNIK-FAKT"
    return "REAL STORY" if lang == "en" else "FAKTEN-CHECK"


def _make_doku_bed(dur: float, seed: int) -> np.ndarray:
    """Nhạc nền documentary editorial trầm ấm & sạch (pulse nhẹ + hòa âm trưởng/thứ điện ảnh)."""
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float32) / SR
    rng = np.random.default_rng(seed + 77)
    roots = [110.0, 98.0, 123.47, 130.81]
    r0 = roots[seed % len(roots)]
    chord_hz = [r0, r0 * 1.5, r0 * 2.0, r0 * 2.4]
    pad = np.zeros(n, dtype=np.float32)
    for idx, f in enumerate(chord_hz):
        pad += np.sin(2 * np.pi * f * t + idx * 0.6) * (0.045 / (idx + 1))
    beat_p = t % 0.5
    pulse = np.exp(-beat_p * 26.0) * np.sin(2 * np.pi * (r0 * 2.0) * beat_p) * 0.055
    bar_env = 0.72 + 0.28 * np.sin(2 * np.pi * t / 8.0)
    mono = (pad * bar_env + pulse) * np.minimum(1.0, t / 0.8) * np.minimum(1.0, np.maximum(0.0, (dur - t) / 0.8))
    jitter = rng.normal(0, 0.0005, n).astype(np.float32)
    return np.column_stack([mono + jitter, mono - jitter])


def _sfx_chime(dur: float = 0.45) -> np.ndarray:
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float32) / SR
    s = (np.sin(2 * np.pi * 880 * t) * 0.24 + np.sin(2 * np.pi * 1320 * t) * 0.13) * np.exp(-t * 8.5)
    return np.column_stack([s, s])


def _paper_canvas(hole: Optional[Tuple[int, int, int, int]], th: Dict[str, Any], channel_id: int, ui: Dict[str, Any]) -> Tuple[Image.Image, ImageDraw.ImageDraw]:
    """Khung giấy tạp chí châu Âu: masthead kẻ đôi + bóng khối in ấn cho ảnh vuông góc."""
    img = Image.new("RGBA", (W, H), (*th["paper"], 255))
    dr = ImageDraw.Draw(img)
    # Thanh nhấn mỏng trên cùng + Masthead báo chí kẻ đôi
    dr.rectangle([0, 0, W, 10], fill=th["accent"])
    dr.line([(56, 152), (W - 56, 152)], fill=th["rule"], width=4)
    dr.line([(56, 160), (W - 56, 160)], fill=th["rule"], width=1)
    dr.text((56, 174), th["pub"], font=_serif_font(28, bold=True), fill=th["accent"])
    iss = ui["issue_fmt"].format(ch=channel_id or 1)
    iw = dr.textbbox((0, 0), iss, font=df._font(True, 22))[2]
    dr.text((W - 56 - iw, 180), iss, font=df._font(True, 22), fill=th["mut"])
    dr.line([(56, 218), (W - 56, 218)], fill=th["rule"], width=2)

    if hole:
        x0, y0, x1, y1 = hole
        # Đổ bóng khối in ấn (offset solid shadow kiểu tạp chí Thụy Sĩ/Đức)
        dr.rectangle([x0 + 12, y0 + 12, x1 + 12, y1 + 12], fill=th["shadow"])
        dr.rectangle([x0 - 3, y0 - 3, x1 + 3, y1 + 3], fill=th["ink"])
        dr.rectangle([x0, y0, x1, y1], fill=(0, 0, 0, 0))
    return img, dr


def _ov_hook(path: Path, headline: str, stat_big: str, ui: Dict[str, Any], theme: Optional[Dict[str, Any]] = None, channel_id: int = 0):
    th = theme or pick_theme(channel_id)
    bx, by, bw, bh = HOOK_BOX
    img, dr = _paper_canvas((bx, by, bx + bw, by + bh), th, channel_id, ui)
    hl = df._cut_words(headline, 26)
    dr.text((56, 242), hl, font=_fit_serif(hl, 968, 62, bold=True), fill=th["ink"])
    dr.rectangle([56, 332, 186, 340], fill=th["accent"])
    dr.text((56, 358), ui["hook_sub"], font=_serif_font(31, bold=False), fill=th["mut"])

    # Khối Pull-Quote số liệu lớn dưới ảnh (không bo tròn tối)
    y0, y1 = by + bh + 38, by + bh + 216
    dr.rectangle([56, y0, W - 56, y1], fill=th["card"], outline=th["rule"], width=2)
    dr.rectangle([56, y0, 72, y1], fill=th["accent"])
    dr.text((98, y0 + 22), ui["stat_lbl"], font=df._font(True, 22), fill=th["accent"])
    dr.text((98, y0 + 62), stat_big, font=_fit_serif(stat_big, 880, 64, bold=True), fill=th["ink"])
    img.save(path)


def _ov_chapter(path: Path, ch_idx: int, headline: str, chapter_title: str, stat_big: str, stat_note: str, ui: Dict[str, Any], theme: Optional[Dict[str, Any]] = None, channel_id: int = 0):
    th = theme or pick_theme(channel_id)
    bx, by, bw, bh = MEDIA_BOX
    img, dr = _paper_canvas((bx, by, bx + bw, by + bh), th, channel_id, ui)
    hl = df._cut_words(headline, 28)
    dr.text((56, 238), hl, font=_fit_serif(hl, 968, 52, bold=True), fill=th["ink"])

    # Dòng mục lục La Mã trên đường kẻ tạp chí (I. FAKT  |  II. HINTERGRUND  |  III. FAZIT)
    y_idx = 330
    dr.line([(56, y_idx), (W - 56, y_idx)], fill=th["rule"], width=1)
    dr.line([(56, y_idx + 54), (W - 56, y_idx + 54)], fill=th["rule"], width=1)
    col_w = (W - 112) // 3
    for i, lbl in enumerate(ui["chapters"]):
        x0 = 56 + i * col_w
        if i == ch_idx:
            dr.rectangle([x0, y_idx + 49, x0 + col_w - 8, y_idx + 56], fill=th["accent"])
            df._center_text(dr, x0 + col_w // 2, y_idx + 12, lbl, df._font(True, 24), th["accent"])
        else:
            df._center_text(dr, x0 + col_w // 2, y_idx + 12, lbl, df._font(False, 23), th["mut"])
        if i > 0:
            dr.line([(x0, y_idx + 10), (x0, y_idx + 44)], fill=th["rule"], width=1)

    # Nhãn chương nhỏ sắc cạnh góc trên trái ảnh
    ch_lbl = df._cut_words(chapter_title, 26)
    lw = dr.textbbox((0, 0), ch_lbl, font=df._font(True, 22))[2] + 28
    dr.rectangle([bx, by, bx + lw, by + 40], fill=th["accent"])
    dr.text((bx + 14, by + 8), ch_lbl, font=df._font(True, 22), fill=(255, 255, 255, 255))

    # Khối Pull-Quote báo chí: số chương Serif cỡ lớn bên trái + thông tin bên phải
    y0, y1 = by + bh + 38, by + bh + 252
    dr.rectangle([56, y0, W - 56, y1], fill=th["card"], outline=th["rule"], width=2)
    df._center_text(dr, 148, y0 + 50, f"0{ch_idx + 1}", _serif_font(86, bold=True), th["accent"])
    dr.line([(236, y0 + 24), (236, y1 - 24)], fill=th["rule"], width=2)
    dr.text((264, y0 + 24), ui["stat_lbl"], font=df._font(True, 20), fill=th["accent"])
    sb = df._cut_words(stat_big, 28)
    dr.text((264, y0 + 56), sb, font=_fit_serif(sb, 730, 42, bold=True), fill=th["ink"])
    sn = df._cut_words(stat_note, 48)
    dr.text((264, y0 + 124), sn, font=_fit_serif(sn, 730, 27, bold=False), fill=th["mut"])
    img.save(path)


def _make_outro(path: Path, frame_jpg: Path, crop, stat_big: str, ui: Dict[str, Any], theme: Optional[Dict[str, Any]] = None, channel_id: int = 0):
    th = theme or pick_theme(channel_id)
    img, dr = _paper_canvas(None, th, channel_id, ui)
    dr.text((56, 246), ui["out_h1"], font=_fit_serif(ui["out_h1"], 968, 62, bold=True), fill=th["ink"])
    dr.text((56, 332), ui["out_sub"], font=df._font(True, 26), fill=th["accent"])

    # Ảnh tạp chí vuông góc + bóng đổ khối
    x0, y0, pw, ph = 56, 405, 968, 560
    dr.rectangle([x0 + 12, y0 + 12, x0 + pw + 12, y0 + ph + 12], fill=th["shadow"])
    im = ImageOps.fit(Image.open(frame_jpg).crop((crop[0], crop[1], crop[0] + crop[2], crop[1] + crop[3])), (pw, ph), method=Image.Resampling.LANCZOS)
    img.paste(im, (x0, y0))
    dr.rectangle([x0 - 2, y0 - 2, x0 + pw + 2, y0 + ph + 2], outline=th["ink"], width=4)
    st_w = dr.textbbox((0, 0), stat_big[:22], font=_serif_font(30, bold=True))[2] + 36
    dr.rectangle([x0, y0, x0 + st_w, y0 + 54], fill=th["accent"])
    dr.text((x0 + 18, y0 + 10), stat_big[:22], font=_serif_font(30, bold=True), fill=(255, 255, 255, 255))

    # Thẻ kết luận biên tập kẻ đôi
    dr.rectangle([56, 1040, W - 56, 1270], fill=th["ink"])
    dr.rectangle([56, 1040, W - 56, 1052], fill=th["accent"])
    df._center_text(dr, W // 2, 1094, ui["out_cta"], _serif_font(52, bold=True), th["paper"])
    df._center_text(dr, W // 2, 1178, ui["out_bot"], _fit_serif(ui["out_bot"], 900, 32, bold=False), th["cap_hi"])
    img.convert("RGB").save(path, quality=94)


def _render_editorial_captions(voices: List[Tuple[float, Dict[str, Any]]], total_dur: float, tmp: Path, th: Dict[str, Any]) -> Path:
    """Phụ đề sắc cạnh kiểu băng trích dẫn báo chí (đồng bộ màu từng kênh, không dùng pill tròn tối)."""
    cap_dir = tmp / "ed_caps"
    cap_dir.mkdir(exist_ok=True)
    fnt = df._font(True, 39)
    items: List[Tuple[float, float, Path]] = []
    for offset, info in voices:
        words = list(info.get("words") or [])
        if not words and info.get("text"):
            toks = info["text"].split()
            dt = max(0.25, float(info["dur"]) - 0.1) / max(1, len(toks))
            words = [{"t": i * dt, "d": dt, "w": tok} for i, tok in enumerate(toks)]
        i = 0
        while i < len(words):
            chunk = words[i : i + 4]
            for k, wobj in enumerate(chunk):
                if wobj["w"].endswith((".", "!", "?", ":")):
                    chunk = chunk[: k + 1]
                    break
            t0 = max(0.0, offset + chunk[0]["t"])
            t1 = min(total_dur, offset + chunk[-1]["t"] + max(chunk[-1]["d"], 0.22))
            if t1 <= t0 + 0.04:
                i += len(chunk)
                continue
            pdr = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
            while len(chunk) > 1:
                bb = pdr.textbbox((0, 0), " ".join(w["w"] for w in chunk), font=fnt)
                if (bb[2] - bb[0]) <= 860:
                    break
                chunk = chunk[:-1]
                t1 = min(total_dur, offset + chunk[-1]["t"] + max(chunk[-1]["d"], 0.22))
            png_p = cap_dir / f"ec_{len(items):03d}.png"
            strip = Image.new("RGBA", (W, 106), (0, 0, 0, 0))
            dr = ImageDraw.Draw(strip)
            txt = " ".join(w["w"] for w in chunk)
            bb = dr.textbbox((0, 0), txt, font=fnt)
            tw, th_px = bb[2] - bb[0], bb[3] - bb[1]
            px, py = 28, 16
            bx0, by0 = (W - tw) // 2 - px, (106 - th_px) // 2 - py
            dr.rectangle([bx0, by0, bx0 + tw + px * 2, by0 + th_px + py * 2], fill=th["cap_bg"])
            dr.rectangle([bx0, by0, bx0 + 10, by0 + th_px + py * 2], fill=th["accent"])
            dr.text(((W - tw) // 2 - bb[0], (106 - th_px) // 2 - bb[1]), txt, font=fnt, fill=th["cap_fg"])
            strip.save(png_p)
            items.append((t0, t1, png_p))
            i += len(chunk)

    for j in range(len(items) - 1):
        if items[j][1] > items[j + 1][0]:
            items[j] = (items[j][0], max(items[j][0] + 0.05, items[j + 1][0] - 0.02), items[j][2])
    blank = cap_dir / "blank.png"
    Image.new("RGBA", (W, 106), (0, 0, 0, 0)).save(blank)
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
    out_mov = tmp / "ed_caps.mov"
    df._run([df._bin("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-r", str(FPS), "-c:v", "png", "-pix_fmt", "rgba", str(out_mov)], timeout=180)
    return out_mov


def _media_crop(src: str, tmp: Path, sw: int, sh: int, dur: float) -> Tuple[int, int, int, int]:
    """Crop sạch phụ đề vàng cháy sẵn (y>=58%) và logo mép trái/phải (ARTE/SPOT/ZDF) trên clip dọc full-bleed."""
    if sh > sw:
        t_mid = max(1.0, min(dur - 1.0, dur * 0.35))
        raw = subprocess.run([
            df._bin("ffmpeg"), "-v", "error", "-ss", f"{t_mid:.2f}", "-i", src,
            "-frames:v", "1", "-vf", "scale=108:192", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ], capture_output=True, timeout=20).stdout
        is_lb = False
        if len(raw) >= 108 * 192 * 3:
            fr = np.frombuffer(raw[:108 * 192 * 3], dtype=np.uint8).reshape(192, 108, 3).astype(np.float32)
            is_lb = float(fr[:22].mean()) < 24.0 and float(fr[-22:].mean()) < 24.0
        if not is_lb:
            # Cắt lề trái 8%, lề phải 24% (loại sạch logo SPOT/ARTE/WDR góc phải) và giữ y=6%..56% (trên dải phụ đề)
            return (
                df._even(sw * 0.08),
                df._even(sh * 0.06),
                df._even(sw * 0.68),
                df._even(sh * 0.50),
            )
    crop = df.detect_clean_crop(src, tmp, 0.0, min(dur, 30.0))
    if sh > sw and crop[3] >= sh * 0.45:
        dx, dy = df._even(crop[2] * 0.04), df._even(crop[3] * 0.04)
        if crop[2] - 2 * dx >= 480 and crop[3] - 2 * dy >= 360:
            crop = (crop[0] + dx, crop[1] + dy, df._even(crop[2] - 2 * dx), df._even(crop[3] - 2 * dy))
    return crop


def plan_doku_script(src: str, crop, dur: float, title: str, transcript: str, lang: str, mode: str, tmp: Path) -> Dict[str, Any]:
    """Lập kịch bản 3 chương + số liệu thật qua Gemini Vision/API (fallback phụ đề thật)."""
    raw_ct = df._clean_title(title)
    ct = raw_ct if lang == "en" else ("" if df._is_english_title(raw_ct) else raw_ct)
    real_stat = _extract_real_stat(f"{title} {transcript}", lang, mode)

    if os.environ.get("TOKMATRIX_FORENSIC_VISION", "1") != "0":
        try:
            win_start = min(3.5, dur * 0.08) if dur > 25.0 else 0.3
            win_end = min(dur - 4.0 if dur > 25.0 else dur - 0.5, win_start + 45.0)
            grid = df._build_vision_grid(src, [(win_start, max(win_start + 4.0, win_end))], [crop], tmp / "doku_grid.jpg", tmp)
            lang_lbl = "British English" if lang == "en" else "German"
            prompt = (
                f"You are an Economist/ARTE-style {lang_lbl} documentary shorts editor.\n"
                f"Video duration: {dur:.1f}s. Title: {title or 'n/a'}\n"
                f"Transcript: {(transcript or '').strip()[:1800] or '(none)'}\n\n"
                "LOOK AT the attached visual grid. Write a sharp, intriguing 3-chapter editorial short script in "
                f"{lang_lbl} (NO emojis, NO hashtags, NEVER invent numbers or facts not in the title/transcript/visuals):\n"
                "- headline (<=26 chars, punchy editorial headline)\n"
                "- hook_say (<=14 words, punchy curiosity hook)\n"
                "- stat_big (<=20 chars: REAL number/year/fact from source, e.g. 'SEIT 2012' or '100.000 VERMISST')\n"
                "- chapters: array of EXACTLY 3 objects: "
                '{"t0": sec, "t1": sec, "label": "<=22 chars", "card_title": "<=26 chars", "card_note": "<=46 chars", "say": "<=16 words"}\n'
                "VISUAL CLEANLINESS RULE: Pick t0..t1 strictly on REAL photographic scenes (people, places, objects) — "
                "EXCLUDE black text-only screens, giant yellow title cards, transition fades, and end credits!\n"
                f"Keep all t0/t1 strictly inside [{win_start:.1f}, {win_end:.1f}] with t1 - t0 >= 2.2s.\n"
                'Return ONLY valid JSON: {"headline":"...","hook_say":"...","stat_big":"...","chapters":[...]}'
            )
            ans = None
            from bkt_web import chatgpt_web, transform_script
            if any(chatgpt_web._reachable(chatgpt_web.PROVIDERS[n]["cdp"]) for n in chatgpt_web.GEMINI_NAMES):
                try:
                    ans = transform_script.ask_gemini(prompt, [str(grid)])
                except Exception:
                    ans = None
            if ans is None:
                from bkt_web import key_vault, xavier_meme
                key = key_vault.get_key("ai.gemini") or os.environ.get("GEMINI_API_KEY", "")
                if key:
                    parts = [
                        {"text": prompt},
                        {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(grid.read_bytes()).decode("ascii")}},
                    ]
                    ans = xavier_meme._call_gemini_json(parts, key)
            if isinstance(ans, dict) and isinstance(ans.get("chapters"), list) and len(ans["chapters"]) >= 3:
                chs = []
                for idx, ch in enumerate(ans["chapters"][:3]):
                    a = max(0.2, min(dur - 2.5, float(ch.get("t0", idx * (dur / 3.5)))))
                    b = max(a + 2.2, min(dur - 0.2, float(ch.get("t1", a + 5.0))))
                    chs.append({
                        "t0": round(a, 2), "t1": round(b, 2),
                        "label": df._cut_words(str(ch.get("label") or f"TEIL 0{idx+1}").upper(), 24),
                        "card_title": df._cut_words(str(ch.get("card_title") or real_stat), 28),
                        "card_note": df._cut_words(str(ch.get("card_note") or ""), 48),
                        "say": df._short_words(str(ch.get("say") or "").strip(), 17),
                    })
                if all(c["say"] for c in chs) and str(ans.get("hook_say") or "").strip():
                    return {
                        "headline": df._cut_words(str(ans.get("headline") or ct or real_stat), 26),
                        "hook_say": df._short_words(str(ans["hook_say"]).strip(), 15),
                        "stat_big": df._cut_words(str(ans.get("stat_big") or real_stat).upper(), 22),
                        "chapters": chs,
                        "planner": "gemini",
                    }
        except Exception as e:
            print(f"[doku_brief] Vision fallback: {str(e)[:140]}", flush=True)

    sents = [s for _, s in df._extract_scene_sentences(transcript, 0.0, dur, dur=dur)]
    span = min(dur, 40.0)
    t_step = max(2.5, (span - 1.0) / 3.0)
    if lang == "en":
        hl = df._cut_words(ct, 26) if len(ct) >= 6 else "Hidden Fact Brief"
        hook = df._short_words(f"{ct}. Here is the detail almost everyone misses." if ct else "Here is a real story almost everyone overlooks.", 15)
        defaults = [
            ("FIRST LOOK", real_stat, "Look closely at the key turning point here.", "At first glance everything looks ordinary, until you look closer."),
            ("THE CONTEXT", "BEHIND THE STORY", "Every single piece of evidence matters.", "Once you see the full context, the truth becomes impossible to ignore."),
            ("TAKEAWAY", "WORTH REMEMBERING", "One detail changes how you see the whole story.", "That single detail is why this story stays with people."),
        ]
    else:
        hl = df._cut_words(ct, 26) if len(ct) >= 6 else "Fakten im Blick"
        hook = df._short_words(f"{ct}. Dieses Detail übersehen fast alle." if ct else "Dieses überraschende Detail übersehen fast alle auf den ersten Blick.", 15)
        defaults = [
            ("ERSTER BLICK", real_stat, "Schau genau auf dieses entscheidende Detail.", "Auf den ersten Blick wirkt alles normal, doch es steckt mehr dahinter."),
            ("HINTERGRUND", "IM DETAIL GEPRÜFT", "Hier zeigt sich, was wirklich passiert ist.", "Erst mit dem vollen Hintergrund versteht man das ganze Ausmaß."),
            ("DAS FAZIT", "FAKTEN-CHECK", "Genau deshalb bewegt diese Geschichte so viele.", "Ein echtes Detail, das man so schnell nicht wieder vergisst."),
        ]
    chs = []
    for i in range(3):
        a = round(0.4 + i * t_step, 2)
        b = round(min(dur - 0.2, a + max(2.5, t_step - 0.3)), 2)
        lbl, ct_i, cn_i, d_say = defaults[i]
        say = df._short_words(sents[i], 17) if i < len(sents) else d_say
        chs.append({"t0": a, "t1": b, "label": lbl, "card_title": ct_i, "card_note": cn_i, "say": say})
    return {"headline": hl, "hook_say": hook, "stat_big": real_stat, "chapters": chs, "planner": "fallback"}


def make_doku_brief(
    sources: List[Dict[str, Any]],
    out: str,
    country: str = "DE",
    topic_group: str = "DOKU_DE",
    channel_id: int = 0,
    min_total: float = 0.0,
    seed: int = 1,
) -> Dict[str, Any]:
    """Dựng 1 video Editorial Print Magazine cho kênh DOKU (~26-34s CHƯA BKT, mỗi channel_id 1 màu tạp chí)."""
    from bkt_web import transform_script
    valid = [s for s in (sources or []) if s.get("path") and Path(str(s["path"])).is_file()]
    if not valid:
        raise ValueError("Thiếu file video nguồn hợp lệ cho doku_brief")
    src = str(valid[0]["path"])
    title = str(valid[0].get("title") or "")
    transcript = str(valid[0].get("transcript") or "")
    lang = df._lang_of(country or "DE")
    ui = _UI[(lang, "doku")]
    th = pick_theme(channel_id)
    voice = transform_script.voice_for(country or "DE", channel_id or 0)

    with tempfile.TemporaryDirectory(prefix="doku_") as td:
        tmp = Path(td)
        sw, sh, dur = df.probe_video(src)
        crop = _media_crop(src, tmp, sw, sh, dur)

        plan = plan_doku_script(src, crop, dur, title, transcript, lang, "doku", tmp)
        print(f"[doku_brief] ({lang}/{th['name']}/{plan['planner']}): hl={plan['headline']!r} stat={plan['stat_big']!r}", flush=True)

        voice_items = [("hook", plan["hook_say"])]
        for i, ch in enumerate(plan["chapters"]):
            voice_items.append((f"c{i}", ch["say"]))
        voice_items.append(("outro", ui["tts_out"]))
        tts = df._tts_all(voice_items, voice, tmp)

        segs: List[Path] = []
        voices: List[Tuple[float, Dict[str, Any]]] = []
        sfx_ev: List[Tuple[str, float]] = []
        cur_t = 0.0

        def _add(p: Path) -> Tuple[float, float]:
            nonlocal cur_t
            _, _, d_real = df.probe_video(str(p))
            s0 = cur_t; cur_t += d_real; segs.append(p)
            return s0, d_real

        ov_h = tmp / "ov_hook.png"
        _ov_hook(ov_h, plan["headline"], plan["stat_big"], ui, theme=th, channel_id=channel_id)
        p_h = tmp / "seg_hook.mp4"
        d_h = max(3.6, tts["hook"]["dur"] + 0.45)
        h_ch = plan["chapters"][1] if len(plan["chapters"]) >= 2 else plan["chapters"][0]
        h_s0 = h_ch["t0"]
        df._seg_card(src, p_h, h_s0, max(1.8, min(3.4, h_ch["t1"] - h_s0)), crop, ov_h, d_h, box=HOOK_BOX, pan_zoom=True,
                     grade="eq=contrast=1.06:brightness=0.01:saturation=1.06")
        sh0, _ = _add(p_h)
        voices.append((sh0 + 0.12, tts["hook"]))
        sfx_ev.append(("chime", sh0 + 0.05))

        for i, ch in enumerate(plan["chapters"]):
            ov_c = tmp / f"ov_c{i}.png"
            _ov_chapter(ov_c, i, plan["headline"], ch["label"], ch["card_title"], ch["card_note"], ui, theme=th, channel_id=channel_id)
            p_c = tmp / f"seg_c{i}.mp4"
            d_c = max(5.6, tts[f"c{i}"]["dur"] + 0.48)
            df._seg_card(src, p_c, ch["t0"], max(1.5, ch["t1"] - ch["t0"]), crop, ov_c, d_c, box=MEDIA_BOX, pan_zoom=True,
                         grade="eq=contrast=1.06:brightness=0.01:saturation=1.06")
            sc0, _ = _add(p_c)
            voices.append((sc0 + 0.12, tts[f"c{i}"]))
            sfx_ev.append(("whoosh", max(0.0, sc0 - 0.08)))
            sfx_ev.append(("chime", sc0 + 0.18))

        fr_jpg = tmp / "outro_fr.jpg"
        out_ch = plan["chapters"][0]
        t_fr = min(max(0.5, (out_ch["t0"] + out_ch["t1"]) * 0.5), max(0.2, dur - 0.5))
        df._run([df._bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{t_fr:.2f}", "-i", src, "-frames:v", "1", "-q:v", "2", str(fr_jpg)], timeout=30)
        outro_jpg = tmp / "outro_card.jpg"
        _make_outro(outro_jpg, fr_jpg, crop, plan["stat_big"], ui, theme=th, channel_id=channel_id)
        p_o = tmp / "seg_outro.mp4"
        d_o = max(4.5, tts["outro"]["dur"] + 0.50)
        df._seg_outro(outro_jpg, p_o, d_o)
        so0, _ = _add(p_o)
        voices.append((so0 + 0.15, tts["outro"]))
        sfx_ev.append(("whoosh", max(0.0, so0 - 0.08)))

        total_dur = cur_t
        lst = tmp / "concat.txt"
        lst.write_text("".join(f"file '{str(s).replace(chr(92), '/')}'\n" for s in segs), encoding="utf-8")
        merged = tmp / "merged.mp4"
        df._run([df._bin("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(merged)])

        n_tot = int((total_dur + 0.35) * SR)
        vbuf = np.zeros((n_tot, 2), dtype=np.float32)
        duck = np.ones(n_tot, dtype=np.float32)
        for off, info in voices:
            clip = df._read_wav(Path(info["wav"]))
            df._mix_in(vbuf, clip, off, gain=1.08)
            duck[max(0, int((off - 0.08) * SR)) : min(n_tot, int((off + len(clip) / SR + 0.12) * SR))] = 0.28
        k_d = np.ones(int(0.08 * SR), dtype=np.float32); k_d /= k_d.sum()
        bed = _make_doku_bed(n_tot / SR, seed + channel_id * 7)
        m_len = min(n_tot, len(bed))
        bed = bed[:m_len] * (np.convolve(duck, k_d, mode="same")[:m_len, None] * 0.55)
        sbuf = np.zeros((n_tot, 2), dtype=np.float32)
        for kind, ts in sfx_ev:
            df._mix_in(sbuf, _sfx_chime() if kind == "chime" else df._sfx_whoosh(0.30, seed), ts, gain=0.52)
        mix_wav = tmp / "mix.wav"
        df._write_wav(mix_wav, vbuf[:m_len] + bed + sbuf[:m_len])
        cap_mov = _render_editorial_captions(voices, total_dur, tmp, th)

        bar_hex = f"0x{th['accent'][0]:02x}{th['accent'][1]:02x}{th['accent'][2]:02x}"
        out_p = Path(out); out_p.parent.mkdir(parents=True, exist_ok=True)
        v_fc = (
            f"[0:v][1:v]overlay=0:1510:shortest=1,"
            f"drawbox=x=0:y=0:w={W}:h=10:color=0x000000@0.20:t=fill,"
            f"drawbox=x=0:y=0:w='min({W},max(2,{W}*t/{total_dur:.3f}))':h=10:color={bar_hex}@1.0:t=fill[vout]"
        )
        df._run([
            df._bin("ffmpeg"), "-v", "error", "-y", *df._fthreads(),
            "-i", str(merged), "-i", str(cap_mov), "-i", str(mix_wav),
            "-filter_complex", v_fc, "-map", "[vout]", "-map", "2:a",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=9",
            *df._venc(), "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", str(SR),
            "-movflags", "+faststart", "-shortest", str(out_p),
        ])

    _, _, final_dur = df.probe_video(str(out))
    if min_total and final_dur < min_total:
        Path(out).unlink(missing_ok=True)
        raise ValueError(f"video doku_brief dựng {final_dur:.1f}s ngắn hơn yêu cầu {min_total:.0f}s")
    return {"genre": "doku_brief", "mode": "doku", "theme": th["name"], "duration": final_dur, "segments": len(segs), "voice": voice}
