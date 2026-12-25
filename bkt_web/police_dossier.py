"""Công thức edit Police Dossier (Hồ Sơ Vụ Án / Bodycam Breakdown) cho kênh POLICE_DE & POLICE_GB.

Tái sử dụng lõi CV/FFmpeg/TTS/Captions từ `dashcam_forensic.py` để giữ code gọn, ổn định:
  - Dải đèn cảnh sát Đỏ/Xanh Navy trên nền hồ sơ tối (#080D18), thanh tiến trình 3 chương (KONTROLLE -> ESKALATION -> KONSEQUENZ).
  - Cắt gọn logo đài truyền hình (SAT.1 / WDR / ITV / Joyn) + khoá điểm lật kèo (Gemini Vision hoặc CV fallback).
  - Thẻ luật hình sự / hành chính thật (StGB / StVG / OWiG cho DE; PACE / Road Traffic Act / Public Order Act cho GB).
  - CHƯA BKT dựng 1 vụ (~26-34s) + Outro bình chọn JA/NEIN (YES/NO); BKT (>=60s) tự nối 2 vụ (>=62s).
"""
from __future__ import annotations

import json
import os
import re
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFont, ImageOps

from bkt_web import dashcam_forensic as df

W, H, FPS, SR = df.W, df.H, df.FPS, df.SR
WHITE = df.WHITE
MUTED = df.MUTED
# Full-width edge-to-edge Bodycam/CCTV viewport (hoàn toàn khác thẻ bo góc của dashcam/doku/auto)
FEED_BOX = (0, 448, 1080, 760)
COLD_BOX = (0, 448, 1080, 810)

# 10 bảng màu Tactical riêng cho từng tài khoản (chọn cố định theo channel_id -> mỗi acc 1 màu đồng nhất!)
POLICE_THEMES: List[Dict[str, Any]] = [
    {"name": "polizei_blue", "bg": (8, 13, 24), "panel": (14, 22, 38, 246), "a1": (239, 68, 68, 255), "a2": (59, 130, 246, 255), "hi": (250, 204, 21, 255), "fg": (248, 250, 252, 255), "mut": (156, 174, 202, 255), "cam": "BODYCAM-01"},
    {"name": "sek_amber", "bg": (16, 18, 20), "panel": (26, 29, 34, 246), "a1": (245, 158, 11, 255), "a2": (239, 68, 68, 255), "hi": (253, 224, 71, 255), "fg": (248, 248, 246, 255), "mut": (168, 173, 182, 255), "cam": "SEK-CAM"},
    {"name": "kripo_cyan", "bg": (9, 20, 28), "panel": (14, 30, 42, 246), "a1": (6, 182, 212, 255), "a2": (244, 63, 94, 255), "hi": (103, 232, 249, 255), "fg": (242, 250, 255, 255), "mut": (148, 184, 202, 255), "cam": "KRIPO-LOG"},
    {"name": "bka_emerald", "bg": (10, 22, 18), "panel": (16, 34, 28, 246), "a1": (16, 185, 129, 255), "a2": (245, 158, 11, 255), "hi": (110, 231, 183, 255), "fg": (242, 252, 248, 255), "mut": (150, 186, 172, 255), "cam": "STREIFE-HD"},
    {"name": "nightops_crimson", "bg": (18, 11, 14), "panel": (30, 18, 22, 246), "a1": (225, 29, 72, 255), "a2": (248, 250, 252, 255), "hi": (251, 191, 36, 255), "fg": (255, 246, 248, 255), "mut": (190, 162, 170, 255), "cam": "CCTV-LIVE"},
    {"name": "autobahn_orange", "bg": (18, 17, 22), "panel": (28, 27, 36, 246), "a1": (249, 115, 22, 255), "a2": (56, 189, 248, 255), "hi": (253, 186, 116, 255), "fg": (250, 250, 252, 255), "mut": (172, 174, 188, 255), "cam": "EINSATZ-24"},
    {"name": "zoll_teal", "bg": (8, 22, 26), "panel": (14, 34, 40, 246), "a1": (20, 184, 166, 255), "a2": (251, 146, 60, 255), "hi": (94, 234, 212, 255), "fg": (242, 252, 252, 255), "mut": (148, 184, 188, 255), "cam": "ZOLL-CAM"},
    {"name": "forensic_violet", "bg": (17, 13, 28), "panel": (28, 22, 44, 246), "a1": (168, 85, 247, 255), "a2": (250, 204, 21, 255), "hi": (216, 180, 254, 255), "fg": (250, 246, 255, 255), "mut": (178, 166, 202, 255), "cam": "AKTE-LIVE"},
    {"name": "soko_lime", "bg": (14, 19, 14), "panel": (22, 30, 22, 246), "a1": (132, 204, 22, 255), "a2": (239, 68, 68, 255), "hi": (217, 249, 157, 255), "fg": (246, 252, 242, 255), "mut": (162, 180, 158, 255), "cam": "SOKO-UNIT"},
    {"name": "casefile_steel", "bg": (236, 240, 246), "panel": (255, 255, 255, 250), "a1": (29, 78, 216, 255), "a2": (220, 38, 38, 255), "hi": (180, 83, 9, 255), "fg": (15, 23, 42, 255), "mut": (71, 85, 105, 255), "cam": "LEITSTELLE"},
]


def pick_theme(channel_id: int = 0) -> Dict[str, Any]:
    return POLICE_THEMES[abs(int(channel_id or 0)) % len(POLICE_THEMES)]


def _mono_font(size: int) -> ImageFont.FreeTypeFont:
    for p in (
        "C:/Windows/Fonts/consolab.ttf",
        "C:/Windows/Fonts/courbd.ttf",
        "/System/Library/Fonts/Supplemental/Courier New Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
    ):
        if Path(p).is_file():
            return ImageFont.truetype(p, size)
    return df._font(True, size)

