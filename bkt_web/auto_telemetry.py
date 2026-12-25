"""Công thức edit Auto Motorsport Telemetry (Cockpit HUD / Showroom Xe Cộ) cho kênh AUTO_DE & AUTO_GB.

Khác biệt 100% về thị giác so với Police (Bodycam) & Doku (Tạp chí giấy sáng):
  - Lưới nền Carbon + vát chéo 18° kiểu giải đua Motorsport + font cô đặc DIN Condensed / Impact.
  - 10 bộ màu Livery xe đua riêng theo `channel_id` (McLaren Papaya, Petronas Teal, BMW M, Aston BRG, Ferrari, Porsche Chalk sáng...).
  - Khung màn hình buồng lái cắt vát 4 góc 45° (chamfered cockpit viewport) + dải đèn LED RPM 12 nấc kiểu vô-lăng F1.
  - Bảng đồng hồ 3 ô thông số (3-Cell Telemetry Grid) dưới màn hình + thanh đo điểm Carwow (`FLOP <-> TOP`) ở Outro.
  - Nhạc nền Motorsport Electro-Drive 122 BPM + SFX rev/whoosh + phụ đề viền chéo (-14 LUFS).
"""
from __future__ import annotations

import base64
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from bkt_web import dashcam_forensic as df
from bkt_web import doku_brief as db

W, H, FPS, SR = df.W, df.H, df.FPS, df.SR
COCKPIT_BOX = (44, 504, 992, 646)

# 10 bộ màu Motorsport Livery riêng theo từng channel_id (mỗi acc 1 màu đồng nhất!)
AUTO_THEMES: List[Dict[str, Any]] = [
    {"name": "mclaren_papaya", "bg": (16, 18, 22), "cell": (26, 30, 38, 250), "a1": (255, 107, 0, 255), "a2": (56, 189, 248, 255), "fg": (250, 250, 252, 255), "mut": (162, 170, 186, 255), "tag": "MOTORSPORT LAB"},
    {"name": "petronas_teal", "bg": (12, 17, 19), "cell": (20, 28, 32, 250), "a1": (0, 210, 190, 255), "a2": (244, 63, 94, 255), "fg": (245, 252, 252, 255), "mut": (148, 174, 176, 255), "tag": "TURBO TELEMETRY"},
    {"name": "bmw_m_cyan", "bg": (18, 21, 28), "cell": (28, 33, 44, 250), "a1": (0, 160, 233, 255), "a2": (225, 6, 0, 255), "fg": (248, 250, 255, 255), "mut": (160, 172, 194, 255), "tag": "M-POWER CHECK"},
    {"name": "aston_brg", "bg": (9, 30, 24), "cell": (16, 44, 36, 250), "a1": (200, 245, 38, 255), "a2": (248, 250, 252, 255), "fg": (245, 252, 248, 255), "mut": (152, 186, 172, 255), "tag": "GT PERFORMANCE"},
    {"name": "ferrari_rosso", "bg": (20, 14, 16), "cell": (34, 22, 25, 250), "a1": (220, 0, 0, 255), "a2": (255, 213, 0, 255), "fg": (255, 248, 248, 255), "mut": (192, 164, 168, 255), "tag": "SUPERCAR SPEC"},
    {"name": "porsche_chalk", "bg": (236, 235, 230), "cell": (255, 255, 255, 252), "a1": (213, 0, 28, 255), "a2": (20, 22, 26, 255), "fg": (20, 22, 26, 255), "mut": (96, 98, 106, 255), "tag": "SHOWROOM SPEC"},
    {"name": "lambo_lime", "bg": (16, 19, 16), "cell": (26, 31, 26, 250), "a1": (163, 230, 53, 255), "a2": (250, 204, 21, 255), "fg": (248, 252, 244, 255), "mut": (162, 178, 158, 255), "tag": "HYPERCAR LAB"},
    {"name": "gulf_heritage", "bg": (16, 22, 32), "cell": (24, 34, 48, 250), "a1": (56, 189, 248, 255), "a2": (251, 146, 60, 255), "fg": (246, 250, 255, 255), "mut": (154, 176, 200, 255), "tag": "LE MANS TECH"},
    {"name": "audi_crimson", "bg": (24, 26, 31), "cell": (36, 40, 48, 250), "a1": (225, 29, 72, 255), "a2": (226, 232, 240, 255), "fg": (250, 250, 252, 255), "mut": (168, 174, 188, 255), "tag": "QUATTRO CHECK"},
    {"name": "gt_gold", "bg": (18, 18, 20), "cell": (30, 30, 34, 250), "a1": (245, 158, 11, 255), "a2": (56, 189, 248, 255), "fg": (252, 250, 244, 255), "mut": (176, 172, 162, 255), "tag": "AUTO GARAGE"},
]


