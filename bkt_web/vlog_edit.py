"""Edit kiểu Pop-Variety / Comic Diary cho VLOG_KR, COMEDY_JP, GAMESHOW_JP (giữ lời thoại + phản ứng thật).

Khác biệt 100% về thị giác so với Police (Bodycam), Doku (Tạp chí Serif), Auto (Cockpit Carbon), Cooking & DIY:
  - Nền Pop/Pastel tươi + viền truyện tranh nét mực dày (thick comic ink border + offset shadow) + chấm halftone góc.
  - 10 bảng màu Variety riêng theo `channel_id` (mỗi acc 1 màu đồng nhất, không đụng nhau).
  - Giữ khung video lớn 992x1180 biểu cảm rõ mặt; cắt sạch dải phụ đề cháy sẵn của nguồn theo Gemini Vision.
  - Mở đầu 1s nhá cú lật + đứng hình sticker truyện tranh -> toàn bộ clip gốc kèm sticker lật trạng thái
    (Trước cú lật -> 반전 폭발 / PLOT TWIST), zoom + rung ở khoảnh khắc buồn cười nhất, phụ đề bong bóng thoại CJK sắc nét
    -> Outro bong bóng hỏi bình luận kéo tương tác. Giữ nguyên 100% âm thanh gốc (không đổi pitch, không chèn SFX tổng hợp) + -14 LUFS.
"""
from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from bkt_web import cooking_card as cc
from bkt_web import transform_edit as te

W, H, FPS = 1080, 1920, 30
TEASE_FREEZE, END_HOLD = 0.9, 1.8
FRAME_BOX = (44, 296, 992, 1180)  # Khung dọc lớn để giữ trọn biểu cảm hài

QUESTION = {"ko": "여러분은 어느 쪽?", "en": "Which one are you?", "de": "Wer bist du?", "ja": "あなたはどっち？"}
CTA = {"ko": "댓글로 알려줘요!", "en": "Tell me in the comments!", "de": "Schreib's in die Kommentare!", "ja": "コメントで教えて！"}
HOOK2 = {"ko": "끝까지 보면 빵 터짐", "en": "Wait for the end", "de": "Warte aufs Ende", "ja": "最後まで見て"}
BADGE_TAG = {"ko": "웃긴 일상", "ja": "爆笑バラエティ", "de": "COMEDY VLOG", "en": "COMEDY VLOG"}
DEFAULT_LBL_A = {"ko": "평화로운 일상", "ja": "普段の様子", "de": "DAVOR", "en": "BEFORE"}
DEFAULT_LBL_B = {"ko": "반전 폭발!", "ja": "まさかの展開!", "de": "PLOT TWIST!", "en": "PLOT TWIST!"}

# 10 bảng màu Pop-Variety / Comic Diary riêng theo từng channel_id (mỗi acc 1 màu đồng nhất)
VLOG_THEMES: List[Dict[str, Any]] = [
    {"name": "seoul_butter", "bg": (255, 243, 196), "dot": (245, 218, 130, 255), "ink": (24, 20, 28, 255), "a1": (255, 77, 109, 255), "a2": (37, 99, 235, 255), "pop": (253, 224, 71, 255), "bubble": (255, 255, 255, 252)},
    {"name": "mint_pop", "bg": (216, 248, 236), "dot": (167, 234, 210, 255), "ink": (20, 24, 28, 255), "a1": (236, 72, 153, 255), "a2": (13, 148, 136, 255), "pop": (254, 240, 138, 255), "bubble": (255, 255, 255, 252)},
    {"name": "sky_comic", "bg": (219, 234, 254), "dot": (174, 208, 250, 255), "ink": (18, 24, 42, 255), "a1": (249, 115, 22, 255), "a2": (55, 48, 163, 255), "pop": (253, 224, 71, 255), "bubble": (255, 255, 255, 252)},
    {"name": "lavender_soda", "bg": (237, 233, 254), "dot": (208, 196, 250, 255), "ink": (26, 20, 44, 255), "a1": (124, 58, 237, 255), "a2": (132, 204, 22, 255), "pop": (254, 240, 138, 255), "bubble": (255, 255, 255, 252)},
    {"name": "peach_fizz", "bg": (255, 237, 213), "dot": (250, 208, 162, 255), "ink": (32, 22, 18, 255), "a1": (225, 29, 72, 255), "a2": (13, 148, 136, 255), "pop": (253, 224, 71, 255), "bubble": (255, 255, 255, 252)},
    {"name": "strawberry_milk", "bg": (252, 231, 243), "dot": (244, 194, 222, 255), "ink": (30, 18, 28, 255), "a1": (29, 78, 216, 255), "a2": (245, 158, 11, 255), "pop": (254, 240, 138, 255), "bubble": (255, 255, 255, 252)},
    {"name": "lemon_soda", "bg": (254, 252, 232), "dot": (242, 232, 160, 255), "ink": (22, 28, 22, 255), "a1": (5, 150, 105, 255), "a2": (219, 39, 119, 255), "pop": (253, 224, 71, 255), "bubble": (255, 255, 255, 252)},
    {"name": "retro_cyan", "bg": (207, 250, 254), "dot": (152, 232, 242, 255), "ink": (18, 28, 38, 255), "a1": (244, 63, 94, 255), "a2": (30, 41, 59, 255), "pop": (253, 224, 71, 255), "bubble": (255, 255, 255, 252)},
    {"name": "matcha_pop", "bg": (236, 252, 203), "dot": (202, 236, 144, 255), "ink": (24, 30, 18, 255), "a1": (157, 23, 77, 255), "a2": (234, 88, 12, 255), "pop": (254, 240, 138, 255), "bubble": (255, 255, 255, 252)},
    {"name": "neon_variety", "bg": (24, 19, 38), "dot": (46, 36, 74, 255), "ink": (255, 255, 255, 255), "a1": (244, 114, 182, 255), "a2": (56, 189, 248, 255), "pop": (253, 224, 71, 255), "bubble": (28, 22, 46, 248)},
]