_UI = {
    "de": {
        "cold_pill": "CASE FILE  •  EINSATZ DE",
        "cold_h1": "EIN SATZ — DANN ESKALIERT ES!",
        "cold_sub": "Was die Polizei gleich entdeckt...",
        "cold_frz1": "BEWEIS-AUFNAHME GESTOPPT",
        "cold_frz2": "WIE KAM ES ZU DIESEM EINSATZ?",
        "setup_pill": "AKTE 0{n}  •  POLIZEI DE",
        "chapters": ("01 KONTROLLE", "02 ESKALATION", "03 KONSEQUENZ"),
        "setup_sub0": "Die Kontrolle beginnt scheinbar harmlos...",
        "setup_sub1": "VERDACHT: Die Lage kippt in Sekunden!",
        "radar_tag": "VERDACHT!",
        "setup_msg0": "Polizeieinsatz • Chronologische Auswertung",
        "setup_msg1": "GENAU HINSEHEN: Hier verliert jemand die Nerven!",
        "rep_pill": "AKTE 0{n}  •  BEWEIS-ZOOM",
        "rep_st_hi": "ESKALATION!",
        "rep_st_lo": "BEWEIS",
        "rep_steps": {1: "DIE AUSGANGSSITUATION", 2: "DER ENTSCHEIDENDE FEHLER", 3: "HIER KIPPT DER EINSATZ!"},
        "rep_zoom": "EVIDENCE ZOOM {z:.1f}x",
        "rule_pill": "AKTE 0{n}  •  RECHTSLAGE DE",
        "rule_h1": "GERECHTFERTIGT ODER ZU HART?",
        "rule_sub": "Einschätzung nach deutschem Recht",
        "tr_pill": "AKTE 01 WAR ERST DER ANFANG",
        "tr_h1": "ABER WARTE AUF FALL 2!",
        "tr_sub": "NOCH HEFTIGER  •  NOCH DREISTER",
        "tr_prev": "NÄCHSTE AKTE: {hl}",
        "tr_frz1": "AKTE 02 WIRD GEÖFFNET...",
        "tr_frz2": "WER ÜBERTREIBT HIER WIRKLICH?",
        "out_pill": "DEIN URTEIL  •  FALL-CHECK",
        "out_c1": "1  •  AKTE 01",
        "out_c2": "2  •  AKTE 02",
        "out_2h1": "WELCHER FALL WAR KRASSER?",
        "out_2sub": "AKTE 1   vs   AKTE 2",
        "out_2cta": "SCHREIB  1  ODER  2",
        "out_1h1": "WAR DER EINSATZ GERECHTFERTIGT?",
        "out_1sub": "DEINE MEINUNG ZÄHLT",
        "out_1cta": "SCHREIB  JA  ODER  NEIN",
        "out_bot": "IN DIE KOMMENTARE!",
        "tts_hook": "Ein falscher Moment, und die Kontrolle eskaliert komplett. Schau genau hin.",
        "tts_trans": "Das war erst Akte eins. Warte ab, wie dreist Fall zwei gleich wird.",
        "tts_out2": "Akte eins oder Akte zwei. Welcher Einsatz war heftiger? Schreib eins oder zwei in die Kommentare.",
        "tts_out1": "War das Vorgehen der Polizei hier gerechtfertigt? Schreib Ja oder Nein in die Kommentare.",
    },
    "en": {
        "cold_pill": "CASE FILE  •  UK 999",
        "cold_h1": "ONE MISTAKE — THEN CUFFS!",
        "cold_sub": "Watch what officers uncover next...",
        "cold_frz1": "EVIDENCE TAPE PAUSED",
        "cold_frz2": "HOW DID THIS STOP ESCALATE?",
        "setup_pill": "FILE 0{n}  •  UK POLICE",
        "chapters": ("01 STOP", "02 ESCALATION", "03 OUTCOME"),
        "setup_sub0": "The stop begins calm — until one detail slips...",
        "setup_sub1": "RED FLAG: Things escalate in seconds!",
        "radar_tag": "RED FLAG!",
        "setup_msg0": "Police response • Step-by-step case file",
        "setup_msg1": "WATCH CLOSELY: This is the exact turning point!",
        "rep_pill": "FILE 0{n}  •  EVIDENCE ZOOM",
        "rep_st_hi": "ESCALATION!",
        "rep_st_lo": "EVIDENCE",
        "rep_steps": {1: "THE INITIAL STOP", 2: "THE CRITICAL MISTAKE", 3: "THE TURNING POINT!"},
        "rep_zoom": "EVIDENCE ZOOM {z:.1f}x",
        "rule_pill": "FILE 0{n}  •  UK LAW CHECK",
        "rule_h1": "FAIR ARREST OR TOO FAR?",
        "rule_sub": "Breakdown under UK law",
        "tr_pill": "FILE 01 WAS JUST THE START",
        "tr_h1": "WAIT FOR CASE 2 NEXT!",
        "tr_sub": "EVEN TENSER  •  EVEN WILDER",
        "tr_prev": "NEXT FILE: {hl}",
        "tr_frz1": "OPENING CASE FILE 02...",
        "tr_frz2": "WHO WENT TOO FAR HERE?",
        "out_pill": "YOUR VERDICT  •  UK LAW",
        "out_c1": "1  •  FILE 01",
        "out_c2": "2  •  FILE 02",
        "out_2h1": "WHICH CASE WAS WILDER?",
        "out_2sub": "FILE 1   vs   FILE 2",
        "out_2cta": "COMMENT  1  OR  2",
        "out_1h1": "FAIR ARREST OR TOO FAR?",
        "out_1sub": "YOUR VERDICT COUNTS",
        "out_1cta": "COMMENT  YES  OR  NO",
        "out_bot": "DROP IT BELOW!",
        "tts_hook": "One wrong move, and a routine stop spirals out of control. Watch closely.",
        "tts_trans": "That was only file one. Wait until you see what happens in case two next.",
        "tts_out2": "File one or file two. Which stop was wilder? Comment one or two below.",
        "tts_out1": "Was the police response fair or too far? Comment yes or no below.",
    },
}


def pick_police_law(text: str, lang: str = "de") -> Tuple[str, str, str]:
    """Chọn đúng thẻ luật thật (StGB/StVG/OWiG cho DE; PACE/RTA/Public Order cho GB), không bịa số liệu."""
    low = (text or "").lower()
    if lang == "en":
        if re.search(r"resist|assault|fight|handcuff|refuse|obstruct|arrest|aggressive", low):
            return "PACE s.24  •  ARREST", "Officers may arrest when safety or ID is at risk.", "Resisting a lawful stop makes matters worse!"
        if re.search(r"drink|drunk|alcohol|drug|breathaly|cannabis|cocaine|dui", low):
            return "RTA s.5  •  IMPAIRED DRIVE", "Driving over the legal limit triggers immediate ban.", "One reckless decision risks every life on the road!"
        if re.search(r"chase|flee|pursuit|escape|fail to stop|ran|rammed", low):
            return "RTA s.163  •  FAIL TO STOP", "Failing to stop for police is an arrestable offence.", "Pursuits escalate minor offences into custody!"
        if re.search(r"court|trial|judge|jury|verdict|sentence|lawyer|cross.?exam|witness", low):
            return "UK COURT  •  EVIDENCE", "Every statement under oath is weighed against facts.", "One contradiction can flip an entire case!"
        if re.search(r"speed|dangerous|reckless|license|licence|insur", low):
            return "RTA s.2  •  DANGEROUS DRIVE", "Driving far below expected care carries severe penalties.", "Police cameras record every second as evidence!"
        return "UK LAW  •  POLICE STOP", "Officers act under statutory powers during stops.", "Cooperation keeps routine stops from escalating!"
    if re.search(r"widerstand|handschelle|festnahme|angriff|beleidig|eskaliert|ausraste", low):
        return "§ 113 StGB  •  WIDERSTAND", "Widerstand gegen Vollstreckungsbeamte ist strafbar.", "Eskalation macht aus einer Kontrolle eine Anzeige!"
    if re.search(r"alkohol|promille|drogen|betrunken|cannabis|trunkenheit|blutprobe", low):
        return "§ 316 StGB  •  TRUNKENHEIT", "Fahren unter Alkohol oder Drogen kostet den Schein.", "Ein riskanter Fehler mit sofortigen Folgen!"
    if re.search(r"flucht|verfolgung|flieht|abgehauen|fahrerflucht|verfolgungsjagd", low):
        return "§ 315d StGB  •  FLUCHT", "Flucht vor der Polizei verschärft die Strafe massiv.", "Die Streife bricht bei Gefährdung nicht einfach ab!"
    if re.search(r"führerschein|ohne fahrerlaubnis|unversichert|kennzeichen|tuning", low):
        return "§ 21 StVG  •  FAHRERLAUBNIS", "Fahren ohne gültige Fahrerlaubnis ist eine Straftat.", "Bei jeder Routinekontrolle fliegt das sofort auf!"
    if re.search(r"gericht|prozess|urteil|zeuge|mord|verbrechen|krimi|täter|ermittl", low):
        return "StPO  •  ERMITTLUNG", "Jedes Detail entscheidet im Strafverfahren über Schuld.", "Beweise und Aussagen werden Punkt für Punkt geprüft!"
    return "§ 36 StVO  •  KONTROLLE", "Weisungen der Polizei sind im Einsatz sofort zu folgen.", "Ruhe bewahren verhindert unnötige Eskalation!"


def _is_letterboxed_vertical(src: str, dur: float) -> bool:
    """Kiểm tra clip dọc (9:16) có thanh đen letterbox trên/dưới thật hay là full-bleed 9:16."""
    import subprocess
    t_mid = max(0.5, min(dur - 0.5, dur * 0.4))
    raw = subprocess.run([
        df._bin("ffmpeg"), "-v", "error", "-ss", f"{t_mid:.2f}", "-i", src,
        "-frames:v", "1", "-vf", "scale=108:192", "-f", "rawvideo", "-pix_fmt", "rgb24", "-",
    ], capture_output=True, timeout=20).stdout
    if len(raw) < 108 * 192 * 3:
        return False
    fr = np.frombuffer(raw[:108 * 192 * 3], dtype=np.uint8).reshape(192, 108, 3).astype(np.float32)
    return float(fr[:22].mean()) < 24.0 and float(fr[-22:].mean()) < 24.0


