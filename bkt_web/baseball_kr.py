"""Công thức edit KBO Stadium Broadcast (Bảng Tỉ Số & Truyền Hình Bóng Chày) cho kênh BASEBALL_KR (#333).

Khác biệt hoàn toàn về thị giác so với 6 mẫu còn lại (Police / Doku / Auto / Cooking / DIY / Vlog):
  - Nền sân cỏ đêm / bảng điểm truyền hình SPOTV-KBO + họa tiết đường khâu bóng chày + đồ họa sân kim cương (◇ 1B-2B-3B)
    tự động bật sáng từng chốt theo 3 hiệp (1회 배경 -> 2회 핵심 -> 3회 전망).
  - 10 bộ màu câu lạc bộ KBO riêng theo `channel_id` (Samsung Blue, Hanwha Orange, KIA Crimson, LG Twins, Doosan, Lotte, DayGame Chalk...).
  - Tự động phát hiện và cắt sạch 2 dải khung giấy/tiêu đề trên-dưới + dải phụ đề cháy sẵn của nguồn (kiểu @야구수다85 / @KBOTUBE).
  - Giữ nguyên 100% âm thanh gốc thật (giọng cầu thủ, tiếng chày, cổ động viên) chuẩn hoá -14 LUFS; nhá 2s câu đắt giá ở đầu clip
    -> toàn bộ clip kèm Lower-Third phân tích 3 hiệp + phụ đề KBO tiếng Hàn sắc nét -> Outro bình chọn Fan Vote.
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
from PIL import Image, ImageDraw, ImageOps

from bkt_web import cooking_card as cc
from bkt_web import dashcam_forensic as df
from bkt_web import vlog_edit as ve

W, H, FPS = 1080, 1920, 30
VIDEO_BOX = (36, 444, 1008, 616)  # Khung truyền hình 16:9 rộng sắc nét (1008x616)

# 10 bộ màu lấy cảm hứng từ các CLB KBO (cố định theo channel_id -> mỗi acc 1 màu đồng nhất)
KBO_THEMES: List[Dict[str, Any]] = [
    {"name": "samsung_blue", "bg": (8, 28, 22), "turf": (12, 42, 32), "panel": (10, 22, 42, 248), "a1": (7, 76, 161, 255), "a2": (245, 197, 24, 255), "stitch": (239, 68, 68, 255), "fg": (248, 250, 252, 255), "mut": (166, 188, 206, 255), "net": "KBO LIVE"},
    {"name": "hanwha_orange", "bg": (11, 20, 34), "turf": (16, 28, 48), "panel": (18, 26, 44, 248), "a1": (243, 115, 33, 255), "a2": (253, 224, 71, 255), "stitch": (243, 115, 33, 255), "fg": (250, 250, 252, 255), "mut": (172, 184, 204, 255), "net": "BASEBALL NOW"},
    {"name": "kia_crimson", "bg": (20, 16, 20), "turf": (30, 22, 28), "panel": (28, 20, 26, 248), "a1": (234, 0, 41, 255), "a2": (250, 204, 21, 255), "stitch": (234, 0, 41, 255), "fg": (255, 248, 248, 255), "mut": (196, 174, 180, 255), "net": "STADIUM HOT"},
    {"name": "lg_twins", "bg": (16, 16, 24), "turf": (24, 22, 34), "panel": (26, 22, 36, 248), "a1": (195, 4, 82, 255), "a2": (226, 232, 240, 255), "stitch": (244, 63, 94, 255), "fg": (250, 248, 252, 255), "mut": (182, 176, 198, 255), "net": "KBO FOCUS"},
    {"name": "doosan_navy", "bg": (11, 18, 36), "turf": (16, 26, 52), "panel": (16, 24, 48, 248), "a1": (237, 28, 36, 255), "a2": (96, 165, 250, 255), "stitch": (237, 28, 36, 255), "fg": (248, 250, 255, 255), "mut": (162, 178, 208, 255), "net": "DIAMOND TV"},
    {"name": "ssg_emerald", "bg": (9, 32, 22), "turf": (14, 46, 32), "panel": (14, 34, 26, 248), "a1": (206, 14, 45, 255), "a2": (250, 204, 21, 255), "stitch": (250, 204, 21, 255), "fg": (246, 252, 248, 255), "mut": (158, 192, 176, 255), "net": "PRO BALL KR"},
    {"name": "lotte_busan", "bg": (6, 26, 54), "turf": (10, 38, 74), "panel": (10, 32, 64, 248), "a1": (208, 15, 49, 255), "a2": (56, 189, 248, 255), "stitch": (208, 15, 49, 255), "fg": (246, 250, 255, 255), "mut": (158, 184, 214, 255), "net": "BALLPARK KR"},
    {"name": "kiwoom_wine", "bg": (22, 14, 24), "turf": (34, 20, 36), "panel": (34, 20, 36, 248), "a1": (148, 16, 54, 255), "a2": (251, 191, 36, 255), "stitch": (244, 63, 94, 255), "fg": (252, 246, 250, 255), "mut": (190, 168, 186, 255), "net": "DOME TALK"},
    {"name": "nc_gold", "bg": (8, 24, 48), "turf": (12, 36, 68), "panel": (14, 32, 58, 248), "a1": (199, 160, 82, 255), "a2": (56, 189, 248, 255), "stitch": (199, 160, 82, 255), "fg": (248, 250, 255, 255), "mut": (166, 186, 210, 255), "net": "KBO INSIDE"},
    {"name": "daygame_chalk", "bg": (240, 244, 240), "turf": (226, 234, 226), "panel": (255, 255, 255, 252), "a1": (21, 128, 61, 255), "a2": (220, 38, 38, 255), "stitch": (220, 38, 38, 255), "fg": (15, 23, 20, 255), "mut": (76, 94, 84, 255), "net": "DAY GAME KR"},
]


def pick_theme(channel_id: int = 0) -> Dict[str, Any]:
    return KBO_THEMES[abs(int(channel_id or 0)) % len(KBO_THEMES)]


def detect_baseball_crop(src: str, dur: float) -> Tuple[int, int, int, int]:
    """Tự động dò dải khung video 16:9 nằm giữa 2 banner giấy/chữ tĩnh trên-dưới (như @야구수다85) và cắt sạch phụ đề đáy."""
    sw, sh, _ = df.probe_video(src)
    if sw >= sh:
        return (df._even(sw * 0.02), df._even(sh * 0.02), df._even(sw * 0.96), df._even(sh * 0.86))
    # Lấy 6 khung rải đều, tính độ biến thiên theo từng hàng y -> vùng video chuyển động có std theo thời gian > banner tĩnh!
    frames = []
    for i in range(6):
        t = max(0.3, min(dur - 0.3, dur * (0.10 + 0.80 * i / 5.0)))
        raw = subprocess.run([
            df._bin("ffmpeg"), "-v", "error", "-ss", f"{t:.2f}", "-i", src,
            "-frames:v", "1", "-vf", "scale=108:192", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
        ], capture_output=True, timeout=20).stdout
        if len(raw) >= 108 * 192 * 3:
            frames.append(np.frombuffer(raw[:108 * 192 * 3], dtype=np.uint8).reshape(192, 108, 3).astype(np.float32))
    if len(frames) >= 4:
        arr = np.stack(frames, axis=0)  # (T, 192, 108, 3)
        row_motion = arr.std(axis=0).mean(axis=(1, 2))  # chuyển động trung bình mỗi dòng y
        thr = max(3.5, float(row_motion.max()) * 0.22)
        active = np.where(row_motion >= thr)[0]
        if len(active) >= 36:
            y0_r = max(0, int(active[0]))
            y1_r = min(191, int(active[-1]))
            # Nếu là hộp 16:9 nằm giữa (dải động chiếm 25%..65% chiều cao), thu đáy thêm 17% chiều cao hộp để cắt sạch phụ đề cháy sẵn!
            span_r = y1_r - y0_r
            if 44 <= span_r <= 125:
                y0_px = df._even(sh * (y0_r + 2) / 192.0)
                y1_px = df._even(sh * max(y0_r + 36, y1_r - int(span_r * 0.19)) / 192.0)
                return (df._even(sw * 0.02), y0_px, df._even(sw * 0.96), max(360, df._even(y1_px - y0_px)))
    # Fallback full-bleed dọc: giữ khung trên-giữa sạch phụ đề dưới
    return (df._even(sw * 0.03), df._even(sh * 0.14), df._even(sw * 0.94), df._even(sh * 0.56))


def _plan_baseball_script(src: str, crop: Tuple[int, int, int, int], dur: float, title: str, transcript: str, tmp: Path) -> Dict[str, Any]:
    """Dùng Gemini Vision/API đọc bối cảnh + phụ đề KBO thật để viết 3 hiệp (1회/2회/3회), mốc highlight nhá đầu & câu bình chọn."""
    clean_t = re.sub(r"#\S+", "", cc._strip_emoji(title)).strip(" ?!|•-")
    if os.environ.get("TOKMATRIX_FORENSIC_VISION", "1") != "0":
        try:
            grid = df._build_vision_grid(src, [(0.3, max(2.5, dur - 0.3))], [crop], tmp / "kbo_grid.jpg", tmp)
            prompt = (
                "You are a senior Korean KBO sports TV producer (SPOTV / SBS Sports style).\n"
                f"Video duration: {dur:.1f}s | Source title: {title or 'n/a'}\n"
                f"Korean transcript:\n{(transcript or '')[:2200] or '(none)'}\n\n"
                "LOOK AT the attached visual grid and transcript. Write crisp, authentic KOREAN sports broadcast graphics "
                "(100% KOREAN, ZERO English filler sentences, ZERO emojis, ZERO hashtags, NEVER invent stats or player names not in the source):\n"
                "- headline (<=18 Korean chars, punchy KBO breaking headline)\n"
                "- sub_tag (<=18 Korean chars, e.g. player/team context from source)\n"
                "- tease_start (seconds, pick the single punchiest 2.2s highlight/quote moment in the second half of the video)\n"
                "- innings: EXACTLY 3 objects representing start/mid/end lower-third cards: "
                '[{"tag":"<=8 chars","title":"<=18 chars","note":"<=28 chars"}, ...]\n'
                "- poll_q (<=18 Korean chars, fan debate question)\n"
                "- poll_a (<=8 Korean chars, option 1), poll_b (<=8 Korean chars, option 2)\n"
                'Return ONLY valid JSON: {"headline":"...","sub_tag":"...","tease_start":24.0,"innings":[...],"poll_q":"...","poll_a":"...","poll_b":"..."}'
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
            if isinstance(ans, dict) and isinstance(ans.get("innings"), list) and len(ans["innings"]) >= 3:
                inns = []
                for idx, it in enumerate(ans["innings"][:3], 1):
                    inns.append({
                        "tag": cc._cut_words(str(it.get("tag") or f"{idx}회 핵심"), 10),
                        "title": cc._cut_words(str(it.get("title") or clean_t), 20),
                        "note": cc._cut_words(str(it.get("note") or ""), 34),
                    })
                ts_val = float(ans.get("tease_start", dur * 0.55))
                ts_val = max(1.0, min(max(1.2, dur - 2.6), ts_val))
                return {
                    "headline": cc._cut_words(str(ans.get("headline") or clean_t or "KBO 핫이슈"), 20),
                    "sub_tag": cc._cut_words(str(ans.get("sub_tag") or "프로야구 핵심 토크"), 22),
                    "tease_start": round(ts_val, 2),
                    "innings": inns,
                    "poll_q": cc._cut_words(str(ans.get("poll_q") or "팬 여러분의 생각은?"), 20),
                    "poll_a": cc._cut_words(str(ans.get("poll_a") or "찬성 / 잔류"), 10),
                    "poll_b": cc._cut_words(str(ans.get("poll_b") or "반대 / 이적"), 10),
                    "planner": "gemini",
                }
        except Exception as e:
            print(f"[baseball_kr] Vision fallback: {str(e)[:140]}", flush=True)

    return {
        "headline": cc._cut_words(clean_t or "KBO 핫이슈 하이라이트", 20),
        "sub_tag": "KBO 프로야구 핵심 포인트",
        "tease_start": round(max(1.0, min(max(1.2, dur - 2.6), dur * 0.55)), 2),
        "innings": [
            {"tag": "1회 배경", "title": "화제의 발언 시작", "note": "야구 팬들 사이에서 뜨거운 화제"},
            {"tag": "2회 핵심", "title": "결정적 한마디", "note": "직접 밝힌 솔직한 속마음 공개"},
            {"tag": "3회 전망", "title": "앞으로의 행보는?", "note": "이번 시즌 팬들의 기대감 폭발"},
        ],
        "poll_q": "야구 팬 여러분의 선택은?",
        "poll_a": "강력 찬성",
        "poll_b": "신중 반대",
        "planner": "fallback",
    }


def _draw_diamond_bases(dr: ImageDraw.ImageDraw, cx: int, cy: int, lit_bases: int, th: Dict[str, Any]):
    """Đồ họa sân bóng chày kim cương (1B / 2B / 3B) bật sáng từng chốt theo hiệp 1 -> 2 -> 3."""
    sz = 15
    # 2B trên, 3B trái, 1B phải
    coords = [(cx + 22, cy), (cx, cy - 22), (cx - 22, cy)]  # 1B -> 2B -> 3B
    for idx, (bx, by) in enumerate(coords):
        pts = [(bx, by - sz), (bx + sz, by), (bx, by + sz), (bx - sz, by)]
        on = idx < lit_bases
        dr.polygon(pts, fill=th["a2"] if on else (45, 58, 72, 170), outline=th["fg"] if on else th["mut"], width=2)


def _draw_baseball_stitches(dr: ImageDraw.ImageDraw, x0: int, x1: int, y: int, col):
    """Đường chỉ khâu đỏ bóng chày chạy ngang tinh tế ngăn cách bảng điểm."""
    for x in range(x0, x1 - 14, 24):
        dr.line([(x, y - 4), (x + 10, y + 4)], fill=col, width=3)


def _stadium_canvas(th: Dict[str, Any], channel_id: int, inning_idx: int, headline: str, sub_tag: str, is_tease: bool = False) -> Tuple[Image.Image, ImageDraw.ImageDraw]:
    """Nền sân cỏ đêm kẻ sọc mowed-turf + Bảng điểm KBO Broadcast + khung 16:9 rộng."""
    img = Image.new("RGBA", (W, H), (*th["bg"], 255))
    dr = ImageDraw.Draw(img)
    # Sọc cỏ sân bóng chày (mowed turf stripes tinh tế)
    for sx in range(0, W, 120):
        if (sx // 120) % 2 == 0:
            dr.rectangle([sx, 0, sx + 120, H], fill=(*th["turf"], 255))
    # Dải đầu trang truyền hình KBO
    dr.rectangle([0, 0, W, 12], fill=th["a1"])

    # Scoreboard Bug trên cùng (trái: KBO LIVE #333 | phải: Hiệp + sân kim cương 1B-2B-3B)
    dr.rounded_rectangle([36, 152, W - 36, 232], radius=14, fill=th["panel"], outline=th["a1"], width=3)
    dr.rounded_rectangle([36, 152, 52, 232], radius=6, fill=th["a1"])
    nf = cc._font(True, 26, lang="kr")
    net_lbl = f"{th['net']}  •  #{channel_id or 333}"
    dr.text((74, 174), net_lbl, font=nf, fill=th["a2"] if sum(th["bg"]) < 400 else th["a1"])

    inn_lbl = "PRE-GAME" if is_tease else f"INNING 0{inning_idx + 1} / 03"
    iw = dr.textbbox((0, 0), inn_lbl, font=nf)[2]
    dr.text((W - 140 - iw, 174), inn_lbl, font=nf, fill=th["fg"])
    _draw_diamond_bases(dr, W - 88, 200, 3 if is_tease else (inning_idx + 1), th)

    # Tiêu đề tin nóng KBO cỡ lớn
    hf = cc._fit_font(headline, W - 80, 56, heavy=True, lang="kr")
    hb = dr.textbbox((0, 0), headline, font=hf)
    dr.text(((W - (hb[2] - hb[0])) // 2 - hb[0], 258 - hb[1]), headline, font=hf, fill=th["fg"])
    sf = cc._fit_font(sub_tag, W - 120, 28, heavy=False, lang="kr")
    sb = dr.textbbox((0, 0), sub_tag, font=sf)
    dr.text(((W - (sb[2] - sb[0])) // 2 - sb[0], 338 - sb[1]), sub_tag, font=sf, fill=th["a2"] if sum(th["bg"]) < 400 else th["a1"])
    _draw_baseball_stitches(dr, 90, W - 90, 404, th["stitch"])

    # Đục lỗ khung truyền hình 16:9 sắc cạnh viền màu CLB
    bx, by, bw, bh = VIDEO_BOX
    dr.rectangle([bx - 4, by - 4, bx + bw + 4, by + bh + 4], fill=th["a1"])
    dr.rectangle([bx, by, bx + bw, by + bh], fill=(0, 0, 0, 0))
    return img, dr


def _ov_inning(path: Path, inning_idx: int, plan: Dict[str, Any], th: Dict[str, Any], channel_id: int, is_tease: bool = False):
    img, dr = _stadium_canvas(th, channel_id, inning_idx, plan["headline"], plan["sub_tag"], is_tease=is_tease)
    bx, by, bw, bh = VIDEO_BOX
    # Tem góc trong khung truyền hình
    tag_top = "하이라이트 미리보기" if is_tease else plan["innings"][inning_idx]["tag"]
    tf = cc._font(True, 24, lang="kr")
    tw = dr.textbbox((0, 0), tag_top, font=tf)[2] + 34
    dr.rectangle([bx + 16, by + 16, bx + 16 + tw, by + 58], fill=th["a1"])
    dr.text((bx + 33, by + 23), tag_top, font=tf, fill=(255, 255, 255, 255))

    # Lower-Third Broadcast Card ngay dưới khung 16:9 (y=1086..1318)
    y0, y1 = by + bh + 28, by + bh + 244
    dr.rounded_rectangle([36, y0, W - 36, y1], radius=16, fill=th["panel"], outline=th["a1"], width=3)
    dr.rounded_rectangle([36, y0, 224, y1], radius=14, fill=th["a1"])
    b_txt = "HOT" if is_tease else f"0{inning_idx + 1}회"
    bf = cc._fit_font(b_txt, 160, 56, heavy=True, lang="kr")
    bb = dr.textbbox((0, 0), b_txt, font=bf)
    dr.text((130 - (bb[2] - bb[0]) // 2 - bb[0], (y0 + y1) // 2 - (bb[3] - bb[1]) // 2 - bb[1]), b_txt, font=bf, fill=(255, 255, 255, 255))

    if is_tease:
        c_tag, c_title, c_note = "핵심 하이라이트", plan["headline"], "잠시 후 풀 스토리가 이어집니다!"
    else:
        it = plan["innings"][inning_idx]
        c_tag, c_title, c_note = it["tag"], it["title"], it["note"]
    dr.text((254, y0 + 24), c_tag, font=cc._font(True, 24, lang="kr"), fill=th["a2"] if sum(th["bg"]) < 400 else th["a1"])
    dr.text((254, y0 + 66), c_title, font=cc._fit_font(c_title, 760, 42, heavy=True, lang="kr"), fill=th["fg"])
    dr.text((254, y0 + 132), c_note, font=cc._fit_font(c_note, 760, 28, heavy=False, lang="kr"), fill=th["mut"])
    img.save(path)


def _make_outro_card(path: Path, frame_jpg: Path, crop: Tuple[int, int, int, int], plan: Dict[str, Any], th: Dict[str, Any], channel_id: int):
    img, dr = _stadium_canvas(th, channel_id, 2, plan["poll_q"], "KBO FAN VOTE  •  댓글 투표", is_tease=False)
    bx, by, bw, bh = VIDEO_BOX
    im = ImageOps.fit(Image.open(frame_jpg).crop((crop[0], crop[1], crop[0] + crop[2], crop[1] + crop[3])), (bw, bh), method=Image.Resampling.LANCZOS)
    img.paste(im, (bx, by))
    dr.rectangle([bx - 4, by - 4, bx + bw + 4, by + bh + 4], outline=th["a2"], width=4)

    # 2 khối Fan Vote đối xứng kiểu bảng tỉ số sân vận động (A vs B)
    y0, y1 = by + bh + 34, by + bh + 236
    dr.rounded_rectangle([36, y0, 520, y1], radius=16, fill=th["a1"], outline=th["a2"], width=3)
    dr.rounded_rectangle([560, y0, W - 36, y1], radius=16, fill=th["panel"], outline=th["a2"], width=3)
    af = cc._fit_font(f"1. {plan['poll_a']}", 440, 46, heavy=True, lang="kr")
    ab = dr.textbbox((0, 0), f"1. {plan['poll_a']}", font=af)
    dr.text((278 - (ab[2] - ab[0]) // 2 - ab[0], (y0 + y1) // 2 - (ab[3] - ab[1]) // 2 - ab[1]), f"1. {plan['poll_a']}", font=af, fill=(255, 255, 255, 255))

    bf = cc._fit_font(f"2. {plan['poll_b']}", 440, 46, heavy=True, lang="kr")
    bb = dr.textbbox((0, 0), f"2. {plan['poll_b']}", font=bf)
    dr.text((802 - (bb[2] - bb[0]) // 2 - bb[0], (y0 + y1) // 2 - (bb[3] - bb[1]) // 2 - bb[1]), f"2. {plan['poll_b']}", font=bf, fill=th["a2"] if sum(th["bg"]) < 400 else th["a1"])

    cf = cc._font(True, 32, lang="kr")
    c_txt = "댓글에 1번 또는 2번을 남겨주세요!"
    cb = dr.textbbox((0, 0), c_txt, font=cf)
    dr.text(((W - (cb[2] - cb[0])) // 2 - cb[0], y1 + 36 - cb[1]), c_txt, font=cf, fill=th["fg"])
    img.convert("RGB").save(path, quality=94)


def _render_kbo_captions(cues: List[List[Any]], dur: float, th: Dict[str, Any], tmp: Path) -> Optional[Path]:
    """Phụ đề truyền hình KBO sắc nét đặt gọn dưới Lower-Third (y=1365), đồng bộ màu CLB."""
    valid = [(max(0.0, float(a)), min(dur, float(b)), str(s).strip()) for a, b, s in cues if float(a) < dur and min(dur, float(b)) > float(a) + 0.04 and str(s).strip()]
    if not valid:
        return None
    cap_dir = tmp / "kbo_caps"
    cap_dir.mkdir(exist_ok=True)
    fnt = cc._font(True, 42, lang="kr")
    sh_h = 190
    blank = cap_dir / "blank.png"
    Image.new("RGBA", (W, sh_h), (0, 0, 0, 0)).save(blank)

    items: List[Tuple[float, float, Path]] = []
    for idx, (a, b, raw_s) in enumerate(valid):
        txt = ve._wrap(raw_s, 17)
        strip = Image.new("RGBA", (W, sh_h), (0, 0, 0, 0))
        dr = ImageDraw.Draw(strip)
        bb = dr.multiline_textbbox((0, 0), txt, font=fnt, spacing=10, align="center")
        tw, th_px = bb[2] - bb[0], bb[3] - bb[1]
        px, py = 32, 18
        bw = min(W - 80, tw + px * 2)
        bh = min(sh_h - 20, th_px + py * 2)
        bx0, by0 = (W - bw) // 2, (sh_h - bh) // 2
        dr.rounded_rectangle([bx0, by0, bx0 + bw, by0 + bh], radius=14, fill=(10, 14, 22, 238), outline=th["a2"], width=3)
        dr.multiline_text((W // 2 - tw // 2 - bb[0], (sh_h - th_px) // 2 - bb[1]), txt, font=fnt, fill=(255, 255, 255, 255), spacing=10, align="center")
        p = cap_dir / f"kc_{idx:03d}.png"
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
    out_mov = tmp / "kbo_caps.mov"
    df._run([df._bin("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-r", str(FPS), "-c:v", "png", "-pix_fmt", "rgba", str(out_mov)], timeout=180)
    return out_mov


def make_baseball_kr(
    sources: List[Dict[str, Any]],
    out: str,
    country: str = "KR",
    channel_id: int = 333,
    min_total: float = 0.0,
    seed: int = 1,
    vtt_path: Optional[str] = None,
) -> Dict[str, Any]:
    """Dựng 1 video KBO Stadium Broadcast giữ nguyên 100% âm thanh gốc + 10 bộ màu CLB theo channel_id."""
    valid = [s for s in (sources or []) if s.get("path") and Path(str(s["path"])).is_file()]
    if not valid:
        raise ValueError("Thiếu file video nguồn hợp lệ cho baseball_kr")
    src = str(valid[0]["path"])
    title = str(valid[0].get("title") or "")
    transcript = str(valid[0].get("transcript") or "")
    _, _, dur = df.probe_video(src)
    dur = max(2.0, round(dur - 0.05, 2))
    th = pick_theme(channel_id)
    cues = (
        ve.parse_vtt(Path(vtt_path).read_text(encoding="utf-8", errors="replace")) if vtt_path and Path(vtt_path).is_file()
        else ve.cues_from_transcript(transcript, dur)
    )
    if not transcript and cues:
        transcript = "\n".join(f"[{a:.1f}s] {s}" for a, _, s in cues)

    with tempfile.TemporaryDirectory(prefix="kbo_") as td:
        tmp = Path(td)
        crop = detect_baseball_crop(src, dur)
        plan = _plan_baseball_script(src, crop, dur, title, transcript, tmp)
        print(f"[baseball_kr] ({th['name']}/{plan['planner']}): hl={plan['headline']!r} crop={crop} cues={len(cues)}", flush=True)

        ov_t = tmp / "ov_tease.png"
        ov_i = [tmp / f"ov_i{k}.png" for k in range(3)]
        _ov_inning(ov_t, 0, plan, th, channel_id, is_tease=True)
        for k in range(3):
            _ov_inning(ov_i[k], k, plan, th, channel_id, is_tease=False)

        fr_jpg = tmp / "out_fr.jpg"
        df._run([df._bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{plan['tease_start']:.2f}", "-i", src, "-frames:v", "1", "-q:v", "2", str(fr_jpg)], timeout=30)
        outro_jpg = tmp / "outro.jpg"
        _make_outro_card(outro_jpg, fr_jpg, crop, plan, th, channel_id)
        cap_mov = _render_kbo_captions(cues, dur, th, tmp)

        bx, by, bw, bh = VIDEO_BOX
        cx, cy, cw, ch = crop
        tease_d = min(2.2, max(1.0, dur * 0.15))
        t_s0 = min(plan["tease_start"], max(0.2, dur - tease_d - 0.1))
        outro_d = 2.6
        t_b1, t_b2 = dur / 3.0, dur * 2.0 / 3.0
        bg_hex = f"0x{th['bg'][0]:02x}{th['bg'][1]:02x}{th['bg'][2]:02x}"
        bar_hex = f"0x{th['a2'][0]:02x}{th['a2'][1]:02x}{th['a2'][2]:02x}"
        fit_v = f"crop={cw}:{ch}:{cx}:{cy},scale={bw}:{bh}:force_original_aspect_ratio=increase:flags=lanczos,crop={bw}:{bh},eq=contrast=1.06:saturation=1.12,unsharp=3:3:0.5:3:3:0.0"

        inputs = [
            "-i", src,
            "-loop", "1", "-i", str(ov_t),
            "-loop", "1", "-i", str(ov_i[0]),
            "-loop", "1", "-i", str(ov_i[1]),
            "-loop", "1", "-i", str(ov_i[2]),
            "-loop", "1", "-i", str(outro_jpg),
        ]
        if cap_mov:
            inputs += ["-i", str(cap_mov)]

        tot_est = tease_d + dur + outro_d
        g = [
            # 1) Pre-roll Highlight Tease (2.2s, âm thanh gốc thật)
            f"color=c={bg_hex}:s={W}x{H}:r={FPS}:d={tease_d:.3f}[tb];"
            f"[0:v]trim={t_s0:.3f}:{t_s0 + tease_d:.3f},setpts=PTS-STARTPTS,fps={FPS},{fit_v}[tv];"
            f"[tb][tv]overlay={bx}:{by}:shortest=1[tb1];[tb1][1:v]overlay=0:0:shortest=1[t]",
            # 2) Full Clip với 3 hiệp Lower-Third + Sân Kim Cương tự chuyển (1회 -> 2회 -> 3회)
            f"color=c={bg_hex}:s={W}x{H}:r={FPS}:d={dur:.3f}[mb];"
            f"[0:v]trim=0:{dur:.3f},setpts=PTS-STARTPTS,fps={FPS},{fit_v}[mv];"
            f"[mb][mv]overlay={bx}:{by}:shortest=1[mb1];"
            f"[mb1][2:v]overlay=0:0:shortest=1:enable='lt(t,{t_b1:.3f})'[mb2];"
            f"[mb2][3:v]overlay=0:0:shortest=1:enable='between(t,{t_b1:.3f},{t_b2:.3f})'[mb3];"
            f"[mb3][4:v]overlay=0:0:shortest=1:enable='gte(t,{t_b2:.3f})'" + ("[mb4];[mb4][6:v]overlay=0:1365:shortest=1[m]" if cap_mov else "[m]"),
            # 3) Fan Vote Outro Card (2.6s zoom nhẹ)
            f"[5:v]trim=0:{outro_d:.3f},setpts=PTS-STARTPTS,fps={FPS},fade=t=in:st=0:d=0.20[e]",
            f"[t][m][e]concat=n=3:v=1:a=0,drawbox=x=0:y=0:w='min({W},max(2,{W}*t/{tot_est:.3f}))':h=12:color={bar_hex}@1.0:t=fill[v]",
        ]

        # Giữ nguyên 100% âm thanh gốc thật (giọng cầu thủ / tiếng sân vận động), chỉ loudnorm -14 LUFS
        has_a = ve._has_audio(src)
        aud = "[0:a]"
        if not has_a:
            g.append(f"anullsrc=r=48000:cl=stereo:d={dur:.3f}[a0]")
            aud = "[a0]"
        g.append(f"{aud}asplit=2[ta0][ma0]")
        g.append(f"[ta0]atrim={t_s0:.3f}:{t_s0 + tease_d:.3f},asetpts=PTS-STARTPTS,aresample=48000,apad=whole_dur={tease_d:.3f},aformat=channel_layouts=stereo[t3]")
        g.append(f"[ma0]atrim=0:{dur:.3f},asetpts=PTS-STARTPTS,aresample=48000,apad=whole_dur={dur:.3f},aformat=channel_layouts=stereo[m3]")
        g.append(f"anullsrc=r=48000:cl=stereo:d={outro_d:.3f}[e3]")
        g.append("[t3][m3][e3]concat=n=3:v=0:a=1,loudnorm=I=-14:TP=-1.5:LRA=11[a]")

        out_p = Path(out); out_p.parent.mkdir(parents=True, exist_ok=True)
        df._run([
            df._bin("ffmpeg"), "-v", "error", "-y", *df._fthreads(), *inputs,
            "-filter_complex", ";".join(g), "-map", "[v]", "-map", "[a]",
            *df._venc(), "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", "48000",
            "-shortest", "-movflags", "+faststart", str(out_p),
        ], timeout=300)

    _, _, final_dur = df.probe_video(str(out))
    if min_total and final_dur < min_total:
        Path(out).unlink(missing_ok=True)
        raise ValueError(f"video baseball_kr dựng {final_dur:.1f}s ngắn hơn yêu cầu {min_total:.0f}s")
    return {"genre": "baseball_kr", "theme": th["name"], "duration": final_dur, "cues": len(cues), "headline": plan["headline"]}
