"""Engine vẽ lại hoàn toàn (100% mới) nhân vật, thủy quái, thuyền, nhà sàn, cầu cảng, hộp sọ và dãy phố
theo phong cách 2D Dark-Folklore u ám cho kênh @bachquytoanthu:
- Giữ nguyên 100% cốt truyện, mạch 38 phân đoạn, phụ đề trên nền trời đêm, nhãn thoại nhân vật và Title Card.
- Thay thế toàn bộ nhân vật & đồ vật gốc (đầu tròn trắng 2 lỗ mắt đơn điệu) bằng hệ thống Rig & Prop mới:
  + Nhân vật: Đầu có tóc/khăn vấn/nón lá tre, chân mày, mắt sáng u ám, cổ, áo vạt chéo có đai lưng, tay khớp động.
  + Thủy quái (Antu Banyu): Ma nước da xanh xám, tai vây cá, mắt phát sáng xanh/đỏ, 14 lọn tóc đen uốn lượn như xúc tu, bàn tay 4 móng có màng.
  + Thuyền gỗ: Thuyền mũi cong truyền thống (sampan / thuyền đua đầu rồng) có ván gỗ, đèn lồng treo mũi thuyền và mái chèo.
  + Bối cảnh & Đồ vật: Nhà sàn mái cong dựng trên cột gỗ, cầu cảng gỗ treo đèn bão, nội thất nhà sàn vách tre có cửa sổ & đèn dầu treo, dãy nhà phố 2 tầng mái ngói có đèn đường.
"""
from __future__ import annotations

import math
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw


def _poly(draw: ImageDraw.ImageDraw, pts: List[Tuple[float, float]], fill: Any, outline: Any = (10, 12, 16, 255), width: int = 3) -> None:
    ipts = [(int(round(x)), int(round(y))) for x, y in pts]
    draw.polygon(ipts, fill=fill)
    if outline and width > 0:
        draw.line(ipts + [ipts[0]], fill=outline, width=width, joint="curve")


def _ellipse(draw: ImageDraw.ImageDraw, cx: float, cy: float, rx: float, ry: float, fill: Any, outline: Any = None, width: int = 3) -> None:
    box = (int(round(cx - rx)), int(round(cy - ry)), int(round(cx + rx)), int(round(cy + ry)))
    draw.ellipse(box, fill=fill, outline=outline, width=width if outline else 0)


_SKY_CACHE: Dict[Tuple[int, int, int, Tuple[int, int, int], Tuple[int, int, int]], Image.Image] = {}
_WATER_CACHE: Dict[Tuple[int, int, int, bool], Image.Image] = {}
_CURRENT_CANVAS: Optional[Image.Image] = None


def draw_sky_and_horizon(draw: ImageDraw.ImageDraw, w: int, h: int, horizon_y: int, sky_top: Tuple[int, int, int], sky_bot: Tuple[int, int, int], canvas: Optional[Image.Image] = None) -> None:
    """Vẽ bầu trời đêm chuyển sắc mượt từ đỉnh xuống đường chân trời (có cache numpy)."""
    key = (w, h, horizon_y, sky_top, sky_bot)
    if key not in _SKY_CACHE:
        p = (np.linspace(0.0, 1.0, horizon_y, dtype=np.float32) ** 1.4)[:, None, None]
        top_a = np.array(sky_top, dtype=np.float32)[None, None, :]
        bot_a = np.array(sky_bot, dtype=np.float32)[None, None, :]
        grad = np.clip(top_a + (bot_a - top_a) * p, 0, 255).astype(np.uint8)
        arr = np.repeat(grad, w, axis=1)
        _SKY_CACHE[key] = Image.fromarray(arr, mode="RGB")
    target = canvas or _CURRENT_CANVAS
    if target is not None:
        target.paste(_SKY_CACHE[key], (0, 0))


def draw_crescent_moon(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    r: float,
    color: Tuple[int, int, int] = (232, 214, 168),
    sky_bg: Tuple[int, int, int] = (18, 28, 44),
) -> None:
    """Vẽ trăng lưỡi liềm kèm quầng sáng mờ ảo."""
    for k in range(4, 0, -1):
        _ellipse(draw, cx, cy, r * (1.0 + k * 0.45), r * (1.0 + k * 0.45), fill=(*color, 14 * (5 - k)))
    _ellipse(draw, cx, cy, r, r, fill=(*color, 240))
    _ellipse(draw, cx + r * 0.36, cy - r * 0.16, r * 0.84, r * 0.84, fill=(*sky_bg, 255))