def _tv_safe_crop(src: str, tmp: Path, s0: float, s1: float) -> Tuple[int, int, int, int]:
    """Crop sạch logo đài (SAT.1/WDR/ITV/Kabel1) & dải chữ dưới, KHÔNG cắt mất mặt người trên clip 9:16 full-bleed."""
    sw, sh, dur = df.probe_video(src)
    if sh > sw and not _is_letterboxed_vertical(src, dur):
        # Clip dọc full-bleed (bodycam / phỏng vấn cảnh sát / CCTV dọc): giữ vùng trên-giữa y=5%..74%
        return (
            df._even(sw * 0.03),
            df._even(sh * 0.05),
            df._even(sw * 0.94),
            df._even(sh * 0.69),
        )
    cx, cy, cw, ch = df.detect_clean_crop(src, tmp, s0, s1)
    if sh > sw and ch >= sh * 0.45:
        dx = df._even(cw * 0.03)
        dy = df._even(ch * 0.04)
        if cw - 2 * dx >= 480 and ch - 2 * dy >= 360:
            return cx + dx, cy + dy, df._even(cw - 2 * dx), df._even(ch - 2 * dy)
    return cx, cy, cw, ch


def _draw_hazard_strip(dr: ImageDraw.ImageDraw, y0: int, h: int, col: Tuple[int, int, int, int], dark=(12, 14, 18, 255)):
    """Dải gạch chéo cảnh báo hiện trường (police tape / tactical hazard seam)."""
    dr.rectangle([0, y0, W, y0 + h], fill=dark)
    step = 34
    for x in range(-h, W + step, step):
        dr.polygon([(x, y0 + h), (x + 16, y0 + h), (x + 16 + h, y0), (x + h, y0)], fill=col)


def _draw_bodycam_osd(dr: ImageDraw.ImageDraw, box: Tuple[int, int, int, int], th: Dict[str, Any], channel_id: int, tc_str: str = "00:14:22", alert: bool = False):
    """Vẽ OSD monospaced Bodycam + 4 ngoặc ngắm góc sắc nét trực tiếp lên khung camera full-width."""
    bx, by, bw, bh = box
    # 4 góc ngắm L-bracket kiểu camera tác chiến
    bl = 32
    bc = th["a1"] if alert else (255, 255, 255, 220)
    for cx, cy, sx, sy in [
        (bx + 26, by + 24, 1, 1), (bx + bw - 26, by + 24, -1, 1),
        (bx + 26, by + bh - 24, 1, -1), (bx + bw - 26, by + bh - 24, -1, -1),
    ]:
        dr.line([(cx, cy), (cx + sx * bl, cy)], fill=bc, width=4)
        dr.line([(cx, cy), (cx, cy + sy * bl)], fill=bc, width=4)
    # Thanh OSD trên góc trái & phải (nền bán trong suốt sắc cạnh)
    mf = _mono_font(24)
    rec_txt = f"  REC  {tc_str}"
    dr.rectangle([bx + 44, by + 34, bx + 286, by + 72], fill=(0, 0, 0, 178))
    dr.ellipse([bx + 54, by + 46, bx + 68, by + 60], fill=(239, 68, 68, 255))
    dr.text((bx + 68, by + 39), rec_txt, font=mf, fill=WHITE)

    cam_lbl = f"{th['cam']} // CH-{channel_id or 1:03d}"
    cw = dr.textbbox((0, 0), cam_lbl, font=mf)[2] + 24
    dr.rectangle([bx + bw - 44 - cw, by + 34, bx + bw - 44, by + 72], fill=(0, 0, 0, 178))
    dr.text((bx + bw - 32 - cw, by + 39), cam_lbl, font=mf, fill=th["hi"])