def pick_theme(channel_id: int = 0) -> Dict[str, Any]:
    return VLOG_THEMES[abs(int(channel_id or 0)) % len(VLOG_THEMES)]


def _cjk_lang(lang: str) -> str:
    return "kr" if lang == "ko" else ("jp" if lang == "ja" else "en")


# ------------------------------------------------------------------ phụ đề

def parse_vtt(text: str) -> List[List[Any]]:
    """VTT -> [[giây vào, giây ra, câu]] (bỏ thẻ giờ từng từ, bỏ ">>", bỏ câu lặp). Mỗi câu giữ tới khi câu sau bắt đầu."""
    cues: List[List[Any]] = []
    for blk in re.split(r"\n\s*\n", text.lstrip("\ufeff").replace("\r", "")):
        m = re.search(r"(?:(\d+):)?(\d+):([\d.,]+)\s+-->\s+(?:(\d+):)?(\d+):([\d.,]+)", blk)
        if not m:
            continue
        a = int(m[1] or 0) * 3600 + int(m[2]) * 60 + float(m[3].replace(",", "."))
        b = int(m[4] or 0) * 3600 + int(m[5]) * 60 + float(m[6].replace(",", "."))
        lines = [l for l in blk[m.end():].splitlines()[1:] if l.strip() and "-->" not in l and "<" not in l]
        txt = re.sub(r"\s*(&gt;&gt;|>>)\s*", " ", " ".join(lines)).replace("&amp;", "&").strip()
        # Bỏ thẻ tự động YouTube kiểu [음악], [Music], [박수] không phải lời thoại
        if re.fullmatch(r"[\[\(][^\]\)]{1,20}[\]\)]", txt):
            continue
        if txt and b - a > 0.05 and not (cues and cues[-1][2] == txt):
            cues.append([a, b, txt])
    for i in range(len(cues) - 1):
        cues[i][1] = max(cues[i][1], cues[i + 1][0])
    return cues


def cues_from_transcript(transcript: str, dur: float) -> List[List[Any]]:
    """transform_script.read_vtt ("[giây] câu") -> cues thô (VPS không có file VTT)."""
    rows = [(float(m[1]), m[2].strip()) for m in re.finditer(r"^\[(\d+(?:\.\d+)?)\]\s*(.+)$", transcript or "", re.M) if m[2].strip()]
    return [[t, rows[i + 1][0] if i + 1 < len(rows) else dur, s] for i, (t, s) in enumerate(rows)]


def _wrap(s: str, n: int) -> str:
    """Bẻ dòng phụ đề dài (Hàn ~16 ký tự/dòng, Latin ~28)."""
    words, lines, cur = s.split(), [], ""
    for w in words:
        if cur and len(cur) + 1 + len(w) > n:
            lines.append(cur); cur = w
        else:
            cur = f"{cur} {w}".strip()
    return "\n".join(lines + [cur])[:120]


# ------------------------------------------------------------------ kế hoạch (agent) + kiểm tra

