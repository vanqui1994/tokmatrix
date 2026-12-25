"""Công thức edit DIY Craft Studio (Before -> After Satisfying Craft) cho kênh DIY_DE.

Phong cách Sáng Ấm Craft Studio:
  - Nền kem linen sáng (#F6F2EB) + thẻ trắng + nhấn đất nung (#D96B43) & xanh rêu (#3D7A5E) giúp đôi tay & hạt thủ công nổi bật rõ nét.
  - 0–3s Hero Hook: Kéo thẳng cảnh THÀNH PHẨM từ cuối video (~82%..95%) lên đầu ("ERGEBNIS IN 30 SEKUNDEN!") để giữ người xem tò mò cách làm.
  - 4 bước (SCHRITT 1/4 -> 4/4) với khung rộng 960x820 KHÔNG che tay thao tác, tua nhẹ 1.25x đoạn lặp, nhạc lo-fi ấm + SFX chime + giọng Đức Edge TTS (-14 LUFS).
  - Outro trưng bày thành phẩm + kêu gọi chấm điểm 1-10 & Save.
"""
from __future__ import annotations

import base64
import os
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageOps

from bkt_web import dashcam_forensic as df

W, H, FPS, SR = df.W, df.H, df.FPS, df.SR
LINEN = (246, 242, 235)
CARD_W = (255, 255, 255, 252)
INK = (30, 27, 24, 255)
MUTED = (115, 108, 98, 255)
BORDER = (224, 216, 204, 255)
CORAL = (217, 107, 67, 255)
SAGE = (61, 122, 94, 255)
GOLD = (224, 158, 34, 255)
WHITE = (255, 255, 255, 255)
CRAFT_BOX = (60, 440, 960, 840)

# 8 bảng màu studio thủ công theo từng channel_id (mỗi acc 1 màu đồng nhất)
DIY_THEMES: List[Dict[str, Any]] = [
    {"name": "linen_coral", "bg": (246, 242, 235), "a1": (217, 107, 67, 255), "a2": (61, 122, 94, 255)},
    {"name": "sage_terra", "bg": (237, 244, 239), "a1": (45, 114, 88, 255), "a2": (198, 86, 54, 255)},
    {"name": "blush_plum", "bg": (249, 240, 243), "a1": (168, 48, 92, 255), "a2": (72, 110, 124, 255)},
    {"name": "mist_cobalt", "bg": (238, 243, 249), "a1": (37, 99, 212, 255), "a2": (217, 119, 6, 255)},
    {"name": "butter_forest", "bg": (250, 246, 232), "a1": (186, 118, 18, 255), "a2": (38, 108, 76, 255)},
    {"name": "sand_ochre", "bg": (244, 239, 230), "a1": (180, 83, 9, 255), "a2": (15, 118, 110, 255)},
    {"name": "pearl_teal", "bg": (240, 246, 246), "a1": (13, 148, 136, 255), "a2": (205, 72, 62, 255)},
    {"name": "lavender_berry", "bg": (244, 241, 249), "a1": (124, 58, 237, 255), "a2": (217, 107, 67, 255)},
]


def pick_theme(channel_id: int = 0) -> Dict[str, Any]:
    return DIY_THEMES[abs(int(channel_id or 0)) % len(DIY_THEMES)]

_UI = {
    "de": {
        "badge": "DIY STUDIO  •  HANDGEMACHT",
        "hero_h1": "WARTE AUF DAS ERGEBNIS!",
        "hero_sub": "Von Hand gemacht  •  Schritt für Schritt",
        "hero_tag": "FERTIGES ERGEBNIS",
        "hero_note": "So einfach baust du es in 4 Schritten nach!",
        "step_lbl": "SCHRITT {i} / 4",
        "tip_lbl": "CRAFT TIPP",
        "out_pill": "DIY ERGEBNIS  •  BEWERTE ES",
        "out_h1": "VON 1 BIS 10 — WIE FINDEST DU'S?",
        "out_sub": "HANDGEMACHTES UNIKAT",
        "out_cta": "SPEICHERN & BEWERTEN!",
        "out_bot": "SCHREIB DEINE NOTE (1–10)!",
        "tts_hook": "Warte bis zum Ende. Aus winzigen Teilen entsteht gleich dieses handgemachte Unikat.",
        "tts_out": "Von eins bis zehn, wie gefällt dir das fertige Ergebnis? Speicher die Idee und schreib deine Note!",
    },
    "en": {
        "badge": "DIY STUDIO  •  HANDMADE",
        "hero_h1": "WAIT FOR THE FINAL RESULT!",
        "hero_sub": "Handmade step by step",
        "hero_tag": "FINAL RESULT",
        "hero_note": "Here is how it comes together in 4 simple steps!",
        "step_lbl": "STEP {i} / 4",
        "tip_lbl": "CRAFT TIP",
        "out_pill": "DIY RESULT  •  RATE IT",
        "out_h1": "RATE THIS FROM 1 TO 10!",
        "out_sub": "HANDMADE DETAIL",
        "out_cta": "SAVE THIS IDEA!",
        "out_bot": "DROP YOUR SCORE (1–10)!",
        "tts_hook": "Wait for the final reveal. Watch how these tiny pieces turn into a handmade creation.",
        "tts_out": "From one to ten, how would you rate the final result? Save this idea and drop your score!",
    },
}


