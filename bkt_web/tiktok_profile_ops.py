"""Đổi Username (uniqueId), Nickname, Bio và Avatar TikTok qua VPN riêng của kênh + Bộ tạo Avatar & Định danh Ngách (0 API).

Nguyên tắc an toàn:
1. Mọi thao tác live với TikTok đều đi qua `profile_session.scan_context(p, channel_id, socks_port, cookies, "profile-edit")`
   và tunnel WireGuard riêng của kênh (`channel_tiktok_session`).
2. Không bao giờ kill Chrome đang mở tay (nếu profile đang bận thì trả lỗi `ProfileBusy` rõ ràng).
3. Hỗ trợ tạo Avatar thương hiệu độc bản 800×800 PNG bằng Pillow (mỗi kênh có chữ ký pixel + dHash riêng biệt,
   tránh trùng lặp hash ảnh đại diện giữa dàn kênh) hoặc chuẩn hóa ảnh tải lên.
4. Hỗ trợ kiểm tra quy tắc `uniqueId` của TikTok + chống đụng độ username nội bộ trước khi gọi lên TikTok.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import io
import json
import os
import re
import sqlite3
import tempfile
import time
from typing import Any

from PIL import Image, ImageDraw, ImageFilter, ImageFont

from bkt_web import paths, profile_session, vpn_manager

USERNAME_RE = re.compile(r"^[a-z0-9_.]{2,24}$")

AVATAR_DIR = paths.STATIC_DIR / "channel_avatars"

AVATAR_THEMES: dict[str, dict[str, Any]] = {
    "neon_cyber": {
        "name": "Neon Cyber Lab",
        "bg_top": (13, 18, 48),
        "bg_bottom": (38, 12, 74),
        "ring_outer": (0, 242, 254),
        "ring_inner": (255, 42, 133),
        "badge_fill": (20, 26, 66),
        "text_color": (245, 252, 255),
        "accent": (0, 242, 254),
        "pattern": "orbital",
    },
    "minimal_swiss": {
        "name": "Minimal Swiss Studio",
        "bg_top": (22, 24, 29),
        "bg_bottom": (10, 11, 14),
        "ring_outer": (255, 87, 34),
        "ring_inner": (240, 242, 245),
        "badge_fill": (32, 35, 42),
        "text_color": (255, 255, 255),
        "accent": (255, 87, 34),
        "pattern": "grid",
    },
    "luxury_gold": {
        "name": "Luxury Onyx Gold",
        "bg_top": (18, 16, 14),
        "bg_bottom": (36, 29, 18),
        "ring_outer": (238, 196, 104),
        "ring_inner": (184, 134, 45),
        "badge_fill": (28, 24, 18),
        "text_color": (255, 236, 179),
        "accent": (238, 196, 104),
        "pattern": "crest",
    },
    "emerald_science": {
        "name": "Bio Emerald Science",
        "bg_top": (8, 36, 34),
        "bg_bottom": (6, 20, 28),
        "ring_outer": (16, 229, 165),
        "ring_inner": (56, 189, 248),
        "badge_fill": (12, 48, 44),
        "text_color": (236, 253, 245),
        "accent": (16, 229, 165),
        "pattern": "hex",
    },
    "sunset_drama": {
        "name": "Cinema Sunset Drama",
        "bg_top": (76, 17, 48),
        "bg_bottom": (24, 10, 32),
        "ring_outer": (255, 138, 76),
        "ring_inner": (244, 63, 94),
        "badge_fill": (52, 16, 38),
        "text_color": (255, 247, 237),
        "accent": (255, 158, 100),
        "pattern": "rays",
    },
    "ocean_trust": {
        "name": "Oceanic News & Trust",
        "bg_top": (10, 34, 64),
        "bg_bottom": (7, 19, 38),
        "ring_outer": (56, 189, 248),
        "ring_inner": (129, 140, 248),
        "badge_fill": (15, 45, 82),
        "text_color": (240, 249, 255),
        "accent": (56, 189, 248),
        "pattern": "orbital",
    },
    "crimson_gaming": {
        "name": "Apex Crimson Arena",
        "bg_top": (32, 8, 14),
        "bg_bottom": (12, 12, 18),
        "ring_outer": (255, 46, 76),
        "ring_inner": (251, 191, 36),
        "badge_fill": (44, 12, 20),
        "text_color": (255, 255, 255),
        "accent": (255, 46, 76),
        "pattern": "hex",
    },
    "pastel_kawaii": {
        "name": "Pastel Studio Glow",
        "bg_top": (67, 56, 118),
        "bg_bottom": (42, 34, 84),
        "ring_outer": (244, 114, 182),
        "ring_inner": (167, 139, 250),
        "badge_fill": (56, 46, 102),
        "text_color": (253, 242, 248),
        "accent": (244, 114, 182),
        "pattern": "crest",
    },
}

NICHE_IDENTITY_TEMPLATES: dict[int, dict[str, Any]] = {
    100: {
        "slugs": ["toon", "animelab", "3dstudio", "motion", "chibiworld", "storytoon"],
        "theme": "pastel_kawaii",
        "nick_by_country": {
            "DE": ["ToonFabrik DE", "3D Geschichten", "Kleine Welt 3D", "Animierte Fakten"],
            "KR": ["3D 애니연구소", "모션스토리 KR", "미니툰 스튜디오", "판타지툰"],
            "JP": ["3Dアニメ研究所", "ミニ物語スタジオ", "モーションラボ", "ちびアニメJP"],
            "US": ["3D Story Studio", "ToonLab Official", "Motion Tales 3D", "Pocket Animation"],
            "VN": ["Xưởng Hoạt Hình 3D", "Truyện Ngắn 3D", "Góc Hoạt Họa", "Phim Ngắn Chibi"],
        },
        "bio_by_country": {
            "DE": "🎬 Täglich neue 3D-Animationen & spannende Kurzgeschichten ✨",
            "KR": "🎬 매일 새로운 3D 애니메이션 & 흥미진진한 이야기 ✨",
            "JP": "🎬 毎日更新！3Dショートアニメ＆不思議な物語 ✨",
            "US": "🎬 Daily 3D short animations & untold visual stories ✨",
            "VN": "🎬 Hoạt hình 3D & câu chuyện thú vị mỗi ngày ✨",
        },
    },
    104: {
        "slugs": ["funlab", "dailyhumor", "smilebox", "laughhub", "comedyclip", "joyfeed"],
        "theme": "sunset_drama",
        "nick_by_country": {
            "DE": ["LachFabrik DE", "AlltagsHumor", "GuteLaune TV", "WitzMoment"],
            "KR": ["유머연구소 KR", "오늘의웃음", "공감코미디", "스마일박스"],
            "JP": ["笑顔ラボJP", "日常コメディ", "ユーモア劇場", "スマイルTV"],
            "US": ["Daily Laugh Lab", "Smile Hub TV", "Plot Twist Comedy", "Good Vibes Clips"],
            "VN": ["Trạm Tiếng Cười", "Góc Giải Trí", "Tình Huống Hài", "Vitamin Vui Vẻ"],
        },
        "bio_by_country": {
            "DE": "😂 Deine tägliche Dosis Humor & unerwartete Momente!",
            "KR": "😂 하루의 피로를 날리는 유머 & 반전 클립!",
            "JP": "😂 思わず笑ってしまう日常の瞬間をお届け！",
            "US": "😂 Unexpected plot twists & daily dose of good vibes!",
            "VN": "😂 Nạp năng lượng tích cực & tiếng cười mỗi ngày!",
        },
    },
    105: {
        "slugs": ["dailylife", "vibelog", "cozydays", "lifehacks", "minimalday", "cityroutine"],
        "theme": "minimal_swiss",
        "nick_by_country": {
            "DE": ["AlltagsKompass", "SmartLeben DE", "LebensBlick", "KlarTag"],
            "KR": ["데일리라이프 KR", "일상연구소", "스마트루틴", "라이프팁"],
            "JP": ["暮らしの知恵JP", "スマート日常", "ライフログスタジオ", "日々のヒント"],
            "US": ["Smart Daily Routine", "Life Compass TV", "Everyday Hacks Hub", "Mindful Living"],
            "VN": ["Nhịp Sống Thông Minh", "Mẹo Hay Mỗi Ngày", "Góc Sống Chất", "Sổ Tay Đời Sống"],
        },
        "bio_by_country": {
            "DE": "🌿 Clevere Alltagstipps, Routinen & Inspiration für jeden Tag.",
            "KR": "🌿 삶을 더 스마트하게 만드는 일상 꿀팁 & 루틴.",
            "JP": "🌿 毎日がちょっと良くなる暮らしのヒント＆ルーティン。",
            "US": "🌿 Practical life tips, smart routines & daily inspiration.",
            "VN": "🌿 Mẹo vặt cuộc sống & thói quen thông minh mỗi ngày.",
        },
    },
    108: {
        "slugs": ["dramahub", "storypulse", "cineclip", "shortdrama", "plotline", "twiststory"],
        "theme": "sunset_drama",
        "nick_by_country": {
            "DE": ["SchicksalsMomente", "KinoKurz DE", "DramaPuls", "WahreGeschichten"],
            "KR": ["쇼트드라마 KR", "반전스토리", "감동극장", "시네마클립"],
            "JP": ["ショートドラマ劇場", "感動ストーリーJP", "運命の瞬間", "シネマ物語"],
            "US": ["Pulse Short Drama", "Twist Story Studio", "Cinema Moments", "Untold Chronicles"],
            "VN": ["Phim Ngắn Cảm Xúc", "Câu Chuyện Cuộc Đời", "Góc Điện Ảnh", "Kịch Bản Bất Ngờ"],
        },
        "bio_by_country": {
            "DE": "🎭 Packende Kurzgeschichten mit überraschendem Ende.",
            "KR": "🎭 마지막까지 눈을 뗄 수 없는 반전 쇼트 드라마.",
            "JP": "🎭 心揺さぶるショートドラマ＆衝撃のラスト。",
            "US": "🎭 Gripping short stories with endings you won't see coming.",
            "VN": "🎭 Những thước phim ngắn & cái kết bất ngờ mỗi ngày.",
        },
    },
    111: {
        "slugs": ["tastelab", "kitchencraft", "foodielog", "chefbite", "flavorbox", "cookstudio"],
        "theme": "luxury_gold",
        "nick_by_country": {
            "DE": ["GenussKüche DE", "RezeptKompass", "SchnellLecker", "KüchenGeheimnis"],
            "KR": ["맛있는연구소", "홈쿡스튜디오", "레시피노트 KR", "오늘의요리"],
            "JP": ["おうち美食ラボ", "絶品レシピJP", "キッチン物語", "味の秘密"],
            "US": ["Flavor Craft Kitchen", "Quick Gourmet Lab", "Secret Recipe Box", "Taste Studio"],
            "VN": ["Bếp Ngon Mỗi Ngày", "Bí Quyết Ẩm Thực", "Góc Bếp Nhỏ", "Món Ngon Chuẩn Vị"],
        },
        "bio_by_country": {
            "DE": "🍳 Einfache & köstliche Rezepte zum Nachkochen!",
            "KR": "🍳 누구나 쉽게 따라 하는 맛있는 홈쿡 레시피!",
            "JP": "🍳 簡単なのに本格派！毎日の絶品レシピ。",
            "US": "🍳 Simple, mouthwatering recipes & kitchen secrets!",
            "VN": "🍳 Công thức nấu ăn ngon, nhanh & chuẩn vị tại nhà!",
        },
    },
    113: {
        "slugs": ["pawplanet", "wildpulse", "petstory", "natureark", "animalworld", "zoochronicle"],
        "theme": "emerald_science",
        "nick_by_country": {
            "DE": ["TierWelt DE", "NaturWunder", "PfotenFreunde", "WildnisFakten"],
            "KR": ["애니멀플래닛 KR", "동물백과사전", "자연의신비", "펫스토리"],
            "JP": ["どうぶつ惑星JP", "自然の不思議", "アニマル図鑑", "ペット物語"],
            "US": ["Wild Planet Chronicles", "Animal Wonders TV", "Nature Pulse Hub", "Paw Stories"],
            "VN": ["Thế Giới Động Vật", "Hành Tinh Hoang Dã", "Chuyện Thú Cưng", "Bí Ẩn Tự Nhiên"],
        },
        "bio_by_country": {
            "DE": "🐾 Faszinierende Tiergeschichten & Wunder der Natur.",
            "KR": "🐾 신비로운 동물의 세계와 놀라운 자연 이야기.",
            "JP": "🐾 動物たちの驚くべき生態と自然の奇跡。",
            "US": "🐾 Amazing animal stories & hidden wonders of nature.",
            "VN": "🐾 Khám phá thế giới động vật & kỳ quan thiên nhiên.",
        },
    },
    116: {
        "slugs": ["factlab", "mindspark", "sciencenode", "knowhub", "brainatlas", "curiousmind"],
        "theme": "neon_cyber",
        "nick_by_country": {
            "DE": ["WissensKompass", "FaktenLabor DE", "KlugGedacht", "AhaMomente"],
            "KR": ["지식연구소 KR", "과학의발견", "뇌섹노트", "하루한가지지식"],
            "JP": ["知識ラボJP", "科学の扉", "雑学アトラス", "ひらめき図鑑"],
            "US": ["MindSpark Facts", "Science Atlas TV", "Curious Brain Lab", "Daily Knowledge Hub"],
            "VN": ["Giải Mã Kiến Thức", "Khoa Học Thú Vị", "Bản Đồ Tri Thức", "Sự Thật Bất Ngờ"],
        },
        "bio_by_country": {
            "DE": "🧠 Erstaunliche Fakten, Wissenschaft & Wissen in 60 Sekunden.",
            "KR": "🧠 1분 안에 배우는 놀라운 과학 & 지식 이야기.",
            "JP": "🧠 1分でわかる驚きの科学・雑学・世界の仕組み。",
            "US": "🧠 Mind-blowing science, history & facts explained visually.",
            "VN": "🧠 Giải mã khoa học & những sự thật thú vị mỗi ngày.",
        },
    },
    117: {
        "slugs": ["vitalpulse", "bodycare", "fitscience", "healthatlas", "wellbeing", "longevitylab"],
        "theme": "emerald_science",
        "nick_by_country": {
            "DE": ["VitalKompass DE", "GesundWissen", "KörperLogik", "FitImAlltag"],
            "KR": ["건강연구소 KR", "바디케어노트", "활력루틴", "헬스아틀라스"],
            "JP": ["健康サイエンスJP", "カラダ図鑑", "ウェルネス研究所", "毎日ヘルシー"],
            "US": ["Vital Health Atlas", "Body Science Lab", "Wellness Pulse TV", "Longevity Guide"],
            "VN": ["Cẩm Nang Sức Khỏe", "Khoa Học Cơ Thể", "Sống Khỏe Chủ Động", "Bác Sĩ Gia Đình"],
        },
        "bio_by_country": {
            "DE": "💚 Verständliches Gesundheitswissen & Tipps für mehr Energie.",
            "KR": "💚 내 몸을 지키는 쉬운 건강 상식 & 웰니스 팁.",
            "JP": "💚 カラダの仕組みと毎日使える健康知識をわかりやすく解説。",
            "US": "💚 Visual body science, wellness tips & healthy living guide.",
            "VN": "💚 Kiến thức chăm sóc sức khỏe & giải mã cơ thể trực quan.",
        },
    },
    118: {
        "slugs": ["techpulse", "futuregear", "cybernode", "ailab", "digitalcraft", "nextgenhub"],
        "theme": "neon_cyber",
        "nick_by_country": {
            "DE": ["TechKompass DE", "ZukunftsLabor", "DigitalFokus", "SmartTech TV"],
            "KR": ["테크연구소 KR", "디지털노트", "미래기술랩", "스마트기어가이드"],
            "JP": ["テック研究所JP", "未来ガジェット", "デジタル図鑑", "AIトレンドラボ"],
            "US": ["Future Tech Pulse", "CyberGear Studio", "NextGen AI Lab", "Digital Craft TV"],
            "VN": ["Trạm Công Nghệ", "Giải Mã Tương Lai", "Mẹo Số Thông Minh", "Góc Công Nghệ AI"],
        },
        "bio_by_country": {
            "DE": "⚡ Zukunftstechnologie, KI-Trends & smarte Digital-Hacks.",
            "KR": "⚡ 최신 테크 트렌드, AI 활용법 & 스마트 기기 꿀팁.",
            "JP": "⚡ 最新テクノロジー・AI・便利ガジェットをわかりやすく紹介。",
            "US": "⚡ Future tech, AI breakthroughs & smart digital tips.",
            "VN": "⚡ Xu hướng công nghệ, AI & thủ thuật số hữu ích.",
        },
    },
}


def validate_tiktok_username(
    username: str,
    conn: sqlite3.Connection | None = None,
    exclude_channel_id: int | None = None,
) -> dict[str, Any]:
    """Kiểm tra tính hợp lệ của TikTok `uniqueId` theo quy chuẩn nền tảng + chống trùng kênh nội bộ."""
    raw = (username or "").strip()
    clean = raw.lstrip("@").strip().lower()
    errors: list[str] = []
    warnings: list[str] = []

    if not clean:
        errors.append("Username không được để trống.")
    else:
        if len(clean) < 2:
            errors.append("Username TikTok phải có ít nhất 2 ký tự.")
        if len(clean) > 24:
            errors.append(f"Username TikTok tối đa 24 ký tự (hiện tại: {len(clean)}).")
        if not re.fullmatch(r"[a-z0-9_.]+", clean):
            errors.append("Chỉ cho phép chữ thường (a-z), chữ số (0-9), dấu gạch dưới (_) và dấu chấm (.).")
        if clean.endswith("."):
            errors.append("Username TikTok không được kết thúc bằng dấu chấm (.).")
        if clean.startswith("."):
            errors.append("Username TikTok không nên bắt đầu bằng dấu chấm (.).")
        if ".." in clean:
            errors.append("Username TikTok không được chứa 2 dấu chấm liên tiếp (..).")
        if clean.isdigit():
            errors.append("Username TikTok không được chỉ toàn chữ số.")
        if sum(ch.isdigit() for ch in clean) >= 6:
            warnings.append("Username có nhiều chữ số cuối dễ giống tài khoản tự động (bot). Nên dùng hậu tố ngách ngắn gọn.")

    collision_channel_id: int | None = None
    if clean and not errors:
        own_conn = False
        db = conn
        if db is None:
            try:
                db = sqlite3.connect(paths.DB_PATH)
                own_conn = True
            except Exception:
                db = None
        if db is not None:
            try:
                if exclude_channel_id is not None:
                    row = db.execute(
                        "SELECT id FROM channels WHERE lower(username)=lower(?) AND id!=? LIMIT 1",
                        (clean, int(exclude_channel_id)),
                    ).fetchone()
                else:
                    row = db.execute(
                        "SELECT id FROM channels WHERE lower(username)=lower(?) LIMIT 1",
                        (clean,),
                    ).fetchone()
                if row:
                    collision_channel_id = int(row[0])
                    errors.append(f"Username @{clean} đã được sử dụng bởi kênh #{collision_channel_id} trong hệ thống.")
            except sqlite3.Error:
                pass
            finally:
                if own_conn:
                    db.close()

    return {
        "ok": len(errors) == 0,
        "clean_username": clean,
        "length": len(clean),
        "errors": errors,
        "warnings": warnings,
        "collision_channel_id": collision_channel_id,
    }


def _dhash_hex(img: Image.Image) -> str:
    """Tính dHash 64-bit (16 hex) của ảnh để đảm bảo mỗi Avatar xuất ra có chữ ký thị giác rõ ràng."""
    small = img.convert("L").resize((9, 8), Image.Resampling.LANCZOS)
    pixels = list(small.get_flattened_data() if hasattr(small, "get_flattened_data") else small.getdata())
    bits = 0
    for row in range(8):
        offset = row * 9
        for col in range(8):
            bits = (bits << 1) | (1 if pixels[offset + col] > pixels[offset + col + 1] else 0)
    return f"{bits:016x}"


def _load_font(size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    font_candidates = [
        "/System/Library/Fonts/Supplemental/Arial Bold.ttf",
        "/System/Library/Fonts/Helvetica.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf",
    ]
    for fp in font_candidates:
        if os.path.exists(fp):
            try:
                return ImageFont.truetype(fp, size=size)
            except Exception:
                continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def derive_monogram(text: str, fallback: str = "TK") -> str:
    """Rút trích 2–3 ký tự Monogram sắc nét từ Nickname hoặc Username."""
    cleaned = (text or "").strip().lstrip("@")
    if not cleaned:
        return fallback
    parts = [p for p in re.split(r"[\s_.\-]+", cleaned) if p]
    ascii_parts = [re.sub(r"[^A-Za-z0-9]", "", p) for p in parts]
    ascii_parts = [p for p in ascii_parts if p]
    if len(ascii_parts) >= 2:
        return (ascii_parts[0][0] + ascii_parts[1][0]).upper()
    if len(ascii_parts) == 1:
        token = ascii_parts[0].upper()
        return token[:3] if len(token) <= 3 else token[:2]
    return cleaned[:2].upper()


def generate_channel_avatar_png(
    channel_id: int = 0,
    label_text: str = "",
    country: str = "DE",
    category_id: int = 116,
    theme: str = "neon_cyber",
    subtitle: str = "",
    seed: str | None = None,
    save_to_static: bool = True,
) -> dict[str, Any]:
    """Tạo Avatar 800×800 PNG chất lượng Studio cho kênh TikTok (0 API, 100% độc bản hash)."""
    theme_key = theme if theme in AVATAR_THEMES else "neon_cyber"
    spec = AVATAR_THEMES[theme_key]
    size = 800
    seed_str = f"{channel_id}:{label_text}:{country}:{category_id}:{theme_key}:{seed or ''}"
    digest = hashlib.sha256(seed_str.encode("utf-8")).digest()

    img = Image.new("RGB", (size, size), spec["bg_top"])
    draw = ImageDraw.Draw(img)

    r1, g1, b1 = spec["bg_top"]
    r2, g2, b2 = spec["bg_bottom"]
    # Vẽ nền chuyển sắc kèm dịch chuyển góc nhẹ theo digest để mỗi kênh có cấu trúc ảnh riêng
    shift = (digest[0] % 40) - 20
    for y in range(size):
        t = max(0.0, min(1.0, (y + shift) / float(size - 1)))
        r = int(r1 + (r2 - r1) * t)
        g = int(g1 + (g2 - g1) * t)
        b = int(b1 + (b2 - b1) * t)
        draw.line([(0, y), (size, y)], fill=(r, g, b))

    cx, cy = size // 2, size // 2
    pattern = spec.get("pattern", "orbital")
    outer_col = spec["ring_outer"]
    inner_col = spec["ring_inner"]
    accent_col = spec["accent"]

    # Họa tiết nền đặc trưng theo từng chủ đề
    angle_offset = int(digest[1]) % 90
    if pattern == "grid":
        step = 64 + (digest[2] % 16)
        grid_col = (
            min(255, r1 + 22),
            min(255, g1 + 24),
            min(255, b1 + 28),
        )
        for gx in range(step // 2, size, step):
            draw.line([(gx, 60), (gx, size - 60)], fill=grid_col, width=2)
            draw.line([(60, gx), (size - 60, gx)], fill=grid_col, width=2)
    elif pattern == "rays":
        import math
        num_rays = 12 + (digest[2] % 6)
        for i in range(num_rays):
            ang = math.radians(i * (360.0 / num_rays) + angle_offset)
            x_end = int(cx + math.cos(ang) * 370)
            y_end = int(cy + math.sin(ang) * 370)
            draw.line([(cx, cy), (x_end, y_end)], fill=inner_col, width=3)
    elif pattern == "hex":
        import math
        for radius, col, w in [(335, outer_col, 6), (295, inner_col, 4)]:
            pts = []
            for i in range(6):
                ang = math.radians(60 * i + angle_offset)
                pts.append((int(cx + math.cos(ang) * radius), int(cy + math.sin(ang) * radius)))
            draw.polygon(pts, outline=col, width=w)

    # Vòng hào quang ngoài & cung chia độ độc bản theo kênh
    draw.ellipse([54, 54, size - 54, size - 54], outline=outer_col, width=10)
    for arc_idx in range(4):
        start_deg = (angle_offset + arc_idx * 90 + (digest[3 + arc_idx] % 25)) % 360
        span_deg = 42 + (digest[7 + arc_idx] % 26)
        draw.arc(
            [82, 82, size - 82, size - 82],
            start=start_deg,
            end=start_deg + span_deg,
            fill=inner_col,
            width=12,
        )

    # Khiên tròn trung tâm
    draw.ellipse(
        [136, 136, size - 136, size - 136],
        fill=spec["badge_fill"],
        outline=outer_col,
        width=6,
    )
    draw.ellipse(
        [158, 158, size - 158, size - 158],
        outline=inner_col,
        width=3,
    )

    # 4 điểm neo vệ tinh theo digest (tạo khác biệt dHash/pHash tự nhiên)
    import math
    for idx in range(4):
        ang = math.radians(angle_offset + idx * 90 + (digest[11 + idx] % 35))
        dist = 318
        px = int(cx + math.cos(ang) * dist)
        py = int(cy + math.sin(ang) * dist)
        r_dot = 10 + (digest[15 + idx] % 7)
        draw.ellipse([px - r_dot, py - r_dot, px + r_dot, py + r_dot], fill=accent_col)

    # Chữ Monogram trung tâm
    monogram = derive_monogram(label_text, fallback=f"C{channel_id or 1}")
    main_font = _load_font(210 if len(monogram) <= 2 else 165)
    bbox = draw.textbbox((0, 0), monogram, font=main_font)
    tw = bbox[2] - bbox[0]
    th = bbox[3] - bbox[1]
    tx = cx - tw // 2 - bbox[0]
    ty = cy - th // 2 - bbox[1] - 24

    # Bóng đổ nhẹ + chữ chính
    draw.text((tx + 6, ty + 8), monogram, font=main_font, fill=(0, 0, 0))
    draw.text((tx, ty), monogram, font=main_font, fill=spec["text_color"])

    # Nhãn phụ (Country / Niche tag) ở pill phía dưới
    sub_label = (subtitle or country or "STUDIO").strip().upper()[:14]
    pill_w, pill_h = 260, 64
    pill_x1 = cx - pill_w // 2
    pill_y1 = 548
    draw.rounded_rectangle(
        [pill_x1, pill_y1, pill_x1 + pill_w, pill_y1 + pill_h],
        radius=32,
        fill=outer_col,
    )
    sub_font = _load_font(34)
    sb = draw.textbbox((0, 0), sub_label, font=sub_font)
    stw = sb[2] - sb[0]
    sth = sb[3] - sb[1]
    draw.text(
        (cx - stw // 2 - sb[0], pill_y1 + (pill_h - sth) // 2 - sb[1]),
        sub_label,
        font=sub_font,
        fill=(12, 16, 28),
    )

    # Chữ ký vi điểm ảnh (1-LSB salt) đảm bảo file PNG luôn có SHA-256 duy nhất
    px_access = img.load()
    for i in range(32):
        b_val = digest[i]
        x_pos = (i * 23 + b_val) % size
        y_pos = (i * 19 + (b_val >> 2)) % size
        pr, pg, pb = px_access[x_pos, y_pos]
        px_access[x_pos, y_pos] = (pr ^ (b_val & 1), pg ^ ((b_val >> 1) & 1), pb ^ ((b_val >> 2) & 1))

    buf = io.BytesIO()
    img.save(buf, format="PNG", optimize=True)
    png_bytes = buf.getvalue()
    sha256_hex = hashlib.sha256(png_bytes).hexdigest()
    dhash_str = _dhash_hex(img)

    static_url = None
    if save_to_static and channel_id:
        AVATAR_DIR.mkdir(parents=True, exist_ok=True)
        out_path = AVATAR_DIR / f"ch_{int(channel_id)}.png"
        out_path.write_bytes(png_bytes)
        static_url = f"/static/channel_avatars/ch_{int(channel_id)}.png?v={int(time.time())}"

    return {
        "ok": True,
        "theme": theme_key,
        "theme_name": spec["name"],
        "monogram": monogram,
        "subtitle": sub_label,
        "width": size,
        "height": size,
        "sha256": sha256_hex,
        "dhash": dhash_str,
        "png_bytes": png_bytes,
        "data_url": "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii"),
        "static_url": static_url,
    }


def normalize_uploaded_avatar(
    raw_input: bytes | str,
    channel_id: int = 0,
    save_to_static: bool = True,
) -> dict[str, Any]:
    """Chuẩn hóa ảnh Avatar do người dùng tải lên về chuẩn 800×800 PNG + gắn chữ ký pixel chống trùng hash."""
    if isinstance(raw_input, str):
        s = raw_input.strip()
        if "," in s and s.lower().startswith("data:"):
            s = s.split(",", 1)[1]
        raw_bytes = base64.b64decode(s)
    else:
        raw_bytes = raw_input

    img = Image.open(io.BytesIO(raw_bytes)).convert("RGB")
    w, h = img.size
    side = min(w, h)
    left = (w - side) // 2
    top = (h - side) // 2
    cropped = img.crop((left, top, left + side, top + side)).resize((800, 800), Image.Resampling.LANCZOS)

    salt = hashlib.sha256(f"upload:{channel_id}:{len(raw_bytes)}".encode("utf-8")).digest()
    px = cropped.load()
    for i in range(16):
        b_val = salt[i]
        px[i, i] = (
            px[i, i][0] ^ (b_val & 1),
            px[i, i][1] ^ ((b_val >> 1) & 1),
            px[i, i][2] ^ ((b_val >> 2) & 1),
        )

    buf = io.BytesIO()
    cropped.save(buf, format="PNG", optimize=True)
    png_bytes = buf.getvalue()
    static_url = None
    if save_to_static and channel_id:
        AVATAR_DIR.mkdir(parents=True, exist_ok=True)
        out_path = AVATAR_DIR / f"ch_{int(channel_id)}.png"
        out_path.write_bytes(png_bytes)
        static_url = f"/static/channel_avatars/ch_{int(channel_id)}.png?v={int(time.time())}"

    return {
        "ok": True,
        "width": 800,
        "height": 800,
        "sha256": hashlib.sha256(png_bytes).hexdigest(),
        "dhash": _dhash_hex(cropped),
        "png_bytes": png_bytes,
        "data_url": "data:image/png;base64," + base64.b64encode(png_bytes).decode("ascii"),
        "static_url": static_url,
    }


def suggest_profile_identities(
    country: str = "DE",
    category_id: int | None = None,
    current_username: str = "",
    current_nickname: str = "",
    count: int = 8,
    conn: sqlite3.Connection | None = None,
    exclude_channel_id: int | None = None,
) -> dict[str, Any]:
    """Đề xuất 8 bộ (Username, Nickname, Bio, Chủ đề Avatar) chuẩn SEO TikTok theo Quốc gia & Ngách (0 API)."""
    ctry = (country or "DE").strip().upper()
    if ctry not in ("DE", "KR", "JP", "US", "VN"):
        ctry = "DE"
    cat_id = int(category_id) if category_id in NICHE_IDENTITY_TEMPLATES else 116
    tpl = NICHE_IDENTITY_TEMPLATES[cat_id]

    existing_usernames: set[str] = set()
    own_conn = False
    db = conn
    if db is None:
        try:
            db = sqlite3.connect(paths.DB_PATH)
            own_conn = True
        except Exception:
            db = None
    if db is not None:
        try:
            rows = db.execute("SELECT id, lower(COALESCE(username, '')) FROM channels").fetchall()
            for r_id, r_u in rows:
                if exclude_channel_id is not None and int(r_id) == int(exclude_channel_id):
                    continue
                if r_u:
                    existing_usernames.add(str(r_u).strip().lstrip("@"))
        except sqlite3.Error:
            pass
        finally:
            if own_conn:
                db.close()

    base_clean = re.sub(r"[^a-z0-9]", "", (current_username or "").lower().lstrip("@"))[:10]
    slugs = list(tpl["slugs"])
    if base_clean and len(base_clean) >= 3:
        slugs.insert(0, base_clean)

    nick_list = tpl["nick_by_country"].get(ctry) or tpl["nick_by_country"]["US"]
    bio_text = tpl["bio_by_country"].get(ctry) or tpl["bio_by_country"]["US"]
    country_suffix = ctry.lower()
    suffix_pool = [
        country_suffix,
        f"{country_suffix}.tv",
        f"studio.{country_suffix}",
        f"hub.{country_suffix}",
        "official",
        "daily",
        f"lab.{country_suffix}",
        "plus",
    ]

    theme_keys = list(AVATAR_THEMES.keys())
    pref_theme = tpl.get("theme", "neon_cyber")

    suggestions: list[dict[str, Any]] = []
    idx = 0
    while len(suggestions) < count and idx < 40:
        slug = slugs[idx % len(slugs)]
        suf = suffix_pool[idx % len(suffix_pool)]
        candidate = f"{slug}.{suf}" if "." not in suf else f"{slug}_{suf}"
        candidate = re.sub(r"[^a-z0-9_.]", "", candidate.lower()).strip(".")[:24]
        if len(candidate) < 4:
            candidate = f"{candidate}_{country_suffix}"[:24]

        if candidate in existing_usernames or any(s["username"] == candidate for s in suggestions):
            candidate = f"{slug}.{country_suffix}{idx + 1}"[:24]

        val = validate_tiktok_username(candidate, conn=conn, exclude_channel_id=exclude_channel_id)
        if val["ok"]:
            nick = nick_list[len(suggestions) % len(nick_list)]
            theme_choice = pref_theme if len(suggestions) == 0 else theme_keys[(len(suggestions) + cat_id) % len(theme_keys)]
            suggestions.append({
                "username": candidate,
                "nickname": nick,
                "bio": bio_text,
                "theme": theme_choice,
                "theme_name": AVATAR_THEMES[theme_choice]["name"],
                "monogram": derive_monogram(nick, fallback=ctry),
            })
        idx += 1

    return {
        "country": ctry,
        "category_id": cat_id,
        "current_username": (current_username or "").lstrip("@"),
        "current_nickname": current_nickname or "",
        "themes": [
            {"id": k, "name": v["name"]}
            for k, v in AVATAR_THEMES.items()
        ],
        "suggestions": suggestions,
    }


def suggest_channel_identity(
    channel_id: int,
    current_username: str = "",
    current_nickname: str = "",
    country: str = "DE",
    note: str = "",
) -> dict[str, str]:
    """Đề xuất 1 bộ (username, nickname, bio, theme) độc nhất theo channel_id, quốc gia và ghi chú nguồn Reup."""
    ctry = (country or "DE").strip().upper()
    suf = "uk" if ctry == "GB" else ctry.lower()
    m_src = re.search(r"Reup\s+@([A-Za-z0-9_.]+)", str(note or ""))
    src_raw = re.sub(r"[^a-z0-9]", "", (m_src.group(1) if m_src else "").lower())[:10]
    res = suggest_profile_identities(
        country=ctry if ctry in ("DE", "KR", "JP", "US", "VN") else ("US" if ctry == "GB" else "DE"),
        exclude_channel_id=channel_id,
    )
    first = (res.get("suggestions") or [{}])[0]
    base_slug = src_raw if len(src_raw) >= 4 else re.sub(r"[^a-z0-9]", "", str(first.get("username") or "creator").split(".")[0])[:10]
    uname = f"{base_slug}.{suf}{channel_id}"[:24]
    nick_base = str(first.get("nickname") or f"Creator {ctry}").strip()
    if src_raw and len(src_raw) >= 4:
        nick_base = f"{src_raw.capitalize()}Puls {ctry}"[:28]
    return {
        "username": uname,
        "nickname": nick_base,
        "bio": str(first.get("bio") or "✨ Daily highlights, stories & viral moments 🔥"),
        "theme": str(first.get("theme") or "ocean_trust"),
    }


async def _wait_locator_visible(loc: Any, timeout_ms: int = 15000) -> bool:
    """Chờ phần tử hiển thị trên trang thật, tương thích ngược với mock locator trong unit test."""
    try:
        if hasattr(loc, "wait_for"):
            res = loc.wait_for(state="visible", timeout=timeout_ms)
            if asyncio.iscoroutine(res):
                await res
            return True
    except Exception:
        pass
    try:
        cnt = loc.count()
        if asyncio.iscoroutine(cnt):
            cnt = await cnt
        return int(cnt or 0) > 0
    except Exception:
        return False


async def _resolve_logged_in_unique_id(page: Any, fallback: str = "") -> str:
    """Đọc uniqueId thực tế của phiên đang đăng nhập từ `__UNIVERSAL_DATA_FOR_REHYDRATION__`.
    Tránh lỗi khi DB nội bộ đã lưu nháp username mới nhưng trên TikTok vẫn là username cũ."""
    try:
        ev = page.evaluate(
            """() => {
                try {
                    const el = document.getElementById("__UNIVERSAL_DATA_FOR_REHYDRATION__");
                    if (!el) return "";
                    const d = JSON.parse(el.textContent || "{}");
                    const u = ((d.__DEFAULT_SCOPE__ || {})["webapp.app-context"] || {}).user || {};
                    return String(u.uniqueId || "").trim();
                } catch (e) {
                    return "";
                }
            }"""
        )
        real_uid = await ev if asyncio.iscoroutine(ev) else ev
        if isinstance(real_uid, str) and real_uid.strip():
            return real_uid.strip().lstrip("@")
    except Exception:
        pass
    return (fallback or "").strip().lstrip("@")


def purge_flagged_channel(channel_id: int) -> None:
    """Chuyển kênh vào Thùng Rác (status='THÙNG RÁC') khi gặp lỗi 3002284 ('Slow down, you are editing too fast' — acc sắp bị TikTok banned)."""
    db_candidates = {
        str(paths.DB_PATH),
        "/Users/quinguyen/Code/SSMATool/bkt_web/bkt_channels.db",
        "/Users/quinguyen/Code/SSMATool Tiktok/bkt_web/bkt_channels.db",
    }
    for dbp in db_candidates:
        if not os.path.isfile(dbp):
            continue
        try:
            conn = sqlite3.connect(dbp, timeout=30.0)
            row = conn.execute("SELECT COALESCE(note, '') FROM channels WHERE id=?", (channel_id,)).fetchone()
            old_note = str(row[0] or "").strip() if row else ""
            if "[THÙNG RÁC:" not in old_note:
                old_note = f"{old_note} [THÙNG RÁC: Slow down, you are editing too fast (3002284)]".strip()
            conn.execute("UPDATE channels SET status='THÙNG RÁC', note=? WHERE id=?", (old_note, channel_id))
            conn.commit()
            conn.close()
        except Exception:
            pass


def fetch_public_user(username: str, cookie: str = "", timeout: int = 12) -> dict[str, Any]:
    """Đọc user thật trên TikTok Web (`webapp.user-detail`). Trả về {'ok', 'status_code', 'user'}; 10221 = acc bị khoá/xoá."""
    import urllib.request

    handle = (username or "").strip().lstrip("@")
    if not handle:
        return {"ok": False, "status_code": None, "user": {}}
    headers = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/125.0.0.0 Safari/537.36"}
    if cookie:
        headers["Cookie"] = cookie
    try:
        req = urllib.request.Request(f"https://www.tiktok.com/@{handle}", headers=headers)
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            html = resp.read().decode("utf-8", errors="ignore")
        m = re.search(r'<script id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>', html, re.S)
        d = json.loads(m.group(1)).get("__DEFAULT_SCOPE__", {}).get("webapp.user-detail", {}) if m else {}
        user = (d.get("userInfo") or {}).get("user") or {}
        return {"ok": bool(user.get("uniqueId")), "status_code": d.get("statusCode"), "user": user}
    except Exception as exc:
        return {"ok": False, "status_code": None, "user": {}, "error": str(exc)}


def _avatar_key(html: str) -> str:
    """Khoá ảnh đại diện (đường dẫn trước '~') của user đang xem, đọc từ dữ liệu rehydration của trang."""
    m = re.search(r'"avatarLarger":"([^"]+)"', html or "")
    return m.group(1).replace("\\u002F", "/").split("~")[0].split("?")[0] if m else ""


async def _remove_cookie_banner(page: Any) -> None:
    """Gỡ bỏ <tiktok-cookie-banner> (EU/KR/US) để không che nút Apply/Save/Confirm trong hộp thoại Edit Profile."""
    try:
        res = page.evaluate('() => document.querySelectorAll("tiktok-cookie-banner, #tiktok-cookie-banner").forEach(e => e.remove())')
        if asyncio.iscoroutine(res):
            await res
    except Exception:
        pass


async def _open_edit_profile_modal(page: Any, clean_current: str) -> tuple[bool, str, str]:
    """Điều hướng tới trang hồ sơ thật của kênh, chờ React hydrate và mở hộp thoại Edit Profile.
    Trả về `(ok, real_current_username, error_msg)`."""
    target_url = f"https://www.tiktok.com/@{clean_current}" if clean_current else "https://www.tiktok.com/profile"
    nav_ok = False
    last_nav_exc: Exception | None = None
    for attempt in range(5):
        try:
            if attempt > 0:
                try:
                    await page.goto("about:blank", timeout=5000)
                except Exception:
                    pass
                await page.wait_for_timeout(1500)
            await page.goto(
                target_url,
                wait_until="domcontentloaded",
                timeout=40000,
            )
            if "chrome-error://" not in (page.url or ""):
                nav_ok = True
                break
        except Exception as exc:
            last_nav_exc = exc
            await page.wait_for_timeout(1000)
    if not nav_ok:
        return False, clean_current, f"Không tải được trang hồ sơ TikTok qua VPN: {last_nav_exc}"

    await page.wait_for_timeout(1500)
    await _remove_cookie_banner(page)
    real_current = await _resolve_logged_in_unique_id(page, fallback=clean_current)

    # Nếu DB nội bộ lưu username nháp khác với uniqueId thật trên TikTok -> điều hướng về đúng trang thật
    if real_current and clean_current and real_current.lower() != clean_current.lower():
        try:
            await page.goto(f"https://www.tiktok.com/@{real_current}", wait_until="domcontentloaded", timeout=40000)
            await page.wait_for_timeout(1500)
            await _remove_cookie_banner(page)
        except Exception:
            pass

    edit_btn = page.locator(
        '[data-e2e="edit-profile-entrance"], '
        'button:has-text("Edit profile"), '
        'button:has-text("Profil bearbeiten"), '
        'button:has-text("프로필 편집"), '
        'button:has-text("プロフィールを編集"), '
        'button:has-text("Sửa hồ sơ")'
    ).first

    visible = await _wait_locator_visible(edit_btn, timeout_ms=22000)
    if not visible and await edit_btn.count() == 0:
        return (
            False,
            real_current,
            "Không tìm thấy nút 'Edit profile' trên trang kênh (cookie có thể đã hết hạn hoặc trang tải chậm qua VPN).",
        )

    await _remove_cookie_banner(page)
    try:
        await page.evaluate(
            """() => {
                document.querySelectorAll('[data-floating-ui-portal], .TUXModal-overlay').forEach(el => {
                    if (!el.querySelector('[data-e2e="edit-profile-popup"]')) el.remove();
                });
            }"""
        )
    except Exception:
        pass
    try:
        await edit_btn.click(timeout=6000)
    except Exception:
        await page.evaluate('() => { const b = document.querySelector("[data-e2e=\\"edit-profile-entrance\\"]"); if (b) b.click(); }')
    popup = page.locator('[data-e2e="edit-profile-popup"]').first
    if not await _wait_locator_visible(popup, timeout_ms=8000):
        await page.evaluate('() => { const b = document.querySelector("[data-e2e=\\"edit-profile-entrance\\"]"); if (b) b.click(); }')
        if not await _wait_locator_visible(popup, timeout_ms=8000):
            return False, real_current, "Không mở được hộp thoại 'Edit profile' trên trang kênh (cookie có thể đã hết hạn)."
    await page.wait_for_timeout(1000)
    await _remove_cookie_banner(page)
    return True, real_current, ""


async def _apply_avatar_in_modal(
    page: Any,
    avatar_bytes: bytes,
    save_btn: Any,
    warnings: list[str],
) -> tuple[bool, str]:
    """Đẩy file ảnh 800×800 vào hộp thoại Edit Profile, bấm Apply ở bước cắt ảnh và chờ `/api/upload/image/` hoàn tất."""
    with tempfile.NamedTemporaryFile(suffix=".png", delete=False) as tmp:
        tmp.write(avatar_bytes)
        tmp_path = tmp.name
    try:
        try:
            os.chmod(tmp_path, 0o644)
        except OSError:
            pass

        file_input = page.locator(
            '[data-e2e="edit-profile-popup"] input[type="file"], '
            '[data-e2e="edit-profile-photo"] input[type="file"], '
            '[data-e2e="edit-profile-avatar"] input[type="file"], '
            'input[type="file"]'
        ).first
        if await file_input.count() == 0:
            return False, "Không tìm thấy ô tải ảnh đại diện (input[type=file]) trong hộp thoại Edit Profile."

        await file_input.set_input_files(tmp_path)
        await page.wait_for_timeout(1800)
        await _remove_cookie_banner(page)

        # Tìm nút Apply / Anwenden / 적용 / 適用 / Áp dụng trong khung cắt ảnh (Foto bearbeiten / Edit photo)
        # Lưu ý: Hộp thoại cắt ảnh nằm trong [role="dialog"] riêng, ngoài [data-e2e="edit-profile-popup"]
        apply_btn = page.locator(
            '[data-e2e="edit-profile-avatar-apply"], '
            '[role="dialog"] button:has-text("Apply"), '
            '[role="dialog"] button:has-text("Anwenden"), '
            '[role="dialog"] button:has-text("적용"), '
            '[role="dialog"] button:has-text("適用"), '
            '[role="dialog"] button:has-text("Áp dụng"), '
            '[role="dialog"] button:has-text("Appliquer"), '
            '[role="dialog"] button:has-text("Aplicar"), '
            'button:has-text("Apply"), '
            'button:has-text("Anwenden"), '
            'button:has-text("적용")'
        ).last

        clicked_crop = False
        try:
            clicked_crop = bool(
                await page.evaluate(
                    """() => {
                        const labels = new Set(["apply", "anwenden", "적용", "適用", "áp dụng", "appliquer", "aplicar"]);
                        const btns = Array.from(document.querySelectorAll('[data-e2e="edit-profile-avatar-apply"], [role="dialog"] button, button'));
                        for (let i = btns.length - 1; i >= 0; i--) {
                            const b = btns[i];
                            const t = (b.innerText || b.textContent || "").trim().toLowerCase();
                            if (b.getAttribute("data-e2e") === "edit-profile-avatar-apply" || (labels.has(t) && b.offsetParent !== null)) {
                                b.click();
                                return true;
                            }
                        }
                        return false;
                    }"""
                )
            )
        except Exception:
            clicked_crop = False

        if not clicked_crop:
            if await apply_btn.count() > 0 and await apply_btn.is_visible():
                await apply_btn.click(timeout=8000, force=True)
                clicked_crop = True
            else:
                crop_btns = page.locator(
                    '[role="dialog"] button:not([data-e2e="edit-profile-cancel"]):not([data-e2e="edit-profile-save"])'
                )
                if await crop_btns.count() > 0:
                    last_crop_btn = crop_btns.last
                    if await _wait_locator_visible(last_crop_btn, timeout_ms=5000):
                        try:
                            await last_crop_btn.click(timeout=4000, force=True)
                        except Exception:
                            await last_crop_btn.evaluate("el => el.click()")
                        clicked_crop = True

        if clicked_crop:
            # Chờ TikTok tải ảnh lên CDN (/api/upload/image/) và bật sáng nút Save (Speichern)
            for _ in range(36):
                await page.wait_for_timeout(500)
                try:
                    if await save_btn.count() > 0 and not await save_btn.is_disabled():
                        break
                except Exception:
                    pass
        else:
            await page.wait_for_timeout(1500)

        return True, ""
    finally:
        try:
            os.unlink(tmp_path)
        except OSError:
            pass


async def _async_update_tiktok_profile(
    channel_id: int,
    cookie_list: list[dict],
    socks_port: int,
    current_username: str = "",
    new_username: str | None = None,
    new_nickname: str | None = None,
    new_bio: str | None = None,
    avatar_bytes: bytes | None = None,
    action_mode: str = "all",
) -> dict[str, Any]:
    """Thực thi cập nhật Avatar và/hoặc Username trên TikTok qua Playwright + VPN kênh.
    `action_mode`:
      - `'avatar'`: Chỉ đổi Avatar (không chạm vào Username / Nickname / Bio).
      - `'username'`: Chỉ đổi Username / Nickname / Bio (không chạm vào Avatar).
      - `'all'`: Cập nhật các trường được truyền vào.
    """
    from playwright.async_api import async_playwright

    clean_current = (current_username or "").strip().lstrip("@")
    clean_new_user = (new_username or "").strip().lstrip("@").lower() if new_username else None
    mode = (action_mode or "all").strip().lower()

    api_events: list[dict[str, Any]] = []
    warnings: list[str] = []

    try:
        from bkt_web import browser_engine
        p_dir = profile_session._pdir(channel_id)
        ch_country = "DE"
        ch_vpn_loc = ""
        try:
            with profile_session._db() as conn:
                r_ch = conn.execute("SELECT COALESCE(country, 'DE'), COALESCE(vpn_location, '') FROM channels WHERE id=?", (channel_id,)).fetchone()
                if r_ch:
                    ch_country, ch_vpn_loc = str(r_ch[0] or "DE"), str(r_ch[1] or "")
        except Exception:
            pass

        lock_cm = profile_session.acquire(channel_id, "profile-edit")
        lock_cm.__enter__()
        async with async_playwright() as p:
            _b = None
            _is_resident = False
            try:
                _b, context, _prof = await browser_engine.open_channel_gpm_browser_context(
                    playwright=p,
                    channel_id=channel_id,
                    socks_port=int(socks_port),
                    headless=True,
                    country=ch_country,
                    vpn_loc=ch_vpn_loc,
                    cookie_list=cookie_list,
                    persistent=True,
                    profile_dir=str(p_dir) if p_dir else None,
                )
            except Exception:
                lock_cm.__exit__(None, None, None)
                raise
            try:
                page = context.pages[0] if context.pages else await context.new_page()

                update_req_started = False

                def _on_request(req):
                    nonlocal update_req_started
                    if "/update/profile" in req.url or "/update_profile" in req.url:
                        update_req_started = True

                async def _on_response(resp):
                    u = resp.url
                    if resp.request.method == "HEAD":
                        return
                    if any(k in u for k in ("/uniqueid/check", "/upload/image", "/update_profile", "/update/profile", "/commit/user", "/user/update")):
                        try:
                            body = await resp.json()
                        except Exception:
                            body = {}
                        api_events.append({"url": u, "method": resp.request.method, "status": resp.status, "body": body})

                page.on("request", _on_request)
                page.on("response", _on_response)

                ok_open, real_current, err_open = await _open_edit_profile_modal(page, clean_current)
                if not ok_open:
                    return {"ok": False, "error": err_open}
                avatar_before = _avatar_key(await page.content())

                save_btn = page.locator(
                    '[data-e2e="edit-profile-save"], '
                    'button:has-text("Save"), '
                    'button:has-text("Speichern"), '
                    'button:has-text("저장"), '
                    'button:has-text("保存"), '
                    'button:has-text("Lưu")'
                ).first

                avatar_updated = False
                username_updated = False
                nickname_updated = False
                bio_updated = False

                # 1. Hành động Đổi Avatar (nếu mode là 'avatar' hoặc 'all')
                if mode in ("avatar", "all") and avatar_bytes:
                    ok_av, err_av = await _apply_avatar_in_modal(page, avatar_bytes, save_btn, warnings)
                    if not ok_av:
                        if mode == "avatar":
                            return {"ok": False, "error": err_av}
                        warnings.append(err_av)
                    else:
                        avatar_updated = True

                # 2. Hành động Đổi Nickname / Bio / Username (nếu mode là 'username' hoặc 'all')
                if mode in ("username", "all"):
                    if new_nickname is not None and new_nickname.strip():
                        # [data-e2e="edit-profile-name-input"] trên TikTok cũng là thẻ DIV bọc ngoài thẻ <input>
                        n_input = page.locator(
                            '[data-e2e="edit-profile-name-input"] input, '
                            '[data-e2e="edit-profile-name"] input, '
                            'input[data-e2e="edit-profile-name-input"]'
                        ).first
                        if await n_input.count() > 0:
                            if not await n_input.is_disabled():
                                await n_input.click()
                                await n_input.fill(new_nickname.strip()[:30])
                                await page.wait_for_timeout(500)
                                nickname_updated = True
                            else:
                                warnings.append("Ô Nickname đang trong thời gian chờ 7 ngày của TikTok.")

                    if new_bio is not None:
                        b_input = page.locator(
                            'textarea[data-e2e="edit-profile-bio-input"], '
                            '[data-e2e="edit-profile-bio"] textarea, '
                            '[data-e2e="edit-profile-bio-input"]'
                        ).first
                        if await b_input.count() > 0 and not await b_input.is_disabled():
                            await b_input.click()
                            await b_input.fill(new_bio.strip()[:80])
                            await page.wait_for_timeout(500)
                            bio_updated = True

                    if clean_new_user and clean_new_user == real_current.lower():
                        username_updated = True
                    elif clean_new_user and clean_new_user != real_current.lower():
                        # Lưu ý: [data-e2e="edit-profile-username-input"] trên TikTok là thẻ DIV bọc ngoài thẻ <input>
                        u_input = page.locator(
                            '[data-e2e="edit-profile-username-input"] input, '
                            '[data-e2e="edit-profile-username"] input, '
                            'input[data-e2e="edit-profile-username-input"]'
                        ).first
                        if await u_input.count() > 0:
                            if await u_input.is_disabled():
                                msg_lock = "Ô Username đang bị khóa trên TikTok (chưa đủ 30 ngày kể từ lần đổi trước)."
                                if mode == "username" and not new_nickname and new_bio is None:
                                    return {"ok": False, "error": msg_lock}
                                warnings.append(msg_lock)
                            else:
                                await u_input.click()
                                await u_input.fill("")
                                await u_input.press_sequentially(clean_new_user, delay=40)
                                # Chờ TikTok gọi /api/uniqueid/check/ và mở khóa nút Save (tối đa 10s)
                                u_rejected = False
                                for _ in range(20):
                                    await page.wait_for_timeout(500)
                                    err_loc = page.locator('[data-e2e="edit-profile-username-error"]').first
                                    if await err_loc.count() > 0 and await err_loc.is_visible():
                                        err_txt = (await err_loc.inner_text()).strip()
                                        if err_txt:
                                            u_rejected = True
                                            warnings.append(f"TikTok chưa cho đổi Username @{clean_new_user} ({err_txt}) — giữ nguyên @{real_current} để lưu Avatar/Name/Bio.")
                                            await u_input.click()
                                            await u_input.fill("")
                                            await u_input.press_sequentially(real_current, delay=25)
                                            await page.wait_for_timeout(1200)
                                            break
                                    if not await save_btn.is_disabled():
                                        break
                                if not u_rejected and await save_btn.is_disabled():
                                    return {
                                        "ok": False,
                                        "error": f"Nút Save bị khóa khi đổi Username @{clean_new_user} (/api/uniqueid/check trả rỗng — cần đăng nhập lại phiên mới).",
                                        "warnings": warnings,
                                        "api_events": api_events[-5:],
                                    }
                                if not u_rejected:
                                    username_updated = True
                        else:
                            warnings.append("Không tìm thấy ô nhập Username trong hộp thoại Edit Profile.")

                # 3. Bấm nút Save & xác nhận đổi Username (nếu TikTok hỏi xác nhận 30 ngày)
                if await save_btn.count() == 0:
                    return {"ok": False, "error": "Không tìm thấy nút Save trong hộp thoại Edit Profile."}

                # Chờ thêm tối đa 5s nếu nút Save đang cập nhật trạng thái
                for _ in range(10):
                    if not await save_btn.is_disabled():
                        break
                    await page.wait_for_timeout(500)

                if await save_btn.is_disabled():
                    return {
                        "ok": False,
                        "error": (
                            "Nút Save trên TikTok vẫn đang bị khóa (ảnh đại diện chưa tải xong qua VPN hoặc dữ liệu giống hệt hiện tại / vướng giới hạn 30 ngày)."
                        ),
                        "warnings": warnings,
                        "api_events": api_events[-5:],
                    }

                await _remove_cookie_banner(page)
                try:
                    await save_btn.click(timeout=6000)
                except Exception:
                    await page.evaluate('() => { const b = document.querySelector("[data-e2e=\\"edit-profile-save\\"]"); if (b) b.click(); }')
                await page.wait_for_timeout(1500)

                confirm_btn = page.locator(
                    '[data-e2e="set-username-popup-confirm"], '
                    '[data-e2e="edit-profile-username-confirm"], '
                    'button:has-text("Confirm"), '
                    'button:has-text("Bestätigen"), '
                    'button:has-text("확인"), '
                    'button:has-text("確認"), '
                    'button:has-text("Confirmer"), '
                    'button:has-text("Confirmar"), '
                    'button:has-text("Xác nhận"), '
                    'button:has-text("Set username"), '
                    'button:has-text("Benutzername festlegen"), '
                    'button:has-text("사용자 아이디 설정"), '
                    'button:has-text("ユーザー名を設定"), '
                    'button:has-text("Đặt tên người dùng")'
                ).first
                # Bấm nút xác nhận trong popup ĐÚNG 1 LẦN (tránh bấm đúp 2 lần làm request thứ 2 bị báo 3002284 Slow down)
                await _remove_cookie_banner(page)
                if not update_req_started and not any(
                    ev.get("method") == "POST" and ("/update/profile" in str(ev.get("url") or "") or "/update_profile" in str(ev.get("url") or ""))
                    for ev in api_events
                ):
                    if await confirm_btn.count() > 0 and await confirm_btn.is_visible():
                        try:
                            await confirm_btn.click(timeout=4000)
                        except Exception:
                            await page.evaluate(
                                """() => {
                                    const b = document.querySelector('[data-e2e="set-username-popup-confirm"], [data-e2e="edit-profile-username-confirm"]');
                                    if (b) { b.click(); return; }
                                    const labels = new Set(['confirm','bestätigen','확인','確認','confirmer','confirmar','xác nhận','set username','benutzername festlegen']);
                                    for (const btn of document.querySelectorAll('button')) {
                                        if (labels.has((btn.innerText || '').trim().toLowerCase())) { btn.click(); return; }
                                    }
                                }"""
                            )
                        await page.wait_for_timeout(2500)

                for _ in range(16):
                    await page.wait_for_timeout(500)
                    if any(
                        ev.get("method") == "POST" and ("/update/profile" in str(ev.get("url") or "") or "/update_profile" in str(ev.get("url") or ""))
                        for ev in api_events
                    ):
                        break
                await page.wait_for_timeout(1000)

                update_evs = [
                    ev for ev in api_events
                    if ev.get("method") == "POST" and ("/update/profile" in str(ev.get("url") or "") or "/update_profile" in str(ev.get("url") or ""))
                ]
                if not update_evs:
                    return {
                        "ok": False,
                        "error": "Không nhận được phản hồi POST /api/update/profile/ từ TikTok.",
                        "warnings": warnings,
                        "api_events": api_events[-5:],
                    }
                ok_ev = next(
                    (
                        ev for ev in reversed(update_evs)
                        if (ev.get("body") or {}).get("status_code") == 0
                        or (ev.get("status") == 200 and not ev.get("body"))
                    ),
                    None,
                )
                if not ok_ev:
                    b = update_evs[-1].get("body") or {}
                    sc = b.get("status_code")
                    smsg = str(b.get("status_msg") or "")
                    is_slow_down = (sc is not None and int(sc) == 3002284) or ("editing too fast" in smsg.lower()) or ("slow down" in smsg.lower())
                    # 3002284 hay trả về khi request trước vừa lưu xong -> đọc lại uniqueId thật trước khi đưa vào Thùng Rác
                    if is_slow_down and clean_new_user:
                        try:
                            await page.goto("https://www.tiktok.com/profile", wait_until="domcontentloaded", timeout=30000)
                            await page.wait_for_timeout(2500)
                        except Exception:
                            pass
                        if (await _resolve_logged_in_unique_id(page, "")).lower() == clean_new_user:
                            warnings.append(f"TikTok báo {smsg or sc} nhưng @{clean_new_user} đã được lưu thật.")
                            return {
                                "ok": True,
                                "action_mode": mode,
                                "real_previous_username": real_current,
                                "saved_unique_id": clean_new_user,
                                "saved_nickname": str(new_nickname or ""),
                                "avatar_updated": avatar_updated,
                                "username_updated": True,
                                "nickname_updated": nickname_updated,
                                "bio_updated": bio_updated,
                                "warnings": warnings,
                                "api_events": api_events[-5:],
                            }
                    return {
                        "ok": False,
                        "purge_account": is_slow_down,
                        "error": f"TikTok từ chối lưu hồ sơ: {smsg or sc or 'empty_body'} (status_code={sc})",
                        "warnings": warnings,
                        "api_events": api_events[-5:],
                    }
                saved_user = ((ok_ev.get("body") or {}).get("user") or {})
                saved_uid = str(saved_user.get("unique_id") or "").strip()
                if saved_uid and clean_new_user and saved_uid.lower() == clean_new_user.lower():
                    username_updated = True

                if avatar_updated:
                    # TikTok có lúc trả 200 rỗng mà không áp dụng ảnh → tải lại trang hồ sơ để kiểm tra thật
                    avatar_after = ""
                    try:
                        await page.goto(f"https://www.tiktok.com/@{saved_uid or real_current}", wait_until="domcontentloaded", timeout=40000)
                        await page.wait_for_timeout(2500)
                        avatar_after = _avatar_key(await page.content())
                    except Exception:
                        pass
                    if not avatar_after or avatar_after == avatar_before:
                        avatar_updated = False
                        msg_av = ("TikTok đã nhận file ảnh nhưng không áp dụng Avatar mới (trang hồ sơ vẫn ảnh cũ). "
                                  "Có thể ảnh đang chờ TikTok duyệt hoặc acc bị hạn chế đổi ảnh — kiểm tra lại sau vài giờ.")
                        if mode == "avatar":
                            return {"ok": False, "error": msg_av, "warnings": warnings, "api_events": api_events[-5:]}
                        warnings.append(msg_av)

                return {
                    "ok": True,
                    "action_mode": mode,
                    "real_previous_username": real_current,
                    "saved_unique_id": saved_uid or (clean_new_user if username_updated else real_current),
                    "saved_nickname": str(saved_user.get("nickname") or new_nickname or ""),
                    "avatar_updated": avatar_updated,
                    "username_updated": username_updated,
                    "nickname_updated": nickname_updated,
                    "bio_updated": bio_updated,
                    "warnings": warnings,
                    "api_events": api_events[-5:],
                }
            finally:
                try:
                    await profile_session.write_back(channel_id, context)
                except Exception:
                    pass
                if not _is_resident:
                    try:
                        await context.close()
                    except Exception:
                        pass
                    if _b and _b is not context:
                        try:
                            await _b.close()
                        except Exception:
                            pass
                try:
                    lock_cm.__exit__(None, None, None)
                except Exception:
                    pass
    except profile_session.ProfileBusy as exc:
        return {"ok": False, "error": str(exc)}
    except Exception as exc:
        return {"ok": False, "error": f"Lỗi khi cập nhật hồ sơ TikTok: {exc}"}


def update_tiktok_avatar(
    channel_id: int,
    cookie: str,
    socks_port: int,
    current_username: str | bytes = "",
    avatar_bytes: bytes | str | None = None,
) -> dict[str, Any]:
    """Hành động độc lập 1: Chỉ đổi Avatar trên TikTok qua VPN riêng của kênh."""
    if isinstance(current_username, (bytes, bytearray)):
        actual_avatar_bytes = bytes(current_username)
        actual_username = str(avatar_bytes or "")
    else:
        actual_username = str(current_username or "")
        actual_avatar_bytes = bytes(avatar_bytes) if isinstance(avatar_bytes, (bytes, bytearray)) else None
    if not socks_port:
        return {"ok": False, "error": "Thiếu cổng SOCKS VPN của kênh"}
    if not actual_avatar_bytes:
        return {"ok": False, "error": "Thiếu dữ liệu ảnh Avatar (avatar_bytes)"}
    cookies = vpn_manager.build_persistent_cookie_list(cookie)
    if not cookies:
        return {"ok": False, "error": "Cookie kênh trống hoặc không hợp lệ"}
    res = asyncio.run(
        _async_update_tiktok_profile(
            channel_id=channel_id,
            cookie_list=cookies,
            socks_port=socks_port,
            current_username=actual_username,
            avatar_bytes=actual_avatar_bytes,
            action_mode="avatar",
        )
    )
    return res


def update_tiktok_username(
    channel_id: int,
    cookie: str,
    socks_port: int,
    current_username: str = "",
    new_username: str | None = None,
    new_nickname: str | None = None,
    new_bio: str | None = None,
) -> dict[str, Any]:
    """Hành động độc lập 2: Chỉ đổi Username (@uniqueId), Nickname & Bio trên TikTok qua VPN riêng của kênh."""
    if not socks_port:
        return {"ok": False, "error": "Thiếu cổng SOCKS VPN của kênh"}
    cookies = vpn_manager.build_persistent_cookie_list(cookie)
    if not cookies:
        return {"ok": False, "error": "Cookie kênh trống hoặc không hợp lệ"}
    res = asyncio.run(
        _async_update_tiktok_profile(
            channel_id=channel_id,
            cookie_list=cookies,
            socks_port=socks_port,
            current_username=current_username,
            new_username=new_username,
            new_nickname=new_nickname,
            new_bio=new_bio,
            avatar_bytes=None,
            action_mode="username",
        )
    )
    return res


def update_tiktok_profile(
    channel_id: int,
    cookie: str,
    socks_port: int,
    current_username: str = "",
    new_username: str | None = None,
    new_nickname: str | None = None,
    new_bio: str | None = None,
    avatar_bytes: bytes | None = None,
    action_mode: str = "all",
) -> dict[str, Any]:
    """Hàm đồng bộ bọc `_async_update_tiktok_profile` để gọi qua `asyncio.to_thread`."""
    if not socks_port:
        return {"ok": False, "error": "Thiếu cổng SOCKS VPN của kênh"}
    cookies = vpn_manager.build_persistent_cookie_list(cookie)
    if not cookies:
        return {"ok": False, "error": "Cookie kênh trống hoặc không hợp lệ"}
    res = asyncio.run(
        _async_update_tiktok_profile(
            channel_id=channel_id,
            cookie_list=cookies,
            socks_port=socks_port,
            current_username=current_username,
            new_username=new_username,
            new_nickname=new_nickname,
            new_bio=new_bio,
            avatar_bytes=avatar_bytes,
            action_mode=action_mode,
        )
    )
    return res