def _draw_tactical_header(dr: ImageDraw.ImageDraw, tag: str, title: str, sub: str, th: Dict[str, Any], active_step: int = -1, chapters: Tuple[str, str, str] = ()):
    """Đầu trang kiểu Dispatch/Bodycam căn trái + thanh dọc nhấn màu (khác hoàn toàn pill căn giữa)."""
    # Thanh đèn 2 nửa trên cùng
    dr.rectangle([0, 0, W // 2, 10], fill=th["a1"])
    dr.rectangle([W // 2, 0, W, 10], fill=th["a2"])
    # Thanh dọc nhấn bên trái
    dr.rectangle([38, 168, 50, 342], fill=th["a1"])
    mf = _mono_font(25)
    dr.text((70, 168), tag.upper(), font=mf, fill=th["a2"])
    dr.text((70, 212), df._cut_words(title, 36), font=df._fit_font(df._cut_words(title, 36), 960, 52), fill=th["fg"])
    dr.text((70, 286), df._cut_words(sub, 46), font=df._fit_font(df._cut_words(sub, 46), 960, 28, heavy=False), fill=th["mut"])

    if chapters:
        y0, bar_h = 368, 46
        col_w = (W - 76 - 16) // 3
        for i, lbl in enumerate(chapters):
            x0 = 38 + i * (col_w + 8)
            is_cur = i == active_step
            is_done = i < active_step
            bg = th["a1"] if (is_cur and i == 1) else (th["a2"] if is_cur else th["panel"])
            cur_fg = (12, 14, 18, 255) if sum(bg[:3]) > 440 else WHITE
            fg = cur_fg if is_cur else (th["hi"] if is_done else th["mut"])
            dr.rectangle([x0, y0, x0 + col_w, y0 + bar_h], fill=bg, outline=th["a1"] if is_cur else (90, 104, 128, 130), width=2 if is_cur else 1)
            df._center_text(dr, x0 + col_w // 2, y0 + 13, lbl, _mono_font(21), fg)


def _dossier_canvas(holes: List[Tuple[int, int, int, int]], th: Dict[str, Any]) -> Tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (W, H), (*th["bg"], 255))
    dr = ImageDraw.Draw(img)
    for x0, y0, x1, y1 in holes:
        dr.rectangle([x0, y0, x1, y1], fill=(0, 0, 0, 0))
    return img, dr


def _ov_cold_open(path: Path, is_freeze: bool, headline: str, lang: str = "de", theme: Optional[Dict[str, Any]] = None, channel_id: int = 0):
    th = theme or pick_theme(channel_id)
    ui = _UI[lang]
    bx, by, bw, bh = COLD_BOX
    img, dr = _dossier_canvas([(bx, by, bx + bw, by + bh)], th)
    _draw_tactical_header(dr, ui["cold_pill"], ui["cold_h1"], ui["cold_sub"], th)
    _draw_hazard_strip(dr, by - 14, 14, th["a1"] if is_freeze else th["a2"])
    _draw_hazard_strip(dr, by + bh, 14, th["a1"] if is_freeze else th["a2"])
    _draw_bodycam_osd(dr, COLD_BOX, th, channel_id, tc_str="00:00:02", alert=is_freeze)
    if not is_freeze:
        dr.rectangle([0, by + bh + 34, W, by + bh + 132], fill=th["panel"])
        dr.rectangle([0, by + bh + 34, 16, by + bh + 132], fill=th["a1"])
        hl = df._cut_words(headline, 28)
        df._center_text(dr, W // 2, by + bh + 62, hl, df._fit_font(hl, 960, 42), th["fg"])
    else:
        dr.rectangle([0, 690, W, 1085], fill=(8, 10, 16, 206))
        dr.rectangle([0, 690, W, 696], fill=th["a1"])
        dr.rectangle([0, 1079, W, 1085], fill=th["a2"])
        df._center_text(dr, W // 2, 742, ui["cold_frz1"], df._fit_font(ui["cold_frz1"], 960, 56), WHITE)
        df._center_text(dr, W // 2, 848, ui["cold_frz2"], df._fit_font(ui["cold_frz2"], 960, 38), th["hi"])
        df._rewind_badge(dr, W // 2, 950)
    img.save(path)


def _ov_setup(path: Path, case_num: int, headline: str, crop, ax: float, ay: float, show_radar: bool, lang: str = "de", theme: Optional[Dict[str, Any]] = None, channel_id: int = 0):
    th = theme or pick_theme(channel_id)
    ui = _UI[lang]
    bx, by, bw, bh = FEED_BOX
    img, dr = _dossier_canvas([(bx, by, bx + bw, by + bh)], th)
    _draw_tactical_header(
        dr, ui["setup_pill"].format(n=case_num), headline,
        ui["setup_sub1"] if show_radar else ui["setup_sub0"],
        th, active_step=1 if show_radar else 0, chapters=ui["chapters"],
    )
    _draw_hazard_strip(dr, by - 14, 14, th["a1"] if show_radar else th["a2"])
    _draw_hazard_strip(dr, by + bh, 14, th["a1"] if show_radar else th["a2"])
    _draw_bodycam_osd(dr, FEED_BOX, th, channel_id, tc_str="00:08:19" if show_radar else "00:04:05", alert=show_radar)
    if show_radar:
        cx, cy = df._map_crop_point(crop, FEED_BOX, ax, ay)
        cx, cy = max(bx + 84, min(bx + bw - 84, cx)), max(by + 100, min(by + bh - 84, cy))
        # Tâm ngắm chữ thập tactical crosshair
        dr.ellipse([cx - 64, cy - 64, cx + 64, cy + 64], outline=th["a1"], width=5)
        dr.line([(cx - 88, cy), (cx - 40, cy)], fill=th["a1"], width=4)
        dr.line([(cx + 40, cy), (cx + 88, cy)], fill=th["a1"], width=4)
        dr.line([(cx, cy - 88), (cx, cy - 40)], fill=th["a1"], width=4)
        dr.line([(cx, cy + 40), (cx, cy + 88)], fill=th["a1"], width=4)
        tx = 46 if cx > 540 else 730
        dr.rectangle([tx, by + 94, tx + 290, by + 144], fill=th["a1"])
        df._center_text(dr, tx + 145, by + 105, ui["radar_tag"], _mono_font(27), WHITE)
    # Thanh trạng thái sắc cạnh bên dưới
    dr.rectangle([38, by + bh + 34, W - 38, by + bh + 136], fill=th["panel"], outline=th["a1"] if show_radar else th["a2"], width=2)
    dr.rectangle([38, by + bh + 34, 52, by + bh + 136], fill=th["a1"] if show_radar else th["a2"])
    msg = ui["setup_msg1"] if show_radar else ui["setup_msg0"]
    dr.text((76, by + bh + 68), df._cut_words(msg, 58), font=df._fit_font(msg, 940, 30, heavy=False), fill=th["hi"] if show_radar else th["fg"])
    img.save(path)


def _ov_dual_replay(path: Path, case_num: int, step: int, wide_crop, zoom_crop, zoom_factor: float = 1.9, lang: str = "de", theme: Optional[Dict[str, Any]] = None, channel_id: int = 0):
    th = theme or pick_theme(channel_id)
    ui = _UI[lang]
    wide_box = (40, 310, 1000, 430)
    img, dr = _dossier_canvas([(40, 310, 1040, 740), (40, 845, 1040, 1445)], th)
    dr.rectangle([0, 0, W // 2, 10], fill=th["a1"])
    dr.rectangle([W // 2, 0, W, 10], fill=th["a2"])
    mf = _mono_font(26)
    dr.rectangle([38, 175, 50, 260], fill=th["a1"])
    dr.text((68, 176), ui["rep_pill"].format(n=case_num), font=mf, fill=th["a2"])
    dr.text((68, 216), ui["rep_steps"][step], font=df._fit_font(ui["rep_steps"][step], 690, 36), fill=th["fg"])
    st_txt, st_col = (ui["rep_st_hi"], th["a1"]) if step >= 3 else (ui["rep_st_lo"], th["a2"])
    sw_t = dr.textbbox((0, 0), st_txt, font=mf)[2] + 34
    dr.rectangle([W - 38 - sw_t, 182, W - 38, 236], fill=st_col)
    df._center_text(dr, W - 38 - sw_t // 2, 196, st_txt, mf, WHITE)

    dr.rectangle([38, 308, 1042, 742], outline=th["a2"], width=3)
    dr.rectangle([52, 322, 272, 358], fill=(0, 0, 0, 190))
    dr.text((64, 328), "WIDE // CAM-01", font=_mono_font(22), fill=WHITE)
    rx1, ry1, rx2, ry2 = df._map_crop_rect(wide_crop, zoom_crop, wide_box)
    vf_col = th["a1"] if step >= 3 else th["hi"]
    dr.rectangle([rx1, ry1, rx2, ry2], outline=(*vf_col[:3], 180), width=2)
    blen = max(16, min(32, (rx2 - rx1) // 5))
    for cx0, cy0, sx, sy in [(rx1, ry1, 1, 1), (rx2, ry1, -1, 1), (rx1, ry2, 1, -1), (rx2, ry2, -1, -1)]:
        dr.line([(cx0, cy0), (cx0 + sx * blen, cy0)], fill=vf_col, width=5)
        dr.line([(cx0, cy0), (cx0, cy0 + sy * blen)], fill=vf_col, width=5)

    dr.rectangle([0, 748, W, 838], fill=th["panel"])
    _draw_hazard_strip(dr, 748, 10, th["a1"] if step >= 3 else th["a2"])
    badge, col = {1: ("STEP 01", th["a2"]), 2: ("STEP 02", th["hi"]), 3: ("ALERT 03", th["a1"])}[step]
    dr.rectangle([40, 770, 224, 824], fill=col)
    df._center_text(dr, 132, 784, badge, _mono_font(24), (12, 14, 18, 255) if step == 2 else WHITE)
    dr.text((248, 780), ui["rep_zoom"].format(z=zoom_factor), font=_mono_font(28), fill=th["fg"])
    dr.rectangle([38, 843, 1042, 1447], outline=vf_col, width=4)
    img.save(path)


def _ov_rule_card(path: Path, case_num: int, rule_badge: str, l1: str, l2: str, lang: str = "de", theme: Optional[Dict[str, Any]] = None, channel_id: int = 0):
    th = theme or pick_theme(channel_id)
    ui = _UI[lang]
    bx, by, bw, bh = FEED_BOX
    img, dr = _dossier_canvas([(bx, by, bx + bw, by + bh)], th)
    _draw_tactical_header(dr, ui["rule_pill"].format(n=case_num), ui["rule_h1"], ui["rule_sub"], th, active_step=2, chapters=ui["chapters"])
    _draw_hazard_strip(dr, by - 14, 14, th["a2"])
    _draw_hazard_strip(dr, by + bh, 14, th["a2"])
    _draw_bodycam_osd(dr, FEED_BOX, th, channel_id, tc_str="00:19:44", alert=False)

    # Tem luật hình sự kiểu dấu đóng hồ sơ (khối mã luật bên trái + nội dung bên phải)
    y0, y1 = by + bh + 28, by + bh + 206
    dr.rectangle([38, y0, W - 38, y1], fill=th["panel"], outline=th["a1"], width=3)
    dr.rectangle([38, y0, 340, y1], fill=th["a1"])
    parts = [p.strip() for p in rule_badge.split("•", 1)]
    df._center_text(dr, 189, y0 + 36, parts[0][:14], df._fit_font(parts[0][:14], 270, 38), WHITE)
    if len(parts) > 1:
        df._center_text(dr, 189, y0 + 96, parts[1][:18], _mono_font(22), (255, 240, 210, 255))
    dr.text((366, y0 + 34), df._cut_words(l1, 38), font=df._fit_font(df._cut_words(l1, 38), 650, 30), fill=th["fg"])
    dr.text((366, y0 + 98), df._cut_words(l2, 42), font=df._fit_font(df._cut_words(l2, 42), 650, 26, heavy=False), fill=th["hi"])
    img.save(path)


def _ov_transition_hook(path: Path, is_freeze: bool, next_headline: str, lang: str = "de", theme: Optional[Dict[str, Any]] = None, channel_id: int = 0):
    th = theme or pick_theme(channel_id)
    ui = _UI[lang]
    bx, by, bw, bh = COLD_BOX
    img, dr = _dossier_canvas([(bx, by, bx + bw, by + bh)], th)
    _draw_tactical_header(dr, ui["tr_pill"], ui["tr_h1"], ui["tr_sub"], th)
    _draw_hazard_strip(dr, by - 14, 14, th["a1"])
    _draw_hazard_strip(dr, by + bh, 14, th["a1"])
    _draw_bodycam_osd(dr, COLD_BOX, th, channel_id, tc_str="00:28:10", alert=True)
    if not is_freeze:
        dr.rectangle([0, by + bh + 34, W, by + bh + 132], fill=th["panel"])
        dr.rectangle([0, by + bh + 34, 16, by + bh + 132], fill=th["hi"])
        prev = ui["tr_prev"].format(hl=df._cut_words(next_headline, 24))
        df._center_text(dr, W // 2, by + bh + 64, prev, df._fit_font(prev, 960, 38), th["hi"])
    else:
        dr.rectangle([0, 690, W, 1085], fill=(8, 10, 16, 206))
        dr.rectangle([0, 690, W, 696], fill=th["hi"])
        dr.rectangle([0, 1079, W, 1085], fill=th["hi"])
        df._center_text(dr, W // 2, 742, ui["tr_frz1"], df._fit_font(ui["tr_frz1"], 940, 56), WHITE)
        df._center_text(dr, W // 2, 850, ui["tr_frz2"], df._fit_font(ui["tr_frz2"], 940, 38), th["hi"])
        df._rewind_badge(dr, W // 2, 950)
    img.save(path)


def _make_outro_card(path: Path, f1_jpg: Path, c1, f2_jpg: Optional[Path], c2, lang: str = "de", theme: Optional[Dict[str, Any]] = None, channel_id: int = 0):
    th = theme or pick_theme(channel_id)
    ui = _UI[lang]
    img = Image.new("RGBA", (W, H), (*th["bg"], 255))
    dr = ImageDraw.Draw(img)
    _draw_tactical_header(
        dr, ui["out_pill"],
        ui["out_2h1"] if (f2_jpg and c2) else ui["out_1h1"],
        ui["out_2sub"] if (f2_jpg and c2) else ui["out_1sub"],
        th,
    )
    if f2_jpg and c2:
        im1 = ImageOps.fit(Image.open(f1_jpg).crop((c1[0], c1[1], c1[0] + c1[2], c1[1] + c1[3])), (534, 580), method=Image.Resampling.LANCZOS)
        im2 = ImageOps.fit(Image.open(f2_jpg).crop((c2[0], c2[1], c2[0] + c2[2], c2[1] + c2[3])), (534, 580), method=Image.Resampling.LANCZOS)
        img.paste(im1, (0, 410))
        img.paste(im2, (546, 410))
        dr.rectangle([534, 410, 546, 990], fill=th["bg"])
        dr.rectangle([0, 912, 534, 990], fill=(8, 10, 16, 224))
        dr.rectangle([546, 912, W, 990], fill=(8, 10, 16, 224))
        df._center_text(dr, 267, 932, ui["out_c1"], _mono_font(32), th["a1"])
        df._center_text(dr, 813, 932, ui["out_c2"], _mono_font(32), th["a2"])
        left_vote, right_vote = ("1  •  AKTE 01", "2  •  AKTE 02") if lang == "de" else ("1  •  FILE 01", "2  •  FILE 02")
    else:
        im1 = ImageOps.fit(Image.open(f1_jpg).crop((c1[0], c1[1], c1[0] + c1[2], c1[1] + c1[3])), (W, 590), method=Image.Resampling.LANCZOS)
        img.paste(im1, (0, 410))
        _draw_bodycam_osd(dr, (0, 410, W, 590), th, channel_id, tc_str="00:25:00", alert=True)
        left_vote, right_vote = ("JA", "NEIN") if lang == "de" else ("YES", "NO")
    _draw_hazard_strip(dr, 396, 14, th["a1"])
    _draw_hazard_strip(dr, 1000, 14, th["a2"])

    # 2 khối bình chọn đối xứng kiểu bảng kiểm phiếu cảnh sát (không dùng 1 khung bo góc tối giống Doku/Auto)
    dr.rectangle([38, 1068, 522, 1255], fill=th["a2"])
    dr.rectangle([558, 1068, W - 38, 1255], fill=th["a1"])
    df._center_text(dr, 280, 1132, left_vote, df._fit_font(left_vote, 420, 62), WHITE)
    df._center_text(dr, 800, 1132, right_vote, df._fit_font(right_vote, 420, 62), WHITE)
    df._center_text(dr, W // 2, 1295, ui["out_bot"], _mono_font(34), th["hi"])
    img.convert("RGB").save(path, quality=94)


def build_police_copy(
    title: str, transcript: str, case_num: int,
    scene: Tuple[float, float] = (0.0, 9999.0), t_climax: float = 0.0, dur: float = 0.0,
    lang: str = "de",
) -> Dict[str, Any]:
    raw_ct = df._clean_title(title)
    ct = raw_ct if lang == "en" else ("" if df._is_english_title(raw_ct) else raw_ct)
    timed = df._extract_scene_sentences(transcript, scene[0], scene[1], dur=dur)
    scene_text = " ".join(s for _, s in timed)
    rule_badge, rule_l1, rule_l2 = pick_police_law(f"{raw_ct} {scene_text}", lang=lang)
    before = [s for t, s in timed if t_climax <= 0.0 or t < t_climax + 0.5]
    after = [s for t, s in timed if t_climax > 0.0 and t >= t_climax + 0.5]

    if len(before) >= 2:
        setup_say = df._short_words(before[0], 17)
        replay_say = df._short_words(" ".join(before[1:3]), 16)
    elif len(before) == 1:
        setup_say = df._short_words(before[0], 17)
        replay_say = (
            "In slow motion you see the exact moment the whole encounter turns."
            if lang == "en" else "In der Zeitlupe sieht man genau, in welchem Moment der Einsatz kippt."
        )
    else:
        if lang == "en":
            lead = f"{ct}." if ct and len(ct) >= 8 else "What starts as a routine police check quickly takes an unexpected turn."
            setup_say = df._short_words(f"File {case_num}: {lead} Watch how the tension builds.", 17)
            replay_say = "Look closely at the exact second the officers have to step in."
        else:
            lead = f"{ct}." if ct and len(ct) >= 8 else "Eine normale Polizeikontrolle nimmt plötzlich eine unerwartete Wendung."
            setup_say = df._short_words(f"Akte {case_num}: {lead} Achte genau auf die Reaktion.", 17)
            replay_say = "Im Zoom sieht man genau, warum die Beamten sofort eingreifen müssen."

    if after:
        after_say = df._short_words(after[0], 16)
    else:
        prefix = "Under UK law, the consequences are clear." if lang == "en" else "Rechtlich hat dieser Moment klare Konsequenzen."
        after_say = df._short_words(f"{prefix} {rule_l2}", 16)

    default_hl = f"POLICE CASE • FILE 0{case_num}" if lang == "en" else f"POLIZEI-EINSATZ • AKTE 0{case_num}"
    return {
        "headline": df._cut_words(ct.upper(), 28) if len(ct) >= 6 else default_hl,
        "setup_say": setup_say,
        "replay_say": replay_say,
        "after_say": after_say,
        "rule_badge": rule_badge,
        "rule_l1": rule_l1,
        "rule_l2": rule_l2,
    }


def _plan_police_vision(src: str, scenes, crops, title: str, transcript: str, case_num: int, tmp: Path, cv_hint, lang: str) -> Optional[Dict[str, Any]]:
    """Dùng Gemini Web (trên Xeon) hoặc Gemini API (`ai.gemini`) xem lưới 20 khung để viết kịch bản vụ án bám hình thật."""
    if os.environ.get("TOKMATRIX_FORENSIC_VISION", "1") == "0":
        return None
    try:
        grid_jpg = df._build_vision_grid(src, scenes, crops, tmp / "police_grid.jpg", tmp, cv_hint=cv_hint)
        sc_desc = ", ".join(f"S{i}=[{a:.1f}s..{b:.1f}s]" for i, (a, b) in enumerate(scenes))
        is_en = lang == "en"
        role = "British UK police/true-crime" if is_en else "German police/true-crime"
        lang_lbl = "British English" if is_en else "German"
        rule_ex = "PACE s.24  •  ARREST" if is_en else "§ 113 StGB  •  WIDERSTAND"
        prompt = (
            f"You are a {role} documentary shorts editor analyzing Clip #{case_num}.\n"
            f"Source title: {title or 'n/a'}\nScenes: {sc_desc}\n"
            f"Transcript: {(transcript or '').strip()[:1500] or '(none)'}\n\n"
            "LOOK AT the attached 5x4 grid with red 20/40/60/80% coordinates.\n"
            "1. Pick ONE continuous scene_idx with the strongest confrontation, suspect/robber entering, officer action, arrest, or chase — NEVER pick an empty floor or blank doorway!\n"
            "2. Identify climax_at (a person, suspect, weapon, or police officer MUST be clearly visible in that frame!), replay_start (~1.2s before), replay_end (~1.0s after), setup_start, after_end — ALL inside that scene.\n"
            "3. Focus focus_box_start, focus_box_end, radar_xy on the main person/action (avoid TV logos/empty walls).\n"
            f"4. Write natural, suspenseful {lang_lbl} narration (NO emojis, NO hashtags, <=16 words each, NEVER invent facts not seen/heard):\n"
            f"   - headline (<=26 chars, ALL CAPS {lang_lbl}), setup_say, replay_say, after_say\n"
            f"   - rule_badge (e.g. '{rule_ex}'), rule_l1 (<=42 chars), rule_l2 (<=44 chars)\n"
            'Return ONLY valid JSON: {"scene_idx":0,"climax_at":10.5,"replay_start":9.3,"replay_end":11.5,"setup_start":4.0,"after_end":16.0,'
            '"focus_box_start":[24,35,76,88],"focus_box_end":[24,35,76,88],"radar_xy":[50,58],'
            '"headline":"...","setup_say":"...","replay_say":"...","after_say":"...","rule_badge":"...","rule_l1":"...","rule_l2":"..."}'
        )
        ans = None
        from bkt_web import chatgpt_web, transform_script
        if any(chatgpt_web._reachable(chatgpt_web.PROVIDERS[n]["cdp"]) for n in chatgpt_web.GEMINI_NAMES):
            try:
                ans = transform_script.ask_gemini(prompt, [str(grid_jpg)])
            except Exception:
                ans = None
        if ans is None:
            from bkt_web import key_vault, xavier_meme
            import base64
            key = key_vault.get_key("ai.gemini") or os.environ.get("GEMINI_API_KEY", "")
            if key:
                parts = [
                    {"text": prompt},
                    {"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(grid_jpg.read_bytes()).decode("ascii")}},
                ]
                ans = xavier_meme._call_gemini_json(parts, key)
        if not isinstance(ans, dict) or "climax_at" not in ans:
            return None
        si = int(ans.get("scene_idx", 0))
        si = si if 0 <= si < len(scenes) else 0
        s0, s1 = scenes[si]
        pad0, pad1 = min(s0 + 0.25, s1 - 0.5), max(s0 + 0.5, s1 - 0.25)
        tc = max(pad0 + 0.8, min(pad1 - 0.5, float(ans["climax_at"])))
        base_xy = df._parse_focus_box(ans.get("focus_xy"), (0.50, 0.55))[:2]
        ax0, ay0, w0 = df._parse_focus_box(ans.get("focus_box_start") or ans.get("focus_xy"), base_xy)
        ax1, ay1, w1 = df._parse_focus_box(ans.get("focus_box_end") or ans.get("focus_box_start"), (ax0, ay0))
        rx, ry = df._parse_focus_box(ans.get("radar_xy"), (ax0, ay0))[:2]
        rb, rl1, rl2 = pick_police_law(f"{title} {ans.get('setup_say', '')} {ans.get('replay_say', '')}", lang=lang)
        copy = {
            "headline": df._cut_words(str(ans.get("headline") or df._clean_title(title)).upper(), 28),
            "setup_say": df._short_words(str(ans.get("setup_say") or "").strip(), 17),
            "replay_say": df._short_words(str(ans.get("replay_say") or "").strip(), 16),
            "after_say": df._short_words(str(ans.get("after_say") or "").strip(), 16),
            "rule_badge": df._cut_words(str(ans.get("rule_badge") or rb).strip(), 28),
            "rule_l1": df._cut_words(str(ans.get("rule_l1") or rl1).strip(), 44),
            "rule_l2": df._cut_words(str(ans.get("rule_l2") or rl2).strip(), 46),
        }
        if not (copy["setup_say"] and copy["replay_say"] and copy["after_say"]):
            return None
        z_fac = round(max(1.50, min(2.05, 0.90 / max(0.45, max(w0, w1) + 0.12))), 2)
        return {
            "scene_idx": si, "scene": (pad0, pad1), "crop": crops[si],
            "t_climax": round(tc, 2),
            "replay_start": round(float(ans.get("replay_start", tc - 1.25)), 2),
            "replay_end": round(float(ans.get("replay_end", tc + 1.05)), 2),
            "ax": round((ax0 + ax1) * 0.5, 3), "ay": round((ay0 + ay1) * 0.5, 3),
            "ax0": round(ax0, 3), "ay0": round(ay0, 3), "ax1": round(ax1, 3), "ay1": round(ay1, 3),
            "radar_xy": (round(rx, 3), round(ry, 3)),
            "setup_s0": round(max(pad0, min(tc - 1.4, float(ans.get("setup_start", max(pad0, tc - 6.5))))), 2),
            "after_e": round(max(min(pad1, tc + 1.2), min(pad1, float(ans.get("after_end", min(pad1, tc + 5.0))))), 2),
            "zoom_factor": z_fac, "show_radar": True, "copy": copy, "planner": "gemini",
        }
    except Exception as e:
        print(f"[police_dossier] Vision fallback CV: {str(e)[:140]}", flush=True)
        return None


def analyze_police_case(src: str, title: str, transcript: str, case_num: int, tmp: Path, lang: str = "de") -> Dict[str, Any]:
    _, _, dur = df.probe_video(src)
    scenes = df.detect_scenes(src, tmp)
    crops, cv_dets = [], []
    best_si, best_rank = 0, -1.0
    for si, (a, b) in enumerate(scenes):
        cdir = tmp / f"cr_{si}"; cdir.mkdir(exist_ok=True)
        cr = _tv_safe_crop(src, cdir, a, b)
        crops.append(cr)
        pad0, pad1 = min(a + 0.25, b - 0.5), max(a + 0.5, b - 0.25)
        mdir = tmp / f"sc_{si}"; mdir.mkdir(exist_ok=True)
        det = df.detect_climax_detail(src, cr, mdir, pad0, pad1)
        cv_dets.append(((pad0, pad1), det))
        rank = min(max(0.5, pad1 - pad0), 16.0) * (0.7 + det["conf"])
        if rank > best_rank:
            best_rank, best_si = rank, si

    best_det = cv_dets[best_si][1]
    plan = _plan_police_vision(src, scenes, crops, title, transcript, case_num, tmp, (best_si, best_det["t_climax"]), lang)
    if plan:
        si = plan["scene_idx"]
        _, det = cv_dets[si]
        plan["sub_cuts"] = det.get("sub_cuts") or []
        plan["path"], plan["dur"] = src, dur
        z_fac = plan["zoom_factor"]
        plan["zbox"] = df._zoom_box(plan["crop"], plan["ax"], plan["ay"], factor=z_fac)
        plan["zbox_start"] = df._zoom_box(plan["crop"], plan["ax0"], plan["ay0"], factor=z_fac)
        plan["zbox_end"] = df._zoom_box(plan["crop"], plan["ax1"], plan["ay1"], factor=z_fac)
        return plan

    (pad0, pad1), det = cv_dets[best_si]
    cr, tc, z_fac = crops[best_si], det["t_climax"], min(1.85, det["zoom_factor"])
    copy = build_police_copy(title, transcript, case_num, scene=(pad0, pad1), t_climax=tc, dur=dur, lang=lang)
    return {
        "path": src, "dur": dur, "scene_idx": best_si, "scene": (pad0, pad1), "crop": cr,
        "zbox": df._zoom_box(cr, det["ax"], det["ay"], factor=z_fac),
        "zbox_start": df._zoom_box(cr, det["ax0"], det["ay0"], factor=z_fac),
        "zbox_end": df._zoom_box(cr, det["ax1"], det["ay1"], factor=z_fac),
        "t_climax": tc, "ax": det["ax"], "ay": det["ay"],
        "ax0": det["ax0"], "ay0": det["ay0"], "ax1": det["ax1"], "ay1": det["ay1"],
        "radar_xy": det["radar_xy"], "sub_cuts": det["sub_cuts"],
        "setup_s0": round(max(pad0, tc - 6.8), 2), "after_e": round(min(pad1, tc + 5.5), 2),
        "zoom_factor": z_fac, "show_radar": det["conf"] >= 0.35, "copy": copy, "planner": "cv",
    }


def make_police_dossier(
    sources: List[Dict[str, Any]],
    out: str,
    country: str = "DE",
    channel_id: int = 0,
    min_total: float = 0.0,
    seed: int = 1,
) -> Dict[str, Any]:
    """Dựng 1 video Police Dossier từ 1-2 nguồn [{'path', 'title', 'transcript'}]."""
    from bkt_web import transform_script
    valid_sources = [s for s in (sources or []) if s.get("path") and Path(str(s["path"])).is_file()][:2]
    if not valid_sources:
        raise ValueError("Thiếu file video nguồn hợp lệ cho police_dossier")
    if min_total >= 61:
        min_total = max(float(min_total), 62.0)

    lang = df._lang_of(country or "DE")
    ui = _UI[lang]
    voice = transform_script.voice_for(country or "DE", channel_id or 0)
    two_clips = len(valid_sources) >= 2

    with tempfile.TemporaryDirectory(prefix="police_") as td:
        tmp = Path(td)
        analyzed = []
        for idx, s in enumerate(valid_sources, 1):
            sub_tmp = tmp / f"an_{idx}"; sub_tmp.mkdir(exist_ok=True)
            an = analyze_police_case(str(s["path"]), str(s.get("title") or ""), str(s.get("transcript") or ""), idx, sub_tmp, lang=lang)
            analyzed.append(an)
            print(f"[police_dossier] File {idx} ({lang}/{an['planner']}): hl={an['copy']['headline']!r} law={an['copy']['rule_badge']!r}", flush=True)

        c1 = analyzed[0]["copy"]
        voice_items: List[Tuple[str, str]] = [
            ("c1_hook", ui["tts_hook"]),
            ("c1_setup", c1["setup_say"]),
            ("c1_replay", c1["replay_say"]),
            ("c1_after", c1["after_say"]),
        ]
        if two_clips:
            c2 = analyzed[1]["copy"]
            voice_items += [
                ("trans_hook", ui["tts_trans"]),
                ("c2_setup", c2["setup_say"]),
                ("c2_replay", c2["replay_say"]),
                ("c2_after", c2["after_say"]),
                ("outro", ui["tts_out2"]),
            ]
        else:
            voice_items.append(("outro", ui["tts_out1"]))
        tts = df._tts_all(voice_items, voice, tmp)

        def _timings(pfx: str, is_first: bool) -> Dict[str, float]:
            setup_d = max(6.0, tts[f"{pfx}_setup"]["dur"] + 0.45)
            replay_d = max(5.6, tts[f"{pfx}_replay"]["dur"] + 0.45)
            after_d = max(5.0, tts[f"{pfx}_after"]["dur"] + 0.45)
            t = {"setup_a": round(setup_d * 0.55, 2), "setup_b": round(setup_d * 0.45, 2), "replay": round(replay_d, 2), "after": round(after_d, 2)}
            if is_first:
                t.update(hook_act=1.85, hook_frz=round(max(1.5, tts["c1_hook"]["dur"] - 1.85 + 0.40), 2), rewind=0.42)
            else:
                t.update(trans_act=1.85, trans_frz=round(max(2.0, tts["trans_hook"]["dur"] - 1.85 + 0.45), 2), rewind=0.40)
            return t

        tm1 = _timings("c1", True)
        tm2 = _timings("c2", False) if two_clips else None
        outro_d = round(max(4.6, tts["outro"]["dur"] + 0.50), 2)
        est = sum(tm1.values()) + (sum(tm2.values()) if tm2 else 0.0) + outro_d
        if min_total > 0 and est < min_total + 2.0:
            slots = [tm1] + ([tm2] if tm2 else [])
            per = ((min_total + 2.5) - est) / (len(slots) * 3 + 1)
            for sl in slots:
                for k in ("setup_a", "replay", "after"):
                    sl[k] = round(sl[k] + per, 2)
            outro_d = round(outro_d + per, 2)

        segs: List[Path] = []
        events: Dict[str, Any] = {"voices": [], "sfx": []}
        cur_t = 0.0

        def _add(p: Path) -> Tuple[float, float]:
            nonlocal cur_t
            _, _, d_real = df.probe_video(str(p))
            s0 = cur_t; cur_t += d_real; segs.append(p)
            return s0, d_real

        th = pick_theme(channel_id)
        bar_hex = f"0x{th['a1'][0]:02x}{th['a1'][1]:02x}{th['a1'][2]:02x}"
        bg_hex = f"0x{th['bg'][0]:02x}{th['bg'][1]:02x}{th['bg'][2]:02x}"

        def _render_case(an, tm, pfx: str, num: int):
            p_src, crop, zbox, tc, cp = an["path"], an["crop"], an["zbox"], an["t_climax"], an["copy"]
            zb0, zb1 = an.get("zbox_start") or zbox, an.get("zbox_end") or zbox
            rx, ry = an.get("radar_xy") or (an["ax"], an["ay"])
            s0, s1 = an["scene"]
            c_s0 = max(s0, min(tc - 0.45, an.get("replay_start", tc - 1.25)))
            c_e = min(s1, max(c_s0 + 1.05, an.get("replay_end", tc + 1.0)))
            c_span = max(0.85, c_e - c_s0)
            st_s0 = max(s0, min(an.get("setup_s0", tc - 6.5), tc - 1.4))
            st_span = max(1.0, max(st_s0 + 1.2, min(s1, tc - 0.35)) - st_s0)
            af_s0 = max(s0, min(s1 - 1.0, c_e - 0.15))
            af_span = max(0.85, min(s1, max(af_s0 + 0.9, an.get("after_e", tc + 5.5))) - af_s0)

            if num == 1:
                ov1, ov2 = tmp / f"{pfx}_h1.png", tmp / f"{pfx}_h2.png"
                _ov_cold_open(ov1, False, cp["headline"], lang=lang, theme=th, channel_id=channel_id)
                _ov_cold_open(ov2, True, cp["headline"], lang=lang, theme=th, channel_id=channel_id)
                p1a = tmp / f"{pfx}_1a.mp4"
                df._seg_card(p_src, p1a, c_s0, min(1.35, c_span), zbox, ov1, tm["hook_act"], box=COLD_BOX)
                sh1, _ = _add(p1a); events["voices"].append((sh1 + 0.12, tts["c1_hook"]))
                p1b = tmp / f"{pfx}_1b.mp4"
                fr = df._seg_freeze(p_src, p1b, tc, zbox, ov2, tm["hook_frz"], box=COLD_BOX, bw_fx=True, shake=True)
                sh2, _ = _add(p1b)
                events["sfx"] += [("riser", max(0.0, sh2 - 1.4), 1.4, 0.55), ("impact", sh2 - 0.02, 0.90, 0.70)]
                prw = tmp / f"{pfx}_rw.mp4"
                df._seg_rewind(p_src, prw, st_s0, tc, crop, tm["rewind"])
                srw, drw = _add(prw); events["sfx"].append(("rewind", srw, drw, 0.55))
            else:
                ov1, ov2 = tmp / f"{pfx}_t1.png", tmp / f"{pfx}_t2.png"
                _ov_transition_hook(ov1, False, cp["headline"], lang=lang, theme=th, channel_id=channel_id)
                _ov_transition_hook(ov2, True, cp["headline"], lang=lang, theme=th, channel_id=channel_id)
                pta = tmp / f"{pfx}_ta.mp4"
                df._seg_card(p_src, pta, c_s0, min(1.35, c_span), zbox, ov1, tm["trans_act"], box=COLD_BOX)
                sta, _ = _add(pta); events["trans_t0"] = sta
                events["sfx"].append(("whoosh", max(0.0, sta - 0.12), 0.34, 0.70))
                events["voices"].append((sta + 0.12, tts["trans_hook"]))
                ptb = tmp / f"{pfx}_tb.mp4"
                fr = df._seg_freeze(p_src, ptb, tc, zbox, ov2, tm["trans_frz"], box=COLD_BOX, bw_fx=True, shake=True)
                stb, _ = _add(ptb); events["sfx"].append(("impact", stb - 0.02, 0.85, 0.70))
                prw = tmp / f"{pfx}_rw.mp4"
                df._seg_rewind(p_src, prw, st_s0, tc, crop, tm["rewind"])
                srw, drw = _add(prw); events["trans_t1"] = srw + drw
                events["sfx"].append(("rewind", srw, drw, 0.54))

            ovs1, ovs2 = tmp / f"{pfx}_s1.png", tmp / f"{pfx}_s2.png"
            _ov_setup(ovs1, num, cp["headline"], crop, rx, ry, False, lang=lang, theme=th, channel_id=channel_id)
            _ov_setup(ovs2, num, cp["headline"], crop, rx, ry, bool(an.get("show_radar", True)), lang=lang, theme=th, channel_id=channel_id)
            psa, psb = tmp / f"{pfx}_sa.mp4", tmp / f"{pfx}_sb.mp4"
            half = st_span * 0.55
            df._seg_card(p_src, psa, st_s0, half, crop, ovs1, tm["setup_a"], box=FEED_BOX, pan_zoom=True)
            df._seg_card(p_src, psb, st_s0 + half, max(0.6, st_span - half), crop, ovs2, tm["setup_b"], box=FEED_BOX, pan_zoom=False)
            ssa, _ = _add(psa); _add(psb); events["voices"].append((ssa + 0.12, tts[f"{pfx}_setup"]))

            ovr = [tmp / f"{pfx}_r{k}.png" for k in (1, 2, 3)]
            for k, frac in ((1, 0.17), (2, 0.50), (3, 0.83)):
                zbk = (int(round(zb0[0] + (zb1[0] - zb0[0]) * frac)), int(round(zb0[1] + (zb1[1] - zb0[1]) * frac)), zb0[2], zb0[3])
                _ov_dual_replay(ovr[k - 1], num, k, crop, zbk, zoom_factor=float(an.get("zoom_factor", 1.85)), lang=lang, theme=th, channel_id=channel_id)
            prep = tmp / f"{pfx}_rep.mp4"
            df._seg_dual_replay(p_src, prep, c_s0, c_span, crop, zb0, tm["replay"], ovr, zoom_end=zb1)
            srep, drep = _add(prep); events["voices"].append((srep + 0.12, tts[f"{pfx}_replay"]))
            hit_t = srep + drep * 0.64
            events["sfx"] += [("riser", max(0.0, hit_t - 1.2), 1.2, 0.45), ("impact", hit_t - 0.02, 0.90, 0.65)]

            ovaf = tmp / f"{pfx}_af.png"
            _ov_rule_card(ovaf, num, cp["rule_badge"], cp["rule_l1"], cp["rule_l2"], lang=lang, theme=th, channel_id=channel_id)
            paf = tmp / f"{pfx}_af.mp4"
            df._seg_card(p_src, paf, af_s0, af_span, crop, ovaf, tm["after"], box=FEED_BOX, pan_zoom=True)
            saf, _ = _add(paf); events["voices"].append((saf + 0.12, tts[f"{pfx}_after"]))
            return fr

        fr1 = _render_case(analyzed[0], tm1, "c1", 1)
        fr2 = _render_case(analyzed[1], tm2, "c2", 2) if two_clips else None
        outro_jpg = tmp / "outro.jpg"
        _make_outro_card(outro_jpg, fr1, analyzed[0]["zbox"], fr2, analyzed[1]["zbox"] if two_clips else None, lang=lang, theme=th, channel_id=channel_id)
        pout = tmp / "seg_outro.mp4"
        df._seg_outro(outro_jpg, pout, outro_d)
        sout, _ = _add(pout)
        events["sfx"].append(("whoosh", max(0.0, sout - 0.10), 0.30, 0.55))
        events["voices"].append((sout + 0.18, tts["outro"]))

        total_dur = cur_t
        lst = tmp / "concat.txt"
        lst.write_text("".join(f"file '{str(s).replace(chr(92), '/')}'\n" for s in segs), encoding="utf-8")
        merged = tmp / "merged.mp4"
        df._run([df._bin("ffmpeg"), "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", str(merged)])

        n_tot = int((total_dur + 0.35) * SR)
        voice_buf = np.zeros((n_tot, 2), dtype=np.float32)
        duck = np.ones(n_tot, dtype=np.float32)
        for off, info in events["voices"]:
            clip = df._read_wav(Path(info["wav"]))
            df._mix_in(voice_buf, clip, off, gain=1.08)
            duck[max(0, int((off - 0.08) * SR)) : min(n_tot, int((off + len(clip) / SR + 0.12) * SR))] = 0.30
        k_d = np.ones(int(0.08 * SR), dtype=np.float32); k_d /= k_d.sum()
        bed = df._make_bed(n_tot / SR, seed + 31, events.get("trans_t0", -1.0), events.get("trans_t1", -1.0))
        m_len = min(n_tot, len(bed))
        bed = bed[:m_len] * (np.convolve(duck, k_d, mode="same")[:m_len, None] * 0.58)
        sfx_buf = np.zeros((n_tot, 2), dtype=np.float32)
        for idx_s, (kind, ts, d_s, g) in enumerate(events["sfx"]):
            fn = {"riser": df._sfx_riser, "impact": df._sfx_impact, "rewind": lambda d, _s: df._sfx_rewind(d), "whoosh": df._sfx_whoosh}[kind]
            df._mix_in(sfx_buf, fn(d_s, seed + idx_s), ts, gain=g)
        mix_wav = tmp / "mix.wav"
        df._write_wav(mix_wav, voice_buf[:m_len] + bed + sfx_buf[:m_len])
        cap_mov = df._render_caption_track(events["voices"], total_dur, tmp)

        out_p = Path(out); out_p.parent.mkdir(parents=True, exist_ok=True)
        v_fc = (
            f"[0:v][1:v]overlay=0:1510:shortest=1,"
            f"drawbox=x=0:y=0:w={W}:h=8:color={bg_hex}@0.90:t=fill,"
            f"drawbox=x=0:y=0:w='min({W},max(2,{W}*t/{total_dur:.3f}))':h=8:color={bar_hex}@1.0:t=fill[vout]"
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
        raise ValueError(f"video police_dossier dựng {final_dur:.1f}s ngắn hơn yêu cầu {min_total:.0f}s")
    return {"genre": "police_dossier", "duration": final_dur, "segments": len(segs), "voice": voice}