def build_prompt(lang: str, dur: float, title: str, cues: List[List[Any]]) -> str:
    tr = "\n".join(f"[{a:.1f}-{b:.1f}] {t}" for a, b, t in cues) or "(no subtitles: judge from the frames)"
    return (
        f"You edit a short funny vlog / comedy sketch ({dur:.1f}s) for TikTok in language '{lang}'. The original "
        "dialogue stays; you only pick moments and write short on-screen text. Source title: "
        f"{title!r}.\nTranscript with times:\n{tr}\nThe attached images are a timeline of frames with timestamps.\n"
        "Return ONE JSON object: {\"twist\": seconds where the punchline/twist starts, \"hit\": seconds of the single "
        "funniest visual moment (>= twist), \"hook\": headline <= 18 chars that teases without spoiling, "
        "\"label_a\": label for the part before the twist (<= 10 chars or \"\"), \"label_b\": label after the twist "
        "(<= 10 chars or \"\"), \"question\": question to viewers <= 18 chars, \"caption_band\": [top_percent, "
        "bottom_percent] of burned-in captions/logo of the source to crop away, or null}. All text in "
        f"'{lang}', no emojis, no hashtags, never invent names or facts."
    )


TWIST_WORDS = re.compile(r"하지만|그런데|근데|현실은|현실|뭐야|왜 사라|but\b|however|reality|aber\b|しかし|でも|現実")


def check_plan(p: Optional[Dict[str, Any]], dur: float, lang: str, title: str, cues: Optional[List[List[Any]]] = None) -> Dict[str, Any]:
    """Kẹp giá trị agent trả về; thiếu / hỏng thì dùng mặc định (cú lật ở 70 % clip)."""
    p = p if isinstance(p, dict) else {}
    num = lambda v, d: float(v) if isinstance(v, (int, float)) and v == v else d  # noqa: E731
    cut = lambda v, n: re.sub(r"\s+", " ", str(v or "")).strip()[:n]  # noqa: E731
    marker = next((c[0] for c in (cues or []) if c[0] >= 0.4 * dur and TWIST_WORDS.search(str(c[2]))), None)
    twist = marker if marker is not None else num(p.get("twist"), 0.7 * dur)
    twist = min(max(twist, 0.4 * dur, 0.5), max(0.6, dur - 0.6))
    hit = num(p.get("hit"), twist + 0.6)
    hit = min(hit if twist <= hit <= twist + 3.0 else twist + 0.6, max(twist, dur - 0.3))
    band = p.get("caption_band")
    top = bottom = 0.0
    if isinstance(band, (list, tuple)) and len(band) == 2 and all(isinstance(x, (int, float)) for x in band):
        b0, b1 = sorted(min(max(float(x), 0.0), 100.0) for x in band)
        if b1 <= 35:
            top = min(b1 + 5.0, 25.0)
        elif b0 >= 65:
            bottom = min(100 - b0 + 5.0, 25.0)
    return {
        "twist": round(twist, 2), "hit": round(hit, 2),
        "hook": cut(p.get("hook"), 22) or cut(title, 22) or HOOK2.get(lang, HOOK2["en"]),
        "hook2": HOOK2.get(lang, HOOK2["en"]),
        "label_a": cut(p.get("label_a"), 12), "label_b": cut(p.get("label_b"), 12),
        "question": cut(p.get("question"), 22) or QUESTION.get(lang, QUESTION["en"]),
        "cta": CTA.get(lang, CTA["en"]), "crop_top": top, "crop_bottom": bottom,
    }


def plan_with_llm(src: str, work: Path, lang: str, dur: float, title: str, cues: List[List[Any]]) -> Dict[str, Any]:
    from bkt_web import transform_script as ts
    info = ts.analyze(src, work, te.FONT)
    prompt = build_prompt(lang, dur, title, cues)
    try:
        from bkt_web import chatgpt_web
        if any(chatgpt_web._reachable(chatgpt_web.PROVIDERS[n]["cdp"]) for n in chatgpt_web.GEMINI_NAMES):
            ans = ts.ask_gemini(prompt, [info["timeline"]])
            if isinstance(ans, dict):
                return ans
    except Exception:
        pass
    from bkt_web import key_vault, xavier_meme
    api_key = key_vault.get_key("ai.gemini") or os.environ.get("GEMINI_API_KEY", "")
    if api_key and Path(info["timeline"]).is_file():
        parts = [
            {"text": prompt},
            {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(Path(info["timeline"]).read_bytes()).decode("ascii")}},
        ]
        ans = xavier_meme._call_gemini_json(parts, api_key)
        if isinstance(ans, dict):
            return ans
    raise RuntimeError("không có Gemini Web/API khả dụng")


# ------------------------------------------------------------------ Pop-Variety Comic HUD (Pillow RGBA)

