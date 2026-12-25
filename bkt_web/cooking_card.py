"""Công thức edit Phương án C — 1-MINUTE KITCHEN CARD (2 món nối ~63–67s chuẩn BKT) cho kênh @1minute.cooking (#266, GB).

Phong cách Warm Modern Cookbook Editorial:
  - Nền kem ấm (#F7F2EA) + thẻ công thức trắng ấm (#FFFDF9) + chữ than chì (#1B1815) + 2 màu nhấn đối lập cho Món 1 & Món 2.
  - Tự đọc công thức thật từ YouTube description / transcript (Calo, Protein, khẩu phần, nguyên liệu) — tuyệt đối không bịa số liệu.
  - Tự dùng Gemini Vision (trên Xeon) nhìn lưới 20 khung hình có vạch % để loại 100% cảnh lộ mặt chủ kênh, bán sách, chai tài trợ,
    chữ/phụ đề cháy sẵn của nguồn; có CV fallback lọc mặt + crop an toàn y=23%..70% khi không có Gemini.
  - Nối 2 món kèm Split Hero Hook -> 4 bước Món 1 + Dual-View Macro -> Hook chuyển món (chuông bếp) -> 4 bước Món 2 -> Outro
    "PAUSE & SAVE + COMMENT 1 OR 2" tóm tắt đủ 2 thẻ công thức.
  - Thay 100% âm thanh gốc bằng giọng UK (en-GB-SoniaNeural) + nhạc bếp Warm Lo-Fi Acoustic biến thiên theo seed + SFX (-14 LUFS).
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

CREAM = (247, 242, 234)
CARD_W = (255, 253, 249, 252)
INK = (27, 24, 21, 255)
MUTED = (112, 102, 92, 255)
BORDER = (224, 214, 200, 255)
TERRA = (217, 78, 42, 255)
HERB = (42, 111, 78, 255)
BERRY = (186, 56, 78, 255)
TEAL = (34, 104, 118, 255)
GOLD = (224, 152, 28, 255)
DARK_PILL = (28, 24, 21, 232)
WHITE = (255, 255, 255, 255)

ACCENT_PAIRS = [
    (TERRA, HERB),
    (HERB, TERRA),
    (BERRY, TEAL),
    ((202, 103, 2, 255), (40, 94, 97, 255)),
    ((180, 42, 72, 255), (29, 78, 137, 255)),
    ((37, 99, 235, 255), (217, 119, 6, 255)),
    ((13, 148, 136, 255), (225, 29, 72, 255)),
    ((124, 58, 237, 255), (217, 119, 6, 255)),
    ((190, 24, 93, 255), (21, 128, 61, 255)),
    ((180, 83, 9, 255), (15, 118, 110, 255)),
]
TOP_BADGES = [
    "1 MINUTE COOKING  •  UK",
    "60-SEC KITCHEN  •  UK",
    "1-MIN RECIPES  •  UK",
    "EASY UK MEALS  •  60S",
]

HOT_WORDS = {
    "crispy", "creamy", "golden", "protein", "calories", "kcal", "save", "comment",
    "unreal", "sixty", "seconds", "dish", "one", "two", "tender", "silky", "crunch",
    "air-fry", "air", "fryer", "slow", "cooker", "juicy", "melted", "spicy", "sweet",
    "healthy", "budget", "quick", "easy", "dinner", "breakfast", "lunch", "pie", "curry",
}
HOT_WORDS_KR = {
    "바삭", "바삭하게", "고소", "초간단", "1분", "저장", "댓글", "꿀팁", "비법", "완성",
    "겉바속촉", "황금비율", "핵심", "마법", "중독", "저녁", "한끼", "재료", "레시피", "진짜",
}
HOT_WORDS_JP = {
    "サクサク", "ジューシー", "簡単", "1分", "保存", "コメント", "完成", "絶品", "時短", "レシピ", "今夜", "最高",
}

_COOK_UI = {
    "en": {
        "badges": TOP_BADGES,
        "hero_2_h1": "2 EASY UK RECIPES",
        "hero_2_sub": "BOTH IN 60 SECONDS  •  WHICH WINS?",
        "hero_1_h1": "1-MINUTE RECIPE",
        "hero_1_sub": "60-SEC KITCHEN  •  SAVE FOR TONIGHT",
        "dish_label": "DISH",
        "dish_one": "1  •  DISH ONE",
        "dish_two": "2  •  DISH TWO",
        "recipe_badge": "1-MIN RECIPE",
        "step_lbl": "STEP",
        "ing_lbl": "INGREDIENTS",
        "finished_fmt": "DISH 0{n}  •  FINISHED",
        "plated_lbl": "PLATED RESULT",
        "macro_sub": "CLOSE-UP TEXTURE  •  READY IN MINUTES",
        "macro_lbl": "MACRO CLOSE-UP",
        "trans_badge": "DISH 01 DONE  •  NEXT UP",
        "trans_h1": "WAIT FOR DISH 2!",
        "trans_sub": "Wait till you see how easy this one is...",
        "outro_badge": "PAUSE & SAVE THIS RECIPE",
        "outro_2_h1": "WHICH ONE TONIGHT?",
        "outro_2_sub": "DISH 1   vs   DISH 2   •   FULL INGREDIENTS",
        "outro_2_cta": "COMMENT  1  OR  2  BELOW!",
        "outro_2_cta2": "HIT SAVE FOR EASY WEEKDAY MEALS",
        "outro_1_cta": "SAVE THIS FOR DINNER!",
        "outro_1_cta2": "FOLLOW FOR 60-SEC UK RECIPES",
        "hashtags": "#ukfood #easyrecipes #highprotein #mealprep #1minutecooking #fypuk",
    },
    "kr": {
        "badges": ["1분 초간단 레시피  •  KR", "오늘 뭐 먹지?  •  1분 요리", "집밥 꿀레시피  •  60초", "초간단 한끼  •  KR"],
        "hero_2_h1": "초간단 1분 레시피 2가지",
        "hero_2_sub": "오늘 저녁 메뉴  •  둘 중 뭐 먹을래?",
        "hero_1_h1": "1분 초간단 집밥",
        "hero_1_sub": "저장해두고 오늘 저녁 바로 만들어보세요!",
        "dish_label": "메뉴",
        "dish_one": "1  •  첫 번째 요리",
        "dish_two": "2  •  두 번째 요리",
        "recipe_badge": "1분 레시피",
        "step_lbl": "STEP",
        "ing_lbl": "핵심 재료",
        "finished_fmt": "메뉴 0{n}  •  완성",
        "plated_lbl": "완성 비주얼",
        "macro_sub": "겉바속촉 클로즈업  •  지금 바로 저장!",
        "macro_lbl": "핵심 클로즈업",
        "trans_badge": "첫 번째 완성  •  다음 요리",
        "trans_h1": "두 번째가 진짜입니다!",
        "trans_sub": "더 간단한 꿀레시피가 이어집니다...",
        "outro_badge": "잠깐 멈추고 레시피 저장!",
        "outro_2_h1": "오늘 저녁 1번 vs 2번?",
        "outro_2_sub": "메뉴 1   vs   메뉴 2   •   재료 한눈에 보기",
        "outro_2_cta": "댓글에  1  또는  2  남겨주세요!",
        "outro_2_cta2": "저장해두고 이번 주 저녁에 바로 도전",
        "outro_1_cta": "저장하고 오늘 저녁 도전!",
        "outro_1_cta2": "팔로우하고 매일 1분 집밥 레시피 받기",
        "hashtags": "#집밥레시피 #1분요리 #초간단요리 #자취요리 #오늘저녁 #틱톡푸드",
    },
    "jp": {
        "badges": ["1分かんたんレシピ  •  JP", "今日のごはん  •  時短料理", "おうちご飯  •  60秒レシピ", "ズボラ飯  •  JP"],
        "hero_2_h1": "1分かんたんレシピ2選",
        "hero_2_sub": "今夜どっち作る？  •  保存必須",
        "hero_1_h1": "1分かんたんレシピ",
        "hero_1_sub": "保存して今夜すぐ作ってみて！",
        "dish_label": "レシピ",
        "dish_one": "1  •  1品目",
        "dish_two": "2  •  2品目",
        "recipe_badge": "1分レシピ",
        "step_lbl": "STEP",
        "ing_lbl": "材料ポイント",
        "finished_fmt": "レシピ 0{n}  •  完成",
        "plated_lbl": "完成ビジュアル",
        "macro_sub": "焼きたてアップ  •  保存して作ろう",
        "macro_lbl": "アップで見る",
        "trans_badge": "1品目完成  •  次はこちら",
        "trans_h1": "2品目がもっと簡単！",
        "trans_sub": "今すぐ試したくなる時短レシピ...",
        "outro_badge": "一時停止してレシピ保存！",
        "outro_2_h1": "今夜作るなら1番？2番？",
        "outro_2_sub": "1品目   vs   2品目   •   材料まとめ",
        "outro_2_cta": "コメントで  1  か  2  を教えて！",
        "outro_2_cta2": "保存して今週の晩ごはんに",
        "outro_1_cta": "保存して今夜作ってみて！",
        "outro_1_cta2": "フォローで毎日1分レシピ",
        "hashtags": "#時短レシピ #簡単レシピ #おうちごはん #料理動画 #今日のごはん #おすすめ",
    },
}


def _lang_of(country: str) -> str:
    cc = str(country or "GB").upper().strip()
    if cc == "KR":
        return "kr"
    if cc == "JP":
        return "jp"
    return "en"


def _voice_for(country: str) -> str:
    cc = str(country or "GB").upper().strip()
    if cc == "KR":
        return "ko-KR-SunHiNeural"
    if cc == "JP":
        return "ja-JP-NanamiNeural"
    if cc in ("GB", "UK"):
        return "en-GB-SoniaNeural"
    return "en-US-AriaNeural"

FOOD_GRADE = (
    "eq=contrast=1.07:brightness=0.015:saturation=1.14,"
    "colorbalance=rs=0.03:gs=0.01:bs=-0.03,"
    "unsharp=5:5:0.75:3:3:0.0"
)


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


def _probe_dur(path: str) -> float:
    out = _run([
        _bin("ffprobe"), "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", str(path),
    ], timeout=30)
    return float(out.strip() or 0.0)


def _pick_font(heavy: bool = True, lang: str = "en") -> Tuple[str, int]:
    if lang == "kr":
        cands = (
            [
                ("C:/Windows/Fonts/malgunbd.ttf", 0),
                ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 6),
                ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 1),
                ("/usr/share/fonts/truetype/noto/NotoSansKR-Bold.ttf", 0),
            ]
            if heavy
            else [
                ("C:/Windows/Fonts/malgunbd.ttf", 0),
                ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 4),
                ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 1),
                ("/usr/share/fonts/truetype/noto/NotoSansKR-Regular.ttf", 0),
            ]
        )
    elif lang == "jp":
        cands = (
            [
                ("C:/Windows/Fonts/meiryob.ttc", 0),
                ("C:/Windows/Fonts/YuGothB.ttc", 0),
                ("/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc", 0),
                ("/System/Library/Fonts/Hiragino Sans GB.ttc", 2),
                ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
                ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 6),
            ]
            if heavy
            else [
                ("C:/Windows/Fonts/meiryob.ttc", 0),
                ("C:/Windows/Fonts/YuGothM.ttc", 0),
                ("/System/Library/Fonts/ヒラギノ角ゴシック W4.ttc", 0),
                ("/System/Library/Fonts/Hiragino Sans GB.ttc", 0),
                ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", 0),
                ("/System/Library/Fonts/AppleSDGothicNeo.ttc", 4),
            ]
        )
    else:
        cands = (
            [
                ("C:/Windows/Fonts/ariblk.ttf", 0),
                ("C:/Windows/Fonts/arialbd.ttf", 0),
                ("/System/Library/Fonts/Supplemental/Arial Black.ttf", 0),
                ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
                ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
                ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
            ]
            if heavy
            else [
                ("C:/Windows/Fonts/arialbd.ttf", 0),
                ("C:/Windows/Fonts/segoeuib.ttf", 0),
                ("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 0),
                ("/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf", 0),
                ("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf", 0),
            ]
        )
    for p, idx in cands:
        if Path(p).is_file():
            return p, idx
    return ("", 0)


_FONT_CACHE: Dict[Tuple[bool, str], Tuple[str, int]] = {}


def _has_cjk(text: str) -> str:
    for ch in text or "":
        o = ord(ch)
        if 0xAC00 <= o <= 0xD7A3 or 0x1100 <= o <= 0x11FF:
            return "kr"
        if 0x3040 <= o <= 0x30FF or 0x4E00 <= o <= 0x9FFF:
            return "jp"
    return ""


def _font(heavy: bool, size: int, lang: str = "en") -> ImageFont.FreeTypeFont:
    key = (bool(heavy), lang)
    if key not in _FONT_CACHE:
        fp, idx = _pick_font(heavy, lang)
        if not fp and lang != "en":
            fp, idx = _pick_font(heavy, "en")
        _FONT_CACHE[key] = (fp, idx)
    fp, idx = _FONT_CACHE[key]
    if not fp:
        return ImageFont.load_default()
    try:
        return ImageFont.truetype(fp, size, index=idx)
    except OSError:
        return ImageFont.truetype(fp, size)


def _fit_font(text: str, max_w: int, max_size: int, heavy: bool = True, lang: str = "en") -> ImageFont.FreeTypeFont:
    eff_lang = _has_cjk(text) or lang
    dr = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
    for sz in range(max_size, 18, -2):
        f = _font(heavy, sz, lang=eff_lang)
        bb = dr.textbbox((0, 0), text, font=f)
        if (bb[2] - bb[0]) <= max_w:
            return f
    return _font(heavy, 18, lang=eff_lang)


def _strip_emoji(s: str) -> str:
    return re.sub(r"[\U00010000-\U0010ffff\u2600-\u27bf\ufe0f]+", "", s or "")


def _clean_title(title: str, lang: str = "en") -> str:
    s = _strip_emoji(title)
    s = re.sub(r"#\S+", "", s)
    s = re.sub(r"\s*\|\s*.*$", "", s)
    s = re.sub(r"\s+", " ", s).strip(" -|•,:")
    if s:
        return s
    return {"kr": "초간단 1분 레시피", "jp": "1分かんたんレシピ"}.get(lang, "EASY 1-MIN RECIPE")


def _cut_words(text: str, max_chars: int) -> str:
    s = re.sub(r"\s+", " ", _strip_emoji(text)).strip()
    if len(s) <= max_chars:
        return s
    cut = s[:max_chars].rsplit(" ", 1)[0].strip(" ,;:-•")
    return cut if len(cut) >= max(4, max_chars // 2) else s[:max_chars].strip(" ,;:-•")


def _short_words(text: str, max_words: int = 15, lang: str = "en") -> str:
    s = re.sub(r"\s+", " ", _strip_emoji(text)).strip()
    if lang == "jp" and len(s.split()) <= 2:
        if len(s) <= 56:
            return s
        return s[:56].rstrip("、, ") + "。"
    ws = s.split()
    if len(ws) <= max_words:
        return " ".join(ws)
    out = " ".join(ws[:max_words]).rstrip(",;:-")
    return out if out.endswith((".", "!", "?", "。")) else out + "."


# ---------------------------------------------------------------------------
# 1. Trích xuất công thức thật từ YouTube description / title / transcript
# ---------------------------------------------------------------------------

def parse_recipe_meta(title: str, description: str = "", transcript: str = "", lang: str = "en") -> Dict[str, Any]:
    """Đọc đúng Calo / Protein / khẩu phần / danh sách nguyên liệu từ mô tả nguồn — không bịa số liệu."""
    clean_t = _clean_title(title, lang=lang)
    blob = f"{clean_t}\n{description or ''}\n{transcript or ''}"

    kcal = ""
    m_cal = re.search(r"\b(\d{2,4})\s*(?:k?cals?|calories|칼로리)\b", blob, re.I)
    if m_cal:
        val = int(m_cal.group(1))
        if 60 <= val <= 1400:
            kcal = f"{val} KCAL"

    protein = ""
    m_pro = re.search(r"\b(\d{1,3})\s*g(?:rams?)?\s*(?:of\s*)?protein\b", blob, re.I)
    if not m_pro and lang == "kr":
        m_pro = re.search(r"단백질\s*(\d{1,3})\s*g", blob, re.I)
    if m_pro:
        val = int(m_pro.group(1))
        if 5 <= val <= 150:
            protein = f"단백질 {val}G" if lang == "kr" else (f"たんぱく質 {val}G" if lang == "jp" else f"{val}G PROTEIN")

    serves = ""
    m_srv = re.search(r"\b(?:serves?|makes?)\s*(\d{1,2})\b", blob, re.I)
    if m_srv:
        serves = f"SERVES {m_srv.group(1)}"
    elif lang == "kr":
        m_ks = re.search(r"(\d{1,2})\s*인분", blob)
        if m_ks:
            serves = f"{m_ks.group(1)}인분"
    elif lang == "jp":
        m_js = re.search(r"(\d{1,2})\s*人分", blob)
        if m_js:
            serves = f"{m_js.group(1)}人分"
    else:
        m_pot = re.search(r"\b(\d{1,2})\s*(pots?|portions?|servings?|bars?|bites?|cookies?|wraps?)\b", blob, re.I)
        if m_pot:
            serves = f"{m_pot.group(1)} {m_pot.group(2).upper()}"

    low = blob.lower()
    if any(k in low for k in ("air fryer", "airfryer", "air-fry", "air fry", "에어프라이어", "ノンフライヤー")):
        method_tag = {"kr": "에어프라이어", "jp": "ノンフライヤー"}.get(lang, "AIR FRYER")
    elif any(k in low for k in ("slow cooker", "slowcooker", "crockpot")):
        method_tag = {"kr": "슬로우쿠커", "jp": "じっくり煮込み"}.get(lang, "SLOW COOKER")
    elif any(k in low for k in ("no bake", "fridge", "노오븐", "전자레인지", "レンジ")):
        method_tag = {"kr": "노오븐 초간단", "jp": "レンジで時短"}.get(lang, "NO BAKE")
    else:
        method_tag = {"kr": "원팬 요리", "jp": "ワンパン時短"}.get(lang, "ONE POT")

    # Trích dòng nguyên liệu sạch từ description (hỗ trợ cả dòng phẩy kiểu Hàn/Nhật)
    ing_lines: List[str] = []
    in_ing = False
    kr_dish_hint = ""
    for raw in (description or "").splitlines():
        ln = re.sub(r"\s+", " ", _strip_emoji(raw)).strip()
        if not ln:
            if in_ing and len(ing_lines) >= 3:
                break
            continue
        low_ln = ln.lower()
        if lang == "kr" and not kr_dish_hint and any(raw.lstrip().startswith(m) for m in ("🔔", "✨", "🍳", "🍽", "[")):
            cand_n = re.sub(r"\(.*?\)", "", ln).strip(" .[]•-*:")
            if 2 <= len(cand_n) <= 22 and not any(w in cand_n for w in ("재료", "영상", "레시피")):
                kr_dish_hint = cand_n
        if re.match(r"^(?:ingredients?|you(?:'ll)? need|재료|준비물|材料)\b", low_ln):
            in_ing = True
            continue
        if re.match(r"^(?:method|instructions?|directions?|steps?|how to|pre-?order|comment\b|buy\b|link\b|shop\b|book\b|http|www\.|#|만드는\s*법|조리\s*순서|作り方)", low_ln):
            if in_ing:
                break
            continue
        if any(bad in low_ln for bad in ("http://", "https://", "cookbook", "comment ", "무단", "복제", "허가 없이", "고정댓글", "풀 영상", "간단하게 볼 수 있는", "구독", "좋아요")):
            continue
        # Dòng nguyên liệu ngăn cách bằng dấu phẩy (rất phổ biến trên kênh ẩm thực KR/JP)
        if lang in ("kr", "jp") and ln.count(",") >= 2 and re.search(r"\d+\s*(?:g|ml|T|t|개|스푼|큰술|컵|大さじ|小さじ|個)", ln):
            for part in ln.split(","):
                p = part.strip(" .•-*")
                if 2 <= len(p) <= 36:
                    ing_lines.append(p)
                if len(ing_lines) >= 10:
                    break
            if len(ing_lines) >= 5:
                continue
        looks_ing = (
            ln.startswith(("-", "•", "*", "·"))
            or bool(re.match(r"^\d+[\d/\.\-\s]*(?:g|kg|ml|l|tbsp|tsp|cup|cups|tin|tins|can|cans|clove|cloves|slice|slices|sheet|sheets|x\b)\b", low_ln))
            or bool(re.match(r"^(?:a |half |1 |2 |3 |4 |5 |6 |8 |pinch |handful )", low_ln))
        )
        if in_ing or looks_ing:
            cleaned = re.sub(r"^(?:[-•*·]+|\d+[.)])\s*", "", ln).strip()
            if 3 <= len(cleaned) <= 72 and not cleaned.lower().startswith(("serve", "cook ", "bake ", "place ", "mix ", "stir ")):
                ing_lines.append(cleaned)
            if len(ing_lines) >= 10:
                break

    pills: List[str] = []
    if kcal:
        pills.append(kcal)
    if protein:
        pills.append(protein)
    if serves:
        pills.append(serves)
    if len(pills) < 3:
        pills.append(method_tag)
    if len(pills) < 3:
        pills.append({"kr": "초간단 집밥", "jp": "1分レシピ"}.get(lang, "EASY RECIPE"))
    if len(pills) < 3 and lang in ("kr", "jp"):
        pills.append("1분 완성" if lang == "kr" else "今夜のおかず")

    if lang == "en":
        short_dish = _cut_words(
            re.sub(r"^(?:slow\s*cooker|air\s*fryer|super\s*easy|healthy|lazy|homemade)[,\s:-]+", "", clean_t, flags=re.I).strip() or clean_t,
            24,
        ).upper()
    else:
        base_name = kr_dish_hint or clean_t
        short_dish = _cut_words(base_name, 18)

    return {
        "title": clean_t,
        "dish_name": short_dish,
        "short_name": _cut_words(short_dish, 14 if lang != "en" else 18),
        "kcal": kcal,
        "protein": protein,
        "serves": serves,
        "method_tag": method_tag,
        "pills": pills[:3],
        "ingredients": ing_lines,
        "description": (description or "")[:2400],
        "transcript": (transcript or "")[:1800],
    }


# ---------------------------------------------------------------------------
# 2. Vision Grid + Gemini Vision Planner + CV Fallback (chống mặt & chữ nguồn)
# ---------------------------------------------------------------------------

def _build_vision_grid(src: str, dur: float, out_jpg: Path, tmp: Path) -> Path:
    """Ghép lưới 5x4 (20 khung dọc 9:16) kèm mốc giây và vạch % ngang y=20/40/60/80 để Gemini khoanh crop sạch."""
    cell_w, cell_h = 216, 384
    n_frames = 20
    t_start, t_end = min(0.4, dur * 0.05), max(0.8, dur - 0.35)
    ts = [round(t_start + (t_end - t_start) * (i / max(1, n_frames - 1)), 2) for i in range(n_frames)]
    cols, rows = 5, 4
    canvas = Image.new("RGB", (cols * cell_w, rows * cell_h), (18, 18, 20))
    dr = ImageDraw.Draw(canvas)
    f_ts = _font(True, 16)
    f_ax = _font(False, 11)

    for idx, t in enumerate(ts):
        jp = tmp / f"cg_{idx:02d}.jpg"
        _run([
            _bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{t:.2f}", "-i", src,
            "-frames:v", "1", "-vf", f"scale={cell_w}:{cell_h}:force_original_aspect_ratio=decrease,pad={cell_w}:{cell_h}:(ow-iw)/2:(oh-ih)/2",
            "-q:v", "3", str(jp),
        ], timeout=30)
        im = Image.open(jp).convert("RGB")
        ox, oy = (idx % cols) * cell_w, (idx // cols) * cell_h
        canvas.paste(im, (ox, oy))
        for p in (20, 40, 60, 80):
            gy = oy + int(cell_h * p / 100)
            dr.line([(ox, gy), (ox + cell_w, gy)], fill=(255, 65, 65), width=1)
            dr.text((ox + 3, gy + 1), f"y{p}", font=f_ax, fill=(255, 115, 115))
        dr.rectangle([ox + 4, oy + 4, ox + 78, oy + 24], fill=(0, 0, 0))
        dr.text((ox + 7, oy + 5), f"t={t:.1f}s", font=f_ts, fill=(255, 225, 40))
    canvas.save(out_jpg, quality=86)
    return out_jpg


def _pct_to_px_crop(box: Any, src_w: int, src_h: int, default_box: Tuple[int, int, int, int], lang: str = "en") -> Tuple[int, int, int, int]:
    """Chuyển [x1%, y1%, x2%, y2%] thành (cx, cy, cw, ch) an toàn trong khung nguồn."""
    if not isinstance(box, (list, tuple)) or len(box) != 4:
        return default_box
    try:
        x1, y1, x2, y2 = [float(v) for v in box]
    except (TypeError, ValueError):
        return default_box
    if x2 < x1:
        x1, x2 = x2, x1
    if y2 < y1:
        y1, y2 = y2, y1
    x1 = max(0.0, min(60.0, x1))
    x2 = max(x1 + 38.0, min(100.0, x2))
    if lang in ("kr", "jp"):
        # Shorts ẩm thực KR/JP thường có banner đen y0..24%, thanh nguyên liệu cháy sẵn y24..36%, footer y84..100%
        y1 = max(36.0, min(68.0, y1))
        y2 = max(y1 + 26.0, min(82.0, y2))
    else:
        y1 = max(5.0, min(68.0, y1))
        # Chặn vùng phụ đề/chữ công thức cháy sẵn của Shorts (thường y=72%..85%) nếu khung mở rộng quá sâu
        if y2 > 72.0 and y1 < 46.0:
            y2 = 71.0
        y2 = max(y1 + 26.0, min(84.0, y2))
    cx = int(round(src_w * x1 / 100.0))
    cy = int(round(src_h * y1 / 100.0))
    cw = max(320, min(src_w - cx, int(round(src_w * (x2 - x1) / 100.0))))
    ch = max(320, min(src_h - cy, int(round(src_h * (y2 - y1) / 100.0))))
    return (cx - cx % 2, cy - cy % 2, cw - cw % 2, ch - ch % 2)


def _clamp_range(t0: float, t1: float, dur: float) -> Tuple[float, float]:
    a = max(0.15, min(max(0.2, dur - 1.0), float(t0)))
    b = max(a + 0.70, min(max(0.95, dur - 0.15), float(t1)))
    if b - a < 0.65:
        a = max(0.15, b - 0.85)
    return round(a, 2), round(b, 2)


def _ask_gemini_cook(prompt: str, img_path: str) -> Optional[Dict[str, Any]]:
    """Thử Gemini Web (Xeon CDP) trước; nếu không khả dụng dùng Gemini API key trong key_vault."""
    llms = [x.strip() for x in os.environ.get("TOKMATRIX_TRANSFORM_LLM", "").split(",") if x.strip()]
    if "gemini" in llms:
        try:
            from bkt_web import chatgpt_web, transform_script
            if any(chatgpt_web._reachable(chatgpt_web.PROVIDERS[n]["cdp"]) for n in chatgpt_web.GEMINI_NAMES):
                for _ in range(2):
                    ans = transform_script.ask_gemini(prompt, [img_path])
                    if isinstance(ans, dict) and isinstance(ans.get("steps"), list) and len(ans["steps"]) >= 3:
                        return ans
                    import time as _t
                    _t.sleep(2.0)
        except Exception:
            pass
    try:
        import base64
        from bkt_web import key_vault, xavier_meme
        api_key = key_vault.get_key("ai.gemini") or os.environ.get("GEMINI_API_KEY", "")
        if api_key:
            parts = [
                {"text": prompt},
                {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(Path(img_path).read_bytes()).decode("ascii")}},
            ]
            ans = xavier_meme._call_gemini_json(parts, api_key)
            if isinstance(ans, dict) and isinstance(ans.get("steps"), list) and len(ans["steps"]) >= 3:
                return ans
    except Exception as e:
        print(f"[cooking_card] Gemini API fallback error: {str(e)[:120]}", flush=True)
    return None


def _plan_dish_with_gemini(
    src: str, src_w: int, src_h: int, dur: float, meta: Dict[str, Any], dish_num: int, tmp: Path, lang: str = "en",
) -> Optional[Dict[str, Any]]:
    """Dùng Gemini Vision phân tích lưới 20 khung + description thật để chọn 4 bước sạch + hero không lộ mặt/chữ."""
    if os.environ.get("TOKMATRIX_COOKING_VISION", "1") == "0":
        return None
    try:
        grid_jpg = _build_vision_grid(src, dur, tmp / f"cook_grid_d{dish_num}.jpg", tmp)
        desc_snip = meta["description"] or "(no description)"
        tr_snip = meta["transcript"] or "(no transcript)"
        if lang == "kr":
            role_txt = (
                f"You are a senior Korean food editor (1분요리 / 집밥 style) planning Dish #{dish_num} for TikTok.\n"
                "LANGUAGE RULE: Write EVERY text field (dish_name, short_name, tagline, step_title, ing_title, ing_detail, say, reveal_say, outro_bullets) "
                "in natural, appetizing KOREAN (한국어). ZERO English sentences, ZERO emojis, ZERO hashtags!\n"
            )
            field_rules = (
                "5. Write punchy Korean narration (8–12 Korean words each, NO emojis, NO hashtags) + concise Korean card text:\n"
                "   - dish_name (<=14 Korean chars, real dish name e.g. '생새우 배추전'), short_name (<=10 Korean chars), tagline (<=18 chars, real info)\n"
                "   - step_title (<=14 Korean chars), ing_title (<=22 Korean chars), ing_detail (<=30 Korean chars), say (8–12 words)\n"
                "   - reveal_say (8–12 words summarizing crispiness/flavour)\n"
                "   - outro_bullets: EXACTLY 5 concise Korean ingredient/tip bullets (<=22 chars each, real amounts from description)\n"
            )
        elif lang == "jp":
            role_txt = (
                f"You are a senior Japanese food editor (クラシル / DELISH KITCHEN style) planning Dish #{dish_num} for TikTok.\n"
                "LANGUAGE RULE: Write EVERY text field in natural, appetizing JAPANESE (日本語). ZERO English sentences, ZERO emojis, ZERO hashtags!\n"
            )
            field_rules = (
                "5. Write punchy Japanese narration (22–38 Japanese chars each, NO emojis, NO hashtags) + concise Japanese card text:\n"
                "   - dish_name (<=14 chars), short_name (<=10 chars), tagline (<=18 chars)\n"
                "   - step_title (<=14 chars), ing_title (<=22 chars), ing_detail (<=28 chars), say (22–38 chars)\n"
                "   - reveal_say (22–38 chars summarizing finished dish)\n"
                "   - outro_bullets: EXACTLY 5 concise Japanese ingredient bullets (<=22 chars each, real amounts from description)\n"
            )
        else:
            role_txt = (
                f"You are a senior UK food editor (Mob Kitchen / Bon Appétit style) planning Dish #{dish_num} "
                f"for a 60-second double-recipe TikTok video.\n"
            )
            field_rules = (
                "5. Write punchy British English narration (10–13 words each, NO emojis, NO hashtags) + concise card text:\n"
                "   - dish_name (<=24 chars ALL CAPS), short_name (<=18 chars ALL CAPS), tagline (<=26 chars, real macros/servings)\n"
                "   - step_title (<=24 chars ALL CAPS), ing_title (<=38 chars), ing_detail (<=52 chars), say (10–13 words)\n"
                "   - reveal_say (10–13 words summarizing finished dish & real calories/protein)\n"
                "   - outro_bullets: EXACTLY 5 concise ingredient/cook bullets (<=34 chars each, real amounts from description)\n"
            )
        prompt = (
            f"{role_txt}"
            f"Video duration: {dur:.1f}s | Source title: {meta['title']}\n"
            f"REAL RECIPE DESCRIPTION (use ONLY real numbers/ingredients from here, NEVER invent calories/protein):\n{desc_snip}\n"
            f"Transcript:\n{tr_snip}\n\n"
            "LOOK AT the attached 5x4 grid (20 frames, labeled t=XX.Xs, with red horizontal guides y20/y40/y60/y80).\n"
            "CRITICAL VISUAL CLEANLINESS RULES:\n"
            "1. EXCLUDE 100% of shots showing the creator's face, torso, taste-test biting/eating, cookbook promo ('Comment PREP'/'Comment TAKEAWAY'), "
            "and dark closed oven-door shots!\n"
            "2. Pick hero_clip [t0, t1] (1.0–3.0s): the MOST appetizing CLOSE-UP TABLE/POT/PLATE shot of the FINISHED dish — NEVER a person holding/eating food, NEVER raw ingredients, NEVER a text-covered endcard!\n"
            "3. Pick 4 chronological cooking steps (step 1..4), each with [t0, t1] strictly showing food/pot/bowl/cooking hands (ZERO face/person!).\n"
            "4. For hero_crop and each step's crop, output [x1%, y1%, x2%, y2%] tightly framing ONLY clean food/pot with ZERO readable source text:\n"
            "   - CROP OUT ALL burned-in yellow/white subtitles (usually y72..y85) AND top header bars (usually y0..y24)!\n"
            "   - CROP OUT ALL large white/black recipe overlay captions (amounts, timers, titles) "
            "which often sit at y15..y35 OR y60..y78 — if text appears at the bottom of a step, set y2 <= 60; if at the top, set y1 >= 30!\n"
            "   - CROP OUT ALL sponsor bottles/appliance logos and human faces!\n"
            "   - Prefer a clean tight food box like [4, 24, 96, 70] (or tighter whenever text overlays appear).\n"
            f"{field_rules}\n"
            'Return ONLY valid JSON: {"dish_name":"...","short_name":"...","tagline":"...",'
            '"hero_clip":[24.5,27.0],"hero_crop":[4,23,96,72],"reveal_say":"...",'
            '"steps":[{"t0":6.5,"t1":9.5,"crop":[4,24,96,72],"step_title":"...","ing_title":"...","ing_detail":"...","say":"..."}],'
            '"outro_bullets":["...","...","...","...","..."]}'
        )
        ans = _ask_gemini_cook(prompt, str(grid_jpg))
        if not isinstance(ans, dict) or not isinstance(ans.get("steps"), list) or len(ans["steps"]) < 3:
            print(f"[cooking_card] Gemini thiếu steps cho Dish {dish_num} -> fallback CV", flush=True)
            return None

        if lang in ("kr", "jp"):
            default_crop = (int(src_w * 0.03) & ~1, int(src_h * 0.36) & ~1, int(src_w * 0.94) & ~1, int(src_h * 0.46) & ~1)
        else:
            default_crop = (int(src_w * 0.04) & ~1, int(src_h * 0.23) & ~1, int(src_w * 0.92) & ~1, int(src_h * 0.49) & ~1)
        hc = ans.get("hero_clip")
        if isinstance(hc, (list, tuple)) and len(hc) >= 2:
            h0, h1 = _clamp_range(hc[0], hc[1], dur)
        else:
            h0, h1 = _clamp_range(max(0.4, dur * 0.72), min(dur - 0.5, dur * 0.85), dur)
        hero_crop = _pct_to_px_crop(ans.get("hero_crop"), src_w, src_h, default_crop, lang=lang)

        steps: List[Dict[str, Any]] = []
        raw_steps = ans["steps"][:4]
        while len(raw_steps) < 4:
            raw_steps.append(raw_steps[-1])
        def_detail = {"kr": "중불에서 노릇하게 익혀주세요", "jp": "こんがり焼き色がつくまで加熱"}.get(lang, "Cook until tender & golden")
        for idx_s, st in enumerate(raw_steps, 1):
            if not isinstance(st, dict):
                return None
            t0, t1 = _clamp_range(st.get("t0", 1.0), st.get("t1", 3.5), dur)
            say = _short_words(str(st.get("say") or ""), 12 if lang in ("kr", "jp") else 15, lang=lang)
            if not say:
                return None
            st_title = _cut_words(str(st.get("step_title") or f"STEP {idx_s}"), 25 if lang == "en" else 18)
            steps.append({
                "clips": [(t0, t1)],
                "crop": _pct_to_px_crop(st.get("crop"), src_w, src_h, default_crop, lang=lang),
                "step_title": st_title.upper() if lang == "en" else st_title,
                "ing_title": _cut_words(str(st.get("ing_title") or meta["dish_name"]), 40 if lang == "en" else 28),
                "ing_detail": _cut_words(str(st.get("ing_detail") or def_detail), 56 if lang == "en" else 38),
                "say": say,
                "hflip": idx_s > 1 or dish_num == 2,
            })

        if not steps:
            return None
        # Post-guard: nếu hero_clip dính mặt người (chủ yếu clip UK/US quay cận người ăn thử) -> đổi sang Step 4.
        # Bỏ qua với góc quay bếp trên xuống KR/JP vì bánh chiên/món vàng giòn có sắc độ giống tông da.
        if lang == "en":
            try:
                t_mid = (h0 + h1) * 0.5
                raw_h = subprocess.run([
                    _bin("ffmpeg"), "-v", "error", "-ss", f"{t_mid:.2f}", "-i", src,
                    "-frames:v", "1", "-vf", "scale=108:192", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
                ], capture_output=True, timeout=20).stdout
                if len(raw_h) >= 108 * 192 * 3:
                    fr_h = np.frombuffer(raw_h[:108 * 192 * 3], dtype=np.uint8).reshape(192, 108, 3).astype(np.int16)
                    hd = fr_h[8:72, 26:82]
                    r, g, b = hd[:, :, 0], hd[:, :, 1], hd[:, :, 2]
                    if float(((r > 95) & (g > 40) & (b > 20) & ((r - g) > 15) & (r > b)).mean()) >= 0.10:
                        h0, h1 = steps[-1]["clips"][0]
                        hero_crop = steps[-1]["crop"]
                        print(f"[cooking_card] Dish {dish_num} hero dính mặt người -> đổi sang Step 4 ({h0}..{h1}s)", flush=True)
            except Exception:
                pass

        bullets = [
            _cut_words(str(b).lstrip("•-* "), 35 if lang == "en" else 28)
            for b in (ans.get("outro_bullets") or [])
            if str(b).strip()
        ][:5]
        if len(bullets) < 5:
            for ing in meta["ingredients"]:
                if len(bullets) >= 5:
                    break
                bullets.append(_cut_words(ing, 35 if lang == "en" else 28))
        pad_bl = {"kr": f"{meta['method_tag']} 초간단 완성", "jp": f"{meta['method_tag']}で簡単完成"}.get(lang, meta["method_tag"].title() + " perfection")
        while len(bullets) < 5:
            bullets.append(pad_bl)

        tagline = _cut_words(str(ans.get("tagline") or " • ".join(meta["pills"][:2])), 28 if lang == "en" else 22)
        def_rev = {
            "kr": f"겉바속촉 {meta['dish_name']} 완성, 오늘 저녁 바로 만들어보세요!",
            "jp": f"{meta['dish_name']}の完成！今夜のごはんに保存して作ってみて。",
        }.get(lang, f"{meta['dish_name'].title()}, ready in minutes!")
        reveal_say = _short_words(str(ans.get("reveal_say") or def_rev), 14, lang=lang)
        dn = _cut_words(str(ans.get("dish_name") or meta["dish_name"]), 24 if lang == "en" else 18)
        sn = _cut_words(str(ans.get("short_name") or meta["short_name"]), 18 if lang == "en" else 14)
        return {
            "dish_name": dn.upper() if lang == "en" else dn,
            "short_name": sn.upper() if lang == "en" else sn,
            "tagline": tagline,
            "pills": meta["pills"],
            "hero_clip": (h0, h1),
            "hero_crop": hero_crop,
            "steps": steps,
            "reveal_say": reveal_say,
            "outro_bullets": bullets[:5],
            "planner": "gemini",
        }
    except Exception as e:  # noqa: BLE001
        print(f"[cooking_card] Gemini vision fallback sang CV cho Dish {dish_num}: {str(e)[:140]}", flush=True)
        return None


def _detect_clean_food_intervals(src: str, dur: float, tmp: Path) -> Tuple[List[Tuple[float, float]], Tuple[float, float]]:
    """CV fallback: lấy 1fps toàn clip, lọc cảnh lộ mặt người (skin ratio vùng trên-giữa) & cắt đuôi bán sách."""
    raw = subprocess.run([
        _bin("ffmpeg"), "-v", "error", "-i", src,
        "-vf", "fps=1,scale=108:192", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], capture_output=True, timeout=60).stdout
    fsize = 108 * 192 * 3
    n = len(raw) // fsize
    if n < 4:
        return [(0.5, max(1.5, dur - 0.5))], (0.5, min(dur - 0.3, 2.5))

    frames = np.frombuffer(raw[:n * fsize], dtype=np.uint8).reshape(n, 192, 108, 3)
    # Bỏ 3.5s cuối nếu clip > 20s (thường là cảnh giới thiệu sách / CTA nguồn)
    usable_n = max(4, n - (3 if dur > 20.0 else 1))
    clean_sec: List[int] = []
    food_scores: List[Tuple[float, int]] = []
    for i in range(usable_n):
        fr = frames[i].astype(np.int16)
        # Vùng đầu/mặt người khi quay nói chuyện (cận cảnh lẫn bán thân đứng trong bếp)
        head = fr[10:64, 30:78]
        r, g, b = head[:, :, 0], head[:, :, 1], head[:, :, 2]
        skin = (r > 95) & (g > 40) & (b > 20) & ((r - g) > 15) & (r > b)
        skin_ratio = float(skin.mean())
        # Vùng đồ ăn chính giữa: y=24%..70%
        mid = fr[46:134, 8:100].astype(np.float32)
        sat = (mid.max(axis=2) - mid.min(axis=2)).mean()
        bright = mid.mean()
        is_clean = (skin_ratio < 0.09) and (bright > 42.0)
        if is_clean:
            clean_sec.append(i)
            # Ưu tiên cảnh nhiều màu sắc món ăn ở đoạn đầu (0..4s) hoặc đoạn thành phẩm cuối (>65%)
            pos_bonus = 1.25 if (i <= 4 or i >= int(usable_n * 0.65)) else 1.0
            food_scores.append((float(sat) * pos_bonus, i))

    if len(clean_sec) < 4:
        clean_sec = list(range(1, usable_n))
        food_scores = [(1.0, i) for i in clean_sec]

    # Gom các giây sạch liên tiếp thành đoạn
    runs: List[Tuple[float, float]] = []
    s0 = clean_sec[0]
    prev = s0
    for s in clean_sec[1:]:
        if s <= prev + 1:
            prev = s
        else:
            runs.append((float(s0) + 0.1, float(prev) + 0.9))
            s0 = prev = s
    runs.append((float(s0) + 0.1, min(dur - 0.3, float(prev) + 0.9)))

    # Chọn hero = giây có điểm màu ẩm thực cao nhất (ưu tiên nửa sau thành phẩm)
    late_scores = [x for x in food_scores if x[1] >= int(usable_n * 0.55)]
    best_hero_sec = max(late_scores or food_scores, key=lambda x: x[0])[1]
    hero = _clamp_range(max(0.3, best_hero_sec - 0.6), min(dur - 0.3, best_hero_sec + 1.4), dur)
    return runs, hero


def _plan_dish_cv_fallback(src: str, src_w: int, src_h: int, dur: float, meta: Dict[str, Any], dish_num: int, tmp: Path, lang: str = "en") -> Dict[str, Any]:
    """Fallback CV hoàn toàn tự động từ description thật + bộ lọc mặt/tối + vùng crop an toàn y=23%..70%."""
    runs, hero = _detect_clean_food_intervals(src, dur, tmp)
    clean_pts: List[float] = []
    for a, b in runs:
        t = a
        while t + 0.7 <= b:
            clean_pts.append(t)
            t += 0.8
    if len(clean_pts) < 4:
        clean_pts = [round(0.4 + (dur - 1.6) * (k / 4.0), 2) for k in range(4)]

    if lang in ("kr", "jp"):
        safe_crop = (
            int(src_w * 0.03) & ~1,
            int(src_h * 0.36) & ~1,
            int(src_w * 0.94) & ~1,
            int(src_h * 0.46) & ~1,
        )
    else:
        safe_crop = (
            int(src_w * 0.04) & ~1,
            int(src_h * 0.23) & ~1,
            int(src_w * 0.92) & ~1,
            int(src_h * 0.47) & ~1,
        )
    ings = meta["ingredients"]
    if lang == "kr":
        step_titles = ["재료 손질하기", "양념 버무리기", "노릇하게 굽기", "바삭하게 완성"]
        ing_chunks = [
            ", ".join(ings[0:2]) if ings[0:2] else meta["dish_name"],
            ", ".join(ings[2:4]) if ings[2:4] else "기본 양념과 소스 준비",
            ", ".join(ings[4:6]) if ings[4:6] else f"{meta['method_tag']} 핵심 조리",
            " • ".join(meta["pills"][:2]) + " — 바로 완성!",
        ]
        say_lines = [
            f"오늘의 초간단 집밥 {meta['dish_name']}. 먼저 {ing_chunks[0]}를 먹기 좋게 준비합니다.",
            f"이어서 {ing_chunks[1]}를 넣고 골고루 섞어 맛의 기본을 잡아주세요.",
            f"팬에 올려 중불에서 앞뒤로 노릇하고 바삭하게 구워주면 향이 살아납니다.",
            f"접시에 담아내면 겉바속촉 {meta['dish_name']} 완성, 오늘 저녁 바로 도전해보세요!",
        ]
        ing_det_def = f"{meta['method_tag']} • 1분 초간단 집밥 레시피"
        pad_bl = f"{meta['method_tag']} — 초간단 조리"
        rev_say = f"겉바속촉 {meta['dish_name']} 완성! 저장해두고 오늘 저녁 꼭 만들어보세요."
    elif lang == "jp":
        step_titles = ["材料を下ごしらえ", "味付けして混ぜる", "こんがり加熱", "仕上げて完成"]
        ing_chunks = [
            "・".join(ings[0:2]) if ings[0:2] else meta["dish_name"],
            "・".join(ings[2:4]) if ings[2:4] else "調味料をしっかり絡める",
            "・".join(ings[4:6]) if ings[4:6] else f"{meta['method_tag']}で時短調理",
            " • ".join(meta["pills"][:2]) + " — 完成！",
        ]
        say_lines = [
            f"今夜の1分レシピは{meta['dish_name']}。まずは{ing_chunks[0]}を準備します。",
            f"次に{ing_chunks[1]}を加えて、全体をよく混ぜ合わせます。",
            f"中火で香ばしく焼き上げれば、食欲そそるいい香り。",
            f"お皿に盛ったら{meta['dish_name']}の完成！今夜すぐ作ってみて。",
        ]
        ing_det_def = f"{meta['method_tag']} • 毎日作れる時短レシピ"
        pad_bl = f"{meta['method_tag']}でかんたん完成"
        rev_say = f"外はカリッと中はジューシーな{meta['dish_name']}が完成！保存して作ってみて。"
    else:
        step_titles = ["PREP THE INGREDIENTS", "BUILD THE FLAVOUR", "COOK UNTIL GOLDEN", "FINISH & SERVE HOT"]
        ing_chunks = [
            ", ".join(ings[0:2]) if ings[0:2] else meta["dish_name"].title(),
            ", ".join(ings[2:4]) if ings[2:4] else "Seasoning, herbs & sauce",
            ", ".join(ings[4:6]) if ings[4:6] else f"{meta['method_tag'].title()} cooking step",
            " • ".join(meta["pills"][:2]) + " — Ready to plate!",
        ]
        say_lines = [
            f"Dish {'one' if dish_num == 1 else 'two'}: {meta['dish_name'].lower()}. Start by prepping {ing_chunks[0].lower()}.",
            f"Next, layer in {ing_chunks[1].lower()} and mix everything thoroughly together.",
            f"Let the {meta['method_tag'].lower()} do the hard work until rich, tender, and fragrant.",
            f"Finish up and serve hot — {meta['kcal'].lower() or 'packed with flavour'} and super easy!",
        ]
        ing_det_def = f"{meta['method_tag'].title()} • Quick British weekday favourite"
        pad_bl = f"{meta['method_tag'].title()} — easy prep"
        cal_txt = meta["kcal"].lower() or "super tasty"
        pro_txt = f" and {meta['protein'].lower()}" if meta["protein"] else ""
        rev_say = f"Only {cal_txt}{pro_txt} per serving. Easy weekday winner!"

    steps: List[Dict[str, Any]] = []
    for k in range(4):
        idx = min(len(clean_pts) - 1, int(k * len(clean_pts) / 4))
        t0 = clean_pts[idx]
        t1 = min(dur - 0.3, t0 + 2.4)
        for ra, rb in runs:
            if ra - 0.15 <= t0 <= rb:
                t1 = min(rb, t0 + 3.2)
                break
        t0, t1 = _clamp_range(t0, t1, dur)
        steps.append({
            "clips": [(t0, t1)],
            "crop": safe_crop,
            "step_title": step_titles[k],
            "ing_title": _cut_words(ing_chunks[k], 38 if lang == "en" else 28),
            "ing_detail": _cut_words(ing_det_def, 52 if lang == "en" else 36),
            "say": _short_words(say_lines[k], 14, lang=lang),
            "hflip": k > 0 or dish_num == 2,
        })

    bullets = [_cut_words(x, 34 if lang == "en" else 26) for x in ings[:5]]
    while len(bullets) < 5:
        bullets.append(pad_bl)
    return {
        "dish_name": meta["dish_name"],
        "short_name": meta["short_name"],
        "tagline": _cut_words(" • ".join(meta["pills"][:2]), 26 if lang == "en" else 22),
        "pills": meta["pills"],
        "hero_clip": hero,
        "hero_crop": safe_crop,
        "steps": steps,
        "reveal_say": _short_words(rev_say, 13, lang=lang),
        "outro_bullets": bullets[:5],
        "planner": "cv",
    }


def analyze_dish(src: str, title: str, description: str, transcript: str, dish_num: int, tmp: Path, lang: str = "en") -> Dict[str, Any]:
    src_w, src_h, dur = probe_video(src)
    meta = parse_recipe_meta(title, description, transcript, lang=lang)
    plan = _plan_dish_with_gemini(src, src_w, src_h, dur, meta, dish_num, tmp, lang=lang)
    if plan is None:
        plan = _plan_dish_cv_fallback(src, src_w, src_h, dur, meta, dish_num, tmp, lang=lang)
    plan["src"] = src
    plan["src_w"] = src_w
    plan["src_h"] = src_h
    plan["dur"] = dur
    return plan


# ---------------------------------------------------------------------------
# 3. Âm thanh: Edge TTS (UK Sonia) + Nhạc bếp Lo-Fi biến thiên theo seed + SFX
# ---------------------------------------------------------------------------

def _tts_all(items: List[Tuple[str, str]], tmp: Path, voice: str = "en-GB-SoniaNeural") -> Dict[str, Dict[str, Any]]:
    import edge_tts

    async def _go():
        out: Dict[str, Dict[str, Any]] = {}
        for key, text in items:
            mp3 = tmp / f"tts_{key}.mp3"
            wav = tmp / f"tts_{key}.wav"
            words: List[Dict[str, Any]] = []

            async def _fetch():
                words.clear()
                comm = edge_tts.Communicate(text, voice=voice, rate="+10%", pitch="+0Hz")
                with open(mp3, "wb") as f:
                    async for ch in comm.stream():
                        if ch["type"] == "audio":
                            f.write(ch["data"])
                        elif ch["type"] == "WordBoundary":
                            words.append({"t": ch["offset"] / 1e7, "d": ch["duration"] / 1e7, "w": ch["text"]})

            last_err = None
            for _ in range(3):
                try:
                    await asyncio.wait_for(_fetch(), timeout=35)
                    last_err = None
                    break
                except Exception as e:  # noqa: BLE001
                    last_err = e
                    await asyncio.sleep(1.0)
            if last_err is not None or not mp3.is_file() or mp3.stat().st_size < 200:
                raise RuntimeError(f"Edge TTS lỗi ({key}): {last_err}")
            _run([
                _bin("ffmpeg"), "-v", "error", "-y", "-i", str(mp3),
                "-af", "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB",
                "-ar", str(SR), "-ac", "2", str(wav),
            ], timeout=60)
            out[key] = {"wav": str(wav), "dur": _probe_dur(str(wav)), "words": words, "text": text}
        return out

    return asyncio.run(_go())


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


def _make_kitchen_groove(total_dur: float, seed: int = 266) -> np.ndarray:
    """Nhạc bếp Warm Lo-Fi Acoustic biến thiên hòa âm & BPM theo seed để chống tự trùng giữa các bài cùng kênh."""
    n = max(1, int(total_dur * SR))
    rng = np.random.default_rng(seed)
    progs = [
        ([[261.63, 329.63, 392.00, 493.88], [220.00, 261.63, 329.63, 392.00], [174.61, 220.00, 261.63, 329.63], [196.00, 246.94, 293.66, 329.63]], [130.81, 110.00, 87.31, 98.00]),
        ([[293.66, 369.99, 440.00, 554.37], [246.94, 293.66, 369.99, 440.00], [196.00, 246.94, 293.66, 369.99], [220.00, 277.18, 329.63, 369.99]], [146.83, 123.47, 98.00, 110.00]),
        ([[233.08, 293.66, 349.23, 440.00], [196.00, 233.08, 293.66, 349.23], [155.56, 196.00, 233.08, 293.66], [174.61, 220.00, 261.63, 293.66]], [116.54, 98.00, 77.78, 87.31]),
        ([[246.94, 311.13, 369.99, 466.16], [207.65, 246.94, 311.13, 369.99], [164.81, 207.65, 246.94, 311.13], [185.00, 233.08, 277.18, 311.13]], [123.47, 103.83, 82.41, 92.50]),
    ]
    chords, roots = progs[abs(int(seed)) % len(progs)]
    bpm = 100.0 + float(abs(int(seed * 7)) % 13)
    beat = 60.0 / bpm
    half = beat / 2.0
    out_l = np.zeros(n, dtype=np.float32)
    out_r = np.zeros(n, dtype=np.float32)

    bar = beat * 4.0
    for bi in range(int(total_dur / bar) + 1):
        i0 = int(bi * bar * SR)
        seg = min(int(bar * SR), n - i0)
        if seg <= 0:
            break
        lt = np.linspace(0, seg / SR, seg, endpoint=False)
        env = np.minimum(1.0, lt / 0.03) * np.exp(-lt * 0.85)
        ch = chords[bi % len(chords)]
        sig_l = np.zeros(seg, dtype=np.float32)
        sig_r = np.zeros(seg, dtype=np.float32)
        for j, f in enumerate(ch):
            tone = (np.sin(2 * np.pi * f * lt) + 0.18 * np.sin(4 * np.pi * f * lt)) * env * 0.040
            pan = 0.42 + 0.16 * (j / max(1, len(ch) - 1))
            sig_l += tone * (1.0 - pan * 0.35)
            sig_r += tone * (0.65 + pan * 0.35)
        p_off = int(beat * (2.5 if bi % 2 == 0 else 1.5) * SR)
        if p_off < seg:
            pl_n = min(int(0.42 * SR), seg - p_off)
            plt = np.linspace(0, pl_n / SR, pl_n, endpoint=False)
            pluck = np.sin(2 * np.pi * ch[-1] * 2.0 * plt) * np.exp(-plt * 8.2) * 0.034
            sig_l[p_off:p_off + pl_n] += pluck * 1.1
            sig_r[p_off:p_off + pl_n] += pluck * 0.85
        out_l[i0:i0 + seg] += sig_l
        out_r[i0:i0 + seg] += sig_r

    for si in range(int(total_dur / half) + 1):
        i0 = int(si * half * SR)
        seg = min(int(half * SR), n - i0)
        if seg <= 0:
            break
        lt = np.linspace(0, seg / SR, seg, endpoint=False)
        bar_idx = (si // 8) % len(roots)
        step = si % 8
        if step in (0, 3, 6):
            bass = np.sin(2 * np.pi * roots[bar_idx] * lt) * np.exp(-lt * 6.5) * (0.11 if step == 0 else 0.07)
            out_l[i0:i0 + seg] += bass
            out_r[i0:i0 + seg] += bass
        if step in (0, 4):
            kf = 52.0 + 55.0 * np.exp(-lt * 26.0)
            kick = np.sin(2 * np.pi * np.cumsum(kf) / SR) * np.exp(-lt * 14.0) * 0.12
            out_l[i0:i0 + seg] += kick
            out_r[i0:i0 + seg] += kick
        if step in (2, 6):
            rim = np.sin(2 * np.pi * (790.0 + (seed % 5) * 20.0) * lt) * np.exp(-lt * 65.0) * 0.044
            out_l[i0:i0 + seg] += rim * 0.9
            out_r[i0:i0 + seg] += rim * 1.1
        sh = rng.standard_normal(seg) * np.exp(-lt * 42.0) * (0.017 if step % 2 == 1 else 0.009)
        out_l[i0:i0 + seg] += sh * 1.1
        out_r[i0:i0 + seg] += sh * 0.9

    fi, fo = min(int(0.4 * SR), n), min(int(0.9 * SR), n)
    out_l[:fi] *= np.linspace(0, 1, fi)
    out_r[:fi] *= np.linspace(0, 1, fi)
    out_l[-fo:] *= np.linspace(1, 0, fo)
    out_r[-fo:] *= np.linspace(1, 0, fo)
    return np.column_stack([out_l, out_r])


def _sfx_pop() -> np.ndarray:
    n = int(0.11 * SR)
    t = np.linspace(0, 0.11, n, endpoint=False)
    freq = 360.0 + 540.0 * np.exp(-t * 45.0)
    s = np.sin(2 * np.pi * np.cumsum(freq) / SR) * np.exp(-t * 36.0) * 0.24
    return np.column_stack([s, s])


def _sfx_ding() -> np.ndarray:
    n = int(0.85 * SR)
    t = np.linspace(0, 0.85, n, endpoint=False)
    s = (
        np.sin(2 * np.pi * 1568.0 * t) * np.exp(-t * 4.5) * 0.22
        + np.sin(2 * np.pi * 3136.0 * t) * np.exp(-t * 7.5) * 0.10
        + np.sin(2 * np.pi * 2349.0 * t) * np.exp(-t * 6.0) * 0.07
    )
    return np.column_stack([s * 0.95, s * 1.05])


def _sfx_whoosh() -> np.ndarray:
    n = int(0.26 * SR)
    t = np.linspace(0, 0.26, n, endpoint=False)
    rng = np.random.default_rng(77)
    k = np.hanning(25)
    k /= k.sum()
    s = np.convolve(rng.standard_normal(n), k, mode="same") * (np.sin(np.pi * t / 0.26) ** 1.5) * 0.35
    return np.column_stack([s * 0.9, s * 1.1])


def _mix_in(buf: np.ndarray, clip: np.ndarray, t_sec: float, gain: float = 1.0) -> None:
    i0 = max(0, int(t_sec * SR))
    i1 = min(len(buf), i0 + len(clip))
    if i1 > i0:
        buf[i0:i1] += clip[:i1 - i0] * gain


# ---------------------------------------------------------------------------
# 4. Vẽ HUD Warm Editorial Cookbook (Pillow RGBA)
# ---------------------------------------------------------------------------

def _cream_canvas(cutouts: List[Tuple[int, int, int, int, int]]) -> Tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (W, H), (*CREAM, 255))
    dr = ImageDraw.Draw(img)
    dr.rectangle([0, 0, W, 16], fill=(235, 226, 212, 255))
    for x1, y1, x2, y2, rad in cutouts:
        dr.rounded_rectangle([x1 + 5, y1 + 8, x2 + 5, y2 + 10], radius=rad + 2, fill=(30, 24, 18, 28))
        dr.rounded_rectangle([x1 - 4, y1 - 4, x2 + 4, y2 + 4], radius=rad + 4, fill=CARD_W, outline=BORDER, width=3)
    mask = Image.new("L", (W, H), 255)
    mdr = ImageDraw.Draw(mask)
    for x1, y1, x2, y2, rad in cutouts:
        mdr.rounded_rectangle([x1, y1, x2, y2], radius=rad, fill=0)
    r, g, b, a = img.split()
    a_arr = np.minimum(np.asarray(a), np.asarray(mask))
    img = Image.merge("RGBA", (r, g, b, Image.fromarray(a_arr)))
    return img, ImageDraw.Draw(img)


def _pill(dr, x, y, text, fnt, bg, fg=WHITE, px=22, py=11, r=999, border=None):
    bb = dr.textbbox((0, 0), text, font=fnt)
    tw, th = bb[2] - bb[0], bb[3] - bb[1]
    w, h = tw + px * 2, th + py * 2
    dr.rounded_rectangle([x, y, x + w, y + h], radius=r, fill=bg, outline=border, width=2 if border else 0)
    dr.text((x + px - bb[0], y + py - bb[1]), text, font=fnt, fill=fg)
    return w, h


def _center_pill(dr, cx, y, text, fnt, bg, fg=WHITE, px=24, py=10, r=999, border=None):
    bb = dr.textbbox((0, 0), text, font=fnt)
    w = (bb[2] - bb[0]) + px * 2
    return _pill(dr, cx - w // 2, y, text, fnt, bg, fg=fg, px=px, py=py, r=r, border=border)


def _center_text(dr, cx, y, text, fnt, fill=INK):
    bb = dr.textbbox((0, 0), text, font=fnt)
    tw = bb[2] - bb[0]
    dr.text((cx - tw // 2 - bb[0], y - bb[1]), text, font=fnt, fill=fill)
    return tw, bb[3] - bb[1]


def _draw_macro_row(dr, y: int, pills: List[Tuple[str, Tuple[int, int, int, int]]], lang: str = "en"):
    fnt = _font(True, 24 if lang in ("kr", "jp") else 25, lang=lang)
    widths = [(dr.textbbox((0, 0), txt, font=fnt)[2] - dr.textbbox((0, 0), txt, font=fnt)[0]) + 34 for txt, _ in pills]
    gap = 14
    cx = (W - (sum(widths) + gap * (len(pills) - 1))) // 2
    for (txt, col), w in zip(pills, widths):
        _pill(dr, cx, y, txt, fnt, (255, 253, 249, 255), fg=col, px=17, py=9, r=999, border=col)
        cx += w + gap


def _paste_rounded_top(dst: Image.Image, photo: Image.Image, xy: Tuple[int, int], rad: int = 18):
    w, h = photo.size
    mask = Image.new("L", (w, h), 0)
    ImageDraw.Draw(mask).rounded_rectangle([0, 0, w - 1, h + rad], radius=rad, fill=255)
    dst.paste(photo, xy, mask)


def _macro_tuples(pills: List[str], a1, a2) -> List[Tuple[str, Tuple[int, int, int, int]]]:
    cols = [a1, a2, GOLD]
    return [(p, cols[i % 3]) for i, p in enumerate(pills[:3])]


def _ov_hero_split(path: Path, d1: Dict[str, Any], d2: Dict[str, Any], a1, a2, badge: str, lang: str = "en"):
    ui = _COOK_UI[lang]
    img, dr = _cream_canvas([(44, 495, 524, 1215, 26), (556, 495, 1036, 1215, 26)])
    _center_pill(dr, W // 2, 175, badge, _font(True, 26, lang=lang), a1, WHITE, px=26, py=10)
    _center_text(dr, W // 2, 252, ui["hero_2_h1"], _fit_font(ui["hero_2_h1"], 960, 58, lang=lang), INK)
    _center_text(dr, W // 2, 334, ui["hero_2_sub"], _fit_font(ui["hero_2_sub"], 940, 29, lang=lang), a1)
    p1 = f"{ui['dish_label']} 1: {d1['pills'][0]}"
    p2 = f"{ui['dish_label']} 2: {d2['pills'][0]}"
    _draw_macro_row(dr, 405, [(p1, a1), (p2, a2)], lang=lang)

    _pill(dr, 66, 518, ui["dish_one"], _font(True, 24, lang=lang), a1, WHITE, px=18, py=8, r=12)
    _pill(dr, 578, 518, ui["dish_two"], _font(True, 24, lang=lang), a2, WHITE, px=18, py=8, r=12)

    dr.rounded_rectangle([44, 1245, 524, 1385], radius=20, fill=CARD_W, outline=a1, width=3)
    _center_text(dr, 284, 1270, d1["short_name"], _fit_font(d1["short_name"], 440, 33, lang=lang), INK)
    _center_text(dr, 284, 1326, d1["tagline"], _fit_font(d1["tagline"], 440, 25, heavy=False, lang=lang), a1)

    dr.rounded_rectangle([556, 1245, 1036, 1385], radius=20, fill=CARD_W, outline=a2, width=3)
    _center_text(dr, 796, 1270, d2["short_name"], _fit_font(d2["short_name"], 440, 33, lang=lang), INK)
    _center_text(dr, 796, 1326, d2["tagline"], _fit_font(d2["tagline"], 440, 25, heavy=False, lang=lang), a2)
    img.save(path)


def _ov_hero_single(path: Path, d1: Dict[str, Any], a1, a2, badge: str, lang: str = "en"):
    ui = _COOK_UI[lang]
    img, dr = _cream_canvas([(60, 495, 1020, 1265, 28)])
    _center_pill(dr, W // 2, 168, badge, _font(True, 26, lang=lang), a1, WHITE, px=26, py=10)
    _center_text(dr, W // 2, 248, d1["dish_name"], _fit_font(d1["dish_name"], 960, 62, lang=lang), INK)
    _center_text(dr, W // 2, 332, ui["hero_1_sub"], _fit_font(ui["hero_1_sub"], 940, 29, lang=lang), a1)
    _draw_macro_row(dr, 405, _macro_tuples(d1["pills"], a1, a2), lang=lang)

    _pill(dr, 82, 518, ui["plated_lbl"], _font(True, 24, lang=lang), DARK_PILL, WHITE, px=18, py=8, r=12)

    dr.rounded_rectangle([60, 1300, 1020, 1445], radius=22, fill=CARD_W, outline=a1, width=3)
    _center_text(dr, W // 2, 1326, d1["tagline"], _fit_font(d1["tagline"], 900, 34, lang=lang), a1)
    sub_b = "  •  ".join(d1["outro_bullets"][:2])
    _center_text(dr, W // 2, 1380, sub_b, _fit_font(sub_b, 900, 26, heavy=False, lang=lang), MUTED)
    img.save(path)


def _ov_step(
    path: Path, dish_num: int, total_dishes: int, dish_title: str,
    macros: List[Tuple[str, Tuple[int, int, int, int]]],
    step_i: int, step_n: int, step_title: str, ing_title: str, ing_detail: str, accent,
    lang: str = "en",
):
    ui = _COOK_UI[lang]
    img, dr = _cream_canvas([(60, 520, 1020, 1260, 28)])
    _pill(dr, 60, 165, f"{ui['dish_label']} 0{dish_num} / 0{total_dishes}", _font(True, 25, lang=lang), accent, WHITE, px=22, py=10)
    rf = _font(True, 24, lang=lang)
    rbb = dr.textbbox((0, 0), ui["recipe_badge"], font=rf)
    rw = (rbb[2] - rbb[0]) + 40
    _pill(dr, W - 60 - rw, 165, ui["recipe_badge"], rf, CARD_W, MUTED, px=20, py=10, border=BORDER)
    _center_text(dr, W // 2, 242, dish_title, _fit_font(dish_title, 960, 52, lang=lang), INK)
    _draw_macro_row(dr, 318, macros, lang=lang)

    dr.rounded_rectangle([60, 412, 1020, 496], radius=18, fill=CARD_W, outline=BORDER, width=2)
    sp_w, _ = _pill(dr, 76, 426, f"{ui['step_lbl']} {step_i} / {step_n}", _font(True, 25, lang=lang), accent, WHITE, px=18, py=9, r=12)
    st_x = 76 + sp_w + 22
    dr.text((st_x, 434), step_title, font=_fit_font(step_title, 1004 - st_x, 34, lang=lang), fill=INK)

    dot_y = 542
    for k in range(1, step_n + 1):
        dx = 975 - (step_n - k) * 34
        col = accent if k <= step_i else (255, 255, 255, 175)
        dr.ellipse([dx - 9, dot_y - 9, dx + 9, dot_y + 9], fill=col, outline=(255, 255, 255, 230), width=2)

    dr.rounded_rectangle([60, 1295, 1020, 1458], radius=22, fill=CARD_W, outline=accent, width=3)
    dr.rounded_rectangle([60, 1295, 78, 1458], radius=8, fill=accent)
    _pill(dr, 100, 1314, ui["ing_lbl"], _font(True, 21, lang=lang), accent, WHITE, px=14, py=5, r=8)
    dr.text((100, 1358), ing_title, font=_fit_font(ing_title, 890, 35, lang=lang), fill=INK)
    dr.text((100, 1406), ing_detail, font=_fit_font(ing_detail, 890, 27, heavy=False, lang=lang), fill=MUTED)
    img.save(path)


def _ov_dual_reveal(path: Path, dish_num: int, title: str, badge_txt: str, accent, lang: str = "en"):
    ui = _COOK_UI[lang]
    img, dr = _cream_canvas([(60, 330, 1020, 800, 24), (60, 910, 1020, 1450, 24)])
    _pill(dr, 60, 165, ui["finished_fmt"].format(n=dish_num), _font(True, 25, lang=lang), accent, WHITE, px=22, py=10)
    bf = _font(True, 23, lang=lang)
    bbb = dr.textbbox((0, 0), badge_txt, font=bf)
    bw = (bbb[2] - bbb[0]) + 40
    _pill(dr, W - 60 - bw, 165, badge_txt, bf, CARD_W, accent, px=20, py=10, border=accent)
    _center_text(dr, W // 2, 238, title, _fit_font(title, 960, 48, lang=lang), INK)

    _pill(dr, 82, 352, ui["plated_lbl"], _font(True, 22, lang=lang), DARK_PILL, WHITE, px=16, py=7, r=10)
    dr.rounded_rectangle([60, 824, 1020, 886], radius=14, fill=CARD_W, outline=accent, width=2)
    _center_text(dr, W // 2, 839, ui["macro_sub"], _fit_font(ui["macro_sub"], 920, 28, lang=lang), accent)
    _pill(dr, 82, 932, ui["macro_lbl"], _font(True, 22, lang=lang), accent, WHITE, px=16, py=7, r=10)
    img.save(path)


def _ov_transition(path: Path, d2: Dict[str, Any], a1, a2, lang: str = "en"):
    ui = _COOK_UI[lang]
    img, dr = _cream_canvas([(60, 500, 1020, 1260, 28)])
    _center_pill(dr, W // 2, 175, ui["trans_badge"], _font(True, 26, lang=lang), a1, WHITE, px=26, py=10)
    _center_text(dr, W // 2, 258, ui["trans_h1"], _fit_font(ui["trans_h1"], 960, 62, lang=lang), INK)
    _center_text(dr, W // 2, 344, d2["dish_name"], _fit_font(d2["dish_name"], 940, 36, lang=lang), a2)
    _draw_macro_row(dr, 412, _macro_tuples(d2["pills"], a2, a1), lang=lang)

    dr.rounded_rectangle([60, 1298, 1020, 1435], radius=22, fill=CARD_W, outline=a2, width=3)
    tg = d2["tagline"].upper() if lang == "en" else d2["tagline"]
    _center_text(dr, W // 2, 1326, tg, _fit_font(tg, 900, 35, lang=lang), a2)
    _center_text(dr, W // 2, 1378, ui["trans_sub"], _fit_font(ui["trans_sub"], 900, 28, heavy=False, lang=lang), MUTED)
    img.save(path)


def _make_outro_recipe_card(
    path: Path, d1: Dict[str, Any], f1_jpg: Path, d2: Optional[Dict[str, Any]], f2_jpg: Optional[Path], a1, a2,
    lang: str = "en",
):
    ui = _COOK_UI[lang]
    img = Image.new("RGBA", (W, H), (*CREAM, 255))
    dr = ImageDraw.Draw(img)
    dr.rectangle([0, 0, W, 16], fill=(235, 226, 212, 255))
    _center_pill(dr, W // 2, 145, ui["outro_badge"], _font(True, 26, lang=lang), INK, WHITE, px=26, py=10)

    c1 = d1["hero_crop"]
    if d2 is not None and f2_jpg is not None:
        _center_text(dr, W // 2, 220, ui["outro_2_h1"], _fit_font(ui["outro_2_h1"], 960, 56, lang=lang), INK)
        _center_text(dr, W // 2, 298, ui["outro_2_sub"], _fit_font(ui["outro_2_sub"], 940, 29, lang=lang), MUTED)

        im1 = ImageOps.fit(Image.open(f1_jpg).crop((c1[0], c1[1], c1[0] + c1[2], c1[1] + c1[3])).transpose(Image.Transpose.FLIP_LEFT_RIGHT), (464, 420), method=Image.Resampling.LANCZOS)
        c2 = d2["hero_crop"]
        im2 = ImageOps.fit(Image.open(f2_jpg).crop((c2[0], c2[1], c2[0] + c2[2], c2[1] + c2[3])).transpose(Image.Transpose.FLIP_LEFT_RIGHT), (464, 420), method=Image.Resampling.LANCZOS)

        for idx, (dish, im_p, acc, x0) in enumerate([(d1, im1, a1, 44), (d2, im2, a2, 556)], 1):
            dr.rounded_rectangle([x0, 375, x0 + 480, 1215], radius=24, fill=CARD_W, outline=acc, width=4)
            _paste_rounded_top(img, im_p, (x0 + 8, 383), rad=18)
            _pill(dr, x0 + 22, 398, f"{idx}  •  {dish['pills'][0]}", _font(True, 23, lang=lang), acc, WHITE, px=16, py=8, r=12)
            dr.text((x0 + 24, 824), dish["short_name"], font=_fit_font(dish["short_name"], 432, 32, lang=lang), fill=INK)
            dr.text((x0 + 24, 870), dish["tagline"], font=_fit_font(dish["tagline"], 432, 23, lang=lang), fill=acc)
            yy = 920
            for bl in dish["outro_bullets"][:5]:
                txt = f"• {bl}"
                dr.text((x0 + 24, yy), txt, font=_fit_font(txt, 434, 22, heavy=False, lang=lang), fill=INK)
                yy += 46

        dr.rounded_rectangle([52, 1255, W - 52, 1445], radius=24, fill=INK, outline=GOLD, width=3)
        _center_text(dr, W // 2, 1286, ui["outro_2_cta"], _fit_font(ui["outro_2_cta"], 920, 48, lang=lang), GOLD)
        _center_text(dr, W // 2, 1362, ui["outro_2_cta2"], _fit_font(ui["outro_2_cta2"], 920, 34, lang=lang), WHITE)
    else:
        _center_text(dr, W // 2, 220, d1["dish_name"], _fit_font(d1["dish_name"], 960, 52, lang=lang), INK)
        im1 = ImageOps.fit(Image.open(f1_jpg).crop((c1[0], c1[1], c1[0] + c1[2], c1[1] + c1[3])).transpose(Image.Transpose.FLIP_LEFT_RIGHT), (944, 460), method=Image.Resampling.LANCZOS)
        dr.rounded_rectangle([60, 360, W - 60, 1220], radius=24, fill=CARD_W, outline=a1, width=4)
        _paste_rounded_top(img, im1, (68, 368), rad=18)
        yy = 860
        for bl in d1["outro_bullets"][:5]:
            txt = f"• {bl}"
            dr.text((92, yy), txt, font=_fit_font(txt, 890, 30, heavy=False, lang=lang), fill=INK)
            yy += 62
        dr.rounded_rectangle([60, 1255, W - 60, 1445], radius=24, fill=INK, outline=GOLD, width=3)
        _center_text(dr, W // 2, 1286, ui["outro_1_cta"], _fit_font(ui["outro_1_cta"], 920, 48, lang=lang), GOLD)
        _center_text(dr, W // 2, 1362, ui["outro_1_cta2"], _fit_font(ui["outro_1_cta2"], 920, 34, lang=lang), WHITE)
    img.convert("RGB").save(path, quality=95)


def _render_caption_track(voice_placements, total_dur: float, tmp: Path, lang: str = "en") -> Path:
    cap_dir = tmp / "caps"
    cap_dir.mkdir(exist_ok=True)
    fnt = _font(True, 38 if lang in ("kr", "jp") else 40, lang=lang)
    hot = HOT_WORDS_KR if lang == "kr" else (HOT_WORDS_JP if lang == "jp" else HOT_WORDS)
    joiner = "" if lang == "jp" else " "
    items: List[Tuple[float, float, Path]] = []

    for offset, seg_end, info in voice_placements:
        cap_max = min(total_dur, seg_end - 0.08)
        words = list(info.get("words") or [])
        if not words and info.get("text"):
            raw_t = info["text"]
            toks = [raw_t[j:j + 6] for j in range(0, len(raw_t), 6)] if (lang == "jp" and " " not in raw_t) else raw_t.split()
            wts = [max(2, len(t.strip(".,!?:;。、"))) + (3.2 if t.endswith((".", "!", "?", "。")) else (1.4 if t.endswith((",", ":", "、")) else 0.0)) for t in toks]
            tot_w = sum(wts) or 1.0
            cur_t, usable = 0.0, max(0.3, min(float(info["dur"]) - 0.08, cap_max - offset))
            for tok, wt in zip(toks, wts):
                dt = usable * (wt / tot_w)
                words.append({"t": cur_t, "d": dt, "w": tok})
                cur_t += dt
        i = 0
        max_per = 5 if lang == "jp" else 4
        while i < len(words):
            chunk = words[i:i + max_per]
            for k, wobj in enumerate(chunk):
                if wobj["w"].endswith((".", "!", "?", ":", "。")):
                    chunk = chunk[:k + 1]
                    break
            t0 = max(0.0, offset + chunk[0]["t"])
            t1 = min(cap_max, offset + chunk[-1]["t"] + max(chunk[-1]["d"], 0.22))
            if t1 <= t0 + 0.04:
                i += len(chunk)
                continue
            probe_dr = ImageDraw.Draw(Image.new("RGBA", (10, 10)))
            while len(chunk) > 1:
                probe_s = joiner.join(w["w"].upper() if lang == "en" else w["w"] for w in chunk)
                bb = probe_dr.textbbox((0, 0), probe_s, font=fnt)
                if (bb[2] - bb[0]) <= 890:
                    break
                chunk = chunk[:-1]
                t1 = min(cap_max, offset + chunk[-1]["t"] + max(chunk[-1]["d"], 0.22))

            png_p = cap_dir / f"c_{len(items):03d}.png"
            strip = Image.new("RGBA", (W, 108), (0, 0, 0, 0))
            dr = ImageDraw.Draw(strip)
            tokens = [w["w"].upper() if lang == "en" else w["w"] for w in chunk]
            sp_w = 0 if lang == "jp" else dr.textbbox((0, 0), " ", font=fnt)[2]
            ws = [dr.textbbox((0, 0), tk, font=fnt)[2] - dr.textbbox((0, 0), tk, font=fnt)[0] for tk in tokens]
            tw = sum(ws) + sp_w * max(0, len(tokens) - 1)
            ref_s = "가나" if lang == "kr" else ("あ漢" if lang == "jp" else "AG")
            ref_bb = dr.textbbox((0, 0), ref_s, font=fnt)
            th = ref_bb[3] - ref_bb[1]
            px, py = 26, 15
            bx0, by0 = (W - tw) // 2 - px, (108 - th) // 2 - py
            dr.rounded_rectangle([bx0, by0, bx0 + tw + px * 2, by0 + th + py * 2],
                                 radius=18, fill=DARK_PILL, outline=(224, 152, 28, 190), width=2)
            cur_x, ty = (W - tw) // 2, (108 - th) // 2 - ref_bb[1]
            for tk, wpx in zip(tokens, ws):
                clean_tk = tk.strip(".,!?:;。、")
                is_hot = (clean_tk.lower() in hot) if lang == "en" else any(hw in clean_tk for hw in hot)
                col = (255, 196, 61, 255) if is_hot else WHITE
                dr.text((cur_x, ty), tk, font=fnt, fill=col)
                cur_x += wpx + sp_w
            strip.save(png_p)
            items.append((t0, t1, png_p))
            i += len(chunk)

    for j in range(len(items) - 1):
        if items[j][1] > items[j + 1][0]:
            items[j] = (items[j][0], max(items[j][0] + 0.05, items[j + 1][0] - 0.02), items[j][2])

    blank = cap_dir / "blank.png"
    Image.new("RGBA", (W, 108), (0, 0, 0, 0)).save(blank)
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
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst),
        "-r", str(FPS), "-c:v", "png", "-pix_fmt", "rgba", str(out_mov),
    ], timeout=180)
    return out_mov


# ---------------------------------------------------------------------------
# 5. Render FFmpeg Segments (QSV + libx264, tpad bảo vệ không bao giờ cụt clip)
# ---------------------------------------------------------------------------

def _seg_hero_split(
    s1: str, s2: str, out: Path, ov_png: Path, dur: float,
    h1: Tuple[float, float], c1: Tuple[int, int, int, int],
    h2: Tuple[float, float], c2: Tuple[int, int, int, int],
):
    d1_src = max(0.5, h1[1] - h1[0])
    d2_src = max(0.5, h2[1] - h2[0])
    sp1 = max(0.18, min(1.6, d1_src / dur))
    sp2 = max(0.18, min(1.6, d2_src / dur))
    fc = (
        f"color=c=0xF7F2EA:s={W}x{H}:r={FPS}:d={dur:.3f}[base];"
        f"[0:v]trim=start={h1[0]:.3f}:duration={d1_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{sp1:.4f},"
        f"tpad=stop_mode=clone:stop_duration=3.0,"
        f"crop={c1[2]}:{c1[3]}:{c1[0]}:{c1[1]},hflip,scale=510:760:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop=480:720:'(iw-ow)/2':'(ih-oh)/2',{FOOD_GRADE}[v1];"
        f"[1:v]trim=start={h2[0]:.3f}:duration={d2_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{sp2:.4f},"
        f"tpad=stop_mode=clone:stop_duration=3.0,"
        f"crop={c2[2]}:{c2[3]}:{c2[0]}:{c2[1]},hflip,scale=510:760:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop=480:720:'(iw-ow)/2':'(ih-oh)/2',{FOOD_GRADE}[v2];"
        f"[base][v1]overlay=44:495:shortest=1[b1];"
        f"[b1][v2]overlay=556:495:shortest=1[b2];"
        f"[b2][2:v]overlay=0:0:shortest=1,fps={FPS},trim=duration={dur:.3f},setpts=PTS-STARTPTS[vout]"
    )
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
        "-i", s1, "-i", s2, "-loop", "1", "-i", str(ov_png),
        "-filter_complex", fc, "-map", "[vout]", "-an", *_venc(), "-r", str(FPS), str(out),
    ], timeout=180)


def _seg_cook_card(
    src: str, out: Path, clips: List[Tuple[float, float]], crop: Tuple[int, int, int, int],
    ov_png: Path, dur_target: float,
    box: Tuple[int, int, int, int] = (60, 520, 960, 740),
    hflip: bool = True,
):
    bx, by, bw, bh = box
    cx, cy, cw, ch = crop
    tot_src = sum(max(0.3, b - a) for a, b in clips)
    speed = max(0.16, min(1.85, tot_src / max(0.4, dur_target)))
    parts, tags = [], []
    for k, (a, b) in enumerate(clips):
        parts.append(f"[0:v]trim=start={a:.3f}:duration={max(0.3, b - a):.3f},setpts=PTS-STARTPTS[p{k}]")
        tags.append(f"[p{k}]")
    joined = f"{''.join(tags)}concat=n={len(clips)}:v=1:a=0[cat]" if len(clips) > 1 else "[p0]copy[cat]"
    fl = ",hflip" if hflip else ""
    sw, sh = int(bw * 1.09), int(bh * 1.09)
    fc = (
        f"color=c=0xF7F2EA:s={W}x{H}:r={FPS}:d={dur_target:.3f}[base];"
        f"{';'.join(parts)};{joined};"
        f"[cat]setpts=PTS/{speed:.4f},tpad=stop_mode=clone:stop_duration=3.5,crop={cw}:{ch}:{cx}:{cy}{fl},"
        f"scale={sw}:{sh}:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop={bw}:{bh}:'(iw-ow)/2+sin(t*0.7)*14':'(ih-oh)/2',{FOOD_GRADE}[fg];"
        f"[base][fg]overlay={bx}:{by}:shortest=1[v1];"
        f"[v1][1:v]overlay=0:0:shortest=1,fps={FPS},trim=duration={dur_target:.3f},setpts=PTS-STARTPTS[vout]"
    )
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
        "-i", src, "-loop", "1", "-i", str(ov_png),
        "-filter_complex", fc, "-map", "[vout]", "-an", *_venc(), "-r", str(FPS), str(out),
    ], timeout=180)


def _seg_dual_reveal(
    src: str, out: Path, h_range: Tuple[float, float], wide_crop: Tuple[int, int, int, int],
    ov_png: Path, dur_target: float,
):
    ss, t_src = h_range[0], max(0.5, h_range[1] - h_range[0])
    speed = max(0.18, min(1.6, t_src / max(0.5, dur_target)))
    wx, wy, ww, wh = wide_crop
    # Macro zoom vào tâm 72% của vùng thành phẩm (tuyệt đối không lộ chữ/viền ngoài)
    mw, mh = int(ww * 0.72) & ~1, int(wh * 0.72) & ~1
    mx, my = (wx + (ww - mw) // 2) & ~1, (wy + (wh - mh) // 2) & ~1
    fc = (
        f"color=c=0xF7F2EA:s={W}x{H}:r={FPS}:d={dur_target:.3f}[base];"
        f"[0:v]trim=start={ss:.3f}:duration={t_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{speed:.4f},"
        f"tpad=stop_mode=clone:stop_duration=3.0,"
        f"crop={ww}:{wh}:{wx}:{wy},hflip,scale=960:470:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop=960:470,{FOOD_GRADE}[wide];"
        f"[0:v]trim=start={ss:.3f}:duration={t_src:.3f},setpts=PTS-STARTPTS,setpts=PTS/{speed:.4f},"
        f"tpad=stop_mode=clone:stop_duration=3.0,"
        f"crop={mw}:{mh}:{mx}:{my},hflip,scale=1020:580:force_original_aspect_ratio=increase:flags=lanczos,"
        f"crop=960:540:'(iw-ow)/2+sin(t*0.8)*12':'(ih-oh)/2',{FOOD_GRADE}[macro];"
        f"[base][wide]overlay=60:330:shortest=1[v1];"
        f"[v1][macro]overlay=60:910:shortest=1[v2];"
        f"[v2][1:v]overlay=0:0:shortest=1,fps={FPS},trim=duration={dur_target:.3f},setpts=PTS-STARTPTS[vout]"
    )
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
        "-i", src, "-loop", "1", "-i", str(ov_png),
        "-filter_complex", fc, "-map", "[vout]", "-an", *_venc(), "-r", str(FPS), str(out),
    ], timeout=180)


def _seg_outro(card_jpg: Path, out: Path, dur_target: float):
    frames = max(30, int(dur_target * FPS))
    fc = (
        f"[0:v]zoompan=z='1+0.03*on/{frames}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)':d={frames}:s={W}x{H}:fps={FPS},"
        f"fade=t=in:st=0:d=0.22[vout]"
    )
    _run([
        _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(), "-i", str(card_jpg),
        "-filter_complex", fc, "-map", "[vout]", "-an", *_venc(), "-r", str(FPS), str(out),
    ], timeout=180)


# ---------------------------------------------------------------------------
# 6. Entry Point: make_cooking_card()
# ---------------------------------------------------------------------------

def make_cooking_card(
    sources: List[Dict[str, Any]],
    out_path: str,
    country: str = "GB",
    channel_id: int = 266,
    min_total: float = 62.0,
    seed: int = 1,
) -> Dict[str, Any]:
    """Dựng 1 video 1-Minute Kitchen Card từ 2 (hoặc 1) video nguồn nấu ăn -> trả dict metadata."""
    valid = [s for s in (sources or []) if s and s.get("path") and Path(str(s["path"])).is_file()]
    if not valid:
        raise ValueError("Thiếu file video nguồn hợp lệ cho cooking_card")
    valid = valid[:2]

    eff_seed = abs(int(seed or 1)) + int(channel_id or 0) * 17
    lang = _lang_of(country)
    ui = _COOK_UI[lang]
    # Màu nhấn cố định theo channel_id để mỗi acc giữ 1 bộ màu nhận diện riêng xuyên suốt
    a1, a2 = ACCENT_PAIRS[abs(int(channel_id or 0)) % len(ACCENT_PAIRS)]
    top_badge = ui["badges"][abs(int(channel_id or 0)) % len(ui["badges"])]
    bar_hex = f"0x{a1[0]:02X}{a1[1]:02X}{a1[2]:02X}"
    voice_name = _voice_for(country)

    with tempfile.TemporaryDirectory(prefix="cook_card_") as td:
        tmp = Path(td)
        plans = []
        for idx, s in enumerate(valid, 1):
            an = analyze_dish(
                str(s["path"]), str(s.get("title") or ""), str(s.get("description") or ""),
                str(s.get("transcript") or ""), idx, tmp, lang=lang,
            )
            print(f"[cooking_card] Dish {idx} ({an['planner']}, {lang}): {an['dish_name']} | hero={an['hero_clip']} | pills={an['pills']}", flush=True)
            plans.append(an)

        d1 = plans[0]
        d2 = plans[1] if len(plans) >= 2 else None

        voice_items: List[Tuple[str, str]] = []
        if d2 is not None:
            if lang == "kr":
                voice_items.append(("hero", f"오늘 저녁 1분 레시피 두 가지! {d1['short_name']} 그리고 {d2['short_name']}, 저장 필수입니다."))
            elif lang == "jp":
                voice_items.append(("hero", f"今夜の1分レシピ2選！{d1['short_name']}と{d2['short_name']}、どっちも保存必須です。"))
            else:
                voice_items.append(("hero", f"Two easy recipes in sixty seconds flat: {d1['short_name'].lower()} versus {d2['short_name'].lower()}. Save this!"))
        else:
            if lang == "kr":
                voice_items.append(("hero", f"1분 만에 완성하는 초간단 {d1['dish_name']}! 저장해두고 오늘 저녁 바로 만들어보세요."))
            elif lang == "jp":
                voice_items.append(("hero", f"1分で完成する絶品{d1['dish_name']}！保存して今夜すぐ作ってみて。"))
            else:
                voice_items.append(("hero", f"Easy {d1['dish_name'].lower()} in sixty seconds flat. Save this for tonight!"))

        for i, st in enumerate(d1["steps"], 1):
            voice_items.append((f"d1_s{i}", st["say"]))
        voice_items.append(("d1_rev", d1["reveal_say"]))

        if d2 is not None:
            cal2 = d2["pills"][0].lower()
            if lang == "kr":
                voice_items.append(("trans", f"첫 번째 완성! 이제 두 번째 요리 {d2['dish_name']}, 훨씬 더 간단합니다."))
            elif lang == "jp":
                voice_items.append(("trans", f"1品目完成！続いて2品目の{d2['dish_name']}、さらに簡単です。"))
            else:
                voice_items.append(("trans", f"Dish one sorted. Now wait for dish two: {d2['dish_name'].lower()}, {cal2}!"))
            for i, st in enumerate(d2["steps"], 1):
                voice_items.append((f"d2_s{i}", st["say"]))
            if lang == "kr":
                voice_items.append(("outro", f"오늘 저녁 {d1['short_name']} 1번, {d2['short_name']} 2번! 댓글에 번호 남기고 저장하세요."))
            elif lang == "jp":
                voice_items.append(("outro", f"今夜は1番{d1['short_name']}か2番{d2['short_name']}か、コメントで教えてね！"))
            else:
                voice_items.append(("outro", f"{d1['short_name'].title()} or {d2['short_name'].title()} tonight? Comment one or two and hit save!"))
        else:
            if lang == "kr":
                voice_items.append(("outro", f"오늘 저녁 {d1['short_name']} 어떠세요? 저장해두고 매일 1분 레시피 받아보세요!"))
            elif lang == "jp":
                voice_items.append(("outro", f"今夜のごはんに{d1['short_name']}はどう？保存してフォローもよろしくね！"))
            else:
                voice_items.append(("outro", f"Would you make this {d1['short_name'].lower()} tonight? Hit save and follow for more!"))

        tts = _tts_all(voice_items, tmp, voice=voice_name)

        segs: List[Path] = []
        voices: List[Tuple[float, float, Dict[str, Any]]] = []
        sfx_events: List[Tuple[str, float, float]] = []
        cur_t = 0.0

        def _add(p: Path) -> Tuple[float, float]:
            nonlocal cur_t
            d = _probe_dur(str(p))
            s0 = cur_t
            cur_t += d
            segs.append(p)
            return s0, d

        # 0) Hero (2-món Split Hero hoặc 1-món Finished Hero Hook!)
        if d2 is not None:
            ov_hero = tmp / "ov_hero.png"
            _ov_hero_split(ov_hero, d1, d2, a1, a2, top_badge, lang=lang)
            d_hero = max(4.2, tts["hero"]["dur"] + 0.45)
            p_hero = tmp / "00_hero.mp4"
            _seg_hero_split(d1["src"], d2["src"], p_hero, ov_hero, d_hero, d1["hero_clip"], d1["hero_crop"], d2["hero_clip"], d2["hero_crop"])
            s0, d0 = _add(p_hero)
            voices.append((s0 + 0.08, s0 + d0, tts["hero"]))
            sfx_events.append(("whoosh", 0.02, 0.55))
        else:
            ov_hero = tmp / "ov_hero.png"
            _ov_hero_single(ov_hero, d1, a1, a2, top_badge, lang=lang)
            d_hero = max(3.6, tts["hero"]["dur"] + 0.40)
            p_hero = tmp / "00_hero.mp4"
            _seg_cook_card(d1["src"], p_hero, [d1["hero_clip"]], d1["hero_crop"], ov_hero, d_hero, box=(60, 495, 960, 770), hflip=True)
            s0, d0 = _add(p_hero)
            voices.append((s0 + 0.08, s0 + d0, tts["hero"]))
            sfx_events.append(("whoosh", 0.02, 0.55))

        # 1) Dish 1 — 4 Steps + Dual-View Macro Reveal
        m1 = _macro_tuples(d1["pills"], a1, a2)
        total_d = 2 if d2 is not None else 1
        for idx, st in enumerate(d1["steps"], 1):
            k = f"d1_s{idx}"
            ov = tmp / f"ov_{k}.png"
            _ov_step(ov, 1, total_d, d1["dish_name"], m1, idx, 4, st["step_title"], st["ing_title"], st["ing_detail"], a1, lang=lang)
            dur = max(3.8 if d2 is None else 4.2, tts[k]["dur"] + 0.42)
            sp = tmp / f"seg_{k}.mp4"
            _seg_cook_card(d1["src"], sp, st["clips"], st["crop"], ov, dur, hflip=st["hflip"])
            st_t, sd = _add(sp)
            voices.append((st_t + 0.08, st_t + sd, tts[k]))
            sfx_events.append(("pop", st_t + 0.04, 0.70))

        ov_d1r = tmp / "ov_d1_rev.png"
        _ov_dual_reveal(ov_d1r, 1, d1["dish_name"], " • ".join(d1["pills"][:2]), a1, lang=lang)
        d_d1r = max(3.8 if d2 is None else 4.2, tts["d1_rev"]["dur"] + 0.45)
        p_d1r = tmp / "seg_d1_rev.mp4"
        _seg_dual_reveal(d1["src"], p_d1r, d1["hero_clip"], d1["hero_crop"], ov_d1r, d_d1r)
        st_t, sd = _add(p_d1r)
        voices.append((st_t + 0.08, st_t + sd, tts["d1_rev"]))
        sfx_events.append(("ding", st_t + 0.05, 0.65))

        # 2) Transition + Dish 2 (4 Steps)
        if d2 is not None:
            ov_tr = tmp / "ov_trans.png"
            _ov_transition(ov_tr, d2, a1, a2, lang=lang)
            d_tr = max(4.2, tts["trans"]["dur"] + 0.45)
            p_tr = tmp / "seg_trans.mp4"
            _seg_cook_card(d2["src"], p_tr, [d2["hero_clip"]], d2["hero_crop"], ov_tr, d_tr, box=(60, 500, 960, 760), hflip=True)
            st_t, sd = _add(p_tr)
            voices.append((st_t + 0.08, st_t + sd, tts["trans"]))
            sfx_events.append(("ding", st_t, 0.80))
            sfx_events.append(("whoosh", st_t + 0.15, 0.65))

            m2 = _macro_tuples(d2["pills"], a2, a1)
            for idx, st in enumerate(d2["steps"], 1):
                k = f"d2_s{idx}"
                ov = tmp / f"ov_{k}.png"
                _ov_step(ov, 2, 2, d2["dish_name"], m2, idx, 4, st["step_title"], st["ing_title"], st["ing_detail"], a2, lang=lang)
                dur = max(4.2, tts[k]["dur"] + 0.45)
                sp = tmp / f"seg_{k}.mp4"
                _seg_cook_card(d2["src"], sp, st["clips"], st["crop"], ov, dur, hflip=st["hflip"])
                st_t, sd = _add(sp)
                voices.append((st_t + 0.08, st_t + sd, tts[k]))
                sfx_events.append(("pop", st_t + 0.04, 0.70))

        # 3) Outro Recipe Card (bảo đảm >= min_total chuẩn BKT!)
        f1_jpg = tmp / "f1.jpg"
        t_f1 = (d1["hero_clip"][0] + d1["hero_clip"][1]) * 0.5
        _run([_bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{t_f1:.2f}", "-i", d1["src"], "-frames:v", "1", "-q:v", "2", str(f1_jpg)], timeout=30)
        f2_jpg: Optional[Path] = None
        if d2 is not None:
            f2_jpg = tmp / "f2.jpg"
            t_f2 = (d2["hero_clip"][0] + d2["hero_clip"][1]) * 0.5
            _run([_bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{t_f2:.2f}", "-i", d2["src"], "-frames:v", "1", "-q:v", "2", str(f2_jpg)], timeout=30)
        outro_jpg = tmp / "outro_card.jpg"
        _make_outro_recipe_card(outro_jpg, d1, f1_jpg, d2, f2_jpg, a1, a2, lang=lang)
        target_floor = max(62.5 if d2 is not None else 0.0, float(min_total or 0))
        d_outro = max(4.6 if d2 is None else 5.6, tts["outro"]["dur"] + 0.70, target_floor - cur_t)
        p_out = tmp / "seg_outro.mp4"
        _seg_outro(outro_jpg, p_out, d_outro)
        st_t, sd = _add(p_out)
        voices.append((st_t + 0.12, st_t + sd, tts["outro"]))
        sfx_events.append(("ding", st_t + 0.05, 0.75))

        total_dur = cur_t
        lst = tmp / "concat.txt"
        lst.write_text("".join(f"file '{str(s).replace(chr(92), '/')}'\n" for s in segs), encoding="utf-8")
        merged = tmp / "merged.mp4"
        _run([_bin("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(merged)], timeout=120)

        # 4) Mix Audio: Voice + Kitchen Lo-Fi Groove ducking + SFX -> -14 LUFS
        n_tot = int((total_dur + 0.35) * SR)
        v_buf = np.zeros((n_tot, 2), dtype=np.float32)
        duck = np.ones(n_tot, dtype=np.float32)
        for off, _se, info in voices:
            clip = _read_wav(Path(info["wav"]))
            _mix_in(v_buf, clip, off, gain=1.08)
            i0 = max(0, int((off - 0.08) * SR))
            i1 = min(n_tot, int((off + len(clip) / SR + 0.12) * SR))
            duck[i0:i1] = 0.30
        k_d = np.ones(int(0.08 * SR), dtype=np.float32)
        k_d /= k_d.sum()
        bed = _make_kitchen_groove(n_tot / SR, seed=eff_seed)
        m_len = min(n_tot, len(bed))
        bed = bed[:m_len] * (np.convolve(duck, k_d, mode="same")[:m_len, None] * 0.72)

        s_buf = np.zeros((n_tot, 2), dtype=np.float32)
        pop_w, ding_w, whoosh_w = _sfx_pop(), _sfx_ding(), _sfx_whoosh()
        for kind, ts, g in sfx_events:
            _mix_in(s_buf, pop_w if kind == "pop" else (ding_w if kind == "ding" else whoosh_w), ts, gain=g)

        mix_wav = tmp / "mix.wav"
        _write_wav(mix_wav, v_buf[:m_len] + bed + s_buf[:m_len])

        # 5) Ghép Kinetic Captions RGBA + thanh tiến độ trên cùng
        cap_mov = _render_caption_track(voices, total_dur, tmp, lang=lang)
        v_fc = (
            f"[0:v][1:v]overlay=0:1510:shortest=1,"
            f"drawbox=x=0:y=0:w={W}:h=10:color=0xE0D6C8@0.95:t=fill,"
            f"drawbox=x=0:y=0:w='min({W},max(2,{W}*t/{total_dur:.3f}))':h=10:color={bar_hex}@1.0:t=fill[vout]"
        )
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        _run([
            _bin("ffmpeg"), "-v", "error", "-y", *_fthreads(),
            "-i", str(merged), "-i", str(cap_mov), "-i", str(mix_wav),
            "-filter_complex", v_fc, "-map", "[vout]", "-map", "2:a",
            "-af", "loudnorm=I=-14:TP=-1.5:LRA=9",
            *_venc(), "-r", str(FPS), "-c:a", "aac", "-b:a", "192k", "-ar", str(SR),
            "-movflags", "+faststart", "-shortest", str(out_path),
        ], timeout=300)

        out_dur = _probe_dur(out_path)
        if min_total and out_dur < float(min_total) - 0.5:
            Path(out_path).unlink(missing_ok=True)
            raise RuntimeError(f"cooking_card dựng ra {out_dur:.1f}s < yêu cầu {min_total:.0f}s")

        if lang == "kr":
            cap_txt = (
                f"{d1['short_name']} vs {d2['short_name']} — 오늘 저녁 1번? 2번? 댓글 남기고 저장!"
                if d2 is not None
                else f"1분 초간단 {d1['dish_name']} 레시피! 저장해두고 오늘 저녁 바로 만들어보세요"
            )
        elif lang == "jp":
            cap_txt = (
                f"{d1['short_name']} vs {d2['short_name']} — 今夜作るなら1番？2番？保存必須！"
                if d2 is not None
                else f"1分で完成する{d1['dish_name']}！保存して今夜作ってみて"
            )
        else:
            cap_txt = (
                f"{d1['short_name'].title()} vs {d2['short_name'].title()} — which one tonight? Comment 1 or 2 & hit Save!"
                if d2 is not None
                else f"{d1['dish_name'].title()} in 60 seconds! Save for dinner tonight"
            )
        return {
            "genre": "cooking_card",
            "duration": round(out_dur, 2),
            "segments": len(segs),
            "sources_used": len(plans),
            "planners": [p["planner"] for p in plans],
            "dish1": d1["dish_name"],
            "dish2": d2["dish_name"] if d2 else "",
            "caption": cap_txt,
            "hashtags": ui["hashtags"],
        }