def pick_theme(channel_id: int = 0) -> Dict[str, Any]:
    return AUTO_THEMES[abs(int(channel_id or 0)) % len(AUTO_THEMES)]


def _cond_font(size: int) -> ImageFont.FreeTypeFont:
    for p in (
        "C:/Windows/Fonts/impact.ttf",
        "C:/Windows/Fonts/bahnschrift.ttf",
        "/System/Library/Fonts/Supplemental/DIN Condensed Bold.ttf",
        "/System/Library/Fonts/Supplemental/Impact.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSansNarrow-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return df._font(True, size)


def _fit_cond(text: str, max_w: int, max_size: int) -> ImageFont.FreeTypeFont:
    dr = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    for sz in range(max_size, 24, -2):
        f = _cond_font(sz)
        bb = dr.textbbox((0, 0), text, font=f)
        if (bb[2] - bb[0]) <= max_w:
            return f
    return _cond_font(24)


_UI = {
    "de": {
        "hook_tag": "TECHNIK-CHECK",
        "hook_sub": "SCHAU AUF DIESES DETAIL",
        "phases": ("01 DESIGN", "02 TECHNIK", "03 URTEIL"),
        "c_lbls": ("PHASE", "KEY SPEC", "FAKT"),
        "out_h1": "GENIAL ODER ÜBERTRIEBEN?",
        "out_sub": "DEIN AUTO-URTEIL ZÄHLT",
        "flop": "FLOP",
        "top": "TOP!",
        "out_bot": "SCHREIB TOP ODER FLOP IN DIE KOMMENTARE!",
        "tts_out": "Genial gebaut oder völlig übertrieben? Schreib Top oder Flop in die Kommentare.",
    },
    "en": {
        "hook_tag": "SPEC CHECK",
        "hook_sub": "LOOK CLOSELY AT THIS ENGINEERING",
        "phases": ("01 LOOK", "02 SPECS", "03 VERDICT"),
        "c_lbls": ("STAGE", "KEY SPEC", "FACT"),
        "out_h1": "GENIUS OR OVERKILL?",
        "out_sub": "DROP YOUR VERDICT BELOW",
        "flop": "PASS",
        "top": "BUY!",
        "out_bot": "COMMENT GENIUS OR OVERKILL BELOW!",
        "tts_out": "Genius engineering or total overkill? Drop your verdict in the comments.",
    },
}


def _chamfer_pts(x0: int, y0: int, x1: int, y1: int, c: int = 34) -> List[Tuple[int, int]]:
    return [(x0 + c, y0), (x1 - c, y0), (x1, y0 + c), (x1, y1 - c), (x1 - c, y1), (x0 + c, y1), (x0, y1 - c), (x0, y0 + c)]


def _draw_skew_badge(dr: ImageDraw.ImageDraw, x: int, y: int, w: int, h: int, fill, skew: int = 18):
    dr.polygon([(x + skew, y), (x + w + skew, y), (x + w, y + h), (x, y + h)], fill=fill)


def _draw_rpm_strip(dr: ImageDraw.ImageDraw, y0: int, lit: int, th: Dict[str, Any]):
    """Dải 12 đèn LED RPM kiểu vô-lăng F1 sáng dần theo tiến trình video."""
    n = 12
    gap = 10
    total_w = W - 88
    bw = (total_w - gap * (n - 1)) // n
    for i in range(n):
        x0 = 44 + i * (bw + gap)
        if i < lit:
            col = (239, 68, 68, 255) if i >= 9 else (th["a1"] if i >= 4 else th["a2"])
        else:
            col = (60, 66, 78, 120)
        dr.polygon([(x0 + 6, y0), (x0 + bw + 6, y0), (x0 + bw, y0 + 18), (x0, y0 + 18)], fill=col)


def _cockpit_canvas(hole: Optional[Tuple[int, int, int, int]], th: Dict[str, Any], channel_id: int, lit_leds: int) -> Tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (W, H), (*th["bg"], 255))
    dr = ImageDraw.Draw(img)
    # Đường vát chéo carbon nhẹ ở nền (tạo texture thể thao không tốn CPU)
    is_light = sum(th["bg"]) > 400
    r0, g0, b0 = th["bg"]
    d = -10 if is_light else 10
    stripe_c = (max(0, min(255, r0 + d)), max(0, min(255, g0 + d)), max(0, min(255, b0 + d)), 255)
    for k in range(-H, W + H, 64):
        dr.line([(k, 0), (k + H // 2, H)], fill=stripe_c, width=14)

    # Dải sọc đua vát chéo 2 màu góc trên cùng
    dr.polygon([(0, 0), (W, 0), (W, 14), (0, 14)], fill=th["a1"])
    dr.polygon([(W - 280, 0), (W - 200, 0), (W - 245, 84), (W - 325, 84)], fill=th["a1"])
    dr.polygon([(W - 185, 0), (W - 135, 0), (W - 180, 84), (W - 230, 84)], fill=th["a2"])

    # Header vát chéo Motorsport
    _draw_skew_badge(dr, 44, 162, 320, 46, th["a1"])
    tag_fg = (14, 16, 20, 255) if sum(th["a1"][:3]) > 440 else (255, 255, 255, 255)
    df._center_text(dr, 212, 174, f"{th['tag']} #{channel_id or 1:02d}", _cond_font(28), tag_fg)
    _draw_rpm_strip(dr, 448, lit_leds, th)

    if hole:
        x0, y0, x1, y1 = hole
        # Đục lỗ đa giác cắt vát 4 góc 45° kiểu màn hình buồng lái
        mask = Image.new("L", (W, H), 255)
        ImageDraw.Draw(mask).polygon(_chamfer_pts(x0, y0, x1, y1, c=34), fill=0)
        r, g, b, a = img.split()
        img = Image.merge("RGBA", (r, g, b, Image.fromarray(np.minimum(np.asarray(a), np.asarray(mask)))))
        dr = ImageDraw.Draw(img)
        dr.polygon(_chamfer_pts(x0 - 3, y0 - 3, x1 + 3, y1 + 3, c=36), outline=th["a1"], width=5)
        # Vạch nhấn góc trên trái / dưới phải
        dr.line([(x0 + 36, y0 - 3), (x0 + 210, y0 - 3)], fill=th["a2"], width=7)
        dr.line([(x1 - 210, y1 + 3), (x1 - 36, y1 + 3)], fill=th["a2"], width=7)
    return img, dr


def _ov_hook(path: Path, headline: str, stat_big: str, ui: Dict[str, Any], th: Dict[str, Any], channel_id: int):
    bx, by, bw, bh = COCKPIT_BOX
    img, dr = _cockpit_canvas((bx, by, bx + bw, by + bh), th, channel_id, lit_leds=4)
    hl = df._cut_words(headline.upper(), 26)
    dr.text((48, 224), hl, font=_fit_cond(hl, 984, 88), fill=th["fg"])
    dr.text((48, 336), ui["hook_sub"], font=df._font(True, 28), fill=th["a1"])

    # Băng thông số vát chéo bên dưới
    y0, y1 = by + bh + 38, by + bh + 210
    dr.polygon(_chamfer_pts(44, y0, W - 44, y1, c=24), fill=th["cell"], outline=th["a1"], width=3)
    _draw_skew_badge(dr, 74, y0 + 22, 230, 38, th["a2"])
    sub_fg = (14, 16, 20, 255) if sum(th["a2"][:3]) > 460 else (255, 255, 255, 255)
    df._center_text(dr, 196, y0 + 28, ui["hook_tag"], _cond_font(26), sub_fg)
    dr.text((78, y0 + 78), stat_big.upper(), font=_fit_cond(stat_big.upper(), 900, 74), fill=th["a1"])
    img.save(path)


def _ov_chapter(path: Path, ch_idx: int, headline: str, label: str, stat_big: str, note: str, ui: Dict[str, Any], th: Dict[str, Any], channel_id: int):
    bx, by, bw, bh = COCKPIT_BOX
    lit = {0: 5, 1: 9, 2: 12}[ch_idx]
    img, dr = _cockpit_canvas((bx, by, bx + bw, by + bh), th, channel_id, lit_leds=lit)
    hl = df._cut_words(headline.upper(), 26)
    dr.text((48, 222), hl, font=_fit_cond(hl, 984, 78), fill=th["fg"])

    # Thanh bước Motorsport nghiêng
    y_st = 336
    cw = 312
    for i, ph in enumerate(ui["phases"]):
        x0 = 44 + i * (cw + 16)
        cur = i == ch_idx
        fill = th["a1"] if cur else th["cell"]
        fg = ((14, 16, 20, 255) if sum(th["a1"][:3]) > 440 else (255, 255, 255, 255)) if cur else th["mut"]
        _draw_skew_badge(dr, x0, y_st, cw - 12, 48, fill, skew=14)
        df._center_text(dr, x0 + cw // 2, y_st + 12, ph, _cond_font(31), fg)

    # Nhãn góc trên trong khung buồng lái
    _draw_skew_badge(dr, bx + 28, by + 22, 260, 42, (12, 14, 18, 220), skew=12)
    df._center_text(dr, bx + 164, by + 32, df._cut_words(label.upper(), 18), _cond_font(27), th["a1"])

    # Bảng đồng hồ 3 ô thông số (3-Cell Telemetry Grid) bên dưới màn hình
    y0, y1 = by + bh + 34, by + bh + 244
    # Ô 1 trái (số giai đoạn) | Ô 2 giữa (Spec lớn) | Ô 3 dưới ghi chú kỹ thuật
    dr.polygon(_chamfer_pts(44, y0, 274, y1, c=20), fill=th["a1"])
    t1_fg = (14, 16, 20, 255) if sum(th["a1"][:3]) > 460 else (255, 255, 255, 255)
    df._center_text(dr, 159, y0 + 22, ui["c_lbls"][0], _cond_font(26), t1_fg)
    df._center_text(dr, 159, y0 + 62, f"0{ch_idx + 1}", _cond_font(104), t1_fg)

    dr.polygon(_chamfer_pts(292, y0, W - 44, y1, c=20), fill=th["cell"], outline=th["a1"], width=3)
    dr.text((324, y0 + 20), f"{ui['c_lbls'][1]}  //  {label[:18]}", font=_cond_font(26), fill=th["a2"])
    sb = df._cut_words(stat_big.upper(), 26)
    dr.text((324, y0 + 58), sb, font=_fit_cond(sb, 680, 62), fill=th["fg"])
    dr.line([(324, y0 + 134), (W - 76, y0 + 134)], fill=th["a1"], width=2)
    dr.text((324, y0 + 148), df._cut_words(note, 46), font=df._fit_font(df._cut_words(note, 46), 680, 25, heavy=False), fill=th["mut"])
    img.save(path)


def _make_outro(path: Path, frame_jpg: Path, crop, stat_big: str, ui: Dict[str, Any], th: Dict[str, Any], channel_id: int):
    img, dr = _cockpit_canvas(None, th, channel_id, lit_leds=12)
    dr.text((48, 224), ui["out_h1"], font=_fit_cond(ui["out_h1"], 984, 78), fill=th["fg"])
    dr.text((48, 322), ui["out_sub"], font=df._font(True, 30), fill=th["a1"])

    # Ảnh xe cắt vát 4 góc
    x0, y0, pw, ph = 44, 494, 992, 540
    im = ImageOps.fit(Image.open(frame_jpg).crop((crop[0], crop[1], crop[0] + crop[2], crop[1] + crop[3])), (pw, ph), method=Image.Resampling.LANCZOS)
    mask = Image.new("L", (pw, ph), 0)
    ImageDraw.Draw(mask).polygon(_chamfer_pts(0, 0, pw, ph, c=34), fill=255)
    img.paste(im, (x0, y0), mask)
    dr.polygon(_chamfer_pts(x0 - 2, y0 - 2, x0 + pw + 2, y0 + ph + 2, c=36), outline=th["a1"], width=5)
    _draw_skew_badge(dr, x0 + 26, y0 + 22, 340, 48, th["a1"], skew=16)
    fg_b = (14, 16, 20, 255) if sum(th["a1"][:3]) > 460 else (255, 255, 255, 255)
    df._center_text(dr, x0 + 204, y0 + 28, stat_big[:20].upper(), _cond_font(34), fg_b)

    # Thanh đo Verdict kiểu Carwow / Top Gear (FLOP ◀ ▓▓▓▓▓▓▓▓░░ ▶ TOP)
    vy = 1094
    dr.polygon(_chamfer_pts(44, vy, W - 44, vy + 226, c=24), fill=th["cell"], outline=th["a1"], width=3)
    _draw_skew_badge(dr, 74, vy + 28, 210, 68, (220, 38, 38, 255), skew=14)
    df._center_text(dr, 186, vy + 40, ui["flop"], _cond_font(44), (255, 255, 255, 255))
    _draw_skew_badge(dr, W - 304, vy + 28, 210, 68, (16, 185, 129, 255), skew=14)
    df._center_text(dr, W - 192, vy + 40, ui["top"], _cond_font(44), (255, 255, 255, 255))
    # 10 vạch đồng hồ giữa FLOP và TOP
    for i in range(10):
        bx_i = 326 + i * 44
        col_i = (220, 38, 38, 255) if i < 3 else (th["a1"] if i < 7 else (16, 185, 129, 255))
        dr.polygon([(bx_i + 6, vy + 42), (bx_i + 34, vy + 42), (bx_i + 28, vy + 82), (bx_i, vy + 82)], fill=col_i)
    df._center_text(dr, W // 2, vy + 140, ui["out_bot"], _fit_cond(ui["out_bot"], 920, 42), th["fg"])
    img.convert("RGB").save(path, quality=94)


def _make_drive_bed(dur: float, seed: int) -> np.ndarray:
    """Nhạc Motorsport Electro-Drive 122 BPM (bass synth nhịp gấp, khác hoàn toàn Police & Doku)."""
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float32) / SR
    step_s = 60.0 / (120.0 + (seed % 8)) / 2.0
    roots = [55.0, 61.74, 65.41, 73.42]
    r0 = roots[seed % len(roots)]
    seq = [r0, r0, r0 * 1.189, r0, r0 * 1.335, r0, r0 * 1.498, r0 * 1.189]
    mono = np.zeros(n, dtype=np.float32)
    for i in range(int(dur / step_s) + 1):
        i0 = int(i * step_s * SR)
        if i0 >= n:
            break
        ln = min(n - i0, int(step_s * 0.92 * SR))
        tt = np.arange(ln, dtype=np.float32) / SR
        f = seq[i % len(seq)]
        # Saw-ish synth bass + subtle kick on even beats
        bass = (np.sin(2 * np.pi * f * tt) + 0.35 * np.sin(4 * np.pi * f * tt) + 0.15 * np.sin(6 * np.pi * f * tt)) * np.exp(-tt * 7.5) * 0.085
        if i % 2 == 0:
            kf = 54.0 + 75.0 * np.exp(-tt * 34.0)
            bass += np.sin(2 * np.pi * np.cumsum(kf) / SR) * np.exp(-tt * 16.0) * 0.10
        mono[i0 : i0 + ln] += bass
    env = np.minimum(1.0, t / 0.45) * np.minimum(1.0, np.maximum(0.0, (dur - t) / 0.6))
    return np.column_stack([mono * env, mono * env])


def _plan_auto_script(src: str, crop, dur: float, title: str, transcript: str, lang: str, tmp: Path) -> Dict[str, Any]:
    raw_ct = df._clean_title(title)
    ct = raw_ct if lang == "en" else ("" if df._is_english_title(raw_ct) else raw_ct)
    real_stat = db._extract_real_stat(f"{title} {transcript}", lang, "auto")
    if os.environ.get("TOKMATRIX_FORENSIC_VISION", "1") != "0":
        try:
            win_start = 0.3
            win_end = min(dur - 0.4, 42.0)
            grid = df._build_vision_grid(src, [(win_start, max(win_start + 3.0, win_end))], [crop], tmp / "auto_grid.jpg", tmp)
            lang_lbl = "British English" if lang == "en" else "German"
            prompt = (
                f"You are a Top Gear / Carwow-style {lang_lbl} automotive shorts editor.\n"
                f"Video duration: {dur:.1f}s. Title: {title or 'n/a'}\n"
                f"Transcript: {(transcript or '').strip()[:1800] or '(none)'}\n\n"
                "LOOK AT the attached visual grid. Write a sharp, punchy 3-stage automotive spec breakdown in "
                f"{lang_lbl} (NO emojis, NO hashtags, NEVER invent specs/HP/prices not in the title/transcript/visuals):\n"
                "- headline (<=24 chars ALL CAPS, punchy car hook)\n"
                "- hook_say (<=14 words, intriguing car hook)\n"
                "- stat_big (<=18 chars ALL CAPS: real standout detail/number from source, e.g. 'ALLES 2X VERBAUT' or '650 PS')\n"
                "- chapters: array of EXACTLY 3 objects: "
                '{"t0": sec, "t1": sec, "label": "<=16 chars", "card_title": "<=22 chars", "card_note": "<=42 chars", "say": "<=16 words"}\n'
                "VISUAL RULE: Pick t0..t1 strictly on clear vehicle/engine/cockpit shots (avoid blank blue/black transition screens).\n"
                f"Keep all t0/t1 inside [{win_start:.1f}, {win_end:.1f}] with t1 - t0 >= 2.0s.\n"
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
                    a = max(0.2, min(dur - 2.2, float(ch.get("t0", idx * (dur / 3.5)))))
                    b = max(a + 2.0, min(dur - 0.2, float(ch.get("t1", a + 4.5))))
                    chs.append({
                        "t0": round(a, 2), "t1": round(b, 2),
                        "label": df._cut_words(str(ch.get("label") or f"SPEC 0{idx+1}").upper(), 18),
                        "card_title": df._cut_words(str(ch.get("card_title") or real_stat).upper(), 24),
                        "card_note": df._cut_words(str(ch.get("card_note") or ""), 44),
                        "say": df._short_words(str(ch.get("say") or "").strip(), 16),
                    })
                if all(c["say"] for c in chs) and str(ans.get("hook_say") or "").strip():
                    return {
                        "headline": df._cut_words(str(ans.get("headline") or ct or real_stat).upper(), 24),
                        "hook_say": df._short_words(str(ans["hook_say"]).strip(), 15),
                        "stat_big": df._cut_words(str(ans.get("stat_big") or real_stat).upper(), 20),
                        "chapters": chs,
                        "planner": "gemini",
                    }
        except Exception as e:
            print(f"[auto_telemetry] Vision fallback: {str(e)[:140]}", flush=True)

    sents = [s for _, s in df._extract_scene_sentences(transcript, 0.0, dur, dur=dur)]
    t_step = max(2.2, (min(dur, 38.0) - 0.8) / 3.0)
    hl = df._cut_words(ct.upper(), 24) if len(ct) >= 6 else ("AUTO SPEC CHECK" if lang == "en" else "AUTO DETAIL-CHECK")
    hook = df._short_words(
        f"{ct}. Look at this clever engineering detail." if lang == "en" else f"{ct}. Schau dir dieses geniale Detail genauer an.", 14,
    )
    defs = (
        [("EXTERIOR", real_stat, "First look at the standout feature.", "At first glance this looks classic, until you spot the hidden engineering."),
         ("TECH", "ENGINEERING", "Built for real-world reliability.", "Look under the surface and you see why engineers built it this way."),
         ("VERDICT", "GENIUS?", "Rare detail you almost never see today.", "Would you want this feature on modern cars today?")]
        if lang == "en"
        else [("DESIGN", real_stat, "Erster Blick auf das besondere Detail.", "Auf den ersten Blick wirkt alles klassisch, doch im Inneren steckt ein Trick."),
              ("TECHNIK", "BAUWEISE", "Durchdachte Technik bis ins Detail.", "Erst beim Blick unter die Haube erkennt man die clevere Idee."),
              ("URTEIL", "GENIAL?", "So baut heute fast niemand mehr Autos.", "Genau dieses Detail macht das Fahrzeug bis heute legendär.")]
    )
    chs = []
    for i, (lbl, ctitle, cnote, dsay) in enumerate(defs):
        a = round(0.4 + i * t_step, 2)
        b = round(min(dur - 0.2, a + max(2.2, t_step - 0.3)), 2)
        chs.append({"t0": a, "t1": b, "label": lbl, "card_title": ctitle, "card_note": cnote, "say": df._short_words(sents[i], 16) if i < len(sents) else dsay})
    return {"headline": hl, "hook_say": hook, "stat_big": real_stat, "chapters": chs, "planner": "fallback"}


def make_auto_telemetry(
    sources: List[Dict[str, Any]],
    out: str,
    country: str = "DE",
    channel_id: int = 0,
    min_total: float = 0.0,
    seed: int = 1,
) -> Dict[str, Any]:
    """Dựng 1 video Motorsport Telemetry Cockpit HUD (~26-34s CHƯA BKT, mỗi channel_id 1 bộ livery xe đua)."""
    from bkt_web import transform_script
    valid = [s for s in (sources or []) if s.get("path") and Path(str(s["path"])).is_file()]
    if not valid:
        raise ValueError("Thiếu file video nguồn hợp lệ cho auto_telemetry")
    src = str(valid[0]["path"])
    title = str(valid[0].get("title") or "")
    transcript = str(valid[0].get("transcript") or "")
    lang = df._lang_of(country or "DE")
    ui = _UI[lang]
    th = pick_theme(channel_id)
    voice = transform_script.voice_for(country or "DE", channel_id or 0)

    with tempfile.TemporaryDirectory(prefix="auto_tel_") as td:
        tmp = Path(td)
        sw, sh, dur = df.probe_video(src)
        crop = df.detect_clean_crop(src, tmp, 0.0, min(dur, 28.0))
        if sh > sw and crop[3] >= sh * 0.45:
            dx, dy = df._even(crop[2] * 0.03), df._even(crop[3] * 0.04)
            if crop[2] - 2 * dx >= 480 and crop[3] - 2 * dy >= 360:
                crop = (crop[0] + dx, crop[1] + dy, df._even(crop[2] - 2 * dx), df._even(crop[3] - 2 * dy))

        plan = _plan_auto_script(src, crop, dur, title, transcript, lang, tmp)
        print(f"[auto_telemetry] ({lang}/{th['name']}/{plan['planner']}): hl={plan['headline']!r} stat={plan['stat_big']!r}", flush=True)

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
        _ov_hook(ov_h, plan["headline"], plan["stat_big"], ui, th, channel_id)
        p_h = tmp / "seg_hook.mp4"
        d_h = max(3.6, tts["hook"]["dur"] + 0.42)
        h_ch = plan["chapters"][0]
        df._seg_card(src, p_h, h_ch["t0"], max(1.8, min(3.4, h_ch["t1"] - h_ch["t0"])), crop, ov_h, d_h, box=COCKPIT_BOX, pan_zoom=True,
                     grade="eq=contrast=1.10:brightness=0.01:saturation=1.12,unsharp=5:5:0.7:3:3:0.0")
        sh0, _ = _add(p_h)
        voices.append((sh0 + 0.10, tts["hook"]))
        sfx_ev.append(("whoosh", 0.05))

        for i, ch in enumerate(plan["chapters"]):
            ov_c = tmp / f"ov_c{i}.png"
            _ov_chapter(ov_c, i, plan["headline"], ch["label"], ch["card_title"], ch["card_note"], ui, th, channel_id)
            p_c = tmp / f"seg_c{i}.mp4"
            d_c = max(5.4, tts[f"c{i}"]["dur"] + 0.45)
            df._seg_card(src, p_c, ch["t0"], max(1.5, ch["t1"] - ch["t0"]), crop, ov_c, d_c, box=COCKPIT_BOX, pan_zoom=True,
                         grade="eq=contrast=1.10:brightness=0.01:saturation=1.12,unsharp=5:5:0.7:3:3:0.0")
            sc0, _ = _add(p_c)
            voices.append((sc0 + 0.10, tts[f"c{i}"]))
            sfx_ev.append(("whoosh", max(0.0, sc0 - 0.06)))

        fr_jpg = tmp / "outro_fr.jpg"
        out_ch = plan["chapters"][-1]
        t_fr = min(max(0.5, (out_ch["t0"] + out_ch["t1"]) * 0.5), max(0.2, dur - 0.5))
        df._run([df._bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{t_fr:.2f}", "-i", src, "-frames:v", "1", "-q:v", "2", str(fr_jpg)], timeout=30)
        outro_jpg = tmp / "outro_card.jpg"
        _make_outro(outro_jpg, fr_jpg, crop, plan["stat_big"], ui, th, channel_id)
        p_o = tmp / "seg_outro.mp4"
        d_o = max(4.5, tts["outro"]["dur"] + 0.48)
        df._seg_outro(outro_jpg, p_o, d_o)
        so0, _ = _add(p_o)
        voices.append((so0 + 0.12, tts["outro"]))
        sfx_ev.append(("whoosh", max(0.0, so0 - 0.06)))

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
        bed = _make_drive_bed(n_tot / SR, seed + channel_id * 11)
        m_len = min(n_tot, len(bed))
        bed = bed[:m_len] * (np.convolve(duck, k_d, mode="same")[:m_len, None] * 0.56)
        sbuf = np.zeros((n_tot, 2), dtype=np.float32)
        for _, ts in sfx_ev:
            df._mix_in(sbuf, df._sfx_whoosh(0.28, seed), ts, gain=0.58)
        mix_wav = tmp / "mix.wav"
        df._write_wav(mix_wav, vbuf[:m_len] + bed + sbuf[:m_len])
        # Phụ đề đồng bộ màu livery riêng của kênh
        cap_th = {
            "cap_bg": (14, 16, 20, 242),
            "cap_fg": (255, 255, 255, 255),
            "accent": th["a1"],
        }
        cap_mov = db._render_editorial_captions(voices, total_dur, tmp, cap_th)

        bar_hex = f"0x{th['a1'][0]:02x}{th['a1'][1]:02x}{th['a1'][2]:02x}"
        out_p = Path(out); out_p.parent.mkdir(parents=True, exist_ok=True)
        v_fc = (
            f"[0:v][1:v]overlay=0:1510:shortest=1,"
            f"drawbox=x=0:y=0:w={W}:h=10:color=0x000000@0.35:t=fill,"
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
        raise ValueError(f"video auto_telemetry dựng {final_dur:.1f}s ngắn hơn yêu cầu {min_total:.0f}s")
    return {"genre": "auto_telemetry", "theme": th["name"], "duration": final_dur, "segments": len(segs), "voice": voice}