def _studio_canvas(hole: Tuple[int, int, int, int], th: Dict[str, Any]) -> Tuple[Image.Image, ImageDraw.ImageDraw]:
    img = Image.new("RGBA", (W, H), (*th["bg"], 255))
    dr = ImageDraw.Draw(img)
    dr.rectangle([0, 0, W, 10], fill=th["a1"])
    x0, y0, x1, y1 = hole
    dr.rectangle([x0, y0, x1, y1], fill=(0, 0, 0, 0))
    return img, dr


def _ov_hero(path: Path, title: str, ui: Dict[str, Any], theme: Optional[Dict[str, Any]] = None):
    th = theme or DIY_THEMES[0]
    bx, by, bw, bh = CRAFT_BOX
    img, dr = _studio_canvas((bx, by, bx + bw, by + bh), th)
    pw = dr.textbbox((0, 0), ui["badge"], font=df._font(True, 25))[2] + 44
    df._pill(dr, (W - pw) // 2, 162, ui["badge"], df._font(True, 25), th["a1"], WHITE, px=22, py=9, r=12)
    df._center_text(dr, W // 2, 245, ui["hero_h1"], df._fit_font(ui["hero_h1"], 960, 52), INK)
    df._center_text(dr, W // 2, 326, df._cut_words(title, 34) or ui["hero_sub"], df._fit_font(title or ui["hero_sub"], 940, 31, heavy=False), th["a2"])
    dr.rounded_rectangle([bx - 3, by - 3, bx + bw + 3, by + bh + 3], radius=24, outline=th["a1"], width=4)
    df._pill(dr, bx + 22, by + 20, ui["hero_tag"], df._font(True, 24), th["a2"], WHITE, px=16, py=7, r=10)
    dr.rounded_rectangle([60, 1315, W - 60, 1435], radius=20, fill=CARD_W, outline=BORDER, width=2)
    df._center_text(dr, W // 2, 1356, ui["hero_note"], df._fit_font(ui["hero_note"], 920, 32), INK)
    img.save(path)


def _ov_step(path: Path, step_i: int, title: str, step_title: str, tip: str, ui: Dict[str, Any], theme: Optional[Dict[str, Any]] = None):
    th = theme or DIY_THEMES[0]
    bx, by, bw, bh = CRAFT_BOX
    img, dr = _studio_canvas((bx, by, bx + bw, by + bh), th)
    accent = th["a1"] if step_i % 2 == 1 else th["a2"]
    df._pill(dr, 60, 160, ui["badge"], df._font(True, 23), CARD_W, MUTED, px=18, py=8, border=BORDER)
    df._pill(dr, W - 275, 160, ui["step_lbl"].format(i=step_i), df._font(True, 24), accent, WHITE, px=18, py=8, r=10)
    df._center_text(dr, W // 2, 238, df._cut_words(title, 30), df._fit_font(df._cut_words(title, 30), 960, 44), INK)

    seg_w = (bw - 36) // 4
    for k in range(4):
        sx = bx + k * (seg_w + 12)
        dr.rounded_rectangle([sx, 396, sx + seg_w, 412], radius=6, fill=accent if k < step_i else BORDER)

    dr.rounded_rectangle([bx - 3, by - 3, bx + bw + 3, by + bh + 3], radius=24, outline=accent, width=4)
    dr.rounded_rectangle([60, 1310, W - 60, 1455], radius=20, fill=CARD_W, outline=accent, width=3)
    dr.rounded_rectangle([60, 1310, 76, 1455], radius=8, fill=accent)
    df._pill(dr, 98, 1326, ui["tip_lbl"], df._font(True, 20), accent, WHITE, px=14, py=5, r=8)
    dr.text((98, 1366), df._cut_words(step_title, 36), font=df._fit_font(df._cut_words(step_title, 36), 880, 33), fill=INK)
    dr.text((98, 1408), df._cut_words(tip, 50), font=df._fit_font(df._cut_words(tip, 50), 880, 25, heavy=False), fill=MUTED)
    img.save(path)


def _make_outro(path: Path, fr_jpg: Path, crop, ui: Dict[str, Any], theme: Optional[Dict[str, Any]] = None):
    th = theme or DIY_THEMES[0]
    img = Image.new("RGBA", (W, H), (*th["bg"], 255))
    dr = ImageDraw.Draw(img)
    dr.rectangle([0, 0, W, 10], fill=th["a2"])
    pw = dr.textbbox((0, 0), ui["out_pill"], font=df._font(True, 25))[2] + 44
    df._pill(dr, (W - pw) // 2, 165, ui["out_pill"], df._font(True, 25), INK, WHITE, px=22, py=9, r=12)
    df._center_text(dr, W // 2, 248, ui["out_h1"], df._fit_font(ui["out_h1"], 960, 48), INK)
    df._center_text(dr, W // 2, 322, ui["out_sub"], df._font(True, 32), th["a2"])

    im = ImageOps.fit(Image.open(fr_jpg).crop((crop[0], crop[1], crop[0] + crop[2], crop[1] + crop[3])), (940, 620), method=Image.Resampling.LANCZOS)
    img.paste(im, (70, 410))
    dr.rounded_rectangle([68, 408, 1012, 1032], radius=24, outline=th["a1"], width=4)

    dr.rounded_rectangle([60, 1110, W - 60, 1320], radius=24, fill=INK, outline=GOLD, width=3)
    df._center_text(dr, W // 2, 1152, ui["out_cta"], df._fit_font(ui["out_cta"], 900, 50), GOLD)
    df._center_text(dr, W // 2, 1236, ui["out_bot"], df._fit_font(ui["out_bot"], 900, 38), WHITE)
    img.convert("RGB").save(path, quality=94)


def _make_craft_bed(dur: float, seed: int) -> np.ndarray:
    """Nhạc acoustic ấm nhẹ kiểu DIY/Craft lo-fi (48kHz stereo)."""
    n = int(dur * SR)
    t = np.arange(n, dtype=np.float32) / SR
    notes = [261.63, 329.63, 392.00, 493.88, 293.66, 349.23, 440.00, 523.25]
    mono = np.zeros(n, dtype=np.float32)
    step_s = 0.50
    for i in range(int(dur / step_s) + 1):
        t0 = i * step_s
        i0 = int(t0 * SR)
        if i0 >= n:
            break
        ln = min(n - i0, int(0.85 * SR))
        tt = np.arange(ln, dtype=np.float32) / SR
        f = notes[(i + seed) % len(notes)]
        pluck = (np.sin(2 * np.pi * f * tt) * 0.08 + np.sin(2 * np.pi * f * 2 * tt) * 0.025) * np.exp(-tt * 4.5)
        mono[i0 : i0 + ln] += pluck
    env = np.minimum(1.0, t / 0.6) * np.minimum(1.0, np.maximum(0.0, (dur - t) / 0.6))
    return np.column_stack([mono * env, mono * env])


def _plan_diy_steps(src: str, crop, dur: float, title: str, lang: str, tmp: Path) -> Dict[str, Any]:
    raw_ct = df._clean_title(title)
    ct = raw_ct if lang == "en" else ("" if df._is_english_title(raw_ct) else raw_ct)
    if os.environ.get("TOKMATRIX_FORENSIC_VISION", "1") != "0":
        try:
            grid = df._build_vision_grid(src, [(0.0, dur)], [crop], tmp / "diy_grid.jpg", tmp)
            lang_lbl = "British English" if lang == "en" else "German"
            prompt = (
                f"You are a cozy {lang_lbl} DIY & Craft Shorts editor. Video duration: {dur:.1f}s. Title: {title or 'n/a'}\n"
                "LOOK AT the attached visual grid showing this handmade craft tutorial.\n"
                f"Write a short, warm, satisfying 4-step script in {lang_lbl} (NO emojis, NO hashtags, describe ONLY what is visible):\n"
                "- craft_title (<=26 chars, e.g. 'PERLEN-KARTE SELBER MACHEN')\n"
                "- steps: EXACTLY 4 objects: {\"title\":\"<=26 chars\",\"tip\":\"<=44 chars\",\"say\":\"<=14 words\"}\n"
                'Return ONLY valid JSON: {"craft_title":"...","steps":[...]}'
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
            if isinstance(ans, dict) and isinstance(ans.get("steps"), list) and len(ans["steps"]) >= 4:
                steps = [
                    {
                        "title": df._cut_words(str(s.get("title") or f"STEP {i+1}"), 28),
                        "tip": df._cut_words(str(s.get("tip") or ""), 46),
                        "say": df._short_words(str(s.get("say") or "").strip(), 15),
                    }
                    for i, s in enumerate(ans["steps"][:4])
                ]
                if all(s["say"] for s in steps):
                    return {"craft_title": df._cut_words(str(ans.get("craft_title") or ct or "DIY HANDARBEIT").upper(), 28), "steps": steps, "planner": "gemini"}
        except Exception as e:
            print(f"[diy_craft] Vision fallback: {str(e)[:140]}", flush=True)

    if lang == "en":
        steps = [
            {"title": "PREPARE THE BASE", "tip": "Lay out the pattern cleanly before starting.", "say": "First, prepare the base and line up every tiny piece neatly."},
            {"title": "BUILD THE PATTERN", "tip": "Keep steady tension for crisp edges.", "say": "Now build the main pattern slowly so every line stays even."},
            {"title": "ADD FINE DETAILS", "tip": "Small colour accents bring it to life.", "say": "Next, add the fine details that make the design really pop."},
            {"title": "FINAL TOUCHES", "tip": "Secure the ends neatly for a clean finish.", "say": "Finish off the last details and check out that clean handmade look."},
        ]
        c_title = df._cut_words(ct.upper(), 28) if len(ct) >= 5 else "HANDMADE DIY CRAFT"
    else:
        steps = [
            {"title": "BASIS VORBEREITEN", "tip": "Alle Materialien sauber griffbereit legen.", "say": "Zuerst wird die Basis sauber vorbereitet und die erste Reihe gesetzt."},
            {"title": "MUSTER AUFBAUEN", "tip": "Gleichmäßiger Zug sorgt für klare Formen.", "say": "Jetzt wächst das Muster Stück für Stück mit ruhiger Hand."},
            {"title": "FEINE DETAILS SETZEN", "tip": "Kleine Akzente lassen das Design leuchten.", "say": "Die feinen Details geben dem ganzen Werk sofort richtig Tiefe."},
            {"title": "LETZTER FEINSCHLIFF", "tip": "Sauber abschließen für perfekte Haltbarkeit.", "say": "Noch der letzte Feinschliff, und das handgemachte Unikat ist fertig."},
        ]
        c_title = df._cut_words(ct.upper(), 28) if len(ct) >= 5 else "DIY PERLEN-KUNST"
    return {"craft_title": c_title, "steps": steps, "planner": "fallback"}


def make_diy_craft(
    sources: List[Dict[str, Any]],
    out: str,
    country: str = "DE",
    channel_id: int = 0,
    min_total: float = 0.0,
    seed: int = 1,
) -> Dict[str, Any]:
    """Dựng 1 video DIY Craft Studio (~25-32s) mở bằng thành phẩm cuối clip -> 4 bước -> Outro."""
    from bkt_web import transform_script
    valid = [s for s in (sources or []) if s.get("path") and Path(str(s["path"])).is_file()]
    if not valid:
        raise ValueError("Thiếu file video nguồn hợp lệ cho diy_craft")
    src = str(valid[0]["path"])
    title = str(valid[0].get("title") or "")
    lang = df._lang_of(country or "DE")
    ui = _UI[lang]
    th = pick_theme(channel_id)
    bar_hex = f"0x{th['a1'][0]:02x}{th['a1'][1]:02x}{th['a1'][2]:02x}"
    voice = transform_script.voice_for(country or "DE", channel_id or 0)

    with tempfile.TemporaryDirectory(prefix="diy_") as td:
        tmp = Path(td)
        sw, sh, dur = df.probe_video(src)
        # Giữ khung giữa sạch tay làm thủ công, cắt viền chữ trên/dưới
        cx, cy = df._even(sw * 0.04), df._even(sh * 0.14 if sh > sw else sh * 0.04)
        cw, ch = df._even(sw * 0.92), df._even(sh * 0.68 if sh > sw else sh * 0.92)
        crop = (cx, cy, cw, ch)

        plan = _plan_diy_steps(src, crop, dur, title, lang, tmp)
        print(f"[diy_craft] ({lang}/{plan['planner']}): title={plan['craft_title']!r}", flush=True)

        voice_items = [("hook", ui["tts_hook"])]
        for i, st in enumerate(plan["steps"], 1):
            voice_items.append((f"s{i}", st["say"]))
        voice_items.append(("outro", ui["tts_out"]))
        tts = df._tts_all(voice_items, voice, tmp)

        segs: List[Path] = []
        voices: List[Tuple[float, Dict[str, Any]]] = []
        cur_t = 0.0

        def _add(p: Path) -> Tuple[float, float]:
            nonlocal cur_t
            _, _, d_real = df.probe_video(str(p))
            s0 = cur_t; cur_t += d_real; segs.append(p)
            return s0, d_real

        grade = "eq=contrast=1.06:brightness=0.02:saturation=1.12,colorbalance=rs=0.02:gs=0.01:bs=-0.02"

        # 0) Final Result Hero Hook từ cuối clip (80%..95%)
        ov_h = tmp / "ov_h.png"
        _ov_hero(ov_h, plan["craft_title"], ui, theme=th)
        p_h = tmp / "seg_h.mp4"
        d_h = max(3.4, tts["hook"]["dur"] + 0.40)
        hero_s0 = max(0.2, dur * 0.80)
        df._seg_card(src, p_h, hero_s0, max(1.5, min(3.8, dur - hero_s0 - 0.15)), crop, ov_h, d_h, box=CRAFT_BOX, pan_zoom=True, grade=grade)
        sh0, _ = _add(p_h); voices.append((sh0 + 0.12, tts["hook"]))

        # 1..4) 4 Craft Steps phủ đều từ 4%..88% clip
        usable = max(4.0, dur * 0.84)
        span = usable / 4.0
        for i, st in enumerate(plan["steps"], 1):
            ov_s = tmp / f"ov_s{i}.png"
            _ov_step(ov_s, i, plan["craft_title"], st["title"], st["tip"], ui, theme=th)
            p_s = tmp / f"seg_s{i}.mp4"
            d_s = max(4.4, tts[f"s{i}"]["dur"] + 0.45)
            ss = max(0.2, dur * 0.04 + (i - 1) * span)
            df._seg_card(src, p_s, ss, max(1.6, min(span * 1.1, dur - ss - 0.1)), crop, ov_s, d_s, box=CRAFT_BOX, pan_zoom=(i % 2 == 1), grade=grade)
            st0, _ = _add(p_s); voices.append((st0 + 0.12, tts[f"s{i}"]))

        # 5) Outro showcase thành phẩm cuối clip
        fr_jpg = tmp / "final_craft.jpg"
        df._run([df._bin("ffmpeg"), "-v", "error", "-y", "-ss", f"{max(0.2, dur * 0.90):.2f}", "-i", src, "-frames:v", "1", "-q:v", "2", str(fr_jpg)], timeout=30)
        outro_jpg = tmp / "outro.jpg"
        _make_outro(outro_jpg, fr_jpg, crop, ui, theme=th)
        p_o = tmp / "seg_o.mp4"
        d_o = max(4.4, tts["outro"]["dur"] + 0.45)
        df._seg_outro(outro_jpg, p_o, d_o)
        so0, _ = _add(p_o); voices.append((so0 + 0.15, tts["outro"]))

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
        bed = _make_craft_bed(n_tot / SR, seed)
        m_len = min(n_tot, len(bed))
        bed = bed[:m_len] * (np.convolve(duck, k_d, mode="same")[:m_len, None] * 0.75)
        mix_wav = tmp / "mix.wav"
        df._write_wav(mix_wav, vbuf[:m_len] + bed)
        cap_mov = df._render_caption_track(voices, total_dur, tmp)

        out_p = Path(out); out_p.parent.mkdir(parents=True, exist_ok=True)
        v_fc = (
            f"[0:v][1:v]overlay=0:1510:shortest=1,"
            f"drawbox=x=0:y=0:w={W}:h=8:color=0xe0d8cc@0.9:t=fill,"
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
    return {"genre": "diy_craft", "duration": final_dur, "segments": len(segs), "voice": voice}