def _comic_box(dr: ImageDraw.ImageDraw, xy: Tuple[int, int, int, int], fill, ink, radius: int = 24, sh: int = 8, width: int = 4):
    """Khối sticker truyện tranh: đổ bóng đen đặc lệch (sh, sh) + viền mực dày sắc nét."""
    x0, y0, x1, y1 = xy
    sh_c = (12, 10, 18, 255) if sum(ink[:3]) < 400 else (0, 0, 0, 220)
    dr.rounded_rectangle([x0 + sh, y0 + sh, x1 + sh, y1 + sh], radius=radius, fill=sh_c)
    dr.rounded_rectangle([x0, y0, x1, y1], radius=radius, fill=fill, outline=ink, width=width)


def _comic_canvas(th: Dict[str, Any], lang: str, channel_id: int) -> Tuple[Image.Image, ImageDraw.ImageDraw]:
    """Khung Pop-Variety Comic Diary có chấm halftone nhẹ 4 góc + lỗ khung lớn bo tròn viền mực dày."""
    img = Image.new("RGBA", (W, H), (*th["bg"], 255))
    dr = ImageDraw.Draw(img)
    # Chấm bi comic nhẹ ở dải trên & dưới (không rối mắt, tạo chất giải trí rất rõ)
    for gy in list(range(36, 260, 38)) + list(range(1530, H - 30, 38)):
        for gx in range(36, W - 20, 44):
            r = 5 if (gx + gy) % 2 == 0 else 3
            dr.ellipse([gx - r, gy - r, gx + r, gy + r], fill=th["dot"])
    # Thanh màu Pop trên cùng
    dr.rectangle([0, 0, W, 12], fill=th["a1"])

    bx, by, bw, bh = FRAME_BOX
    # Đổ bóng comic đặc + viền mực dày xung quanh khung video lớn
    sh_c = (14, 12, 20, 255) if sum(th["ink"][:3]) < 400 else th["a1"]
    dr.rounded_rectangle([bx + 12, by + 12, bx + bw + 12, by + bh + 12], radius=34, fill=sh_c)
    dr.rounded_rectangle([bx - 5, by - 5, bx + bw + 5, by + bh + 5], radius=36, fill=th["ink"])

    mask = Image.new("L", (W, H), 255)
    ImageDraw.Draw(mask).rounded_rectangle([bx, by, bx + bw, by + bh], radius=30, fill=0)
    r, g, b, a = img.split()
    img = Image.merge("RGBA", (r, g, b, Image.fromarray(np.minimum(np.asarray(a), np.asarray(mask)))))
    dr = ImageDraw.Draw(img)

    # Sticker nhỏ góc trên trái ghi tên show của acc
    cl = _cjk_lang(lang)
    tag = f"{BADGE_TAG.get(lang, 'COMEDY VLOG')} #{channel_id or 1:02d}"
    tf = cc._font(True, 26, lang=cl)
    tb = dr.textbbox((0, 0), tag, font=tf)
    tw = (tb[2] - tb[0]) + 42
    _comic_box(dr, (44, 158, 44 + tw, 214), th["pop"], th["ink"], radius=16, sh=6, width=3)
    dr.text((44 + 21 - tb[0], 158 + (56 - (tb[3] - tb[1])) // 2 - tb[1]), tag, font=tf, fill=(20, 18, 24, 255))
    return img, dr


def _ov_tease(path: Path, hook: str, hook2: str, lang: str, th: Dict[str, Any], channel_id: int, show_banner: bool):
    cl = _cjk_lang(lang)
    img, dr = _comic_canvas(th, lang, channel_id)
    # Thanh tiêu đề comic phía trên khung
    hf = cc._fit_font(hook, 930, 44, heavy=True, lang=cl)
    hb = dr.textbbox((0, 0), hook, font=hf)
    dr.text(((W - (hb[2] - hb[0])) // 2 - hb[0], 232 - hb[1]), hook, font=hf, fill=th["ink"])

    if show_banner:
        # Băng comic pop-art nổ ngay giữa khung đứng hình nhá cú lật
        bx, by, bw, bh = FRAME_BOX
        cy = by + bh // 2
        _comic_box(dr, (74, cy - 115, W - 74, cy + 125), th["pop"], (20, 18, 24, 255), radius=28, sh=12, width=5)
        f1 = cc._fit_font(hook, 860, 62, heavy=True, lang=cl)
        b1 = dr.textbbox((0, 0), hook, font=f1)
        dr.text(((W - (b1[2] - b1[0])) // 2 - b1[0], cy - 82 - b1[1]), hook, font=f1, fill=(20, 18, 24, 255))
        f2 = cc._fit_font(hook2, 820, 38, heavy=True, lang=cl)
        b2 = dr.textbbox((0, 0), hook2, font=f2)
        pw = (b2[2] - b2[0]) + 46
        dr.rounded_rectangle([(W - pw) // 2, cy + 28, (W + pw) // 2, cy + 92], radius=16, fill=th["a1"], outline=(20, 18, 24, 255), width=3)
        dr.text(((W - (b2[2] - b2[0])) // 2 - b2[0], cy + 28 + (64 - (b2[3] - b2[1])) // 2 - b2[1]), hook2, font=f2, fill=(255, 255, 255, 255))
    img.save(path)


def _ov_main_state(path: Path, hook: str, mood_lbl: str, is_twist: bool, lang: str, th: Dict[str, Any], channel_id: int):
    cl = _cjk_lang(lang)
    img, dr = _comic_canvas(th, lang, channel_id)
    # Sticker trạng thái góc trên phải lật màu ngay tại mốc twist (Trước -> 반전 폭발!)
    mf = cc._font(True, 26, lang=cl)
    mb = dr.textbbox((0, 0), mood_lbl, font=mf)
    mw = (mb[2] - mb[0]) + 44
    m_bg = th["a1"] if is_twist else th["a2"]
    m_fg = (20, 18, 24, 255) if sum(m_bg[:3]) > 460 else (255, 255, 255, 255)
    _comic_box(dr, (W - 44 - mw, 158, W - 44, 214), m_bg, th["ink"], radius=16, sh=6, width=3)
    dr.text((W - 44 - mw + 22 - mb[0], 158 + (56 - (mb[3] - mb[1])) // 2 - mb[1]), mood_lbl, font=mf, fill=m_fg)

    hf = cc._fit_font(hook, 940, 42, heavy=True, lang=cl)
    hb = dr.textbbox((0, 0), hook, font=hf)
    dr.text(((W - (hb[2] - hb[0])) // 2 - hb[0], 232 - hb[1]), hook, font=hf, fill=th["ink"])

    if is_twist:
        # Tem góc nhỏ bên trong khung video khi cú lật nổ ra
        bx, by, _, _ = FRAME_BOX
        bf = cc._font(True, 28, lang=cl)
        bb = dr.textbbox((0, 0), mood_lbl, font=bf)
        bw2 = (bb[2] - bb[0]) + 36
        _comic_box(dr, (bx + 26, by + 24, bx + 26 + bw2, by + 76), th["a1"], (20, 18, 24, 255), radius=14, sh=5, width=3)
        dr.text((bx + 44 - bb[0], by + 24 + (52 - (bb[3] - bb[1])) // 2 - bb[1]), mood_lbl, font=bf, fill=(255, 255, 255, 255))
    img.save(path)


def _ov_outro(path: Path, question: str, cta: str, lang: str, th: Dict[str, Any], channel_id: int):
    cl = _cjk_lang(lang)
    img, dr = _comic_canvas(th, lang, channel_id)
    bx, by, bw, bh = FRAME_BOX
    # Màn phủ mờ tối bên trong khung + bong bóng câu hỏi Pop-Art kéo bình luận
    scrim = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    ImageDraw.Draw(scrim).rounded_rectangle([bx, by, bx + bw, by + bh], radius=30, fill=(14, 12, 22, 168))
    img = Image.alpha_composite(img, scrim)
    dr = ImageDraw.Draw(img)

    cy = by + bh // 2 - 20
    _comic_box(dr, (84, cy - 135, W - 84, cy + 165), th["bubble"], th["ink"], radius=30, sh=12, width=5)
    qf = cc._fit_font(question, 840, 56, heavy=True, lang=cl)
    qb = dr.textbbox((0, 0), question, font=qf)
    dr.text(((W - (qb[2] - qb[0])) // 2 - qb[0], cy - 86 - qb[1]), question, font=qf, fill=th["ink"])

    cf = cc._fit_font(cta, 780, 38, heavy=True, lang=cl)
    cb = dr.textbbox((0, 0), cta, font=cf)
    cw = (cb[2] - cb[0]) + 64
    _comic_box(dr, ((W - cw) // 2, cy + 38, (W + cw) // 2, cy + 118), th["a1"], th["ink"], radius=20, sh=6, width=4)
    dr.text(((W - (cb[2] - cb[0])) // 2 - cb[0], cy + 38 + (80 - (cb[3] - cb[1])) // 2 - cb[1]), cta, font=cf, fill=(255, 255, 255, 255))
    img.save(path)


def _render_comic_captions(cues: List[List[Any]], dur: float, lang: str, th: Dict[str, Any], tmp: Path) -> Optional[Path]:
    """Dựng dải phụ đề bong bóng thoại CJK sắc nét bằng Pillow RGBA (thay hẳn drawtext hộp đen)."""
    valid = [(max(0.0, float(a)), min(dur, float(b)), str(s).strip()) for a, b, s in cues if float(a) < dur and min(dur, float(b)) > float(a) + 0.04 and str(s).strip()]
    if not valid:
        return None
    cl = _cjk_lang(lang)
    wrap_n = 15 if lang in ("ko", "ja") else 26
    cap_dir = tmp / "vcaps"
    cap_dir.mkdir(exist_ok=True)
    fnt = cc._font(True, 44 if cl in ("kr", "jp") else 42, lang=cl)
    sh_h = 210
    blank = cap_dir / "blank.png"
    Image.new("RGBA", (W, sh_h), (0, 0, 0, 0)).save(blank)

    items: List[Tuple[float, float, Path]] = []
    for idx, (a, b, raw_s) in enumerate(valid):
        txt = _wrap(raw_s, wrap_n)
        strip = Image.new("RGBA", (W, sh_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(strip)
        bb = dr.multiline_textbbox((0, 0), txt, font=fnt, spacing=10, align="center")
        tw, th_px = bb[2] - bb[0], bb[3] - bb[1]
        px, py = 36, 22
        bw = min(W - 88, tw + px * 2)
        bh = min(sh_h - 24, th_px + py * 2)
        bx0, by0 = (W - bw) // 2, (sh_h - bh) // 2
        _comic_box(dr, (bx0, by0, bx0 + bw, by0 + bh), th["bubble"], th["ink"], radius=24, sh=8, width=4)
        dr.multiline_text((W // 2 - tw // 2 - bb[0], (sh_h - th_px) // 2 - bb[1]), txt, font=fnt, fill=th["ink"], spacing=10, align="center")
        p = cap_dir / f"c_{idx:03d}.png"
        strip.save(p)
        items.append((a, b, p))

    for j in range(len(items) - 1):
        if items[j][1] > items[j + 1][0]:
            items[j] = (items[j][0], max(items[j][0] + 0.04, items[j + 1][0] - 0.01), items[j][2])
    lines, cur = [], 0.0
    for a, b, p in items:
        if a > cur + 0.01:
            lines.append(f"file '{str(blank).replace(chr(92), '/')}'\nduration {a - cur:.4f}\n")
        lines.append(f"file '{str(p).replace(chr(92), '/')}'\nduration {max(0.04, b - a):.4f}\n")
        cur = b
    if dur > cur + 0.01:
        lines.append(f"file '{str(blank).replace(chr(92), '/')}'\nduration {dur - cur:.4f}\n")
    lines.append(f"file '{str(blank).replace(chr(92), '/')}'\n")
    lst = cap_dir / "caps.txt"
    lst.write_text("".join(lines), encoding="utf-8")
    out_mov = tmp / "vlog_caps.mov"
    te.run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-r", str(FPS), "-c:v", "png", "-pix_fmt", "rgba", str(out_mov)])
    return out_mov


# ------------------------------------------------------------------ dựng

def _vdur(src: str) -> float:
    r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=duration:format=duration",
                        "-of", "json", src], capture_output=True, text=True, timeout=30).stdout
    d = json.loads(r or "{}")
    v = (d.get("streams") or [{}])[0].get("duration")
    f = d.get("format", {}).get("duration")
    val = v if v not in (None, "N/A", "") else (f if f not in (None, "N/A", "") else 0)
    return float(val or 0)


def _has_audio(src: str) -> bool:
    return bool(subprocess.run(["ffprobe", "-v", "error", "-select_streams", "a", "-show_entries", "stream=index", "-of", "csv=p=0", src],
                               capture_output=True, text=True, timeout=30).stdout.strip())


def render(src: str, plan: Dict[str, Any], cues: List[List[Any]], out: str, lang: str = "ko", channel_id: int = 0) -> float:
    """Dựng Pop-Variety Comic Vlog giữ nguyên giọng gốc + 10 bộ màu theo acc."""
    from bkt_web import transform_script as ts
    info = ts.probe(src)
    v_dur = _vdur(src)
    if v_dur <= 0.1:
        raise ValueError(f"video nguồn quá ngắn ({v_dur:.2f}s)")
    dur = max(0.1, round(v_dur - 0.05, 2))
    twist, hit = min(plan["twist"], dur), min(plan["hit"], dur)
    t1 = min(dur, max(0.1, min(dur - 0.05, hit + 0.5) if dur > 0.2 else dur))
    t0 = max(0.0, min(hit - 0.5, t1 - 0.1))
    ct, cb = plan["crop_top"] / 100.0, plan["crop_bottom"] / 100.0
    th = pick_theme(channel_id)
    bx, by, bw, bh = FRAME_BOX
    bg_hex = f"0x{th['bg'][0]:02x}{th['bg'][1]:02x}{th['bg'][2]:02x}"
    bar_hex = f"0x{th['a1'][0]:02x}{th['a1'][1]:02x}{th['a1'][2]:02x}"

    # Cắt dải chữ cháy sẵn của nguồn + scale vừa sắc nét vào khung biểu cảm lớn (992x1180)
    fit_box = (
        f"crop=iw:ih*{1 - ct - cb:.4f}:0:ih*{ct:.4f},"
        f"scale={bw}:{bh}:force_original_aspect_ratio=increase:flags=lanczos,crop={bw}:{bh},"
        "eq=contrast=1.06:saturation=1.14:brightness=0.015,unsharp=3:3:0.5:3:3:0.0"
    )
    tease_clip_dur = max(0.1, t1 - t0)
    tease_len = tease_clip_dur + TEASE_FREEZE

    with tempfile.TemporaryDirectory(prefix="vlog_pop_") as td:
        tmp = Path(td)
        ov_t0 = tmp / "ov_t0.png"
        ov_t1 = tmp / "ov_t1.png"
        ov_ma = tmp / "ov_ma.png"
        ov_mb = tmp / "ov_mb.png"
        ov_end = tmp / "ov_end.png"
        _ov_tease(ov_t0, plan["hook"], plan["hook2"], lang, th, channel_id, show_banner=False)
        _ov_tease(ov_t1, plan["hook"], plan["hook2"], lang, th, channel_id, show_banner=True)
        lbl_a = plan["label_a"] or DEFAULT_LBL_A.get(lang, "BEFORE")
        lbl_b = plan["label_b"] or DEFAULT_LBL_B.get(lang, "PLOT TWIST!")
        _ov_main_state(ov_ma, plan["hook"], lbl_a, False, lang, th, channel_id)
        _ov_main_state(ov_mb, plan["hook"], lbl_b, True, lang, th, channel_id)
        _ov_outro(ov_end, plan["question"], plan["cta"], lang, th, channel_id)
        cap_mov = _render_comic_captions(cues, dur, lang, th, tmp)

        inputs = [
            "-i", src,
            "-loop", "1", "-i", str(ov_t0),
            "-loop", "1", "-i", str(ov_t1),
            "-loop", "1", "-i", str(ov_ma),
            "-loop", "1", "-i", str(ov_mb),
            "-loop", "1", "-i", str(ov_end),
        ]
        if cap_mov:
            inputs += ["-i", str(cap_mov)]

        g = [
            # 1) Tease clip (t0..t1) + freeze (TEASE_FREEZE) với banner Comic Pop xuất hiện đúng lúc đứng hình
            f"color=c={bg_hex}:s={W}x{H}:r={FPS}:d={tease_len:.3f}[tb];"
            f"[0:v]trim={t0:.3f}:{t1:.3f},setpts=PTS-STARTPTS,fps={FPS},{fit_box},tpad=stop_mode=clone:stop_duration={TEASE_FREEZE:.3f}[tv];"
            f"[tb][tv]overlay={bx}:{by}:shortest=1[tb1];"
            f"[tb1][1:v]overlay=0:0:shortest=1:enable='lt(t,{tease_clip_dur:.3f})'[tb2];"
            f"[tb2][2:v]overlay=0:0:shortest=1:enable='gte(t,{tease_clip_dur:.3f})'[t]",
        ]

        # 2) Main clip (0..dur): zoom + rung đúng mốc cú lật `hit`, sticker tự đổi trạng thái tại `twist`, phụ đề bong bóng CJK
        z = f"if(between(t,{hit - 0.05:.3f},{hit + 1.05:.3f}),1.18,1.0)"
        shake = f"if(between(t,{hit:.3f},{hit + 0.24:.3f}),16*sin(t*90),0)"
        m_chain = (
            f"color=c={bg_hex}:s={W}x{H}:r={FPS}:d={dur:.3f}[mb];"
            f"[0:v]trim=0:{dur:.3f},setpts=PTS-STARTPTS,fps={FPS},{fit_box}[m0];"
            f"[m0]scale=w='{bw}*{z}':h='{bh}*{z}':eval=frame,crop={bw}:{bh}:x='(iw-{bw})/2+{shake}':y='(ih-{bh})/2'[mv];"
            f"[mb][mv]overlay={bx}:{by}:shortest=1[mb1];"
            f"[mb1][3:v]overlay=0:0:shortest=1:enable='lt(t,{twist:.3f})'[mb2];"
            f"[mb2][4:v]overlay=0:0:shortest=1:enable='gte(t,{twist:.3f})'"
        )
        if cap_mov:
            m_chain += "[mb3];[mb3][6:v]overlay=0:1510:shortest=1[m]"
        else:
            m_chain += "[m]"
        g.append(m_chain)

        # 3) Outro Poll Freeze (END_HOLD)
        g.append(
            f"color=c={bg_hex}:s={W}x{H}:r={FPS}:d={END_HOLD:.3f}[eb];"
            f"[0:v]trim={max(0.0, dur - 0.5):.3f}:{dur:.3f},setpts=PTS-STARTPTS,fps={FPS},{fit_box},trim=end_frame=1,"
            f"loop={int(END_HOLD * FPS) - 1}:1:0,setpts=N/{FPS}/TB[ev];"
            f"[eb][ev]overlay={bx}:{by}:shortest=1[eb1];"
            f"[eb1][5:v]overlay=0:0:shortest=1[e]"
        )

        tot_est = tease_len + dur + END_HOLD
        g.append(
            f"[t][m][e]concat=n=3:v=1:a=0,"
            f"drawbox=x=0:y=0:w='min({W},max(2,{W}*t/{tot_est:.3f}))':h=12:color={bar_hex}@1.0:t=fill[v]"
        )

        # Giữ nguyên 100% âm thanh gốc tự nhiên (không đổi pitch, không chèn tiếng bùm/chime tổng hợp)
        aud = "[0:a]"
        if not _has_audio(src):
            g.append(f"anullsrc=r=48000:cl=stereo:d={dur:.3f}[a0]")
            aud = "[a0]"
        g.append(f"{aud}asplit=2[ta0][ma0]")
        g.append(f"[ta0]atrim={t0:.3f}:{t1:.3f},asetpts=PTS-STARTPTS,aresample=48000,apad=whole_dur={tease_len:.3f},aformat=channel_layouts=stereo[t3]")
        g.append(f"[ma0]atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,aresample=48000,apad=whole_dur={dur:.3f},aformat=channel_layouts=stereo[m3]")
        g.append(f"anullsrc=r=48000:cl=stereo:d={END_HOLD:.3f}[e3]")
        g.append("[t3][m3][e3]concat=n=3:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=11[a]")
        Path(out).parent.mkdir(parents=True, exist_ok=True)
        te.run([
            "ffmpeg", "-v", "error", "-y", *te.FTHREADS, *inputs,
            "-filter_complex", ";".join(g), "-map", "[v]", "-map", "[a]",
            *te.VENC, "-r", str(FPS), "-c:a", "aac", "-b:a", "160k", "-shortest", "-movflags", "+faststart", out,
        ])
    return te.probe_dur(out)


def make(
    src: str, out: str, country: str, title: str = "", vtt_path: Optional[str] = None, transcript: str = "",
    work: Optional[Path] = None, use_llm: bool = True, min_total: float = 0, channel_id: int = 0,
) -> Dict[str, Any]:
    """Một video Pop-Variety Vlog hài: giữ lời thoại gốc, 10 màu theo acc, phụ đề bong bóng CJK."""
    from bkt_web import transform_script as ts
    lang = ts.LANG.get((country or "").upper(), "en")
    dur = _vdur(src)
    cues = (
        parse_vtt(Path(vtt_path).read_text(encoding="utf-8", errors="replace")) if vtt_path and Path(vtt_path).is_file()
        else cues_from_transcript(transcript, dur)
    )
    raw, why = None, "agent" if use_llm else "mặc định"
    if use_llm:
        try:
            if work:
                raw = plan_with_llm(src, Path(work), lang, dur, title, cues)
            else:
                with tempfile.TemporaryDirectory(prefix="vlog_") as td:
                    raw = plan_with_llm(src, Path(td), lang, dur, title, cues)
        except Exception as e:  # noqa: BLE001
            why = f"mặc định ({str(e)[:80]})"
    plan = check_plan(raw, dur, lang, title, cues)
    th = pick_theme(channel_id)
    print(f"[vlog_edit] ({th['name']}/{why}): plan={json.dumps(plan, ensure_ascii=False)}", flush=True)
    d = render(src, plan, cues, out, lang, channel_id=channel_id)
    if min_total and d < min_total:
        Path(out).unlink(missing_ok=True)
        raise ValueError(f"video vlog dựng {d:.1f}s ngắn hơn yêu cầu {min_total:.0f}s")
    return {"genre": "vlog", "theme": th["name"], "duration": d, "segments": 3, "plan": plan, "plan_source": why, "cues": len(cues)}