def draw_stilt_village_horizon(draw: ImageDraw.ImageDraw, w: int, horizon_y: int, t: float = 0.0) -> None:
    """Vẽ dãy nhà sàn mái cong (rumah panggung) trên cột gỗ dọc bờ sông xa."""
    # Dải đồi/bờ cây tối phía xa
    pts_hill = [(0, horizon_y + 10)]
    for x in range(0, w + 60, 60):
        dy = math.sin(x * 0.008 + 1.2) * 14 + math.cos(x * 0.02) * 6
        pts_hill.append((x, horizon_y - 12 + dy))
    pts_hill.append((w, horizon_y + 10))
    _poly(draw, pts_hill, fill=(10, 18, 24, 255), outline=None, width=0)

    house_xs = [110, 295, 490, 710, 920]
    for idx, hx in enumerate(house_xs):
        hy = horizon_y - 6 - (idx % 2) * 8
        hw, hh = 74, 42
        # Cột sàn gỗ cắm xuống nước
        for sx in (hx - hw // 2 + 8, hx, hx + hw // 2 - 8):
            draw.line([(sx, hy), (sx, horizon_y + 24)], fill=(18, 14, 12, 255), width=4)
        # Thân nhà gỗ
        draw.rectangle((hx - hw // 2, hy - hh, hx + hw // 2, hy), fill=(22, 30, 36, 255), outline=(8, 12, 16, 255), width=2)
        # Mái cong truyền thống (saddle roof)
        roof_pts = [
            (hx - hw // 2 - 14, hy - hh + 4),
            (hx - hw // 4, hy - hh - 16),
            (hx, hy - hh - 12),
            (hx + hw // 4, hy - hh - 16),
            (hx + hw // 2 + 14, hy - hh + 4),
        ]
        _poly(draw, roof_pts, fill=(14, 20, 26, 255), outline=(6, 10, 14, 255), width=2)
        # Cửa sổ phát sáng vàng ấm có chấn song
        pulse = int(210 + 30 * math.sin(t * 2.2 + idx * 1.3))
        wx, wy = hx - 9, hy - hh + 12
        _ellipse(draw, hx, wy + 7, 22, 16, fill=(245, 190, 85, 38))
        draw.rectangle((wx, wy, wx + 18, wy + 15), fill=(pulse, int(pulse * 0.78), 75, 255), outline=(12, 16, 20, 255), width=2)
        draw.line([(hx, wy), (hx, wy + 15)], fill=(22, 30, 36, 255), width=2)


def draw_river_water(draw: ImageDraw.ImageDraw, w: int, h: int, horizon_y: int, t: float, deep_mode: bool = False, canvas: Optional[Image.Image] = None) -> None:
    """Vẽ mặt sông đêm xanh thẫm kèm gợn sóng động (có cache numpy)."""
    water_h = max(1, h - horizon_y)
    key = (w, water_h, horizon_y, deep_mode)
    if key not in _WATER_CACHE:
        top_c = (15, 34, 44) if not deep_mode else (8, 22, 32)
        bot_c = (9, 20, 28) if not deep_mode else (4, 11, 18)
        p = np.linspace(0.0, 1.0, water_h, dtype=np.float32)[:, None, None]
        top_a = np.array(top_c, dtype=np.float32)[None, None, :]
        bot_a = np.array(bot_c, dtype=np.float32)[None, None, :]
        grad = np.clip(top_a + (bot_a - top_a) * p, 0, 255).astype(np.uint8)
        arr = np.repeat(grad, w, axis=1)
        _WATER_CACHE[key] = Image.fromarray(arr, mode="RGB")
    target = canvas or _CURRENT_CANVAS
    if target is not None:
        target.paste(_WATER_CACHE[key], (0, horizon_y))

    # Các dải sóng ngang chuyển động nhẹ
    for row in range(14):
        wy = horizon_y + 38 + row * 86
        if wy >= h:
            break
        pts = []
        phase = t * 1.4 + row * 0.8
        amp = 4.0 + (row % 3) * 2.0
        for x in range(0, w + 60, 60):
            pts.append((x, int(wy + math.sin(x * 0.018 + phase) * amp)))
        draw.line(pts, fill=(24, 52, 66, 150), width=3)




def draw_ripples(draw: ImageDraw.ImageDraw, cx: float, cy: float, max_r: float, t: float, color: Tuple[int, int, int] = (110, 175, 195)) -> None:
    """Vẽ vòng sóng lan tỏa trên mặt nước."""
    for k in range(3):
        prog = ((t * 0.55 + k / 3.0) % 1.0)
        rx = max_r * (0.25 + 0.75 * prog)
        ry = rx * 0.28
        alpha = int(175 * (1.0 - prog))
        _ellipse(draw, cx, cy, rx, ry, fill=None, outline=(*color, alpha), width=3)


def draw_hanging_lantern(draw: ImageDraw.ImageDraw, lx: float, ly: float, t: float, scale: float = 1.0) -> None:
    """Vẽ đèn bão / đèn dầu cổ điển phát sáng lung linh."""
    sway = math.sin(t * 1.8) * 4.0 * scale
    cx = lx + sway
    cy = ly
    glow_r = (58 + 8 * math.sin(t * 5.2)) * scale
    for k in range(4, 0, -1):
        _ellipse(draw, cx, cy + 18 * scale, glow_r * k * 0.55, glow_r * k * 0.55, fill=(255, 185, 70, 16 * (5 - k)))
    # Dây treo
    draw.line([(lx, ly - 28 * scale), (cx, cy)], fill=(20, 16, 14, 255), width=max(2, int(3 * scale)))
    # Nắp & đế đèn
    w_top = 18 * scale
    h_body = 34 * scale
    _poly(draw, [(cx - w_top, cy), (cx + w_top, cy), (cx + w_top * 0.7, cy - 8 * scale), (cx - w_top * 0.7, cy - 8 * scale)], fill=(42, 32, 24, 255), width=2)
    # Bầu kính đèn phát sáng
    _poly(
        draw,
        [(cx - w_top * 0.75, cy), (cx + w_top * 0.75, cy), (cx + w_top * 0.9, cy + h_body), (cx - w_top * 0.9, cy + h_body)],
        fill=(255, 205, 95, 235),
        outline=(30, 22, 16, 255),
        width=2,
    )
    # Tim lửa bên trong
    _ellipse(draw, cx, cy + h_body * 0.55, 6 * scale, 10 * scale, fill=(255, 248, 200, 255))
    draw.rectangle((int(cx - w_top), int(cy + h_body), int(cx + w_top), int(cy + h_body + 7 * scale)), fill=(42, 32, 24, 255), outline=(15, 12, 10, 255), width=2)


def draw_timber_pier(draw: ImageDraw.ImageDraw, w: int, pier_y: int, side: str = "right", t: float = 0.0, with_lantern: bool = True) -> Tuple[int, int]:
    """Vẽ cầu cảng gỗ nhiều lớp cọc có trụ treo đèn bão (thay cho bàn gỗ đơn điệu gốc)."""
    pw = 410
    x0 = w - pw if side == "right" else 0
    x1 = w if side == "right" else pw
    edge_x = x0 + 28 if side == "right" else x1 - 28

    # Cọc gỗ lớn cắm xuống sông + thanh giằng chéo
    piles = [x0 + 45, x0 + 195, x0 + 345]
    for px in piles:
        draw.rectangle((px - 14, pier_y, px + 14, pier_y + 230), fill=(48, 32, 22, 255), outline=(14, 10, 8, 255), width=3)
        draw.line([(px - 6, pier_y + 10), (px - 6, pier_y + 220)], fill=(66, 46, 32, 180), width=2)
    draw.line([(piles[0], pier_y + 30), (piles[1], pier_y + 160)], fill=(38, 25, 17, 255), width=8)
    draw.line([(piles[1], pier_y + 30), (piles[0], pier_y + 160)], fill=(38, 25, 17, 255), width=8)

    # Mặt sàn ván gỗ dày
    draw.rectangle((x0, pier_y - 22, x1, pier_y + 8), fill=(76, 52, 34, 255), outline=(14, 10, 8, 255), width=3)
    for vx in range(x0 + 25, x1, 36):
        draw.line([(vx, pier_y - 22), (vx, pier_y + 8)], fill=(32, 20, 12, 220), width=2)

    # Cột tre treo đèn bão ở đầu cầu cảng
    if with_lantern:
        post_x = edge_x
        draw.rectangle((post_x - 7, pier_y - 210, post_x + 7, pier_y - 22), fill=(58, 40, 26, 255), outline=(14, 10, 8, 255), width=3)
        arm_dir = -1 if side == "right" else 1
        arm_x = post_x + arm_dir * 52
        draw.line([(post_x, pier_y - 195), (arm_x, pier_y - 195)], fill=(58, 40, 26, 255), width=6)
        draw_hanging_lantern(draw, arm_x, pier_y - 165, t, scale=1.0)

    return (x0 + pw // 2, pier_y - 22)


def draw_folklore_person(
    draw: ImageDraw.ImageDraw,
    cx: float,
    bottom_y: float,
    scale: float = 1.0,
    tunic: Tuple[int, int, int] = (42, 95, 118),
    hat: str = "none",  # "none" | "conical" | "headband" | "shawl"
    pose: str = "stand",  # "stand" | "sit" | "point_left" | "point_right" | "row_left" | "row_right" | "shock" | "dig" | "bow" | "paddle"
    facing: int = -1,
    t: float = 0.0,
    submerged: float = 0.0,  # 0.0 = đứng nguyên, 0.5 = ngập ngang ngực
) -> Tuple[float, float]:
    """Vẽ nhân vật mới theo phong cách Dark-Folklore Á Đông với chuyển động sống động:
    - Thân người đung đưa, bước chân nhịp nhàng, đầu nghiêng gật, mắt chớp & đảo đồng tử, miệng mấp máy.
    - Tay cử động rõ rệt theo từng tư thế (vẫy chỉ tay, đào đất bằng xẻng, chèo thuyền bằng mái chèo, vái lạy trước bàn thờ).
    """
    phase = cx * 0.017
    sway_x = math.sin(t * 2.1 + phase) * 12.0 * scale
    bob = math.sin(t * 3.8 + phase) * 8.5 * scale
    if pose == "bow":
        bob = math.sin(t * 3.2 + phase) * 16.0 * scale
        sway_x = math.cos(t * 1.6 + phase) * 6.0 * scale

    cx = cx + sway_x
    body_h = int(145 * scale * (1.0 - 0.45 * submerged))
    body_w_top = 34 * scale
    body_w_bot = 54 * scale
    neck_y = bottom_y - body_h + bob
    head_r = 38 * scale
    head_ox = math.sin(t * 2.6 + phase) * 5.5 * scale + (facing * 6.0 * scale if pose == "bow" else 0.0)
    head_oy = math.cos(t * 3.8 + phase) * 5.0 * scale + (max(0.0, math.sin(t * 3.2 + phase)) * 12.0 * scale if pose == "bow" else 0.0)
    head_cy = neck_y - head_r * 0.92 + head_oy
    head_cx = cx + head_ox

    # Hai chân bước / nhún nhịp nhàng dưới gấu áo (nếu không ngập nước)
    if submerged < 0.15 and pose not in ("sit", "bow", "paddle"):
        for side in (-1, 1):
            step_lift = max(0.0, math.sin(t * 3.8 + phase + (0.0 if side == -1 else math.pi))) * 14.0 * scale
            step_slide = math.cos(t * 3.8 + phase + (0.0 if side == -1 else math.pi)) * 8.0 * scale
            lx = cx + side * 22 * scale + step_slide
            ly0 = bottom_y - 16 * scale
            ly1 = bottom_y + 24 * scale - step_lift
            draw.line([(lx, ly0), (lx, ly1)], fill=(28, 30, 38, 255), width=max(4, int(13 * scale)))
            _ellipse(draw, lx + facing * 5 * scale, ly1, 12 * scale, 6 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)

    # Cánh tay sau
    hand_x, hand_y = cx + facing * 42 * scale, neck_y + 55 * scale
    if pose in ("point_left", "point_right"):
        pdir = -1 if pose == "point_left" else 1
        shoulder_x = cx + pdir * 26 * scale
        shoulder_y = neck_y + 18 * scale
        wave_y = math.sin(t * 4.4 + phase) * 24.0 * scale
        wave_x = math.cos(t * 3.1 + phase) * 14.0 * scale
        hand_x = cx + pdir * (112 * scale + wave_x)
        hand_y = neck_y - 32 * scale + wave_y
        draw.line([(shoulder_x, shoulder_y), (hand_x, hand_y)], fill=tunic, width=max(4, int(15 * scale)))
        _ellipse(draw, hand_x, hand_y, 9.5 * scale, 9.5 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)
        # Tay phụ bên kia cũng đung đưa đối xứng
        other_sx = cx - pdir * 26 * scale
        other_hx = cx - pdir * (52 * scale - wave_x * 0.5)
        other_hy = neck_y + 62 * scale - wave_y * 0.45
        draw.line([(other_sx, shoulder_y), (other_hx, other_hy)], fill=tunic, width=max(4, int(13 * scale)))
        _ellipse(draw, other_hx, other_hy, 8.5 * scale, 8.5 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)
    elif pose in ("row_left", "row_right", "dig", "paddle", "bow"):
        rdir = -1 if pose in ("row_left", "dig", "bow") else 1
        stroke = math.sin(t * 3.8 + phase) * 28.0 * scale
        lift = math.cos(t * 3.8 + phase) * 18.0 * scale
        hand_x = cx + rdir * (52 * scale + stroke)
        hand_y = neck_y + 52 * scale + lift
    elif pose == "shock":
        for sdir in (-1, 1):
            sx, sy = cx + sdir * 28 * scale, neck_y + 22 * scale
            tremble = math.sin(t * 14.0 + sdir) * 5.0 * scale
            hx, hy = cx + sdir * (50 * scale + tremble), head_cy + 6 * scale - abs(tremble)
            draw.line([(sx, sy), (hx, hy)], fill=tunic, width=max(4, int(13 * scale)))
            _ellipse(draw, hx, hy, 8.5 * scale, 8.5 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)

    # Thân áo vạt chéo (có độ nghiêng theo chuyển động)
    hem_shift = math.cos(t * 2.8 + phase) * 10.0 * scale
    pts_body = [
        (cx - body_w_top, neck_y + 4 * scale),
        (cx + body_w_top, neck_y + 4 * scale),
        (cx + body_w_bot + hem_shift, bottom_y),
        (cx - body_w_bot + hem_shift, bottom_y),
    ]
    _poly(draw, pts_body, fill=(*tunic, 255), outline=(12, 14, 18, 255), width=max(2, int(3.5 * scale)))

    # Cổ áo vạt chéo & đai lưng tối màu
    collar_c = (max(0, tunic[0] - 28), max(0, tunic[1] - 28), max(0, tunic[2] - 28), 255)
    draw.line([(cx - 14 * scale, neck_y + 4 * scale), (cx + 8 * scale, neck_y + 52 * scale)], fill=collar_c, width=max(2, int(4 * scale)))
    draw.line([(cx + 14 * scale, neck_y + 4 * scale), (cx - 4 * scale, neck_y + 36 * scale)], fill=collar_c, width=max(2, int(4 * scale)))
    if submerged < 0.25:
        sash_y = bottom_y - body_h * 0.34
        sash_w = body_w_top + (body_w_bot - body_w_top) * 0.66
        draw.rectangle(
            (int(cx - sash_w + 4), int(sash_y - 7 * scale), int(cx + sash_w - 4), int(sash_y + 7 * scale)),
            fill=(28, 22, 20, 235),
            outline=(10, 12, 14, 255),
            width=2,
        )

    # Cánh tay trước & đạo cụ chuyển động
    if pose == "stand":
        for side in (-1, 1):
            sx, sy = cx + side * 28 * scale, neck_y + 20 * scale
            swing_x = math.sin(t * 3.2 + phase + side * 1.2) * 18.0 * scale
            swing_y = math.cos(t * 3.2 + phase + side * 1.2) * 12.0 * scale
            hx, hy = cx + side * 44 * scale + swing_x, neck_y + 68 * scale + swing_y
            draw.line([(sx, sy), (hx, hy)], fill=tunic, width=max(4, int(13 * scale)))
            _ellipse(draw, hx, hy, 8.5 * scale, 8.5 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)
    elif pose in ("row_left", "row_right"):
        rdir = -1 if pose == "row_left" else 1
        sx, sy = cx + rdir * 22 * scale, neck_y + 22 * scale
        draw.line([(sx, sy), (hand_x, hand_y)], fill=tunic, width=max(4, int(14 * scale)))
        _ellipse(draw, hand_x, hand_y, 9 * scale, 9 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)
    elif pose == "bow":
        # Hai tay chắp trước ngực vái lạy lên xuống nhịp nhàng
        bow_y = neck_y + 38 * scale + math.sin(t * 3.8 + phase) * 26.0 * scale
        bow_x = cx + facing * 34 * scale + math.cos(t * 3.8 + phase) * 8.0 * scale
        for side in (-1, 1):
            draw.line([(cx + side * 22 * scale, neck_y + 22 * scale), (bow_x, bow_y)], fill=tunic, width=max(4, int(13 * scale)))
        _ellipse(draw, bow_x, bow_y, 11 * scale, 14 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)
        # Nén nhang trên tay người vái lạy
        draw.line([(bow_x, bow_y - 6 * scale), (bow_x + facing * 12 * scale, bow_y - 54 * scale)], fill=(186, 142, 74, 255), width=3)
        _ellipse(draw, bow_x + facing * 12 * scale, bow_y - 54 * scale, 4 * scale, 4 * scale, fill=(255, 82, 38, 255))
    elif pose == "dig":
        # Hai tay cầm cán xẻng xúc đất chuyển động mạnh
        dig_ang = math.sin(t * 3.8 + phase) * 0.42
        sh_top_x = cx - 42 * scale + math.sin(dig_ang) * 28 * scale
        sh_top_y = neck_y + 18 * scale - math.cos(dig_ang) * 18 * scale
        sh_bot_x = cx - 125 * scale - math.sin(dig_ang) * 44 * scale
        sh_bot_y = bottom_y + 35 * scale + math.cos(dig_ang) * 26 * scale
        draw.line([(cx - 22 * scale, neck_y + 22 * scale), (sh_top_x, sh_top_y)], fill=tunic, width=max(4, int(14 * scale)))
        draw.line([(cx + 18 * scale, neck_y + 26 * scale), ((sh_top_x + sh_bot_x) * 0.5, (sh_top_y + sh_bot_y) * 0.5)], fill=tunic, width=max(4, int(13 * scale)))
        draw.line([(sh_top_x, sh_top_y), (sh_bot_x, sh_bot_y)], fill=(168, 128, 72, 255), width=max(4, int(8 * scale)))
        # Lưỡi xẻng sắt + đất văng lên khi xúc
        _poly(
            draw,
            [
                (sh_bot_x - 18 * scale, sh_bot_y - 8 * scale),
                (sh_bot_x + 18 * scale, sh_bot_y + 8 * scale),
                (sh_bot_x - 8 * scale, sh_bot_y + 32 * scale),
                (sh_bot_x - 32 * scale, sh_bot_y + 16 * scale),
            ],
            fill=(156, 164, 172, 255),
            outline=(12, 14, 18, 255),
            width=3,
        )
        _ellipse(draw, sh_top_x, sh_top_y, 9 * scale, 9 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)
    elif pose == "paddle":
        # Hai tay cầm mái chèo gỗ khuấy nước nhịp nhàng
        oar_swing = math.sin(t * 3.2 + phase) * 42.0 * scale
        oar_lift = math.cos(t * 3.2 + phase) * 16.0 * scale
        top_x, top_y = cx - 28 * scale - oar_swing * 0.4, neck_y + 24 * scale - oar_lift * 0.5
        mid_x, mid_y = cx + 26 * scale + oar_swing * 0.4, neck_y + 58 * scale + oar_lift * 0.5
        tip_x, tip_y = cx + 98 * scale + oar_swing, bottom_y + 56 * scale - oar_lift
        draw.line([(cx - 24 * scale, neck_y + 20 * scale), (top_x, top_y)], fill=tunic, width=max(4, int(13 * scale)))
        draw.line([(cx + 24 * scale, neck_y + 20 * scale), (mid_x, mid_y)], fill=tunic, width=max(4, int(13 * scale)))
        draw.line([(top_x, top_y), (tip_x, tip_y)], fill=(158, 114, 62, 255), width=max(4, int(8 * scale)))
        _ellipse(draw, tip_x, tip_y, 16 * scale, 9 * scale, fill=(132, 92, 46, 255), outline=(12, 14, 18, 255), width=2)
        _ellipse(draw, top_x, top_y, 8.5 * scale, 8.5 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)
        _ellipse(draw, mid_x, mid_y, 8.5 * scale, 8.5 * scale, fill=(228, 214, 192, 255), outline=(12, 14, 18, 255), width=2)

    # Cổ
    draw.rectangle(
        (int(head_cx - 10 * scale), int(neck_y - 8 * scale), int(head_cx + 10 * scale), int(neck_y + 8 * scale)),
        fill=(212, 198, 176, 255),
        outline=(12, 14, 18, 255),
        width=2,
    )

    # Khăn choàng đầu (shawl) phía sau nếu có
    if hat == "shawl":
        _ellipse(draw, head_cx, head_cy + 6 * scale, head_r * 1.18, head_r * 1.22, fill=collar_c, outline=(12, 14, 18, 255), width=3)

    # Đầu màu ngà ấm
    _ellipse(
        draw,
        head_cx,
        head_cy,
        head_r,
        head_r * 1.04,
        fill=(232, 222, 202, 255),
        outline=(12, 14, 18, 255),
        width=max(2, int(3.5 * scale)),
    )

    # Mái tóc đen tạo khối
    hair_pts = [
        (head_cx - head_r * 0.98, head_cy - head_r * 0.10),
        (head_cx - head_r * 0.85, head_cy - head_r * 0.82),
        (head_cx, head_cy - head_r * 1.08),
        (head_cx + head_r * 0.85, head_cy - head_r * 0.82),
        (head_cx + head_r * 0.98, head_cy - head_r * 0.10),
        (head_cx + head_r * 0.55, head_cy - head_r * 0.42),
        (head_cx + head_r * 0.15, head_cy - head_r * 0.25),
        (head_cx - head_r * 0.30, head_cy - head_r * 0.45),
    ]
    _poly(draw, hair_pts, fill=(18, 20, 26, 255), outline=(10, 12, 16, 255), width=2)

    # Đôi mắt chớp tự nhiên + đảo đồng tử + chân mày nhíu biểu cảm
    blink = (t + cx * 0.01) % 3.1 < 0.13
    eye_ox = facing * 4 * scale + math.sin(t * 2.4 + phase) * 2.5 * scale
    for side in (-1, 1):
        ex = head_cx + side * 13 * scale + eye_ox
        ey = head_cy + 2 * scale
        if blink:
            draw.line([(ex - 7 * scale, ey), (ex + 7 * scale, ey)], fill=(14, 16, 22, 255), width=max(2, int(3 * scale)))
        else:
            _ellipse(draw, ex, ey, 7.5 * scale, 10.5 * scale, fill=(14, 16, 22, 255))
            _ellipse(draw, ex + facing * 1.5 * scale, ey - 2.5 * scale, 2.6 * scale, 3.2 * scale, fill=(238, 232, 215, 235))
        brow_wave = math.sin(t * 3.5 + phase) * 2.0 * scale
        brow_tilt = (-3 * scale * side if pose == "shock" else 2 * scale * side) + brow_wave
        draw.line(
            [(ex - 8 * scale, ey - 14 * scale + brow_tilt), (ex + 8 * scale, ey - 14 * scale - brow_tilt)],
            fill=(16, 18, 24, 255),
            width=max(2, int(3 * scale)),
        )

    # Miệng nhỏ cử động
    mouth_h = (5.0 + 3.5 * abs(math.sin(t * 8.5 + phase))) * scale if pose in ("point_left", "point_right", "shock") else (2.2 + 1.8 * abs(math.sin(t * 6.0 + phase))) * scale
    _ellipse(draw, head_cx + eye_ox, head_cy + 21 * scale, 5.2 * scale, mouth_h, fill=(24, 18, 20, 255))

    # Phụ kiện đầu: Khăn vấn (headband) hoặc Nón lá tre (conical hat)
    if hat == "headband":
        draw.rectangle(
            (int(head_cx - head_r * 0.98), int(head_cy - head_r * 0.52), int(head_cx + head_r * 0.98), int(head_cy - head_r * 0.28)),
            fill=(168, 48, 42, 255),
            outline=(12, 14, 18, 255),
            width=2,
        )
    elif hat == "conical":
        brim_w = head_r * 1.85
        hat_top_y = head_cy - head_r * 1.62
        hat_base_y = head_cy - head_r * 0.32
        _poly(
            draw,
            [(head_cx - brim_w, hat_base_y), (head_cx, hat_top_y), (head_cx + brim_w, hat_base_y)],
            fill=(178, 142, 86, 255),
            outline=(18, 14, 10, 255),
            width=max(2, int(3 * scale)),
        )
        for k in (-0.5, 0.0, 0.5):
            draw.line([(head_cx, hat_top_y), (head_cx + brim_w * k, hat_base_y)], fill=(120, 92, 52, 200), width=2)

    return hand_x, hand_y


def draw_floating_corpse(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float = 1.0,
    tunic: Tuple[int, int, int] = (158, 52, 44),
    show_skull_hole: bool = False,
    t: float = 0.0,
) -> None:
    """Vẽ thi thể nổi úp mặt trên sông kèm vòng sóng và tóc đen xõa."""
    bob = math.sin(t * 2.2) * 4.0 * scale
    y = cy + bob
    draw_ripples(draw, cx, y + 8 * scale, 135 * scale, t, color=(95, 155, 175))
    # Quầng nước quanh thi thể
    _ellipse(draw, cx, y + 10 * scale, 118 * scale, 26 * scale, fill=(32, 64, 78, 150))
    # Lưng áo nổi trên mặt nước
    pts_back = [
        (cx - 95 * scale, y + 6 * scale),
        (cx - 35 * scale, y - 22 * scale),
        (cx + 38 * scale, y - 8 * scale),
        (cx - 95 * scale, y + 6 * scale),
    ]
    _poly(draw, pts_back, fill=(*tunic, 255), outline=(12, 14, 18, 255), width=max(2, int(3 * scale)))
    # Đầu úp mặt + tóc đen trôi theo nước
    h_cx = cx + 56 * scale
    h_cy = y - 4 * scale
    for k in range(-3, 4):
        wy = h_cy + k * 5 * scale
        wave = math.sin(t * 3.0 + k) * 6 * scale
        draw.line(
            [(h_cx + 12 * scale, wy), (h_cx + 52 * scale, wy + wave), (h_cx + 84 * scale, wy + 6 * scale - wave)],
            fill=(14, 16, 20, 220),
            width=max(2, int(3 * scale)),
        )
    _ellipse(draw, h_cx, h_cy, 28 * scale, 26 * scale, fill=(214, 204, 184, 255), outline=(12, 14, 18, 255), width=3)
    _ellipse(draw, h_cx - 4 * scale, h_cy - 4 * scale, 22 * scale, 18 * scale, fill=(24, 22, 20, 255))
    if show_skull_hole:
        _ellipse(draw, h_cx + 6 * scale, h_cy - 2 * scale, 8 * scale, 7 * scale, fill=(4, 6, 8, 255), outline=(160, 45, 45, 200), width=2)


def draw_wooden_boat(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float = 1.0,
    hull_color: Tuple[int, int, int] = (142, 86, 38),
    has_lantern: bool = True,
    t: float = 0.0,
) -> None:
    """Vẽ thuyền gỗ mũi cong truyền thống (sampan / perahu) có đường ván gỗ và đèn mũi thuyền."""
    bob = math.sin(t * 2.0) * 4.0 * scale
    y = cy + bob
    bw = 240 * scale
    bh = 44 * scale
    # Bóng nước dưới đáy thuyền
    _ellipse(draw, cx, y + bh * 0.85, bw * 1.05, 18 * scale, fill=(6, 14, 20, 165))
    # Thân thuyền mũi cong hai đầu
    hull_pts = [
        (cx - bw, y - bh * 0.55),
        (cx - bw * 0.78, y - bh * 0.15),
        (cx + bw * 0.78, y - bh * 0.15),
        (cx + bw, y - bh * 0.55),
        (cx + bw * 0.82, y + bh * 0.72),
        (cx - bw * 0.82, y + bh * 0.72),
    ]
    _poly(draw, hull_pts, fill=(*hull_color, 255), outline=(12, 14, 18, 255), width=max(2, int(3.5 * scale)))
    # Đường ván gỗ & viền mạn thuyền
    rim_c = (min(255, hull_color[0] + 35), min(255, hull_color[1] + 28), min(255, hull_color[2] + 18), 255)
    draw.line([(cx - bw * 0.88, y - bh * 0.12), (cx + bw * 0.88, y - bh * 0.12)], fill=rim_c, width=max(2, int(4 * scale)))
    draw.line([(cx - bw * 0.76, y + bh * 0.28), (cx + bw * 0.76, y + bh * 0.28)], fill=(38, 22, 12, 200), width=max(1, int(2.5 * scale)))

    if has_lantern:
        bow_x = cx - bw * 0.96
        bow_y = y - bh * 0.52
        draw.line([(bow_x, bow_y), (bow_x - 16 * scale, bow_y - 42 * scale)], fill=(48, 32, 20, 255), width=max(2, int(4 * scale)))
        draw_hanging_lantern(draw, bow_x - 16 * scale, bow_y - 18 * scale, t, scale=0.65 * scale)


def draw_water_demon(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float = 1.0,
    pose: str = "rise",  # "rise" | "sit" | "embrace" | "stalk"
    t: float = 0.0,
) -> None:
    """Vẽ Thủy Quái Antu Banyu hoàn toàn mới:
    - Quầng hào quang nước tối, 14 lọn tóc đen dài uốn lượn như xúc tu.
    - Đầu xám xanh có vây tai nhọn, mắt phát sáng xanh băng / đỏ huyết, khe mang cá ở cổ.
    - Cánh tay dài có vây và bàn tay 4 móng nhọn có màng.
    """
    bob = math.sin(t * 1.8) * 6.0 * scale
    y = cy + bob
    head_r = 54 * scale
    head_cy = y - 95 * scale

    # Hào quang u tối dưới nước
    for k in range(3, 0, -1):
        _ellipse(draw, cx, y, 160 * scale * k * 0.45, 190 * scale * k * 0.45, fill=(18, 58, 72, 22 * (4 - k)))

    # 14 lọn tóc đen dài uốn lượn theo sóng sin
    for idx in range(14):
        side = -1 if idx < 7 else 1
        k = idx % 7
        sx = cx + side * (16 + k * 7) * scale
        sy = head_cy - 18 * scale + k * 4 * scale
        pts = [(sx, sy)]
        for step in range(1, 7):
            frac = step / 6.0
            spread = side * (32 + k * 24) * frac * scale
            wave = math.sin(t * 2.6 + idx * 0.7 + step * 0.8) * (14 * frac * scale)
            py = sy + frac * 340 * scale
            pts.append((sx + spread + wave, py))
        draw.line(pts, fill=(10, 14, 18, 235), width=max(3, int((8 - k * 0.6) * scale)))

    # Cánh tay dài + bàn tay 4 móng có màng
    for side in (-1, 1):
        sh_x = cx + side * 42 * scale
        sh_y = head_cy + 72 * scale
        if pose == "rise":
            el_x = cx + side * 145 * scale
            el_y = head_cy + 42 * scale + math.sin(t * 2.2 + side) * 10 * scale
            wr_x = cx + side * 255 * scale
            wr_y = head_cy - 12 * scale + math.cos(t * 2.2 + side) * 14 * scale
        elif pose == "embrace":
            el_x = cx + side * 135 * scale
            el_y = head_cy + 58 * scale
            wr_x = cx + side * 52 * scale
            wr_y = head_cy + 115 * scale
        else:
            el_x = cx + side * 95 * scale
            el_y = head_cy + 135 * scale
            wr_x = cx + side * 125 * scale
            wr_y = head_cy + 225 * scale + math.sin(t * 2.0 + side) * 10 * scale

        draw.line([(sh_x, sh_y), (el_x, el_y), (wr_x, wr_y)], fill=(92, 122, 126, 255), width=max(4, int(18 * scale)))
        # Bàn tay có màng (webbed claw)
        dx = wr_x - el_x
        dy = wr_y - el_y
        base_ang = math.atan2(dy, dx)
        claw_pts = [(wr_x, wr_y)]
        for c_i in range(-2, 3):
            ang = base_ang + c_i * 0.28
            cl_len = (38 if c_i % 2 == 0 else 22) * scale
            claw_pts.append((wr_x + math.cos(ang) * cl_len, wr_y + math.sin(ang) * cl_len))
        _poly(draw, claw_pts, fill=(72, 102, 108, 240), outline=(12, 18, 22, 255), width=max(2, int(2.5 * scale)))

    # Thân thủy quái thuôn dài có vảy mờ
    body_pts = [
        (cx - 46 * scale, head_cy + 58 * scale),
        (cx + 46 * scale, head_cy + 58 * scale),
        (cx + 68 * scale, y + 185 * scale),
        (cx - 68 * scale, y + 185 * scale),
    ]
    _poly(draw, body_pts, fill=(84, 114, 118, 255), outline=(12, 18, 22, 255), width=max(2, int(3.5 * scale)))
    # Khe mang cá ở ngực/cổ
    for g_i in range(3):
        gy = head_cy + 78 * scale + g_i * 16 * scale
        draw.line([(cx - 26 * scale, gy), (cx - 10 * scale, gy + 6 * scale)], fill=(24, 38, 42, 220), width=max(2, int(3 * scale)))
        draw.line([(cx + 26 * scale, gy), (cx + 10 * scale, gy + 6 * scale)], fill=(24, 38, 42, 220), width=max(2, int(3 * scale)))

    # Vây tai nhọn hai bên đầu
    for side in (-1, 1):
        fin_pts = [
            (cx + side * head_r * 0.88, head_cy - 12 * scale),
            (cx + side * head_r * 1.48, head_cy - 34 * scale),
            (cx + side * head_r * 1.32, head_cy + 4 * scale),
            (cx + side * head_r * 0.92, head_cy + 18 * scale),
        ]
        _poly(draw, fin_pts, fill=(68, 98, 104, 255), outline=(12, 18, 22, 255), width=2)

    # Đầu thủy quái
    _ellipse(
        draw,
        cx,
        head_cy,
        head_r,
        head_r * 1.06,
        fill=(102, 132, 136, 255),
        outline=(12, 18, 22, 255),
        width=max(2, int(3.5 * scale)),
    )

    # Hốc mắt sâu đen + đồng tử phát sáng xanh/đỏ ma mị
    for side in (-1, 1):
        ex = cx + side * 18 * scale
        ey = head_cy + 2 * scale
        _ellipse(draw, ex, ey, 12 * scale, 16 * scale, fill=(10, 14, 18, 255))
        glow_c = (235, 65, 65, 245) if pose == "embrace" else (120, 235, 245, 245)
        _ellipse(draw, ex, ey, 4.5 * scale, 6.5 * scale, fill=glow_c)


def draw_skull_hole_closeup(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    horizon_y: int,
    with_hand: bool = False,
    t: float = 0.0,
) -> None:
    """Vẽ cận cảnh đỉnh đầu nạn nhân nổi trên mặt nước xoáy kèm lỗ tròn bằng đồng xu (và bàn tay chạm vào)."""
    cx, cy = w // 2, int(horizon_y + (h - horizon_y) * 0.48) + int(math.sin(t * 2.0) * 6)
    draw_ripples(draw, cx, cy, 340, t, color=(95, 160, 180))

    # Tóc đen trôi tỏa ra xung quanh trong nước
    for k in range(16):
        ang = (k / 16.0) * math.tau
        r0 = 155
        r1 = 235 + (k % 3) * 28
        wobble = math.sin(t * 2.4 + k) * 0.12
        x0, y0 = cx + math.cos(ang) * r0, cy + math.sin(ang) * r0
        x1, y1 = cx + math.cos(ang + wobble) * r1, cy + math.sin(ang + wobble) * r1
        draw.line([(x0, y0), (x1, y1)], fill=(12, 16, 22, 220), width=5)

    # Hộp sọ / đỉnh đầu màu ngà có đường khớp sọ (suture lines) tinh tế
    _ellipse(draw, cx, cy, 182, 168, fill=(218, 210, 192, 255), outline=(14, 16, 20, 255), width=5)
    _ellipse(draw, cx, cy - 8, 162, 146, fill=(230, 222, 205, 255))
    # Các lọn tóc ướt bết trên đỉnh đầu
    for k in (-3, -2, -1, 1, 2, 3):
        sx = cx + k * 34
        draw.line([(sx, cy - 148), (sx + k * 14, cy + 45)], fill=(20, 24, 30, 230), width=5)

    # Lỗ tròn to bằng đồng xu ở chính giữa đỉnh sọ (có viền tối sâu thẳm)
    hole_cx, hole_cy = cx, cy - 18
    _ellipse(draw, hole_cx, hole_cy, 38, 34, fill=(85, 78, 70, 255), outline=(22, 20, 18, 255), width=3)
    _ellipse(draw, hole_cx, hole_cy + 2, 30, 27, fill=(6, 8, 12, 255))
    # Khói âm khí thoát nhẹ từ lỗ sọ
    for w_i in range(3):
        wy = hole_cy - 18 - ((t * 28 + w_i * 22) % 65)
        wx = hole_cx + math.sin(t * 3.0 + w_i) * 12
        _ellipse(draw, wx, wy, 10 - w_i * 2, 10 - w_i * 2, fill=(130, 215, 225, 75))

    # Nếu là cảnh người em chạm ngón tay vào lỗ tròn trên đỉnh sọ
    if with_hand:
        reach = math.sin(t * 2.2) * 8
        arm_x0, arm_y0 = w - 120, horizon_y + 40
        wrist_x, wrist_y = hole_cx + 78, hole_cy - 68 + reach
        draw.line([(arm_x0, arm_y0), (wrist_x, wrist_y)], fill=(42, 95, 118, 255), width=34)
        # Bàn tay & ngón trỏ chạm thẳng vào lỗ sọ
        _ellipse(draw, wrist_x - 14, wrist_y + 14, 26, 22, fill=(228, 214, 192, 255), outline=(14, 16, 20, 255), width=3)
        draw.line([(wrist_x - 22, wrist_y + 22), (hole_cx + 4, hole_cy - 2)], fill=(228, 214, 192, 255), width=14)
        _ellipse(draw, hole_cx + 4, hole_cy - 2, 7, 7, fill=(228, 214, 192, 255))


def draw_stilt_room_scene(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    horizon_y: int,
    closeup: bool = False,
    t: float = 0.0,
) -> None:
    """Vẽ cảnh bên trong nhà sàn dựng trên mặt nước lúc nửa đêm:
    - Vách gỗ/tre, cửa sổ có chấn song (và bóng vuốt thủy quái rình ở cửa sổ).
    - Đèn dầu đồng treo tỏa ánh sáng vàng ấm lung linh.
    - Sàn gỗ ghép có khe hở, bên dưới là mặt nước sông tối thẫm đang phát ra vòng sóng tiếng gọi!
    """
    if not closeup:
        floor_y = 1320
        # Tường gỗ/tre bên trong nhà sàn
        draw.rectangle((0, horizon_y, w, floor_y), fill=(26, 22, 20, 255))
        for vx in range(0, w, 90):
            draw.line([(vx, horizon_y), (vx, floor_y)], fill=(18, 14, 12, 255), width=3)

        # Cửa sổ nhìn ra sông đêm ở bên phải
        win_x1, win_y1, win_x2, win_y2 = 680, 780, 940, 1080
        draw.rectangle((win_x1, win_y1, win_x2, win_y2), fill=(10, 22, 32, 255), outline=(58, 40, 26, 255), width=8)
        for bx in range(win_x1 + 65, win_x2, 65):
            draw.line([(bx, win_y1), (bx, win_y2)], fill=(48, 32, 20, 255), width=4)
        # Đôi mắt sáng & bàn tay có màng rình ngay ngoài cửa sổ
        _ellipse(draw, win_x1 + 95, win_y2 - 42, 7, 10, fill=(130, 235, 245, 210))
        _ellipse(draw, win_x1 + 125, win_y2 - 42, 7, 10, fill=(130, 235, 245, 210))

        # Đèn dầu treo bên trái
        draw_hanging_lantern(draw, 210, 960, t, scale=1.25)

        # Chiếu cói & người em nằm co mình thức trắng
        draw.rectangle((260, floor_y - 36, 760, floor_y), fill=(148, 118, 72, 255), outline=(16, 12, 10, 255), width=3)
        # Chăn đắp màu chàm
        _poly(draw, [(370, floor_y - 36), (730, floor_y - 36), (710, floor_y - 105), (390, floor_y - 95)], fill=(42, 88, 112, 255), width=3)
        # Đầu người em nằm gối, mắt mở to kinh hãi nhìn xuống sàn
        tremble = math.sin(t * 14.0) * 2.0
        h_cx, h_cy = 335 + tremble, floor_y - 72
        _ellipse(draw, h_cx, h_cy, 42, 38, fill=(232, 222, 202, 255), outline=(12, 14, 18, 255), width=3)
        _poly(draw, [(h_cx - 42, h_cy - 10), (h_cx - 10, h_cy - 40), (h_cx + 35, h_cy - 28), (h_cx - 15, h_cy - 8)], fill=(18, 20, 26, 255), width=2)
        _ellipse(draw, h_cx + 8, h_cy - 4, 8, 11, fill=(12, 14, 18, 255))
        _ellipse(draw, h_cx + 8, h_cy + 14, 8, 11, fill=(12, 14, 18, 255))
        _ellipse(draw, h_cx + 10, h_cy - 4, 3, 3, fill=(245, 240, 225, 255))
        _ellipse(draw, h_cx + 10, h_cy + 14, 3, 3, fill=(245, 240, 225, 255))

        # Sàn ván gỗ có khe hở
        draw.rectangle((0, floor_y, w, floor_y + 42), fill=(68, 46, 30, 255), outline=(14, 10, 8, 255), width=3)
        for gx in range(70, w, 110):
            draw.rectangle((gx, floor_y, gx + 10, floor_y + 42), fill=(6, 14, 20, 255))

        # Mặt nước đen ngay dưới sàn nhà + vòng sóng tiếng gọi vọng lên
        draw_river_water(draw, w, h, floor_y + 42, t, deep_mode=True)
        draw_ripples(draw, 460, floor_y + 180, 240, t, color=(125, 215, 230))
        # Bóng thủy quái mờ ảo ngay dưới gầm sàn
        _ellipse(draw, 460, floor_y + 240, 48, 52, fill=(55, 85, 92, 140))
        _ellipse(draw, 444, floor_y + 236, 7, 10, fill=(140, 240, 250, 210))
        _ellipse(draw, 476, floor_y + 236, 7, 10, fill=(140, 240, 250, 210))
    else:
        # Cận cảnh đêm thứ 3: tiếng gọi ở ngay cạnh cửa sổ ngang tầm gối
        draw.rectangle((0, horizon_y, w, h), fill=(20, 16, 15, 255))
        # Cửa sổ lớn bên phải với bàn tay màng cá & bóng ma sát chấn song
        wx1, wy1, wx2, wy2 = 560, 740, 990, 1380
        draw.rectangle((wx1, wy1, wx2, wy2), fill=(8, 20, 30, 255), outline=(62, 42, 26, 255), width=12)
        draw_water_demon(draw, 775, 1260, scale=0.95, pose="rise", t=t)
        for bx in range(wx1 + 105, wx2, 105):
            draw.line([(bx, wy1), (bx, wy2)], fill=(52, 34, 22, 255), width=8)
        # Bàn giường gỗ & người em bật dậy kinh hoàng bên trái
        draw.rectangle((0, 1420, w, 1620), fill=(92, 66, 42, 255), outline=(14, 10, 8, 255), width=4)
        draw_hanging_lantern(draw, 165, 1120, t, scale=1.35)
        draw_folklore_person(draw, 355, 1420, scale=1.45, tunic=(42, 95, 118), pose="shock", facing=1, t=t)


def draw_city_street_scene(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    horizon_y: int,
    mode: str = "storm",  # "storm" | "dawn_puddle"
    t: float = 0.0,
) -> None:
    """Vẽ dãy nhà phố 2 tầng mái ngói cổ điển (thay cho 4 khối hộp xám đơn điệu gốc)."""
    street_y = 1520
    # Dãy 4 căn nhà phố 2 tầng
    house_w = 250
    wall_colors = [(52, 58, 72), (62, 56, 66), (48, 60, 68), (58, 54, 64)]
    for i in range(4):
        x0 = 25 + i * 260
        x1 = x0 + house_w
        top_y = 830
        # Mái ngói nghiêng có diềm mái
        _poly(draw, [(x0 - 12, top_y), (x0 + 18, top_y - 52), (x1 - 18, top_y - 52), (x1 + 12, top_y)], fill=(28, 24, 28, 255), width=3)
        # Tường nhà 2 tầng
        wc = wall_colors[i % len(wall_colors)]
        draw.rectangle((x0, top_y, x1, street_y), fill=(*wc, 255), outline=(12, 14, 18, 255), width=4)
        # Phào chỉ phân tầng
        draw.rectangle((x0, 1140, x1, 1156), fill=(36, 40, 48, 255), outline=(12, 14, 18, 255), width=2)
        # Cửa sổ tầng 2 có mái vòm nhỏ
        win_c = (235, 185, 88, 240) if (mode == "storm" and i == 1) else (135, 152, 168, 210)
        draw.rectangle((x0 + 82, 920, x0 + 168, 1045), fill=win_c, outline=(14, 16, 20, 255), width=3)
        draw.line([(x0 + 125, 920), (x0 + 125, 1045)], fill=(24, 28, 34, 255), width=3)
        draw.line([(x0 + 82, 982), (x0 + 168, 982)], fill=(24, 28, 34, 255), width=3)
        # Cửa chính tầng 1 có bậc thềm
        door_x0, door_y0 = x0 + 78, 1265
        draw.rectangle((door_x0, door_y0, door_x0 + 94, street_y), fill=(12, 14, 18, 255), outline=(28, 32, 38, 255), width=3)
        draw.rectangle((door_x0 - 12, street_y - 22, door_x0 + 106, street_y), fill=(78, 82, 92, 255), outline=(14, 16, 20, 255), width=2)

    # Cột đèn đường cổ điển
    lamp_x = 540
    draw.rectangle((lamp_x - 6, 760, lamp_x + 6, street_y), fill=(22, 26, 32, 255))
    draw_hanging_lantern(draw, lamp_x + 34, 790, t, scale=1.0)

    if mode == "storm":
        # Nước lũ dâng ngập cả mặt đường tới tận bậc thềm nhà
        flood_y = street_y - 28 + int(math.sin(t * 2.5) * 6)
        draw_river_water(draw, w, h, flood_y, t, deep_mode=False)
        # Bóng người em đứng nhìn ra từ khung cửa căn nhà số 2
        draw_folklore_person(draw, 25 + 260 + 125, flood_y, scale=0.88, tunic=(42, 95, 118), pose="stand", facing=1, t=t)
        # Bóng mắt thủy quái lập lòe dưới dòng nước ngập ngoài đường
        draw_ripples(draw, 760, flood_y + 160, 180, t, color=(120, 215, 230))
        _ellipse(draw, 745, flood_y + 155, 7, 10, fill=(130, 240, 250, 230))
        _ellipse(draw, 775, flood_y + 155, 7, 10, fill=(130, 240, 250, 230))
    else:
        # Sáng hôm sau: mặt đường đá có vũng nước nông 30cm ngay trước cửa nhà
        draw.rectangle((0, street_y, w, h), fill=(34, 40, 48, 255))
        # Vũng nước 30cm trước cửa căn nhà số 2
        _ellipse(draw, 440, 1730, 320, 88, fill=(22, 54, 68, 245), outline=(48, 88, 105, 200), width=3)
        # Người em nằm úp mặt trong vũng nước nông, lộ rõ lỗ tròn trên đỉnh sọ
        draw_floating_corpse(draw, 430, 1730, scale=1.05, tunic=(42, 95, 118), show_skull_hole=True, t=t)
        # Bà hàng xóm (khăn choàng tím) & Ông lão chài lưới (nón lá) đứng bàng hoàng bên cạnh
        draw_folklore_person(draw, 150, street_y, scale=0.92, tunic=(112, 58, 124), hat="shawl", pose="shock", facing=1, t=t)
        draw_folklore_person(draw, 810, 1690, scale=1.0, tunic=(96, 102, 68), hat="conical", pose="point_left", facing=-1, t=t, submerged=0.25)


def render_story_frame(t: float, w: int = 1080, h: int = 1920) -> np.ndarray:
    """Vẽ 1 khung hình 2D Dark-Folklore mới hoàn toàn (nhân vật & đồ vật mới) theo đúng tiến trình 171.8s của câu chuyện."""
    global _CURRENT_CANVAS
    pil = Image.new("RGB", (w, h), (4, 7, 12))
    _CURRENT_CANVAS = pil
    draw = ImageDraw.Draw(pil, "RGBA")
    horizon_y = 690


    # Chọn phân cảnh theo mốc thời gian của 38 segment (0..171.8s)
    if t < 11.64:
        # Cảnh 1 (seg 0-2): Thuyền dân chài đội nón lá dùng sào tre đẩy xác nổi trên sông Musi
        draw_sky_and_horizon(draw, w, h, horizon_y, (4, 6, 12), (24, 34, 52))
        draw_crescent_moon(draw, 190, 560, 36, sky_bg=pil.getpixel((190, 560)))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        draw_wooden_boat(draw, 330, 1220, scale=0.95, hull_color=(142, 86, 38), has_lantern=True, t=t)
        draw_folklore_person(draw, 250, 1205, scale=0.72, tunic=(88, 96, 64), hat="conical", pose="row_left", facing=1, t=t)
        hx, hy = draw_folklore_person(draw, 405, 1205, scale=0.76, tunic=(148, 92, 42), hat="conical", pose="point_right", facing=1, t=t)
        draw_floating_corpse(draw, 735, 1480, scale=1.15, tunic=(158, 52, 44), show_skull_hole=False, t=t)
        # Cây sào tre dài đẩy cái xác
        draw.line([(hx - 35, hy + 20), (685, 1475 + math.sin(t * 2.2) * 4)], fill=(186, 152, 82, 255), width=7)

    elif t < 16.88:
        # Cảnh 2 (seg 3): Cận cảnh đỉnh đầu cái xác với lỗ tròn to bằng đồng xu
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 10), (14, 24, 36))
        draw_river_water(draw, w, h, horizon_y, t, deep_mode=True)
        draw_skull_hole_closeup(draw, w, h, horizon_y, with_hand=False, t=t)

    elif t < 21.76:
        # Cảnh 3 (seg 4): Title Card ANTU BANYU + Thủy quái trồi lên
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 10), (12, 22, 34))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t, deep_mode=True)
        draw_water_demon(draw, w // 2, 1620, scale=1.35, pose="rise", t=t)

    elif t < 30.24:
        # Cảnh 4 (seg 5-6): Thủy quái tóc dài ngồi dưới đáy sông, da trơn, kẽ tay có màng
        draw_sky_and_horizon(draw, w, h, horizon_y, (2, 4, 8), (10, 22, 32))
        draw_river_water(draw, w, h, horizon_y, t, deep_mode=True)
        draw_water_demon(draw, w // 2, 1520, scale=1.45, pose="sit", t=t)
        for b_i in range(8):
            by = 1480 - ((t * 55 + b_i * 85) % 680)
            bx = w // 2 + math.sin(t * 2.0 + b_i) * 65 + (b_i - 3.5) * 22
            _ellipse(draw, bx, by, 5 + (b_i % 3) * 2, 5 + (b_i % 3) * 2, fill=(165, 225, 240, 130))

    elif t < 36.92:
        # Cảnh 5 (seg 7-8): Ôm lấy nạn nhân từ phía sau, kéo xuống hút qua lỗ đỉnh đầu
        draw_sky_and_horizon(draw, w, h, horizon_y, (2, 4, 8), (12, 18, 28))
        draw_river_water(draw, w, h, horizon_y, t, deep_mode=True)
        draw_water_demon(draw, w // 2, 1460, scale=1.42, pose="embrace", t=t)
        draw_folklore_person(draw, w // 2, 1680, scale=1.18, tunic=(168, 62, 48), pose="shock", facing=-1, t=t)
        _ellipse(draw, w // 2, 1425, 28, 18, fill=(235, 55, 65, int(110 + 60 * math.sin(t * 6.0))))

    elif t < 45.40:
        # Cảnh 6 (seg 9-10): Chọn người trước bằng cách gọi tên từ mặt nước lúc chạng vạng
        draw_sky_and_horizon(draw, w, h, horizon_y, (6, 8, 16), (36, 32, 52))
        draw_crescent_moon(draw, 210, 555, 38, sky_bg=pil.getpixel((210, 555)))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        px, py = draw_timber_pier(draw, w, 1260, side="right", t=t, with_lantern=True)
        draw_folklore_person(draw, px + 35, py, scale=1.08, tunic=(42, 95, 118), pose="stand", facing=-1, t=t)
        draw_ripples(draw, 340, 1340, 175, t, color=(135, 220, 235))

    elif t < 58.60:
        # Cảnh 7 (seg 11-13): Đua thuyền dài 50 tay chèo, hai anh em chèo mũi và chèo lái
        draw_sky_and_horizon(draw, w, h, horizon_y, (6, 12, 22), (32, 58, 78))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        # Đội thuyền viên ngồi giữa
        for r_i in range(6):
            rx = 365 + r_i * 68
            draw_folklore_person(draw, rx, 1455, scale=0.48, tunic=(185, 138, 52) if r_i % 2 == 0 else (52, 102, 124), hat="headband", pose="stand", t=t)
        # Hai anh em ở mũi và lái
        h1x, h1y = draw_folklore_person(draw, 255, 1465, scale=1.12, tunic=(168, 56, 46), hat="headband", pose="row_left", facing=-1, t=t)
        h2x, h2y = draw_folklore_person(draw, 825, 1465, scale=1.12, tunic=(42, 95, 118), hat="none", pose="row_right", facing=-1, t=t)
        draw_wooden_boat(draw, w // 2, 1490, scale=1.55, hull_color=(165, 96, 38), has_lantern=True, t=t)
        # Hai mái chèo gỗ
        draw.line([(h1x, h1y - 25), (h1x - 42, 1690)], fill=(205, 168, 96, 255), width=9)
        draw.line([(h2x, h2y - 25), (h2x + 42, 1690)], fill=(205, 168, 96, 255), width=9)

    elif t < 70.04:
        # Cảnh 8 (seg 14-15): Người anh rơi xuống nước ngang ngực biến mất, dân làng nhảy xuống mò không thấy
        draw_sky_and_horizon(draw, w, h, horizon_y, (5, 8, 16), (22, 38, 54))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        draw_folklore_person(draw, 820, 1260, scale=1.08, tunic=(42, 95, 118), pose="point_left", facing=-1, t=t)
        draw_wooden_boat(draw, 850, 1280, scale=1.05, hull_color=(165, 96, 38), has_lantern=True, t=t)
        # Dân làng lội ngang ngực tìm kiếm + bọt nước sủi lên nơi người anh chìm
        draw_folklore_person(draw, 540, 1340, scale=0.95, tunic=(96, 102, 68), hat="conical", pose="stand", facing=-1, t=t, submerged=0.52)
        draw_ripples(draw, 330, 1520, 160, t, color=(135, 215, 230))
        for b_i in range(5):
            _ellipse(draw, 310 + b_i * 14, 1510 - ((t * 40 + b_i * 18) % 60), 6, 6, fill=(215, 240, 248, 190))

    elif t < 81.92:
        # Cảnh 9 (seg 16-18): Người em ngồi ở bến 3 ngày liền dưới ánh trăng, chiều ngày 3 xác nổi lên
        draw_sky_and_horizon(draw, w, h, horizon_y, (4, 6, 14), (18, 28, 44))
        draw_crescent_moon(draw, 240, 560, 42, sky_bg=pil.getpixel((240, 560)))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        px, py = draw_timber_pier(draw, w, 1240, side="right", t=t, with_lantern=True)
        draw_folklore_person(draw, px + 30, py, scale=1.10, tunic=(42, 95, 118), pose="stand", facing=-1, t=t)
        if t >= 72.76:
            draw_floating_corpse(draw, 340, 1520, scale=1.08, tunic=(168, 56, 46), show_skull_hole=False, t=t)

    elif t < 92.04:
        # Cảnh 10 (seg 19-20): "Anh tôi đấy! Sao các ông không kéo lên?"
        draw_sky_and_horizon(draw, w, h, horizon_y, (4, 6, 14), (18, 28, 44))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        px, py = draw_timber_pier(draw, w, 1280, side="right", t=t, with_lantern=True)
        draw_folklore_person(draw, px + 20, py, scale=1.22, tunic=(42, 95, 118), pose="point_left", facing=-1, t=t)
        draw_floating_corpse(draw, 440, 1560, scale=1.18, tunic=(168, 56, 46), show_skull_hole=False, t=t)
        draw_folklore_person(draw, 220, 1430, scale=0.95, tunic=(24, 28, 34), hat="conical", pose="stand", facing=1, t=t, submerged=0.45)

    elif t < 101.56:
        # Cảnh 11 (seg 21-22): Tay người em chạm lên đỉnh đầu anh, ngón tay lọt vào lỗ tròn sâu tới đáy sọ
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 10), (14, 24, 36))
        draw_river_water(draw, w, h, horizon_y, t, deep_mode=True)
        draw_skull_hole_closeup(draw, w, h, horizon_y, with_hand=True, t=t)

    elif t < 116.36:
        # Cảnh 12 (seg 23-25): Ngủ trong nhà sàn dựng trên mặt nước, nửa đêm dưới sàn có tiếng gọi tên em
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 10), (12, 18, 28))
        draw_stilt_room_scene(draw, w, h, horizon_y, closeup=False, t=t)

    elif t < 128.12:
        # Cảnh 13 (seg 26-28): Đêm thứ 3 tiếng gọi ở ngay cạnh cửa sổ ngang tầm gối
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 10), (12, 18, 28))
        draw_stilt_room_scene(draw, w, h, horizon_y, closeup=True, t=t)

    elif t < 133.76:
        # Cảnh 14 (seg 29): Ông lão chài lưới dặn đừng đáp, đừng thò đầu ra nhìn
        draw_sky_and_horizon(draw, w, h, horizon_y, (4, 7, 15), (20, 32, 48))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        px, py = draw_timber_pier(draw, w, 1340, side="right", t=t, with_lantern=True)
        draw_folklore_person(draw, px - 65, py, scale=1.12, tunic=(96, 102, 68), hat="conical", pose="point_right", facing=1, t=t)
        draw_folklore_person(draw, px + 85, py, scale=1.08, tunic=(42, 95, 118), pose="stand", facing=-1, t=t)

    elif t < 139.88:
        # Cảnh 15 (seg 30-31): Nó nhớ mùi cả nhà và đi theo nước, nước tới đâu nó tới đó
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 12), (14, 24, 38))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t, deep_mode=True)
        draw_water_demon(draw, 480, 1480, scale=1.22, pose="rise", t=t)
        draw_ripples(draw, 480, 1380, 260, t, color=(135, 220, 235))

    elif t < 151.64:
        # Cảnh 16 (seg 32-33): Dọn lên phố ở nhà xây 2 năm; đêm mưa to nước sông tràn ngập tới bậc thềm
        draw_sky_and_horizon(draw, w, h, horizon_y, (4, 6, 12), (22, 30, 44))
        draw_city_street_scene(draw, w, h, horizon_y, mode="storm", t=t)

    else:
        # Cảnh 17 (seg 34-37): Sáng hôm sau nằm úp mặt trong vũng nước 30cm trước cửa nhà, trên đỉnh đầu vẫn là lỗ tròn bằng đồng xu
        draw_sky_and_horizon(draw, w, h, horizon_y, (8, 12, 20), (38, 48, 64))
        draw_city_street_scene(draw, w, h, horizon_y, mode="dawn_puddle", t=t)

    # Lớp mưa đêm & đom đóm ma trơi + lau sậy tiền cảnh chung cho toàn video
    for k in range(14):
        bx = float((k * 137 + math.sin(t * 0.7 + k) * 36) % w)
        by = float(horizon_y + 40 + ((k * 193 - t * (22 + (k % 5) * 4)) % (h - horizon_y - 60)))
        rad = 3.0 + (k % 3) * 1.5
        alpha_o = int(55 + 45 * math.sin(t * 2.3 + k))
        _ellipse(draw, bx, by, rad * 2.8, rad * 2.8, fill=(240, 190, 95, alpha_o // 4))
        _ellipse(draw, bx, by, rad, rad, fill=(255, 232, 168, alpha_o))

    rain_count = 42 if (139.88 <= t < 151.64) else 22
    for k in range(rain_count):
        rx = int((k * 97 + t * 210) % (w + 120) - 60)
        ry = int((k * 173 + t * 720) % (h - 480) + 480)
        draw.line([(rx, ry), (rx - 16, ry + 56)], fill=(175, 205, 230, 42), width=2)

    for side in (-1, 1):
        base_x = 52 if side == -1 else w - 52
        for blade in range(-3, 4):
            bx0 = base_x + blade * 16
            sway = int(12 * math.sin(t * 1.5 + blade * 0.7) - side * (22 - blade * 5))
            bh = 135 + (abs(blade) % 3) * 40
            draw.line([(bx0, h), (bx0 + sway, h - bh)], fill=(5, 10, 16, 220), width=5)

    return np.asarray(pil, dtype=np.uint8).copy()


def detect_entity_archetype(script: Optional[Dict[str, Any]]) -> str:
    """Nhận diện loại thực thể tâm linh từ tiêu đề và nội dung kịch bản để vẽ đúng tạo hình riêng cho từng truyền thuyết."""
    if not script:
        return "water_demon"
    blob = " ".join(
        [
            str(script.get("title") or ""),
            str(script.get("title_card_main") or ""),
            str(script.get("title_card_sub") or ""),
            " ".join(str(s.get("vi") or "") + " " + str(s.get("text") or "") for s in (script.get("segments") or [])[:8]),
        ]
    ).lower()
    if "antu banyu" in blob or "mưu xí" in blob or "musi" in blob:
        return "antu_banyu"
    if "thần trùng" in blob or "than trung" in blob or "trùng tang" in blob or "death bird" in blob:
        return "than_trung"
    if "bướm" in blob or "butterfly" in blob or "moth" in blob:
        return "funeral_butterfly"
    if "xương cuồng" in blob or "xuong cuong" in blob or "mộc tinh" in blob:
        return "xuong_cuong"
    if "vô thường" in blob or "impermanence" in blob or "reaper" in blob:
        return "reapers"
    if "ngưu đầu" in blob or "mã diện" in blob or "ox-head" in blob or "horse-face" in blob:
        return "ox_horse"
    if "song nang" in blob or "hai chị em" in blob or "2 chị em" in blob or "twin" in blob:
        return "twin_ghosts"
    if "trường thiệt" in blob or "lưỡi dài" in blob or "long tongue" in blob or "long-tongued" in blob:
        return "long_tongue"
    if "krasue" in blob or "ma lai" in blob:
        return "krasue"
    if "pocong" in blob:
        return "pocong"
    if "cương thi" in blob or "jiangshi" in blob:
        return "jiangshi"
    if "kuchisake" in blob or "rách miệng" in blob or "slit-mouthed" in blob:
        return "slit_mouth"
    if "teke" in blob or "chân tôi đâu" in blob:
        return "teke_teke"
    if any(
        k in blob
        for k in (
            "annabelle",
            "robert the doll",
            "okiku",
            "mandy",
            "peggy",
            "pascualita",
            "letta",
            "pupa",
            "kumanthong",
            "búp bê",
            "doll",
            "puppe",
            "인형",
            "人形",
            "mannequin",
            "marionette",
        )
    ):
        return "haunted_doll"
    if script.get("archetype"):
        return str(script["archetype"])
    if "takhian" in blob or "kuntilanak" in blob or "cây" in blob:
        return "tree_spirit"
    if "trùng giáng" in blob or "nam man prai" in blob or "dầu ma" in blob or "bùa" in blob or "bebai" in blob or "quỷ thai" in blob or "dybbuk" in blob:
        return "curse_jar"
    if "họa bì" in blob or "họa trung" in blob or "lột da" in blob or "khon kap lok" in blob:
        return "painted_skin"
    if "lệ quỷ" in blob or "hồng y" in blob or "mae mai" in blob or "góa phụ" in blob or "hone onna" in blob:
        return "crimson_bride"
    return "crimson_bride"


def draw_legend_entity(
    draw: ImageDraw.ImageDraw,
    archetype: str,
    cx: float,
    cy: float,
    scale: float = 1.0,
    pose: str = "rise",
    t: float = 0.0,
    lang: str = "en",
) -> None:
    """Vẽ thực thể tâm linh đặc trưng riêng cho từng truyền thuyết trên kênh @bachquytoanthu / @khuatmatkytruyen."""
    bob = math.sin(t * 2.8) * 12.0 * scale
    sway = math.cos(t * 1.9) * 14.0 * scale
    cx = cx + sway
    y = cy + bob

    if archetype in ("antu_banyu", "water_demon"):
        draw_water_demon(draw, cx, cy, scale=scale, pose=pose, t=t)
        return

    if archetype == "than_trung":
        # Thần Trùng: Hung thần mỏ chim dài sắc nhọn, đôi cánh quạ huyết Vũ vỗ mạnh, tay móng vuốt câu hồn
        wing_flap = math.sin(t * 4.5) * 44.0 * scale
        for side in (-1, 1):
            _poly(
                draw,
                [
                    (cx + side * 38 * scale, y - 135 * scale),
                    (cx + side * 215 * scale, y - 220 * scale + wing_flap),
                    (cx + side * 245 * scale, y - 95 * scale + wing_flap * 0.7),
                    (cx + side * 165 * scale, y - 25 * scale + wing_flap * 0.4),
                    (cx + side * 52 * scale, y - 45 * scale),
                ],
                fill=(32, 18, 28, 240),
                outline=(142, 32, 38, 220),
                width=3,
            )
        # Áo choàng âm ty đen viền đỏ huyết
        _poly(
            draw,
            [
                (cx - 58 * scale, y - 145 * scale),
                (cx + 58 * scale, y - 145 * scale),
                (cx + 105 * scale, y + 165 * scale),
                (cx - 105 * scale, y + 165 * scale),
            ],
            fill=(24, 18, 26, 255),
            outline=(168, 36, 42, 255),
            width=4,
        )
        # Hai tay móng vuốt vươn ra chụp bắt
        claw_reach = math.sin(t * 3.8) * 26.0 * scale
        for side in (-1, 1):
            hx = cx + side * (145 * scale + claw_reach)
            hy = y - 55 * scale - claw_reach * 0.6
            draw.line([(cx + side * 52 * scale, y - 110 * scale), (hx, hy)], fill=(38, 24, 34, 255), width=int(18 * scale))
            for f_ang in (-0.45, -0.15, 0.15, 0.45):
                fx = hx + side * math.cos(f_ang) * 28 * scale
                fy = hy + math.sin(f_ang) * 28 * scale
                draw.line([(hx, hy), (fx, fy)], fill=(215, 188, 138, 255), width=3)
        # Đầu mũ trùm & chiếc mỏ chim Thần Trùng nhọn hoắt
        h_cy = y - 192 * scale
        _ellipse(draw, cx, h_cy, 54 * scale, 56 * scale, fill=(18, 14, 22, 255), outline=(168, 36, 42, 255), width=4)
        for es in (-1, 1):
            _ellipse(draw, cx + es * 18 * scale, h_cy - 6 * scale, 10 * scale, 7 * scale, fill=(255, 48, 42, 255))
            _ellipse(draw, cx + es * 18 * scale, h_cy - 6 * scale, 4 * scale, 4 * scale, fill=(255, 235, 175, 255))
        beak_peck = abs(math.sin(t * 5.2)) * 16.0 * scale
        _poly(
            draw,
            [
                (cx - 16 * scale, h_cy + 8 * scale),
                (cx + 16 * scale, h_cy + 8 * scale),
                (cx, h_cy + 78 * scale + beak_peck),
            ],
            fill=(218, 184, 116, 255),
            outline=(12, 10, 14, 255),
            width=3,
        )
        return

    if archetype == "funeral_butterfly":
        # Linh Điệp Tang Lễ: Bướm đêm khổng lồ vỗ cánh phát quang giữa đàn bướm hồn
        flap = 0.38 + 0.62 * abs(math.cos(t * 5.4))
        for side in (-1, 1):
            w_span = 185 * scale * flap
            _poly(
                draw,
                [
                    (cx, y - 65 * scale),
                    (cx + side * w_span, y - 185 * scale),
                    (cx + side * w_span * 1.08, y - 45 * scale),
                    (cx, y + 10 * scale),
                ],
                fill=(38, 52, 74, 235),
                outline=(185, 228, 245, 240),
                width=4,
            )
            _poly(
                draw,
                [
                    (cx, y - 10 * scale),
                    (cx + side * w_span * 0.82, y - 20 * scale),
                    (cx + side * w_span * 0.65, y + 115 * scale),
                    (cx, y + 65 * scale),
                ],
                fill=(28, 38, 56, 235),
                outline=(218, 178, 92, 230),
                width=3,
            )
            _ellipse(draw, cx + side * w_span * 0.58, y - 95 * scale, 22 * scale * flap, 28 * scale, fill=(245, 195, 78, 235), outline=(12, 14, 18, 255), width=3)
            _ellipse(draw, cx + side * w_span * 0.58, y - 95 * scale, 9 * scale * flap, 12 * scale, fill=(185, 36, 38, 255))
        _ellipse(draw, cx, y - 25 * scale, 14 * scale, 78 * scale, fill=(18, 20, 26, 255), outline=(218, 178, 92, 220), width=3)
        return

    if archetype == "reapers":
        # Hắc Bạch Vô Thường: Bạch Vô Thường áo trắng mũ cao + lưỡi đỏ dài & Hắc Vô Thường áo đen mũ quan + xích sắt
        for side, is_white in ((-1, True), (1, False)):
            rx = cx + side * 145 * scale
            ry = y + (0 if is_white else 18 * scale)
            robe_c = (226, 224, 216) if is_white else (22, 24, 30)
            _ellipse(draw, rx, ry - 90 * scale, 110 * scale, 140 * scale, fill=(140, 210, 225, 22) if is_white else (180, 45, 55, 22))
            # Thân áo quan phục
            _poly(
                draw,
                [(rx - 44 * scale, ry - 125 * scale), (rx + 44 * scale, ry - 125 * scale), (rx + 68 * scale, ry + 135 * scale), (rx - 68 * scale, ry + 135 * scale)],
                fill=(*robe_c, 255),
                outline=(10, 12, 16, 255),
                width=3,
            )
            # Đầu
            h_cy = ry - 168 * scale
            _ellipse(draw, rx, h_cy, 40 * scale, 42 * scale, fill=(228, 222, 208, 255) if is_white else (92, 96, 104, 255), outline=(10, 12, 16, 255), width=3)
            for es in (-1, 1):
                _ellipse(draw, rx + es * 14 * scale, h_cy - 2 * scale, 8 * scale, 11 * scale, fill=(12, 14, 18, 255))
                _ellipse(draw, rx + es * 14 * scale, h_cy - 2 * scale, 3.5 * scale, 4.5 * scale, fill=(235, 65, 65, 255))
            if is_white:
                # Mũ nhọn cao Bạch Vô Thường + lưỡi đỏ dài
                _poly(draw, [(rx - 36 * scale, h_cy - 32 * scale), (rx, h_cy - 185 * scale), (rx + 36 * scale, h_cy - 32 * scale)], fill=(238, 234, 224, 255), width=3)
                draw.line([(rx, h_cy - 135 * scale), (rx, h_cy - 55 * scale)], fill=(185, 42, 42, 230), width=4)
                # Lưỡi đỏ dài uốn lượn
                tw = math.sin(t * 3.0) * 8 * scale
                _poly(draw, [(rx - 10 * scale, h_cy + 18 * scale), (rx + 10 * scale, h_cy + 18 * scale), (rx + tw, h_cy + 98 * scale)], fill=(210, 42, 48, 255), width=2)
            else:
                # Mũ Hắc Vô Thường + dây xích câu hồn
                _poly(draw, [(rx - 48 * scale, h_cy - 28 * scale), (rx - 32 * scale, h_cy - 96 * scale), (rx + 32 * scale, h_cy - 96 * scale), (rx + 48 * scale, h_cy - 28 * scale)], fill=(18, 20, 26, 255), width=3)
                for ck in range(7):
                    cy_k = ry - 60 * scale + ck * 26 * scale
                    cx_k = rx + 65 * scale + math.sin(t * 2.5 + ck) * 8 * scale
                    _ellipse(draw, cx_k, cy_k, 10 * scale, 14 * scale, fill=None, outline=(165, 175, 185, 230), width=4)
        return

    if archetype == "ox_horse":
        # Ngưu Đầu (sừng trâu cong + đinh ba) & Mã Diện (đầu ngựa âm phủ + xích sắt)
        for side, is_ox in ((-1, True), (1, False)):
            rx = cx + side * 150 * scale
            ry = y
            _poly(
                draw,
                [(rx - 48 * scale, ry - 120 * scale), (rx + 48 * scale, ry - 120 * scale), (rx + 72 * scale, ry + 140 * scale), (rx - 72 * scale, ry + 140 * scale)],
                fill=(68, 42, 34, 255) if is_ox else (34, 44, 62, 255),
                width=3,
            )
            h_cy = ry - 168 * scale
            if is_ox:
                # Sừng trâu cong hai bên
                for hs in (-1, 1):
                    _poly(
                        draw,
                        [(rx + hs * 32 * scale, h_cy - 24 * scale), (rx + hs * 88 * scale, h_cy - 78 * scale), (rx + hs * 64 * scale, h_cy - 12 * scale)],
                        fill=(195, 178, 142, 255),
                        width=3,
                    )
                _ellipse(draw, rx, h_cy, 44 * scale, 42 * scale, fill=(112, 78, 62, 255), outline=(12, 14, 18, 255), width=3)
                _ellipse(draw, rx, h_cy + 18 * scale, 14 * scale, 14 * scale, fill=None, outline=(218, 176, 88, 255), width=4)
            else:
                _poly(
                    draw,
                    [(rx - 32 * scale, h_cy - 48 * scale), (rx + 32 * scale, h_cy - 48 * scale), (rx + 24 * scale, h_cy + 36 * scale), (rx - 24 * scale, h_cy + 36 * scale)],
                    fill=(128, 134, 144, 255),
                    width=3,
                )
            for es in (-1, 1):
                _ellipse(draw, rx + es * 14 * scale, h_cy - 6 * scale, 7 * scale, 10 * scale, fill=(240, 75, 55, 255))
        return

    if archetype == "twin_ghosts":
        # Phi Song Nang: Ma 2 chị em mặc sabai lụa Thái truyền thống, tóc đen dài, bay đôi trên mặt nước
        for side, col in ((-1, (148, 52, 68)), (1, (52, 112, 118))):
            gx = cx + side * 125 * scale
            gy = y + side * math.sin(t * 2.2) * 8 * scale
            _ellipse(draw, gx, gy - 60 * scale, 95 * scale, 130 * scale, fill=(130, 220, 235, 24))
            for k in (-2, -1, 0, 1, 2):
                draw.line([(gx + k * 14 * scale, gy - 165 * scale), (gx + k * 24 * scale + math.sin(t * 2.5 + k) * 10 * scale, gy + 85 * scale)], fill=(12, 14, 18, 235), width=6)
            _poly(draw, [(gx - 38 * scale, gy - 115 * scale), (gx + 38 * scale, gy - 115 * scale), (gx + 56 * scale, gy + 125 * scale), (gx - 56 * scale, gy + 125 * scale)], fill=(*col, 255), width=3)
            # Dải lụa sabai vắt chéo ngực
            _poly(draw, [(gx - 38 * scale, gy - 115 * scale), (gx - 8 * scale, gy - 115 * scale), (gx + 46 * scale, gy + 45 * scale), (gx + 18 * scale, gy + 45 * scale)], fill=(218, 178, 92, 235), width=2)
            _ellipse(draw, gx, gy - 158 * scale, 38 * scale, 40 * scale, fill=(216, 224, 222, 255), outline=(12, 14, 18, 255), width=3)
            for es in (-1, 1):
                _ellipse(draw, gx + es * 13 * scale, gy - 158 * scale, 8 * scale, 11 * scale, fill=(12, 14, 18, 255))
                _ellipse(draw, gx + es * 13 * scale, gy - 158 * scale, 3.5 * scale, 4.5 * scale, fill=(140, 245, 255, 255))
        return

    if archetype == "krasue":
        # Krasue / Ma Lai: Đầu phụ nữ tóc đen dài bay lơ lửng kèm tim và nội tạng phát sáng đỏ cam bên dưới
        h_cy = y - 135 * scale
        for k in range(3, 0, -1):
            _ellipse(draw, cx, y - 30 * scale, 95 * scale * k * 0.5, 130 * scale * k * 0.5, fill=(235, 65, 45, 22 * (4 - k)))
        for k in (-4, 5):
            draw.line([(cx + k * 12 * scale, h_cy), (cx + k * 24 * scale + math.sin(t * 2.8 + k) * 14 * scale, y + 115 * scale)], fill=(12, 14, 18, 235), width=6)
        # Tim & mạch phát sáng bên dưới cổ
        for v_i in range(-2, 3):
            vx = cx + v_i * 14 * scale + math.sin(t * 3.2 + v_i) * 8 * scale
            draw.line([(cx, h_cy + 42 * scale), (vx, y + 65 * scale)], fill=(185, 38, 44, 230), width=6)
        pulse_r = (26 + 5 * math.sin(t * 6.0)) * scale
        _ellipse(draw, cx, y - 22 * scale, pulse_r * 1.8, pulse_r * 1.8, fill=(255, 85, 55, 65))
        _ellipse(draw, cx, y - 22 * scale, pulse_r, pulse_r * 1.15, fill=(235, 48, 48, 255), outline=(90, 15, 15, 255), width=3)
        _ellipse(draw, cx, h_cy, 46 * scale, 48 * scale, fill=(218, 224, 220, 255), outline=(12, 14, 18, 255), width=3)
        for es in (-1, 1):
            _ellipse(draw, cx + es * 16 * scale, h_cy + 2 * scale, 9 * scale, 12 * scale, fill=(12, 14, 18, 255))
            _ellipse(draw, cx + es * 16 * scale, h_cy + 2 * scale, 4 * scale, 5 * scale, fill=(255, 75, 65, 255))
        return

    if archetype == "pocong":
        # Pocong: Bóng ma quấn vải liệm trắng buộc túm trên đỉnh đầu, cổ và chân, nhảy lậpờ
        hop = abs(math.sin(t * 3.2)) * 28 * scale
        py = y - hop
        _ellipse(draw, cx, py - 40 * scale, 110 * scale, 165 * scale, fill=(180, 220, 230, 24))
        # Chùm vải buộc trên đỉnh đầu
        _poly(draw, [(cx - 12 * scale, py - 210 * scale), (cx - 28 * scale, py - 255 * scale), (cx + 28 * scale, py - 255 * scale), (cx + 12 * scale, py - 210 * scale)], fill=(232, 228, 216, 255), width=3)
        # Thân vải liệm trắng bó chặt
        _ellipse(draw, cx, py - 35 * scale, 62 * scale, 165 * scale, fill=(232, 228, 216, 255), outline=(18, 20, 24, 255), width=3)
        # Khuôn mặt hốc hác lộ ra ở phần đầu
        _ellipse(draw, cx, py - 155 * scale, 34 * scale, 38 * scale, fill=(42, 46, 48, 255), outline=(18, 20, 24, 255), width=3)
        for es in (-1, 1):
            _ellipse(draw, cx + es * 12 * scale, py - 155 * scale, 6 * scale, 8 * scale, fill=(240, 235, 210, 255))
        # Dây buộc vải liệm ở cổ, bụng, chân
        for ty_off in (-110, -15, 75):
            draw.line([(cx - 52 * scale, py + ty_off * scale), (cx + 52 * scale, py + ty_off * scale)], fill=(88, 76, 62, 255), width=5)
        return

    if archetype == "jiangshi":
        # Cương Thi: Quan phục nhà Thanh, mũ quan có chóp đỏ, hai tay duỗi thẳng phía trước, lá bùa vàng dán trước trán
        _ellipse(draw, cx, y - 55 * scale, 130 * scale, 160 * scale, fill=(110, 210, 225, 25))
        _poly(draw, [(cx - 52 * scale, y - 115 * scale), (cx + 52 * scale, y - 115 * scale), (cx + 76 * scale, y + 145 * scale), (cx - 76 * scale, y + 145 * scale)], fill=(24, 38, 64, 255), width=3)
        # Bổ tử trước ngực
        draw.rectangle((int(cx - 28 * scale), int(y - 82 * scale), int(cx + 28 * scale), int(y - 22 * scale)), fill=(168, 48, 42, 255), outline=(218, 178, 88, 255), width=2)
        # Hai tay duỗi thẳng có móng dài
        for side in (-1, 1):
            draw.line([(cx + side * 48 * scale, y - 92 * scale), (cx + side * 135 * scale, y - 62 * scale)], fill=(24, 38, 64, 255), width=int(22 * scale))
            _ellipse(draw, cx + side * 142 * scale, y - 60 * scale, 10 * scale, 10 * scale, fill=(168, 192, 188, 255), outline=(12, 14, 18, 255), width=2)
        h_cy = y - 162 * scale
        _ellipse(draw, cx, h_cy, 44 * scale, 44 * scale, fill=(176, 196, 192, 255), outline=(12, 14, 18, 255), width=3)
        for es in (-1, 1):
            _ellipse(draw, cx + es * 15 * scale, h_cy + 2 * scale, 9 * scale, 9 * scale, fill=(18, 22, 28, 255))
            _ellipse(draw, cx + es * 15 * scale, h_cy + 2 * scale, 3.5 * scale, 3.5 * scale, fill=(235, 55, 55, 255))
        # Mũ quan nhà Thanh + lá bùa vàng trước trán
        _poly(draw, [(cx - 52 * scale, h_cy - 28 * scale), (cx - 34 * scale, h_cy - 68 * scale), (cx + 34 * scale, h_cy - 68 * scale), (cx + 52 * scale, h_cy - 28 * scale)], fill=(18, 22, 30, 255), width=3)
        _ellipse(draw, cx, h_cy - 74 * scale, 10 * scale, 10 * scale, fill=(215, 42, 42, 255))
        sway = math.sin(t * 3.0) * 6 * scale
        _poly(draw, [(cx - 11 * scale, h_cy - 34 * scale), (cx + 11 * scale, h_cy - 34 * scale), (cx + 11 * scale + sway, h_cy + 22 * scale), (cx - 11 * scale + sway, h_cy + 22 * scale)], fill=(238, 198, 68, 255), width=2)
        draw.line([(cx, h_cy - 26 * scale), (cx + sway * 0.7, h_cy + 14 * scale)], fill=(195, 38, 38, 255), width=3)
        return

    if archetype in ("haunted_doll", "curse_jar"):
        # Bàn thờ cổ / Tủ kính phong ấn Búp Bê Ma Quái (tách biệt hoàn toàn visual cho 4 quốc gia UK / DE / KO / JA) hoặc Hũ trùng giáng
        table_y = y + 75 * scale
        ped_fill = (48, 28, 20, 255) if lang not in ("ko", "ja") else ((24, 18, 22, 255) if lang == "ko" else (34, 24, 18, 255))
        ped_trim = (112, 78, 42, 220) if lang != "ko" else (165, 225, 215, 210)
        draw.rectangle((int(cx - 195 * scale), int(table_y), int(cx + 195 * scale), int(table_y + 105 * scale)), fill=ped_fill, outline=(12, 8, 6, 255), width=5)
        draw.rectangle((int(cx - 175 * scale), int(table_y + 16 * scale), int(cx + 175 * scale), int(table_y + 88 * scale)), fill=(30, 18, 14, 255), outline=ped_trim, width=2)
        if lang == "ko":
            # Hoa văn khảm xà cừ (자개장롱 - mother-of-pearl inlay) và khóa đồng cánh bướm đặc trưng Hàn Quốc trên bệ tủ
            _poly(draw, [(cx - 18 * scale, table_y + 38 * scale), (cx, table_y + 24 * scale), (cx + 18 * scale, table_y + 38 * scale), (cx, table_y + 52 * scale)], fill=(218, 180, 72, 245), outline=(14, 10, 8, 255), width=2)
            for p_side in (-1, 1):
                _ellipse(draw, cx + p_side * 98 * scale, table_y + 52 * scale, 22 * scale, 12 * scale, fill=(175, 238, 225, 185), outline=(215, 248, 240, 210), width=1)

        # Hào quang tà khí đập theo nhịp tim phía sau tủ kính (màu riêng theo từng quốc gia)
        pulse_a = int(26 + 12 * math.sin(t * 4.2))
        aura_rgb = (215, 28, 38) if lang == "en" else ((188, 138, 28) if lang == "de" else ((168, 22, 68) if lang == "ko" else (118, 28, 165)))
        for k in range(4, 0, -1):
            _ellipse(draw, cx, table_y - 135 * scale, 155 * scale * k * 0.42, 175 * scale * k * 0.42, fill=(*aura_rgb, pulse_a * (5 - k) // 3))

        if archetype == "haunted_doll":
            cab_x0, cab_y0 = int(cx - 128 * scale), int(table_y - 310 * scale)
            cab_x1, cab_y1 = int(cx + 128 * scale), int(table_y)
            rock = math.sin(t * 2.6) * 7.5 * scale
            doll_cx = cx + rock * 0.8
            doll_cy = table_y - 110 * scale
            head_tilt = math.sin(t * 2.1) * 9.0 * scale
            h_cx = doll_cx + head_tilt
            h_cy = doll_cy - 86 * scale
            eye_shift = math.sin(t * 3.2) * 4.5 * scale

            if lang == "de":
                # === ĐỨC (DE): Búp bê sứ cổ / Con rối Marionette Pupa trong lồng kính sắt rèn Gothic ===
                _ellipse(draw, cx, cab_y0 + 20 * scale, 128 * scale, 72 * scale, fill=(14, 18, 24, 210), outline=(44, 48, 56, 255), width=7)
                draw.rectangle((cab_x0, cab_y0 + 18 * scale, cab_x1, cab_y1), fill=(14, 18, 24, 200), outline=(48, 52, 62, 255), width=7)
                # Chóp nhọn Gothic sắt rèn trên đỉnh lồng kính
                _poly(draw, [(cx - 14 * scale, cab_y0 - 48 * scale), (cx, cab_y0 - 92 * scale), (cx + 14 * scale, cab_y0 - 48 * scale)], fill=(58, 62, 72, 255), outline=(12, 14, 18, 255), width=3)
                # Thanh chữ thập điều khiển rối gỗ (Spielkreuz) lơ lửng phía trên + 4 dây rối trắng căng xuống tay và đầu
                cross_y = cab_y0 + 28 * scale + math.sin(t * 2.4) * 5.0 * scale
                draw.line([(cx - 78 * scale, cross_y), (cx + 78 * scale, cross_y)], fill=(122, 82, 42, 255), width=max(3, int(8 * scale)))
                draw.line([(cx - 42 * scale, cross_y - 12 * scale), (cx + 42 * scale, cross_y + 12 * scale)], fill=(96, 64, 32, 255), width=max(2, int(6 * scale)))
                # Chân búp bê sứ đi giày bốt cổ điển Đức
                for side in (-1, 1):
                    lx = doll_cx + side * 24 * scale + math.sin(t * 3.4 + side) * 9.0 * scale
                    ly = table_y - 24 * scale
                    draw.line([(doll_cx + side * 18 * scale, doll_cy + 34 * scale), (lx, ly)], fill=(218, 212, 198, 255), width=max(3, int(10 * scale)))
                    _ellipse(draw, lx, ly + 4 * scale, 13 * scale, 9 * scale, fill=(28, 22, 18, 255), outline=(10, 8, 8, 255), width=2)
                # Váy nhung xanh đen Phổ (Prussian velvet) cổ ren trắng + hàng cúc đồng vàng
                _poly(
                    draw,
                    [(doll_cx - 34 * scale, doll_cy - 38 * scale), (doll_cx + 34 * scale, doll_cy - 38 * scale), (doll_cx + 66 * scale, doll_cy + 44 * scale), (doll_cx - 66 * scale, doll_cy + 44 * scale)],
                    fill=(24, 36, 58, 255),
                    outline=(12, 14, 20, 255),
                    width=3,
                )
                _poly(draw, [(doll_cx - 28 * scale, doll_cy - 38 * scale), (doll_cx + 28 * scale, doll_cy - 38 * scale), (doll_cx, doll_cy - 12 * scale)], fill=(236, 230, 216, 255), outline=(18, 16, 20, 255), width=2)
                for btn_k in range(3):
                    _ellipse(draw, doll_cx, doll_cy - 4 * scale + btn_k * 14 * scale, 4.5 * scale, 4.5 * scale, fill=(228, 188, 68, 255))
                # Hai tay khớp gỗ treo dây rối giật lên xuống
                for side in (-1, 1):
                    arm_y = doll_cy - 4 * scale + math.sin(t * 4.6 + side * 1.4) * 14.0 * scale
                    ax = doll_cx + side * 58 * scale
                    draw.line([(doll_cx + side * 30 * scale, doll_cy - 28 * scale), (ax, arm_y)], fill=(26, 38, 62, 255), width=max(3, int(11 * scale)))
                    _ellipse(draw, ax, arm_y, 9 * scale, 9 * scale, fill=(228, 218, 204, 255), outline=(16, 14, 18, 255), width=2)
                    # Dây rối nối từ thanh chữ thập xuống cổ tay và thái dương
                    draw.line([(cx + side * 64 * scale, cross_y), (ax, arm_y)], fill=(235, 235, 242, 175), width=2)
                    draw.line([(cx + side * 26 * scale, cross_y), (h_cx + side * 28 * scale, h_cy - 18 * scale)], fill=(235, 235, 242, 165), width=2)
                # Tóc lọn xoăn vàng cổ điển (blonde ringlets của búp bê Pupa) + gương mặt sứ nứt + mắt hổ phách rực sáng
                for side in (-1, 1):
                    for curl_i in range(4):
                        _ellipse(draw, h_cx + side * 44 * scale, h_cy - 6 * scale + curl_i * 16 * scale, 13 * scale, 11 * scale, fill=(198, 158, 64, 255), outline=(22, 18, 14, 255), width=2)
                _ellipse(draw, h_cx, h_cy, 43 * scale, 45 * scale, fill=(236, 228, 214, 255), outline=(14, 12, 16, 255), width=3)
                _poly(draw, [(h_cx - 42 * scale, h_cy - 12 * scale), (h_cx, h_cy - 50 * scale), (h_cx + 42 * scale, h_cy - 12 * scale), (h_cx, h_cy - 24 * scale)], fill=(204, 164, 68, 255), outline=(20, 16, 12, 255), width=2)
                draw.line([(h_cx + 12 * scale, h_cy - 36 * scale), (h_cx + 4 * scale, h_cy - 8 * scale), (h_cx + 16 * scale, h_cy + 14 * scale)], fill=(20, 16, 22, 240), width=2)
                for es in (-1, 1):
                    ex, ey = h_cx + es * 16 * scale, h_cy - 2 * scale
                    _ellipse(draw, ex, ey, 11 * scale, 12 * scale, fill=(10, 10, 14, 255), outline=(42, 32, 16, 255), width=2)
                    _ellipse(draw, ex + eye_shift, ey, 5.5 * scale, 5.5 * scale, fill=(255, 196, 38, 255))
                draw.line([(h_cx - 16 * scale, h_cy + 20 * scale), (h_cx + 16 * scale, h_cy + 20 * scale)], fill=(88, 22, 28, 255), width=3)

            elif lang == "ko":
                # === HÀN QUỐC (KO): Búp bê gỗ / Hanbok tà thuật (목각인형 / 한복 인형) bị trói chỉ đỏ & dán bùa 부적 trên tủ khảm xà cừ ===
                # Hai chân nến đồng thờ cúng hai bên trên mặt tủ khảm xà cừ
                for c_side in (-1, 1):
                    cand_x = cx + c_side * 148 * scale
                    draw.rectangle((int(cand_x - 8 * scale), int(table_y - 95 * scale), int(cand_x + 8 * scale), int(table_y)), fill=(184, 142, 52, 255), outline=(14, 10, 8, 255), width=2)
                    draw.rectangle((int(cand_x - 6 * scale), int(table_y - 145 * scale), int(cand_x + 6 * scale), int(table_y - 95 * scale)), fill=(238, 232, 218, 255), outline=(14, 10, 8, 255), width=2)
                    fl_x = cand_x + math.sin(t * 6.2 + c_side) * 4.0 * scale
                    _ellipse(draw, fl_x, table_y - 160 * scale, 9 * scale, 16 * scale, fill=(255, 190, 58, 240))
                # Váy Chima đỏ thẫm phồng rộng + Áo Jeogori xanh lục đậm cổ trắng truyền thống Joseon
                _poly(
                    draw,
                    [(doll_cx - 42 * scale, doll_cy - 18 * scale), (doll_cx + 42 * scale, doll_cy - 18 * scale), (doll_cx + 82 * scale, table_y - 4 * scale), (doll_cx - 82 * scale, table_y - 4 * scale)],
                    fill=(158, 22, 36, 255),
                    outline=(14, 10, 12, 255),
                    width=3,
                )
                _poly(
                    draw,
                    [(doll_cx - 46 * scale, doll_cy - 44 * scale), (doll_cx + 46 * scale, doll_cy - 44 * scale), (doll_cx + 54 * scale, doll_cy - 6 * scale), (doll_cx - 54 * scale, doll_cy - 6 * scale)],
                    fill=(24, 78, 56, 255),
                    outline=(12, 10, 12, 255),
                    width=3,
                )
                # Cổ áo trắng 동정 (Dongjeong) và dải lụa 고름 (Goreum)
                draw.line([(doll_cx - 18 * scale, doll_cy - 44 * scale), (doll_cx, doll_cy - 22 * scale), (doll_cx + 18 * scale, doll_cy - 44 * scale)], fill=(242, 238, 230, 255), width=4)
                # Dây chỉ đỏ phong ấn (붉은 실) quấn chằng chịt quanh thân búp bê Hanbok
                for r_idx in range(-2, 3):
                    draw.line([(doll_cx - 64 * scale, doll_cy + r_idx * 16 * scale), (doll_cx + 64 * scale, doll_cy - r_idx * 14 * scale)], fill=(220, 18, 28, 245), width=3)
                # Lá bùa vàng chữ chu sa (부적 - Bujeok) dán ngay trước ngực búp bê
                draw.rectangle((int(doll_cx - 18 * scale), int(doll_cy - 16 * scale), int(doll_cx + 18 * scale), int(doll_cy + 42 * scale)), fill=(242, 198, 52, 250), outline=(18, 12, 10, 255), width=2)
                draw.line([(doll_cx, doll_cy - 10 * scale), (doll_cx, doll_cy + 34 * scale)], fill=(196, 22, 28, 245), width=3)
                # Đầu búp bê gỗ/sứ trắng bệch, tóc đen rẽ ngôi giữa buộc dải lụa đỏ 댕기 (Daenggi)
                _ellipse(draw, h_cx, h_cy, 44 * scale, 46 * scale, fill=(230, 222, 210, 255), outline=(14, 12, 16, 255), width=3)
                _poly(draw, [(h_cx - 45 * scale, h_cy - 4 * scale), (h_cx, h_cy - 52 * scale), (h_cx + 45 * scale, h_cy - 4 * scale), (h_cx, h_cy - 26 * scale)], fill=(12, 14, 18, 255))
                draw.line([(h_cx, h_cy - 50 * scale), (h_cx, h_cy - 24 * scale)], fill=(218, 208, 196, 220), width=2)
                # Bùa vàng dán giữa trán + đôi mắt đen chảy máu đỏ rực
                draw.rectangle((int(h_cx - 10 * scale), int(h_cy - 42 * scale), int(h_cx + 10 * scale), int(h_cy - 8 * scale)), fill=(242, 198, 52, 245), outline=(16, 12, 10, 255), width=2)
                draw.line([(h_cx, h_cy - 36 * scale), (h_cx, h_cy - 14 * scale)], fill=(196, 22, 28, 245), width=2)
                for es in (-1, 1):
                    ex, ey = h_cx + es * 17 * scale, h_cy + 2 * scale
                    draw.line([(ex, ey + 8 * scale), (ex, ey + 28 * scale)], fill=(175, 16, 24, 235), width=3)
                    _ellipse(draw, ex, ey, 10 * scale, 11 * scale, fill=(10, 10, 14, 255))
                    _ellipse(draw, ex + eye_shift, ey, 5.0 * scale, 5.0 * scale, fill=(255, 32, 48, 255))
                draw.line([(h_cx - 14 * scale, h_cy + 22 * scale), (h_cx + 14 * scale, h_cy + 22 * scale)], fill=(165, 18, 28, 255), width=3)

            elif lang == "ja":
                # === NHẬT BẢN (JA): Búp bê Okiku / Ichimatsu (お菊人形 / 市松人形) tóc đen tự mọc dài chấm đất trong khám gỗ Shinto ===
                # Khám gỗ tuyết tùng Nhật Bản (厨子 - Zushi) + dây thừng thiêng Shimenawa (注連縄) và giấy trắng Shide (紙垂)
                draw.rectangle((cab_x0, cab_y0, cab_x1, cab_y1), fill=(18, 14, 16, 225), outline=(64, 38, 24, 255), width=8)
                draw.rectangle((cab_x0 - 16 * scale, cab_y0 - 18 * scale, cab_x1 + 16 * scale, cab_y0 + 6 * scale), fill=(48, 28, 18, 255), outline=(12, 8, 6, 255), width=4)
                # Dây thừng Shimenawa bện ngang nóc khám thờ + 4 dải giấy trắng Shide hình tia chớp đung đưa
                draw.line([(cab_x0 - 6 * scale, cab_y0 + 18 * scale), (cab_x1 + 6 * scale, cab_y0 + 18 * scale)], fill=(198, 168, 96, 255), width=max(4, int(10 * scale)))
                for sh_i in (-3, -1, 1, 3):
                    sh_x = cx + sh_i * 34 * scale + math.sin(t * 3.1 + sh_i) * 4.0 * scale
                    sh_y = cab_y0 + 22 * scale
                    _poly(
                        draw,
                        [(sh_x - 6 * scale, sh_y), (sh_x + 6 * scale, sh_y), (sh_x + 2 * scale, sh_y + 18 * scale), (sh_x + 9 * scale, sh_y + 18 * scale), (sh_x - 4 * scale, sh_y + 42 * scale), (sh_x - 10 * scale, sh_y + 22 * scale)],
                        fill=(245, 245, 248, 250),
                        outline=(24, 20, 22, 220),
                        width=1,
                    )
                # Kimono đỏ thẫm thêu hoa anh đào + đai lưng Obi gấm vàng truyền thống Nhật Bản
                _poly(
                    draw,
                    [(doll_cx - 34 * scale, doll_cy - 38 * scale), (doll_cx + 34 * scale, doll_cy - 38 * scale), (doll_cx + 52 * scale, table_y - 6 * scale), (doll_cx - 52 * scale, table_y - 6 * scale)],
                    fill=(148, 24, 34, 255),
                    outline=(14, 10, 12, 255),
                    width=3,
                )
                # Tay áo Furisode rủ dài hai bên
                for side in (-1, 1):
                    _poly(
                        draw,
                        [(doll_cx + side * 32 * scale, doll_cy - 34 * scale), (doll_cx + side * 66 * scale, doll_cy - 18 * scale), (doll_cx + side * 62 * scale, doll_cy + 36 * scale), (doll_cx + side * 34 * scale, doll_cy + 18 * scale)],
                        fill=(168, 28, 38, 255),
                        outline=(14, 10, 12, 255),
                        width=2,
                    )
                draw.rectangle((int(doll_cx - 38 * scale), int(doll_cy - 10 * scale), int(doll_cx + 38 * scale), int(doll_cy + 14 * scale)), fill=(218, 174, 52, 255), outline=(18, 14, 10, 255), width=2)
                # Gương mặt trắng bệch Gofun + mái ngố Okappa đen nhánh + SUỐI TÓC ĐEN TỰ MỌC DÀI CHẤM ĐẤT đặc trưng của búp bê Okiku
                _ellipse(draw, h_cx, h_cy, 43 * scale, 45 * scale, fill=(242, 238, 232, 255), outline=(14, 12, 16, 255), width=3)
                # Suối tóc đen dài rủ từ đầu xuống tận mặt bàn gỗ và uốn lượn như có sinh mệnh
                for side in (-1, 1):
                    for h_st in range(4):
                        sx0 = h_cx + side * (26 + h_st * 5) * scale
                        sy0 = h_cy - 12 * scale
                        pts_h = [
                            (sx0, sy0),
                            (sx0 + side * 12 * scale + math.sin(t * 2.7 + h_st) * 6 * scale, doll_cy + 10 * scale),
                            (sx0 + side * 18 * scale + math.cos(t * 2.7 + h_st) * 10 * scale, table_y - 4 * scale),
                        ]
                        draw.line(pts_h, fill=(10, 12, 16, 245), width=max(3, int(7 * scale)))
                # Tóc mái bằng Okappa cắt ngang trán
                draw.rectangle((int(h_cx - 42 * scale), int(h_cy - 46 * scale), int(h_cx + 42 * scale), int(h_cy - 12 * scale)), fill=(10, 12, 16, 255))
                for es in (-1, 1):
                    ex, ey = h_cx + es * 16 * scale, h_cy + 2 * scale
                    draw.line([(ex, ey + 8 * scale), (ex, ey + 28 * scale)], fill=(168, 16, 24, 235), width=3)
                    _ellipse(draw, ex, ey, 10 * scale, 9 * scale, fill=(10, 10, 14, 255))
                    _ellipse(draw, ex + eye_shift, ey, 4.8 * scale, 4.8 * scale, fill=(255, 36, 36, 255))
                _ellipse(draw, h_cx, h_cy + 22 * scale, 7 * scale, 4 * scale, fill=(195, 24, 32, 255))

            else:
                # === ANH QUỐC / PHƯƠNG TÂY (UK / EN): Búp bê Annabelle / Peggy trong tủ kính gỗ gụ có biển cảnh báo đỏ ===
                _poly(
                    draw,
                    [(cab_x0 - 14 * scale, cab_y0), (cx, cab_y0 - 44 * scale), (cab_x1 + 14 * scale, cab_y0)],
                    fill=(42, 24, 18, 255),
                    outline=(12, 8, 6, 255),
                    width=4,
                )
                draw.rectangle((cab_x0, cab_y0, cab_x1, cab_y1), fill=(14, 20, 28, 195), outline=(68, 42, 26, 255), width=8)
                draw.rectangle((int(cx - 88 * scale), int(cab_y0 + 10 * scale), int(cx + 88 * scale), int(cab_y0 + 38 * scale)), fill=(168, 24, 28, 245), outline=(240, 210, 150, 240), width=2)
                draw.line([(cx - 66 * scale, cab_y0 + 20 * scale), (cx + 66 * scale, cab_y0 + 20 * scale)], fill=(250, 235, 210, 240), width=3)
                draw.line([(cx - 46 * scale, cab_y0 + 29 * scale), (cx + 46 * scale, cab_y0 + 29 * scale)], fill=(250, 235, 210, 220), width=2)

                chair_cx = cx + rock * 0.5
                draw.rectangle((int(chair_cx - 58 * scale), int(table_y - 195 * scale), int(chair_cx + 58 * scale), int(table_y - 72 * scale)), fill=(62, 36, 24, 245), outline=(14, 10, 8, 255), width=3)
                for c_leg in (-1, 1):
                    draw.line([(chair_cx + c_leg * 48 * scale, table_y - 72 * scale), (chair_cx + c_leg * 56 * scale + rock, table_y - 8 * scale)], fill=(52, 30, 18, 255), width=5)

                for side in (-1, 1):
                    kick_x = math.sin(t * 3.4 + side * 1.3) * 11.0 * scale
                    kick_y = abs(math.cos(t * 3.4 + side * 1.3)) * 8.0 * scale
                    lx = doll_cx + side * 24 * scale + kick_x
                    ly = table_y - 26 * scale - kick_y
                    draw.line([(doll_cx + side * 18 * scale, doll_cy + 34 * scale), (lx, ly)], fill=(228, 220, 206, 255), width=max(3, int(11 * scale)))
                    _ellipse(draw, lx, ly + 4 * scale, 13 * scale, 8 * scale, fill=(16, 16, 20, 255), outline=(8, 8, 10, 255), width=2)

                _poly(
                    draw,
                    [
                        (doll_cx - 32 * scale, doll_cy - 38 * scale),
                        (doll_cx + 32 * scale, doll_cy - 38 * scale),
                        (doll_cx + 62 * scale, doll_cy + 42 * scale),
                        (doll_cx - 62 * scale, doll_cy + 42 * scale),
                    ],
                    fill=(226, 218, 204, 255),
                    outline=(18, 16, 20, 255),
                    width=3,
                )
                draw.rectangle((int(doll_cx - 36 * scale), int(doll_cy - 8 * scale), int(doll_cx + 36 * scale), int(doll_cy + 6 * scale)), fill=(178, 24, 32, 255), outline=(14, 10, 12, 255), width=2)
                _ellipse(draw, doll_cx, doll_cy - 1 * scale, 11 * scale, 11 * scale, fill=(210, 32, 38, 255), outline=(14, 10, 12, 255), width=2)

                for side in (-1, 1):
                    arm_twitch = math.sin(t * 4.8 + side) * 8.0 * scale
                    ax = doll_cx + side * 56 * scale
                    ay = doll_cy + 4 * scale + arm_twitch
                    draw.line([(doll_cx + side * 30 * scale, doll_cy - 28 * scale), (ax, ay)], fill=(226, 218, 204, 255), width=max(3, int(12 * scale)))
                    _ellipse(draw, ax, ay, 9 * scale, 9 * scale, fill=(218, 206, 192, 255), outline=(16, 14, 18, 255), width=2)

                for side in (-1, 1):
                    bx = h_cx + side * 46 * scale
                    by = h_cy + 8 * scale + side * head_tilt * 0.25
                    for b_seg in range(4):
                        _ellipse(draw, bx + side * b_seg * 4 * scale, by + b_seg * 15 * scale, 11 * scale, 10 * scale, fill=(124, 42, 28, 255), outline=(14, 10, 12, 255), width=2)
                    _poly(draw, [(bx - 10 * scale, by + 44 * scale), (bx + 10 * scale, by + 54 * scale), (bx + 10 * scale, by + 44 * scale), (bx - 10 * scale, by + 54 * scale)], fill=(195, 24, 32, 255))

                _ellipse(draw, h_cx, h_cy, 44 * scale, 46 * scale, fill=(232, 224, 212, 255), outline=(14, 12, 16, 255), width=3)
                _poly(
                    draw,
                    [(h_cx - 42 * scale, h_cy - 10 * scale), (h_cx, h_cy - 50 * scale), (h_cx + 42 * scale, h_cy - 10 * scale), (h_cx, h_cy - 22 * scale)],
                    fill=(124, 42, 28, 255),
                    outline=(14, 10, 12, 255),
                    width=2,
                )
                draw.line([(h_cx - 14 * scale, h_cy - 34 * scale), (h_cx - 6 * scale, h_cy - 16 * scale), (h_cx - 18 * scale, h_cy - 4 * scale)], fill=(22, 18, 24, 235), width=2)
                draw.line([(h_cx + 18 * scale, h_cy + 8 * scale), (h_cx + 26 * scale, h_cy + 24 * scale)], fill=(22, 18, 24, 220), width=2)

                for es in (-1, 1):
                    ex = h_cx + es * 16 * scale
                    ey = h_cy - 2 * scale
                    draw.line([(ex, ey + 10 * scale), (ex + es * 2 * scale, ey + 28 * scale)], fill=(168, 18, 24, 230), width=3)
                    _ellipse(draw, h_cx + es * 24 * scale, h_cy + 12 * scale, 8 * scale, 6 * scale, fill=(215, 62, 68, 165))
                    _ellipse(draw, ex, ey, 11 * scale, 12 * scale, fill=(10, 10, 14, 255), outline=(48, 16, 20, 255), width=2)
                    _ellipse(draw, ex + eye_shift, ey, 5.5 * scale, 5.5 * scale, fill=(255, 38, 38, 255))
                    _ellipse(draw, ex + eye_shift - 1.5 * scale, ey - 1.5 * scale, 2.0 * scale, 2.0 * scale, fill=(255, 235, 195, 255))

                draw.arc((int(h_cx - 22 * scale), int(h_cy + 6 * scale), int(h_cx + 22 * scale), int(h_cy + 30 * scale)), start=10, end=170, fill=(175, 22, 28, 255), width=4)
                for st_x in range(-14, 18, 7):
                    draw.line([(h_cx + st_x * scale, h_cy + 19 * scale), (h_cx + st_x * scale, h_cy + 29 * scale)], fill=(18, 14, 18, 240), width=2)

                draw.line([(cab_x0 + 18 * scale, cab_y0 + 48 * scale), (cab_x0 + 58 * scale, cab_y1 - 35 * scale)], fill=(195, 225, 245, 48), width=6)
                t_sway = math.sin(t * 3.5) * 6.0 * scale
                _poly(
                    draw,
                    [(cab_x1 - 28 * scale, cab_y0 + 45 * scale), (cab_x1 - 8 * scale, cab_y0 + 45 * scale), (cab_x1 - 8 * scale + t_sway, cab_y0 + 115 * scale), (cab_x1 - 28 * scale + t_sway, cab_y0 + 115 * scale)],
                    fill=(238, 198, 68, 240),
                    outline=(18, 12, 10, 255),
                    width=2,
                )
                draw.line([(cab_x1 - 18 * scale, cab_y0 + 54 * scale), (cab_x1 - 18 * scale + t_sway * 0.8, cab_y0 + 104 * scale)], fill=(185, 28, 28, 240), width=3)
        else:
            # Hũ sành trùng giáng dán bùa vàng chữ chu sa + khói đen bốc lên
            _ellipse(draw, cx, table_y - 72 * scale, 68 * scale, 74 * scale, fill=(72, 48, 36, 255), outline=(14, 10, 8, 255), width=4)
            draw.rectangle((int(cx - 42 * scale), int(table_y - 162 * scale), int(cx + 42 * scale), int(table_y - 135 * scale)), fill=(168, 38, 38, 255), outline=(14, 10, 8, 255), width=3)
            draw.rectangle((int(cx - 18 * scale), int(table_y - 115 * scale), int(cx + 18 * scale), int(table_y - 38 * scale)), fill=(235, 195, 68, 255), outline=(14, 10, 8, 255), width=2)
            for s_i in (-2, 3):
                sx = cx + s_i * 22 * scale + math.sin(t * 2.8 + s_i) * 14 * scale
                draw.line([(cx + s_i * 10 * scale, table_y - 162 * scale), (sx, table_y - 265 * scale)], fill=(18, 22, 28, 220), width=6)
        return

    # Mặc định cho Lệ Quỷ / Nữ Quỷ Hồng Y / Trường Thiệt Quỷ / Kuchisake-onna / Nàng Takhian / Xương Cuồng:
    h_cy = y - 110 * scale
    for k in range(3, 0, -1):
        _ellipse(draw, cx, y, 155 * scale * k * 0.45, 185 * scale * k * 0.45, fill=(195, 38, 48, 22 * (4 - k)))
    for idx in range(12):
        side = -1 if idx < 6 else 1
        k = idx % 6
        sx = cx + side * (16 + k * 8) * scale
        sy = h_cy - 16 * scale
        pts = [(sx, sy)]
        for step in range(1, 6):
            frac = step / 5.0
            pts.append((sx + side * (36 + k * 22) * frac * scale + math.sin(t * 2.5 + idx + step) * 12 * scale, sy + frac * 310 * scale))
        draw.line(pts, fill=(12, 14, 18, 235), width=max(3, int(7 * scale)))

    robe_c = (46, 118, 82) if archetype in ("tree_spirit", "xuong_cuong") else (158, 32, 42)
    _poly(draw, [(cx - 46 * scale, h_cy + 52 * scale), (cx + 46 * scale, h_cy + 52 * scale), (cx + 78 * scale, y + 175 * scale), (cx - 78 * scale, y + 175 * scale)], fill=(*robe_c, 255), width=3)
    for side in (-1, 1):
        arm_wave = math.sin(t * 3.4 + side) * 26 * scale
        draw.line([(cx + side * 42 * scale, h_cy + 65 * scale), (cx + side * 175 * scale, h_cy + 12 * scale + arm_wave)], fill=(*robe_c, 255), width=int(18 * scale))
    _ellipse(draw, cx, h_cy, 50 * scale, 52 * scale, fill=(224, 218, 208, 255), outline=(12, 14, 18, 255), width=3)
    for es in (-1, 1):
        _ellipse(draw, cx + es * 17 * scale, h_cy + 2 * scale, 10 * scale, 14 * scale, fill=(12, 14, 18, 255))
        _ellipse(draw, cx + es * 17 * scale, h_cy + 2 * scale, 4.5 * scale, 6 * scale, fill=(245, 55, 55, 255))
    if archetype == "long_tongue":
        tw = math.sin(t * 3.2) * 14 * scale
        _poly(draw, [(cx - 12 * scale, h_cy + 24 * scale), (cx + 12 * scale, h_cy + 24 * scale), (cx + tw, h_cy + 165 * scale)], fill=(215, 38, 48, 255), width=2)
    elif archetype == "slit_mouth":
        draw.line([(cx - 34 * scale, h_cy + 22 * scale), (cx + 34 * scale, h_cy + 22 * scale)], fill=(195, 28, 36, 255), width=5)


def draw_khuatmat_scene(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    horizon_y: int,
    mode: str,
    archetype: str,
    t: float,
    lang: str = "en",
) -> None:
    """Vẽ 4 bối cảnh đặc trưng của kênh @khuatmatkytruyen bằng đồ họa 2D mới có chuyển động sống động."""
    ink = (10, 12, 16, 255)
    draw_sky_and_horizon(draw, w, h, horizon_y, (4, 6, 12), (22, 20, 28))

    if mode == "mourning_house":
        # Mặt đất làng quê đêm & ngôi nhà treo vải tang trắng đung đưa trước cửa
        draw.rectangle((0, horizon_y, w, h), fill=(36, 30, 24, 255))
        draw.rectangle((0, 1520, w, h), fill=(52, 42, 30, 255))
        hx0, hy0, hx1, hy1 = 310, 1140, 880, 1535
        # Mái ngói cổ
        _poly(draw, [(hx0 - 65, hy0 + 10), ((hx0 + hx1) // 2, hy0 - 155), (hx1 + 65, hy0 + 10)], fill=(46, 36, 24, 255), outline=ink, width=5)
        # Tường nhà & khung cửa sáng ánh đèn vàng
        draw.rectangle((hx0, hy0, hx1, hy1), fill=(84, 74, 62, 255), outline=ink, width=5)
        dx0, dy0, dx1, dy1 = 515, 1245, 675, 1535
        draw.rectangle((dx0, dy0, dx1, dy1), fill=(218, 178, 98, 255), outline=ink, width=4)
        # Vải tang trắng treo ngang trên cửa đung đưa theo gió đêm
        cloth_sway = math.sin(t * 3.2) * 14.0
        draw.rectangle((dx0 - 38, dy0 - 28, dx1 + 38, dy0 + 12), fill=(238, 238, 242, 255), outline=ink, width=3)
        for side in (-1, 1):
            bx = dx0 - 26 if side == -1 else dx1 + 26
            draw.line([(bx, dy0 + 12), (bx + cloth_sway, dy0 + 115)], fill=(238, 238, 242, 255), width=12)
        # Đèn lồng trắng treo trước hiên
        draw_hanging_lantern(draw, hx0 + 55, hy0 + 55, t, scale=1.05)
        # Cụ già đội nón lá chỉ tay căn dặn & người nhà đứng nghe
        draw_folklore_person(draw, 215, 1555, scale=1.16, tunic=(96, 84, 68), hat="conical", pose="point_right", facing=1, t=t)
        draw_folklore_person(draw, 435, 1555, scale=1.08, tunic=(62, 74, 92), hat="headband", pose="stand", facing=-1, t=t)
        return

    if mode == "memorial_altar":
        # Gian nhà thờ cúng đêm + bàn thờ gỗ + khung di ảnh + bát hương tỏa khói + người nhà vái lạy
        draw.rectangle((0, horizon_y, w, h), fill=(38, 32, 28, 255))
        draw.rectangle((0, 1540, w, h), fill=(58, 44, 34, 255))
        # Bàn thờ gỗ cao
        tx0, ty0, tx1, ty1 = 420, 1295, 885, 1345
        draw.rectangle((tx0, ty0, tx1, ty1), fill=(116, 76, 42, 255), outline=ink, width=4)
        draw.rectangle((tx0 + 28, ty1, tx0 + 48, 1555), fill=(88, 56, 28, 255), outline=ink, width=3)
        draw.rectangle((tx1 - 48, ty1, tx1 - 28, 1555), fill=(88, 56, 28, 255), outline=ink, width=3)
        # Khung di ảnh trên bàn thờ
        px0, py0, px1, py1 = 575, 1055, 730, 1265
        draw.rectangle((px0, py0, px1, py1), fill=(48, 44, 42, 255), outline=ink, width=5)
        draw.rectangle((px0 + 14, py0 + 14, px1 - 14, py1 - 14), fill=(148, 144, 136, 255), outline=ink, width=3)
        # Chân dung trong di ảnh (chớp mắt âm u)
        pcx, pcy = (px0 + px1) // 2, py0 + 95
        _ellipse(draw, pcx, pcy, 32, 34, fill=(226, 218, 202, 255), outline=ink, width=3)
        _poly(draw, [(pcx - 32, pcy - 6), (pcx, pcy - 38), (pcx + 32, pcy - 6)], fill=ink)
        for es in (-1, 1):
            _ellipse(draw, pcx + es * 11, pcy + 2, 5, 7, fill=(185, 36, 36, 255) if (int(t * 2) % 3 == 0) else ink)
        _poly(draw, [(pcx - 38, py1 - 16), (pcx - 24, pcy + 36), (pcx + 24, pcy + 36), (pcx + 38, py1 - 16)], fill=(68, 64, 58, 255), outline=ink, width=3)
        # Bát hương đồng & khói nhang cuộn bay
        _ellipse(draw, pcx, ty0 - 18, 38, 22, fill=(196, 152, 48, 255), outline=ink, width=3)
        for k in range(14):
            frac = k / 13.0
            sx = pcx + math.sin(t * 3.2 + frac * 5.0) * 20 * frac
            sy = ty0 - 45 - frac * 135
            _ellipse(draw, sx, sy, 3 + 5 * frac, 3 + 5 * frac, fill=(235, 238, 242, int(160 * (1.0 - frac * 0.7))))
        # Người thân đội khăn tang trắng chắp tay vái lạy nhịp nhàng bên bàn thờ
        draw_folklore_person(draw, 275, 1555, scale=1.18, tunic=(76, 82, 98), hat="headband", pose="bow", facing=1, t=t)
        return

    if mode == "shadow_interrogate":
        # Thần Trùng / Bóng ma khổng lồ sừng sững phía sau tra khảo linh hồn đang run sợ
        draw.rectangle((0, horizon_y, w, h), fill=(16, 12, 24, 255))
        for r_k in range(4, 0, -1):
            _ellipse(draw, w // 2, 1260, 125 * r_k, 165 * r_k, fill=(92, 24, 38, 18 * (5 - r_k)))
        draw_legend_entity(draw, "than_trung" if archetype == "crimson_bride" else archetype, w // 2, 1290, scale=1.55, pose="embrace", t=t, lang=lang)
        draw_folklore_person(draw, w // 2, 1640, scale=1.32, tunic=(168, 174, 184), hat="none", pose="shock", facing=1, t=t)
        return

    # mode == "soul_cage": Ngục tù âm giới / Chùa trấn trùng với song gỗ & lá bùa vàng bay phần phật
    draw.rectangle((0, horizon_y, w, h), fill=(28, 20, 16, 255))
    pace_x = math.sin(t * 2.8) * 55.0
    draw_folklore_person(draw, w // 2 + pace_x, 1560, scale=1.22, tunic=(158, 164, 172), hat="none", pose="shock", facing=1, t=t)
    # Các thanh song gỗ dọc & lá bùa vàng trấn yểm phía trước
    for bx in range(110, w, 145):
        draw.rectangle((bx - 8, horizon_y + 40, bx + 8, h - 80), fill=(92, 58, 32, 255), outline=ink, width=3)
    for tx in (255, 545, 835):
        t_sway = math.sin(t * 3.6 + tx * 0.01) * 16.0
        _poly(
            draw,
            [(tx - 22, horizon_y + 90), (tx + 22, horizon_y + 90), (tx + 22 + t_sway, horizon_y + 235), (tx - 22 + t_sway, horizon_y + 235)],
            fill=(236, 194, 62, 245),
            outline=ink,
            width=3,
        )
        draw.line([(tx, horizon_y + 108), (tx + t_sway * 0.8, horizon_y + 215)], fill=(188, 34, 32, 240), width=4)


def render_dynamic_folklore_frame(t: float, w: int, h: int, script: Dict[str, Any]) -> np.ndarray:
    """Dựng khung hình 2D Dark-Folklore động theo nội dung từng segment cho BẤT KỲ video nào của @bachquytoanthu / @khuatmatkytruyen."""
    global _CURRENT_CANVAS
    pil = Image.new("RGB", (w, h), (4, 7, 12))
    _CURRENT_CANVAS = pil
    draw = ImageDraw.Draw(pil, "RGBA")
    horizon_y = 690

    archetype = detect_entity_archetype(script)
    if archetype == "antu_banyu":
        return render_story_frame(t, w, h)

    lang = str(script.get("lang") or "en").lower()
    segs = script.get("segments") or []
    title_win = script.get("title_window")
    active_seg = segs[0] if segs else {"i": 0, "text": "", "vi": "", "speaker": ""}
    for s in segs:
        if float(s.get("start", 0)) <= t <= float(s.get("end", 0)) + 0.6:
            active_seg = s
            break
        if float(s.get("start", 0)) <= t:
            active_seg = s

    idx = int(active_seg.get("i", 0))
    txt_blob = (str(active_seg.get("text") or "") + " " + str(active_seg.get("vi") or "")).lower()
    speaker = str(active_seg.get("speaker") or "").strip()
    explicit_scene = str(active_seg.get("scene") or "").strip()

    # Phân loại bối cảnh theo nội dung câu kể và nhịp câu chuyện
    if explicit_scene:
        scene_kind = explicit_scene
    elif script.get("curio_mode"):
        if idx == 0 or (title_win and (title_win[0] - 0.5 <= t <= title_win[1] + 0.5)):
            scene_kind = "curio_counter"
        elif any(k in txt_blob for k in ("water", "river", "boat", "sea", "sailor", "float", "stream", "thủy", "nước", "thuyền")):
            scene_kind = "curio_water_burial"
        elif any(k in txt_blob for k in ("dig", "grave", "earth", "soil", "coffin", "tomb", "exhum", "đất", "mộ", "huyệt", "cải táng")):
            scene_kind = "curio_grave_ritual"
        elif any(k in txt_blob for k in ("urn", "ash", "cremat", "jar", "bone", "tro cốt", "hỏa táng", "tiểu")):
            scene_kind = "curio_host_urn" if idx % 2 == 0 else "curio_host_altar"
        else:
            curio_cycle = ("curio_host_incense", "curio_host_staff", "curio_host_altar", "curio_host_urn")
            scene_kind = curio_cycle[idx % len(curio_cycle)]
    elif title_win and (title_win[0] - 0.5 <= t <= title_win[1] + 0.5):
        scene_kind = "title_reveal"
    elif any(k in txt_blob for k in ("nhà có tang", "đám tang", "đám ma", "mourning", "funeral", "khăn tang", "quan tài", "coffin")):
        scene_kind = "mourning_house"
    elif any(k in txt_blob for k in ("bàn thờ", "di ảnh", "altar", "portrait", "thắp hương", "nhang", "incense", "cúng")):
        scene_kind = "memorial_altar"
    elif any(k in txt_blob for k in ("tra khảo", "interrogat", "torture", "mổ", "peck", "bắt hồn", "thần trùng", "than trung")):
        scene_kind = "shadow_interrogate" if idx % 2 == 0 else "entity_reveal"
    elif any(k in txt_blob for k in ("nhốt", "giam", "chùa", "cage", "prison", "lock", "trap", "phong ấn", "seal")):
        scene_kind = "soul_cage"
    elif speaker:
        scene_kind = "dialogue_pier"
    elif any(k in txt_blob for k in ("sleep", "bed", "midnight", "room", "window", "floor", "ngủ", "cửa sổ", "nửa đêm", "giường", "phòng")):
        scene_kind = "stilt_room" if idx % 2 == 0 else "room_closeup"
    elif any(k in txt_blob for k in ("street", "city", "road", "town", "neighbor", "phố", "đường", "hàng xóm", "làng", "nhà")):
        scene_kind = "mourning_house" if archetype in ("than_trung", "funeral_butterfly") else ("city_storm" if idx % 2 == 0 else "city_dawn")
    elif any(k in txt_blob for k in ("boat", "river", "ferry", "water", "swim", "drown", "sông", "thuyền", "nước", "chèo")):
        scene_kind = "river_boat"
    elif any(k in txt_blob for k in ("kill", "grab", "blood", "corpse", "dead", "die", "scream", "chết", "xác", "máu", "giết", "hút")):
        scene_kind = "shadow_interrogate" if archetype == "than_trung" else "entity_attack"
    else:
        if archetype in ("than_trung", "funeral_butterfly", "xuong_cuong"):
            cycle = ("mourning_house", "memorial_altar", "shadow_interrogate", "soul_cage", "entity_reveal", "stilt_room")
        else:
            cycle = ("entity_reveal", "village_pier", "entity_lore", "river_boat", "stilt_room", "city_storm")
        scene_kind = cycle[(idx // 2) % len(cycle)]

    if scene_kind in ("mourning_house", "memorial_altar", "shadow_interrogate", "soul_cage"):
        draw_khuatmat_scene(draw, w, h, horizon_y, scene_kind, archetype, t, lang=lang)

    elif scene_kind == "title_reveal":
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 10), (14, 24, 38))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t, deep_mode=True)
        draw_legend_entity(draw, archetype, w // 2, 1580, scale=1.32, pose="rise", t=t, lang=lang)

    elif scene_kind == "dialogue_pier":
        draw_sky_and_horizon(draw, w, h, horizon_y, (5, 8, 16), (22, 34, 50))
        draw_crescent_moon(draw, 220, 560, 38, sky_bg=pil.getpixel((220, 560)))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        px, py = draw_timber_pier(draw, w, 1320, side="right", t=t, with_lantern=True)
        draw_folklore_person(draw, px - 60, py, scale=1.12, tunic=(96, 102, 68), hat="conical", pose="point_right", facing=1, t=t)
        draw_folklore_person(draw, px + 85, py, scale=1.08, tunic=(42, 95, 118), pose="stand", facing=-1, t=t)

    elif scene_kind == "river_boat":
        draw_sky_and_horizon(draw, w, h, horizon_y, (4, 6, 12), (24, 36, 54))
        draw_crescent_moon(draw, 190, 560, 36, sky_bg=pil.getpixel((190, 560)))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        draw_wooden_boat(draw, 380, 1320, scale=1.15, hull_color=(142, 86, 38), has_lantern=True, t=t)
        draw_folklore_person(draw, 285, 1300, scale=0.88, tunic=(88, 96, 64), hat="conical", pose="row_left", facing=1, t=t)
        draw_folklore_person(draw, 470, 1300, scale=0.92, tunic=(42, 95, 118), hat="none", pose="point_right", facing=1, t=t)
        draw_ripples(draw, 780, 1460, 190, t, color=(135, 220, 235))

    elif scene_kind == "village_pier":
        draw_sky_and_horizon(draw, w, h, horizon_y, (6, 8, 16), (34, 32, 52))
        draw_crescent_moon(draw, 210, 555, 38, sky_bg=pil.getpixel((210, 555)))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t)
        px, py = draw_timber_pier(draw, w, 1260, side="right", t=t, with_lantern=True)
        draw_folklore_person(draw, px + 35, py, scale=1.10, tunic=(42, 95, 118), pose="stand", facing=-1, t=t)
        draw_legend_entity(draw, archetype, 310, 1480, scale=0.88, pose="rise", t=t, lang=lang)

    elif scene_kind in ("entity_reveal", "entity_lore"):
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 10), (12, 22, 34))
        draw_stilt_village_horizon(draw, w, horizon_y, t)
        draw_river_water(draw, w, h, horizon_y, t, deep_mode=True)
        draw_legend_entity(draw, archetype, w // 2, 1520, scale=1.40, pose="rise", t=t, lang=lang)

    elif scene_kind == "entity_attack":
        draw_sky_and_horizon(draw, w, h, horizon_y, (4, 4, 10), (24, 14, 24))
        draw_river_water(draw, w, h, horizon_y, t, deep_mode=True)
        draw_legend_entity(draw, archetype, w // 2 - 80, 1440, scale=1.35, pose="embrace", t=t, lang=lang)
        draw_folklore_person(draw, w // 2 + 120, 1650, scale=1.18, tunic=(168, 62, 48), pose="shock", facing=-1, t=t)

    elif scene_kind == "stilt_room":
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 10), (12, 18, 28))
        draw_stilt_room_scene(draw, w, h, horizon_y, closeup=False, t=t)

    elif scene_kind == "room_closeup":
        draw_sky_and_horizon(draw, w, h, horizon_y, (3, 5, 10), (12, 18, 28))
        draw_stilt_room_scene(draw, w, h, horizon_y, closeup=True, t=t)

    elif scene_kind == "city_storm":
        draw_sky_and_horizon(draw, w, h, horizon_y, (4, 6, 12), (22, 30, 44))
        draw_city_street_scene(draw, w, h, horizon_y, mode="storm", t=t)

    elif scene_kind.startswith("curio_"):
        draw_curio_stage(
            draw,
            w,
            h,
            mode=scene_kind[6:],
            t=t,
            scroll_text=str(active_seg.get("text") or script.get("title") or ""),
        )

    else:
        draw_sky_and_horizon(draw, w, h, horizon_y, (8, 12, 20), (38, 48, 64))
        draw_city_street_scene(draw, w, h, horizon_y, mode="dawn_puddle", t=t)

    # Lớp đom đóm ma trơi / tàn hương linh khí
    for k in range(14):
        bx = float((k * 137 + math.sin(t * 0.7 + k) * 36) % w)
        by = float(horizon_y + 40 + ((k * 193 - t * (22 + (k % 5) * 4)) % (h - horizon_y - 60)))
        rad = 3.0 + (k % 3) * 1.5
        alpha_o = int(55 + 45 * math.sin(t * 2.3 + k))
        _ellipse(draw, bx, by, rad * 2.8, rad * 2.8, fill=(240, 190, 95, alpha_o // 4))
        _ellipse(draw, bx, by, rad, rad, fill=(255, 232, 168, alpha_o))

    if not scene_kind.startswith("curio_"):
        for k in range(24):
            rx = int((k * 97 + t * 210) % (w + 120) - 60)
            ry = int((k * 173 + t * 720) % (h - 480) + 480)
            draw.line([(rx, ry), (rx - 16, ry + 56)], fill=(175, 205, 230, 42), width=2)

        for side in (-1, 1):
            base_x = 52 if side == -1 else w - 52
            for blade in range(-3, 4):
                bx0 = base_x + blade * 16
                sway = int(12 * math.sin(t * 1.5 + blade * 0.7) - side * (22 - blade * 5))
                bh = 135 + (abs(blade) % 3) * 40
                draw.line([(bx0, h), (bx0 + sway, h - bh)], fill=(5, 10, 16, 220), width=5)

    return np.asarray(pil, dtype=np.uint8).copy()


def draw_curio_shopkeeper(
    draw: ImageDraw.ImageDraw,
    cx: float,
    cy: float,
    scale: float = 1.0,
    prop: str = "incense",
    t: float = 0.0,
    scroll_text: str = "",
) -> None:
    """Vẽ Chủ Tiệm Tạp Hóa Âm Dương mới: Hồ Linh Bạch Diện (White Fox-Spirit Shopkeeper) đội nón lá cổ,
    với chuyển động sống động: nhịp bước chân, đung đưa thân áo, vẫy đuôi hồ ly, vểnh tai, chớp mắt,
    mấp máy môi thuyết minh, và tay vung gậy trúc / vái nhang / nâng hũ tro cốt / mở chiếu thư.
    """
    ink = (10, 12, 16, 255)
    fur = (242, 238, 230, 255)
    robe = (54, 60, 78, 255)
    robe_dark = (38, 44, 58, 255)
    straw = (206, 182, 122, 255)
    straw_dark = (158, 134, 82, 255)

    # Nhịp di chuyển ngang (pacing/swaying) & nhịp nhún thở rõ nét
    pace_x = math.sin(t * 1.85) * (12.0 if prop == "scroll" else 26.0) * scale
    breath = math.sin(t * 3.8) * 10.5 * scale
    hem_sway = math.cos(t * 2.7) * 16.0 * scale
    cx = cx + pace_x

    # Đuôi hồ ly trắng lớn vẫy nhịp nhàng 2 khớp phía sau áo
    tail_sway = math.sin(t * 3.6) * 38.0 * scale
    tail_lift = math.cos(t * 2.9) * 24.0 * scale
    _poly(
        draw,
        [
            (cx + 38 * scale, cy - 92 * scale + breath * 0.4),
            (cx + 125 * scale + tail_sway * 0.7, cy - 115 * scale + tail_lift * 0.5),
            (cx + 178 * scale + tail_sway, cy - 68 * scale + tail_lift),
            (cx + 132 * scale + tail_sway * 0.6, cy - 38 * scale + tail_lift * 0.4),
            (cx + 76 * scale, cy - 52 * scale),
        ],
        fill=fur,
        outline=ink,
        width=4,
    )
    # Chóp đuôi điểm sắc đỏ hồ linh
    _ellipse(
        draw,
        cx + 162 * scale + tail_sway * 0.9,
        cy - 64 * scale + tail_lift * 0.85,
        16 * scale,
        12 * scale,
        fill=(192, 58, 52, 225),
    )

    # Hai chân hồ linh bước nhún dưới tà áo (nếu không đứng sau bàn quầy)
    if prop != "scroll":
        for side in (-1, 1):
            phase_s = 0.0 if side == -1 else math.pi
            step_up = max(0.0, math.sin(t * 3.7 + phase_s)) * 18.0 * scale
            step_x = math.cos(t * 3.7 + phase_s) * 11.0 * scale
            lx = cx + side * 52 * scale + step_x
            ly_foot = cy - step_up
            _poly(
                draw,
                [
                    (lx - 18 * scale, cy - 95 * scale),
                    (lx + 18 * scale, cy - 95 * scale),
                    (lx + 24 * scale, ly_foot - 12 * scale),
                    (lx + 38 * scale, ly_foot),
                    (lx - 22 * scale, ly_foot),
                ],
                fill=fur,
                outline=ink,
                width=4,
            )

    # Thân áo ngũ thân dài (tunic) đung đưa theo nhịp bước
    _poly(
        draw,
        [
            (cx - 88 * scale, cy - 355 * scale + breath),
            (cx + 88 * scale, cy - 355 * scale + breath),
            (cx + 112 * scale + hem_sway, cy - 38 * scale),
            (cx - 112 * scale + hem_sway, cy - 38 * scale),
        ],
        fill=robe,
        outline=ink,
        width=5,
    )
    # Đường vạt áo chữ Y cổ truyền
    draw.line(
        [
            (cx - 28 * scale, cy - 352 * scale + breath),
            (cx + 46 * scale, cy - 285 * scale + breath),
            (cx + 42 * scale + hem_sway * 0.7, cy - 42 * scale),
        ],
        fill=ink,
        width=4,
    )

    # Đầu Hồ Linh Bạch Diện nghiêng gật biểu cảm khi kể chuyện
    head_ox = math.sin(t * 2.4) * 10.0 * scale
    head_oy = math.cos(t * 3.8) * 7.5 * scale
    h_cx = cx + head_ox
    h_cy = cy - 418 * scale + breath + head_oy

    # Hai tai hồ ly nhọn cử động / vểnh nhịp nhàng
    for side in (-1, 1):
        ear_twitch = math.sin(t * (4.8 if side == -1 else 5.4) + side) * 13.0 * scale
        _poly(
            draw,
            [
                (h_cx + side * 42 * scale, h_cy - 35 * scale),
                (h_cx + side * 86 * scale + ear_twitch, h_cy - 110 * scale + abs(ear_twitch) * 0.4),
                (h_cx + side * 18 * scale, h_cy - 68 * scale),
            ],
            fill=fur,
            outline=ink,
            width=4,
        )
        _poly(
            draw,
            [
                (h_cx + side * 45 * scale, h_cy - 44 * scale),
                (h_cx + side * 74 * scale + ear_twitch * 0.85, h_cy - 95 * scale + abs(ear_twitch) * 0.3),
                (h_cx + side * 28 * scale, h_cy - 64 * scale),
            ],
            fill=(188, 68, 62, 220),
        )

    # Khuôn mặt hồ linh thon nhọn
    _poly(
        draw,
        [
            (h_cx - 62 * scale, h_cy - 42 * scale),
            (h_cx + 62 * scale, h_cy - 42 * scale),
            (h_cx + 48 * scale, h_cy + 26 * scale),
            (h_cx, h_cy + 68 * scale),
            (h_cx - 48 * scale, h_cy + 26 * scale),
        ],
        fill=fur,
        outline=ink,
        width=4,
    )
    # Vân đỏ khoé mắt hồ linh + đôi mắt đỏ hổ phách đảo mắt & chớp tự nhiên
    blink = (t % 2.8) < 0.14
    gaze_x = math.sin(t * 2.1) * 4.5 * scale
    for side in (-1, 1):
        ex = h_cx + side * 28 * scale
        ey = h_cy - 4 * scale
        draw.line([(ex + side * 8 * scale, ey - 8 * scale), (ex + side * 24 * scale, ey - 18 * scale)], fill=(195, 38, 38, 235), width=4)
        if blink:
            draw.line([(ex - 13 * scale, ey), (ex + 13 * scale, ey)], fill=ink, width=4)
        else:
            _ellipse(draw, ex, ey, 13 * scale, 8.5 * scale, fill=(245, 240, 230, 255), outline=ink, width=3)
            _ellipse(draw, ex + gaze_x, ey, 6 * scale, 6 * scale, fill=(185, 36, 32, 255))
            _ellipse(draw, ex + gaze_x - 2 * scale, ey - 2 * scale, 2.2 * scale, 2.2 * scale, fill=(255, 220, 180, 255))
    # Chóp mũi đen & miệng mấp máy kể chuyện (lip-sync)
    _ellipse(draw, h_cx, h_cy + 38 * scale, 10 * scale, 7 * scale, fill=ink)
    mouth_open = (2.5 + 5.5 * abs(math.sin(t * 9.5)) * (0.4 + 0.6 * abs(math.cos(t * 3.1)))) * scale
    _ellipse(draw, h_cx, h_cy + 53 * scale, 8.5 * scale, mouth_open, fill=(142, 32, 32, 255), outline=ink, width=2)

    # Nón lá cổ đan nan tre đội trên đầu (nghiêng nhẹ theo đầu)
    hat_tilt = math.sin(t * 2.4) * 8.0 * scale
    hat_top = (h_cx + hat_tilt * 0.6, h_cy - 155 * scale)
    hat_l = (h_cx - 165 * scale, h_cy - 22 * scale - hat_tilt * 0.4)
    hat_r = (h_cx + 165 * scale, h_cy - 22 * scale + hat_tilt * 0.4)
    _poly(draw, [hat_top, hat_r, hat_l], fill=straw, outline=ink, width=5)
    for r_frac in (0.35, 0.65, 0.88):
        ly = hat_top[1] + (hat_l[1] - hat_top[1]) * r_frac
        hw = 165 * scale * r_frac
        draw.arc((h_cx - hw, ly - 14 * scale, h_cx + hw, ly + 14 * scale), start=0, end=180, fill=straw_dark, width=3)
    for spoke in (-0.7, -0.35, 0.0, 0.35, 0.7):
        draw.line([hat_top, (h_cx + spoke * 160 * scale, (hat_l[1] + hat_r[1]) * 0.5)], fill=straw_dark, width=2)

    # Tay và đạo cụ chuyển động mạnh theo từng slide
    if prop == "scroll":
        # Cuộn chiếu thư mở rộng và nhấp nhô theo nhịp tay chủ tiệm
        sc_bob = math.sin(t * 3.2) * 14.0 * scale
        sc_sway = math.cos(t * 2.3) * 10.0 * scale
        sx0, sy0 = int(cx - 178 * scale + sc_sway), int(cy - 325 * scale + breath + sc_bob)
        sx1, sy1 = int(cx + 178 * scale + sc_sway), int(cy - 115 * scale + breath + sc_bob)
        draw.rectangle((sx0 - 18, sy0 - 14, sx1 + 18, sy0 + 8), fill=(116, 76, 36, 255), outline=ink, width=4)
        draw.rectangle((sx0 - 18, sy1 - 8, sx1 + 18, sy1 + 14), fill=(116, 76, 36, 255), outline=ink, width=4)
        draw.rectangle((sx0, sy0, sx1, sy1), fill=(228, 198, 134, 255), outline=ink, width=4)
        draw.rectangle((sx0 + 10, sy0 + 10, sx1 - 10, sy1 - 10), outline=(168, 128, 68, 220), width=2)
        for side in (-1, 1):
            _ellipse(draw, (sx0 if side == -1 else sx1), (sy0 + sy1) * 0.5, 18 * scale, 22 * scale, fill=fur, outline=ink, width=4)
        if scroll_text:
            from pathlib import Path
            from PIL import ImageFont
            f_sc = ImageFont.load_default()
            for fp in (
                "/System/Library/Fonts/AppleSDGothicNeo.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
                "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
                "/System/Library/Fonts/HelveticaNeue.ttc",
                "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
            ):
                if Path(fp).is_file():
                    try:
                        idx = 6 if "AppleSDGothicNeo" in fp else (4 if "HelveticaNeue" in fp else 0)
                        f_sc = ImageFont.truetype(fp, 27, index=idx) if fp.endswith(".ttc") else ImageFont.truetype(fp, 27)
                        break
                    except Exception:
                        pass
            s_clean = " ".join(scroll_text.strip().split())
            lines_s: List[str] = []
            max_sw = (sx1 - sx0) - 36
            has_cjk_scroll = sum(1 for ch in s_clean if ord(ch) > 0x3000) > 5 and s_clean.count(" ") < 3
            if has_cjk_scroll:
                cur_s = ""
                for ch in s_clean:
                    test_s = cur_s + ch
                    bb = draw.textbbox((0, 0), test_s, font=f_sc)
                    if bb[2] - bb[0] <= max_sw or not cur_s:
                        cur_s = test_s
                    else:
                        lines_s.append(cur_s)
                        cur_s = ch
                if cur_s:
                    lines_s.append(cur_s)
            else:
                words = s_clean.split()
                cur_s = ""
                for w_tok in words:
                    test_s = (cur_s + " " + w_tok).strip()
                    bb = draw.textbbox((0, 0), test_s, font=f_sc)
                    if bb[2] - bb[0] <= max_sw or not cur_s:
                        cur_s = test_s
                    else:
                        lines_s.append(cur_s)
                        cur_s = w_tok
                if cur_s:
                    lines_s.append(cur_s)
            lines_s = lines_s[:4]
            lh = 35
            ty_start = (sy0 + sy1) // 2 - (len(lines_s) * lh) // 2
            for li, ln in enumerate(lines_s):
                bb = draw.textbbox((0, 0), ln, font=f_sc)
                tx = (sx0 + sx1 - (bb[2] - bb[0])) // 2
                ty = ty_start + li * lh
                col = (158, 28, 24, 255) if li >= len(lines_s) - 2 else (24, 18, 14, 255)
                draw.text((tx, ty), ln, font=f_sc, fill=col)

    elif prop == "incense":
        # Hai tay chắp trước ngực vái nhang lên xuống nhịp nhàng + khói nhang cuộn bay
        pray_y = math.sin(t * 3.4) * 28.0 * scale
        pray_x = math.cos(t * 2.1) * 14.0 * scale
        hx_c = cx + pray_x
        hy_c = cy - 245 * scale + breath + pray_y
        for side in (-1, 1):
            _poly(
                draw,
                [
                    (cx + side * 86 * scale, cy - 335 * scale + breath),
                    (cx + side * 116 * scale + pray_x * 0.4, cy - 235 * scale + breath + pray_y * 0.5),
                    (hx_c + side * 22 * scale, hy_c + 30 * scale),
                    (hx_c + side * 14 * scale, hy_c - 20 * scale),
                ],
                fill=robe_dark,
                outline=ink,
                width=4,
            )
        _ellipse(draw, hx_c, hy_c, 19 * scale, 27 * scale, fill=fur, outline=ink, width=4)
        # Nén nhang + đốm lửa đỏ rực + khói trắng uốn lượn dày
        ix0, iy0 = hx_c, hy_c - 20 * scale
        ix1, iy1 = hx_c + pray_x * 0.45, hy_c - 122 * scale
        draw.line([(ix0, iy0), (ix1, iy1)], fill=(186, 146, 78, 255), width=4)
        _ellipse(draw, ix1, iy1, (5.5 + 1.5 * math.sin(t * 9.0)) * scale, (5.5 + 1.5 * math.sin(t * 9.0)) * scale, fill=(255, 82, 38, 255))
        for k in range(22):
            frac = k / 21.0
            sx = ix1 + math.sin(t * 3.4 + frac * 5.5) * (26 * frac) * scale
            sy = iy1 - frac * 145 * scale
            _ellipse(draw, sx, sy, (4 + 6 * frac) * scale, (4 + 6 * frac) * scale, fill=(235, 238, 242, int(175 * (1.0 - frac * 0.68))))

    elif prop == "urn":
        # Hai tay nâng & đung đưa hũ tro cốt ngọc bích kèm đốm linh quang bay lên
        urn_lift = math.sin(t * 3.0) * 24.0 * scale
        urn_sway = math.cos(t * 2.2) * 14.0 * scale
        ux = cx + urn_sway
        uy = cy - 248 * scale + breath + urn_lift
        _ellipse(draw, ux, uy, 50 * scale, 56 * scale, fill=(212, 224, 206, 255), outline=ink, width=4)
        _ellipse(draw, ux, uy - 48 * scale, 28 * scale, 11 * scale, fill=(188, 202, 182, 255), outline=ink, width=4)
        for side in (-1, 1):
            _poly(
                draw,
                [
                    (cx + side * 86 * scale, cy - 335 * scale + breath),
                    (cx + side * 112 * scale + urn_sway * 0.4, uy + 12 * scale),
                    (ux + side * 32 * scale, uy + 28 * scale),
                    (ux + side * 26 * scale, uy - 12 * scale),
                ],
                fill=robe_dark,
                outline=ink,
                width=4,
            )
            _ellipse(draw, ux + side * 28 * scale, uy + 8 * scale, 16 * scale, 14 * scale, fill=fur, outline=ink, width=3)
        # Linh quang ngọc bích bay lên từ hũ
        for k in range(6):
            frac = ((t * 0.65 + k * 0.17) % 1.0)
            ox = ux + math.sin(t * 3.0 + k * 1.4) * 32 * scale
            oy = uy - 55 * scale - frac * 115 * scale
            _ellipse(draw, ox, oy, (6 - 3 * frac) * scale, (6 - 3 * frac) * scale, fill=(185, 245, 215, int(190 * (1.0 - frac))))

    elif prop == "staff_point":
        # Tay phải chống gậy trúc gõ nhịp, tay trái vung rộng thuyết giảng sống động
        staff_tap = max(0.0, math.sin(t * 3.4)) * 22.0 * scale
        st_x = cx + 18 * scale + math.cos(t * 1.9) * 8.0 * scale
        draw.line([(st_x, cy - 235 * scale + breath - staff_tap), (st_x, cy - staff_tap)], fill=(196, 174, 118, 255), width=int(10 * scale))
        for joint_y in (80, 145, 205):
            jy = cy - joint_y * scale - staff_tap
            draw.line([(st_x - 7 * scale, jy), (st_x + 7 * scale, jy)], fill=(128, 108, 64, 255), width=3)
        _ellipse(draw, st_x, cy - 220 * scale + breath - staff_tap, 18 * scale, 14 * scale, fill=fur, outline=ink, width=4)

        # Tay trái vung rộng chỉ dẫn theo nhịp nói
        wave_x = math.sin(t * 4.2) * 36.0 * scale
        wave_y = math.cos(t * 3.6) * 34.0 * scale
        hx_l = cx - 142 * scale + wave_x
        hy_l = cy - 338 * scale + breath + wave_y
        _poly(
            draw,
            [
                (cx - 82 * scale, cy - 332 * scale + breath),
                (hx_l - 12 * scale, hy_l + 62 * scale),
                (hx_l + 10 * scale, hy_l + 4 * scale),
                (cx - 72 * scale, cy - 292 * scale + breath),
            ],
            fill=robe_dark,
            outline=ink,
            width=4,
        )
        _ellipse(draw, hx_l, hy_l, 17 * scale, 17 * scale, fill=fur, outline=ink, width=4)


def draw_curio_stage(
    draw: ImageDraw.ImageDraw,
    w: int,
    h: int,
    mode: str = "counter",
    t: float = 0.0,
    scroll_text: str = "",
) -> None:
    """Vẽ trọn bộ bối cảnh Tiệm Tạp Hóa Âm Dương (@taphoaamduong) bằng đồ họa 2D sống động."""
    ink = (10, 12, 16, 255)
    # Tường khói xám nâu đặc trưng với làn khói trôi liên tục
    draw.rectangle((0, 0, w, h), fill=(76, 68, 62, 255))
    for k in range(14):
        sx = int((k * 173 + t * (28 + (k % 3) * 9) + math.sin(t * 0.8 + k) * 45) % (w + 240) - 120)
        sy = int((k * 211 + math.cos(t * 0.6 + k) * 22) % (h - 300) + 120)
        _ellipse(draw, sx, sy, 145 + (k % 4) * 45, 95 + (k % 3) * 35, fill=(58, 50, 44, 72))

    if mode == "counter":
        # Tủ gỗ thuốc Bắc / cổ vật phía sau (3 tầng ngăn kéo)
        draw.rectangle((0, 48, w, 740), fill=(58, 42, 28, 255), outline=ink, width=6)
        for row in range(3):
            ry0 = 64 + row * 220
            ry1 = ry0 + 198
            for col in range(5):
                cx0 = 24 + col * 208
                cx1 = cx0 + 192
                draw.rectangle((cx0, ry0, cx1, ry1), fill=(72, 52, 34, 255), outline=ink, width=5)
                draw.rectangle((cx0 + 84, (ry0 + ry1) // 2 - 22, cx0 + 108, (ry0 + ry1) // 2 + 22), fill=(198, 146, 42, 255), outline=ink, width=3)

        # Biển hiệu gỗ [ YIN-YANG CURIO SHOP ] đung đưa nhẹ
        sign_bob = int(math.sin(t * 2.2) * 4)
        px0, py0, px1, py1 = 148, 500 + sign_bob, w - 148, 588 + sign_bob
        draw.rectangle((px0, py0, px1, py1), fill=(86, 54, 28, 255), outline=(214, 168, 72, 255), width=4)
        draw.rectangle((px0 + 8, py0 + 8, px1 - 8, py1 - 8), outline=ink, width=2)
        from pathlib import Path
        from PIL import ImageFont
        f_pl = ImageFont.load_default()
        for fp in (
            "/System/Library/Fonts/HelveticaNeue.ttc",
            "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        ):
            if Path(fp).is_file():
                try:
                    f_pl = ImageFont.truetype(fp, 38, index=4) if fp.endswith(".ttc") else ImageFont.truetype(fp, 38)
                    break
                except Exception:
                    pass
        shop_lbl = "[ YIN-YANG CURIO SHOP ]"
        bb = draw.textbbox((0, 0), shop_lbl, font=f_pl)
        draw.text(((w - (bb[2] - bb[0])) // 2, py0 + (py1 - py0 - (bb[3] - bb[1])) // 2 - 4), shop_lbl, font=f_pl, fill=(248, 244, 232, 255))

        # Chủ tiệm đứng sau quầy cầm cuộn chiếu thư
        draw_curio_shopkeeper(draw, w // 2, 1380, scale=1.18, prop="scroll", t=t, scroll_text=scroll_text)

        # Mặt bàn quầy gỗ tiền cảnh
        draw.rectangle((0, 1260, w, h), fill=(68, 48, 32, 255), outline=ink, width=6)
        draw.rectangle((0, 1260, w, 1308), fill=(88, 64, 42, 255), outline=ink, width=5)

        # Bát hương vàng bên trái + 3 nén nhang cháy khói cuộn
        bx, by = 118, 1215
        _ellipse(draw, bx, by, 72, 48, fill=(196, 148, 38, 255), outline=ink, width=5)
        draw.rectangle((bx - 52, by + 36, bx + 52, by + 58), fill=(168, 122, 28, 255), outline=ink, width=4)
        for dx in (-22, 0, 22):
            draw.line([(bx + dx, by - 25), (bx + dx * 1.3, by - 145)], fill=(178, 132, 74, 255), width=5)
            _ellipse(draw, bx + dx * 1.3, by - 145, 5.5, 5.5, fill=(255, 82, 38, 255))
            for k in range(16):
                frac = k / 15.0
                wx = bx + dx * 1.3 + math.sin(t * 3.2 + frac * 5.0 + dx) * 22 * frac
                wy = by - 145 - frac * 135
                _ellipse(draw, wx, wy, 4 + 5 * frac, 4 + 5 * frac, fill=(235, 238, 242, int(155 * (1.0 - frac * 0.65))))

        # Gương Bát Quái Âm Dương bên phải (xoay nhẹ vòng thái cực)
        gx, gy = w - 125, 1175
        oct_pts = []
        for a_idx in range(8):
            ang = math.pi / 8 + a_idx * (math.pi / 4)
            oct_pts.append((gx + math.cos(ang) * 86, gy + math.sin(ang) * 86))
        _poly(draw, oct_pts, fill=(198, 152, 42, 255), outline=ink, width=5)
        _ellipse(draw, gx, gy, 38, 38, fill=(242, 240, 232, 255), outline=ink, width=4)
        rot_deg = int((t * 36.0) % 360)
        draw.pieslice((gx - 38, gy - 38, gx + 38, gy + 38), start=90 + rot_deg, end=270 + rot_deg, fill=ink)
        rad_ang = math.radians(rot_deg)
        ox_y = math.sin(rad_ang) * 19
        oy_y = -math.cos(rad_ang) * 19
        _ellipse(draw, gx + ox_y, gy + oy_y, 19, 19, fill=ink)
        _ellipse(draw, gx - ox_y, gy - oy_y, 19, 19, fill=(242, 240, 232, 255))
        _ellipse(draw, gx + ox_y, gy + oy_y, 6, 6, fill=(242, 240, 232, 255))
        _ellipse(draw, gx - ox_y, gy - oy_y, 6, 6, fill=ink)
        return

    if mode == "grave_ritual":
        # Đồng cỏ đêm sương mù + 2 nhân vật đào huyệt & dịch nắp ván gỗ động
        draw.rectangle((0, 0, w, h), fill=(52, 78, 36, 255))
        # Cỏ đêm đung đưa xung quanh gò đất
        for g_idx in range(18):
            gx0 = 70 + g_idx * 56
            gy0 = 1080 if g_idx % 2 == 0 else 1680
            g_sway = math.sin(t * 2.8 + g_idx) * 14
            draw.line([(gx0, gy0), (gx0 + g_sway, gy0 - 48)], fill=(36, 58, 24, 220), width=4)

        _ellipse(draw, w // 2, 1340, 420, 340, fill=(138, 104, 62, 255))
        # Huyệt đất & nắp ván gỗ đang được nâng/dịch chuyển
        _poly(
            draw,
            [(180, 1340), (490, 1280), (740, 1580), (420, 1650)],
            fill=(72, 52, 34, 255),
            outline=ink,
            width=4,
        )
        plank_shift = math.sin(t * 2.6) * 18.0
        _poly(
            draw,
            [
                (210 + plank_shift, 1140 - abs(plank_shift) * 0.4),
                (320 + plank_shift, 1160 - abs(plank_shift) * 0.4),
                (560 + plank_shift * 0.6, 1490),
                (440 + plank_shift * 0.6, 1490),
            ],
            fill=(82, 68, 54, 255),
            outline=ink,
            width=4,
        )
        # Người bên trái chỉ đạo & kéo ván, người bên phải cầm xẻng xúc đất liên tục
        draw_folklore_person(draw, 255, 1345, scale=1.08, tunic=(98, 112, 56), hat="headband", pose="point_right", facing=1, t=t)
        draw_folklore_person(draw, 610, 1295, scale=1.14, tunic=(78, 96, 114), hat="conical", pose="dig", facing=-1, t=t)
        # Các hạt đất văng lên theo nhịp xẻng đào
        dig_phase = max(0.0, math.sin(t * 3.8 + 610 * 0.017))
        if dig_phase > 0.15:
            for d_i in range(6):
                dx = 465 - d_i * 18 - dig_phase * 35
                dy = 1335 - math.sin(dig_phase * math.pi) * (45 + d_i * 12) + d_i * 6
                _ellipse(draw, dx, dy, 6, 5, fill=(106, 76, 42, 230), outline=ink, width=1)
        return

    if mode == "water_burial":
        # Mặt sông gợn sóng + thuyền lướt trên sông + người chèo thuyền + bèo lục bình trôi
        draw.rectangle((0, 0, w, 1080), fill=(92, 96, 92, 255))
        draw.rectangle((0, 1080, w, h), fill=(112, 118, 114, 255))
        boat_x = w // 2 + math.sin(t * 0.95) * 95.0
        boat_y = 1220 + math.sin(t * 2.6) * 12.0
        draw_ripples(draw, boat_x, boat_y + 42, 290, t, color=(155, 168, 162))
        draw_wooden_boat(draw, boat_x, boat_y, scale=1.45, hull_color=(58, 88, 118), has_lantern=False, t=t)
        draw_folklore_person(draw, boat_x, boat_y - 10, scale=1.18, tunic=(54, 88, 132), hat="headband", pose="paddle", facing=1, t=t)
        # Các cụm bèo lục bình xanh trôi ngang qua mặt nước
        for lx, ly, ls in [(210, 1420, 1.1), (430, 1390, 0.85), (820, 1470, 1.25), (690, 1680, 0.95)]:
            drift_x = ((lx + t * 48.0 * ls) % (w + 160)) - 80
            drift_y = ly + math.sin(t * 2.4 + lx * 0.02) * 14
            for dx, dy in [(-28, 8), (28, 10), (0, -18), (-12, 22), (18, 20)]:
                _ellipse(draw, drift_x + dx * ls, drift_y + dy * ls, 34 * ls, 24 * ls, fill=(86, 118, 52, 255), outline=ink, width=4)
        return

    # Nền đất vàng nâu bên dưới cho các cảnh Chủ Tiệm thuyết giảng
    draw.rectangle((0, 1520, w, h), fill=(168, 138, 98, 255))
    for k in range(8):
        px_stone = (110 + k * 125 + int(math.sin(t * 0.5) * 10)) % w
        _ellipse(draw, px_stone, 1560 + (k % 3) * 45, 36, 12, fill=(142, 114, 76, 180))

    if mode == "host_altar":
        draw_curio_shopkeeper(draw, 265, 1545, scale=1.02, prop="staff_point", t=t)
        # Bàn thờ nhỏ ở giữa (2 bát cơm trắng + bát nhang tỏa khói + đĩa lễ)
        draw.rectangle((450, 1445, 635, 1472), fill=(116, 78, 32, 255), outline=ink, width=4)
        draw.rectangle((455, 1472, 472, 1585), fill=(96, 62, 24, 255), outline=ink, width=4)
        draw.rectangle((618, 1472, 635, 1585), fill=(96, 62, 24, 255), outline=ink, width=4)
        _ellipse(draw, 542, 1422, 28, 24, fill=(238, 238, 242, 255), outline=ink, width=3)
        for bx in (490, 595):
            _ellipse(draw, bx, 1432, 22, 16, fill=(238, 238, 242, 255), outline=ink, width=3)
        # Khói hương từ bàn thờ bay lên
        for k in range(12):
            frac = k / 11.0
            sx = 542 + math.sin(t * 3.0 + frac * 5.0) * 18 * frac
            sy = 1400 - frac * 115
            _ellipse(draw, sx, sy, 3 + 4 * frac, 3 + 4 * frac, fill=(235, 238, 242, int(150 * (1.0 - frac * 0.7))))
        # Người phụ nữ mặc áo tím chắp tay vái lạy nhịp nhàng bên chum sành
        draw_folklore_person(draw, 825, 1545, scale=1.04, tunic=(132, 108, 138), hat="shawl", pose="bow", facing=-1, t=t)
        _ellipse(draw, 695, 1485, 62, 76, fill=(78, 56, 38, 255), outline=ink, width=4)
    elif mode == "host_urn":
        draw_curio_shopkeeper(draw, w // 2, 1560, scale=1.08, prop="urn", t=t)
    elif mode == "host_staff":
        draw_curio_shopkeeper(draw, w // 2, 1560, scale=1.08, prop="staff_point", t=t)
    else:
        draw_curio_shopkeeper(draw, w // 2, 1560, scale=1.08, prop="incense", t=t)




