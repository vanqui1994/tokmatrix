"""Remake giữ nguyên hoạt cảnh Canvas tối giản của video gốc (phong cách @bachquytoanthu):
- Xoá sạch phụ đề tiếng Việt ở dải trên (y=260..580) và dòng phụ đề dưới Title Card (y=1040..1098) bằng nội suy nền thông minh
  (giữ nguyên cả vật thể cao như mũ Bạch Vô Thường hoặc hạt mưa).
- Dịch toàn bộ từng câu (30–40 phân đoạn) sang ngôn ngữ đích (en/de/ko/ja) khớp thời lượng từng câu, phân biệt lời dẫn và lời thoại nhân vật.
- Dựng lại typography đúng chuẩn bản gốc: chữ trắng căn giữa bóng đổ mềm cho lời dẫn, nhãn nhân vật chữ hoa vàng khoảng cách rộng
  (YOUNGER BROTHER, OLD FISHERMAN...) + chữ nghiêng đậm cho lời thoại, và phụ đề Title Card (MUSI RIVER SPIRIT • PALEMBANG).
- Lồng tiếng TTS đa giọng theo đúng timestamp từng câu + âm nền dark ambient / tiếng nước mưa (loại bỏ hoàn toàn giọng gốc).
"""
from __future__ import annotations

import asyncio
import json
import re
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont

try:
    from bkt_web.services import gemini
except ImportError:
    from services import gemini  # type: ignore

LANG_NAMES = {"en": "English", "uk": "British English", "de": "German", "ko": "Korean", "ja": "Japanese"}
NARRATOR_VOICES = {
    "en": ("en-US-ChristopherNeural", "+8%", "-6Hz"),
    "uk": ("en-GB-RyanNeural", "+6%", "-6Hz"),
    "de": ("de-DE-ConradNeural", "+6%", "-4Hz"),
    "ko": ("ko-KR-InJoonNeural", "+6%", "-4Hz"),
    "ja": ("ja-JP-KeitaNeural", "+6%", "-4Hz"),
}
DIALOGUE_VOICES = {
    "en": ("en-US-EricNeural", "+8%", "-2Hz"),
    "uk": ("en-GB-ThomasNeural", "+6%", "-2Hz"),
    "de": ("de-DE-KillianNeural", "+6%", "-2Hz"),
    "ko": ("ko-KR-HyunsuNeural", "+6%", "-2Hz"),
    "ja": ("ja-JP-DaichiNeural", "+6%", "-2Hz"),
}


def is_dark_folklore_video(src: Path, source_url: str = "") -> bool:
    """Nhận diện video hoạt hình nền tối phụ đề trên (như @bachquytoanthu, @khuatmatkytruyen)."""
    u = (source_url or "").lower()
    if "bachquytoanthu" in u or "khuatmatkytruyen" in u:
        return True
    try:
        cmd = [
            "ffmpeg", "-v", "error", "-ss", "3", "-i", str(src),
            "-vf", "scale=270:480", "-frames:v", "1", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
        ]
        raw = subprocess.run(cmd, capture_output=True, timeout=15, check=True).stdout
        frame = np.frombuffer(raw, dtype=np.uint8).reshape(480, 270, 3)
        # Vùng đỉnh y=0..60 tối thẫm (trung bình < 28)
        return float(frame[:60, :, :].mean()) < 28.0
    except Exception:
        return False


def probe_video(src: Path) -> Tuple[int, int, float, float]:
    """Trả về (width, height, fps, duration)."""
    cmd = [
        "ffprobe", "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=width,height,r_frame_rate",
        "-show_entries", "format=duration", "-of", "json", str(src)
    ]
    info = json.loads(subprocess.run(cmd, capture_output=True, text=True, check=True).stdout)
    st = info["streams"][0]
    w, h = int(st["width"]), int(st["height"])
    num, den = (st.get("r_frame_rate") or "24/1").split("/")
    fps = float(num) / max(1.0, float(den))
    dur = float(info["format"]["duration"])
    return w, h, fps, dur


def detect_visual_cues(src: Path, segments: List[Dict[str, Any]], work: Path) -> Dict[str, Any]:
    """Quét nhanh video để tìm:
    1. Khung giờ xuất hiện Title Card (chữ lớn ở y=900..1030 + dòng phụ ở y=1040..1098).
    2. Những segment nào có nhãn tên người nói màu vàng ở y=280..385.
    """
    # Quét 2 fps trong 35s đầu để tìm Title Card
    cmd = [
        "ffmpeg", "-v", "error", "-t", "35", "-i", str(src),
        "-vf", "fps=2,scale=270:480", "-f", "rawvideo", "-pix_fmt", "rgb24", "-"
    ]
    raw = subprocess.run(cmd, capture_output=True, check=True).stdout
    frames = np.frombuffer(raw, dtype=np.uint8).reshape(-1, 480, 270, 3)

    title_times: List[float] = []
    for idx, f in enumerate(frames):
        t = idx / 2.0
        # Trong khung 270x480: y=225..258 là chữ lớn, y=258..262 là khoảng trống, y=262..274 là dòng phụ
        main_roi = f[228:255, 30:240]
        gap_roi = f[256:261, 30:240]
        sub_roi = f[262:274, 40:230]
        main_w = float(np.mean((main_roi[:, :, 0] > 200) & (main_roi[:, :, 1] > 200) & (main_roi[:, :, 2] > 200)))
        gap_w = float(np.mean((gap_roi[:, :, 0] > 180) & (gap_roi[:, :, 1] > 180) & (gap_roi[:, :, 2] > 180)))
        sub_w = float(np.mean((sub_roi[:, :, 0] > 120) & (sub_roi[:, :, 1] > 120)))
        if 0.06 <= main_w <= 0.45 and gap_w < 0.03 and sub_w > 0.015:
            title_times.append(t)

    title_window: Optional[Tuple[float, float]] = None
    title_frame_path: Optional[Path] = None
    if title_times:
        t0, t1 = min(title_times), max(title_times) + 0.5
        title_window = (t0, t1)
        mid_t = 0.5 * (t0 + t1)
        title_frame_path = work / "title_card_ref.jpg"
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-ss", f"{mid_t:.2f}", "-i", str(src), "-frames:v", "1", str(title_frame_path)],
            check=False,
        )

    return {"title_window": title_window, "title_frame": str(title_frame_path) if title_frame_path and title_frame_path.is_file() else None}


def translate_segments(job: Dict[str, Any], work: Path) -> Dict[str, Any]:
    """Dịch toàn bộ các segment tiếng Việt sang ngôn ngữ đích, giữ nguyên nhịp kể chuyện và lời thoại."""
    src = Path(job["source"])
    lang = job.get("language") or "en"
    lang_name = LANG_NAMES.get(lang, "English")
    segs = job["transcript"]["segments"]
    cues = detect_visual_cues(src, segs, work)

    numbered = []
    for i, s in enumerate(segs):
        dur = max(1.0, float(s["end"]) - float(s["start"]))
        max_words = max(5, int(round(dur * 2.9)))
        numbered.append(f"[{i}] ({s['start']:.1f}s-{s['end']:.1f}s, max ~{max_words} words): {s['text']}")

    prompt = (
        f"You are adapting a viral Vietnamese dark-folklore animated storytelling video into {lang_name}.\n"
        f"Translate ALL {len(segs)} segments 1-to-1 into chilling, atmospheric, natural {lang_name}.\n"
        "Rules:\n"
        "1. Keep the exact segment index `i` from 0 to N-1. Do NOT merge or skip any segment.\n"
        "2. Each translated line MUST be concise enough to be spoken naturally within its duration window (respect the max words hint).\n"
        "3. Fix ASR homophone errors in the Vietnamese transcript using context (e.g. 'phà Lembang'/'xong mưu xí' -> 'Palembang'/'Musi River', 'an tù ba nhu' -> 'Antu Banyu', 'nhà sản' -> 'stilt house', 'lỗ tròn to bằng đồng xu' -> 'coin-sized round hole').\n"
        "4. If a segment is direct spoken dialogue by a character in the story (e.g. the younger brother shouting for his brother, or the old man warning him), set `speaker` to the character's role in UPPERCASE (e.g. 'YOUNGER BROTHER', 'OLD MAN', 'DRIVER') and wrap `text` in quotation marks. For regular narration, set `speaker` to \"\".\n"
        "5. For the Title Card seen in the video (if any), provide `title_card_main` (e.g. 'ANTU BANYU') and `title_card_sub` (e.g. 'MUSI RIVER SPIRIT • PALEMBANG') in UPPERCASE.\n"
        "Return strict JSON:\n"
        "{\n"
        '  "title": "<Hook title in target language, <= 70 chars>",\n'
        '  "title_card_main": "<ENTITY NAME IN UPPERCASE>",\n'
        '  "title_card_sub": "<SHORT ORIGIN/EPITHET IN UPPERCASE • LOCATION>",\n'
        '  "segments": [{"i": 0, "text": "...", "speaker": ""}, ...]\n'
        "}\n\n"
        "Transcript segments:\n" + "\n".join(numbered)
    )

    parts: List[Dict[str, Any]] = [{"text": prompt}]
    if cues.get("title_frame"):
        import base64
        p = Path(cues["title_frame"])
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(p.read_bytes()).decode()}})

    try:
        data = gemini.generate_json(parts, timeout=180, rounds=2)
    except Exception:
        try:
            from bkt_web import chatgpt_web
        except ImportError:
            import chatgpt_web  # type: ignore
        data = chatgpt_web.ask_parts_json(parts)
    by_idx = {int(item["i"]): item for item in (data.get("segments") or []) if isinstance(item, dict) and "i" in item}

    translated: List[Dict[str, Any]] = []
    for i, s in enumerate(segs):
        got = by_idx.get(i) or {}
        txt = str(got.get("text") or s["text"]).strip()
        sp = str(got.get("speaker") or "").strip().upper()
        translated.append({
            "i": i,
            "start": float(s["start"]),
            "end": float(s["end"]),
            "vi": s["text"],
            "text": txt,
            "speaker": sp,
        })

    return {
        "title": str(data.get("title") or job.get("title") or "Folklore Legend").strip()[:90],
        "title_card_main": str(data.get("title_card_main") or "").strip().upper(),
        "title_card_sub": str(data.get("title_card_sub") or "").strip().upper(),
        "title_window": cues.get("title_window"),
        "segments": translated,
    }


async def _tts_one(idx: int, text: str, speaker: str, lang: str, out_mp3: Path, sem: asyncio.Semaphore) -> None:
    import edge_tts
    clean = re.sub(r'[“”"]', "", text).strip()
    if not clean:
        return
    voice, rate, pitch = DIALOGUE_VOICES.get(lang, DIALOGUE_VOICES["en"]) if speaker else NARRATOR_VOICES.get(lang, NARRATOR_VOICES["en"])
    async with sem:
        for attempt in range(3):
            try:
                comm = edge_tts.Communicate(clean, voice=voice, rate=rate, pitch=pitch)
                await comm.save(str(out_mp3))
                if out_mp3.is_file() and out_mp3.stat().st_size > 200:
                    return
            except Exception:
                await asyncio.sleep(1.0 * (attempt + 1))


def build_audio_track(src: Path, segments: List[Dict[str, Any]], lang: str, duration: float, work: Path) -> Path:
    """Tạo file âm thanh hoàn chỉnh: giọng đọc TTS từng câu khớp timestamp + âm nền u ám đã tách bỏ giọng Việt."""
    tts_dir = work / "tts_faithful"
    tts_dir.mkdir(parents=True, exist_ok=True)

    async def _run_all():
        sem = asyncio.Semaphore(4)
        tasks = []
        for s in segments:
            mp3 = tts_dir / f"seg_{s['i']:03d}.mp3"
            if not (mp3.is_file() and mp3.stat().st_size > 200):
                tasks.append(_tts_one(s["i"], s["text"], s.get("speaker", ""), lang, mp3, sem))
        if tasks:
            await asyncio.gather(*tasks)

    asyncio.run(_run_all())

    sr = 24000
    total_samples = int(duration * sr) + sr
    voice_track = np.zeros(total_samples, dtype=np.float32)

    for idx, s in enumerate(segments):
        mp3 = tts_dir / f"seg_{s['i']:03d}.mp3"
        if not mp3.is_file():
            continue
        next_start = float(segments[idx + 1]["start"]) if idx + 1 < len(segments) else duration
        slot_dur = max(0.6, min(float(s["end"]) + 0.35, next_start - 0.06) - float(s["start"]))

        # Giải mã MP3 sang PCM float32 24kHz mono
        raw = subprocess.run(
            ["ffmpeg", "-v", "error", "-i", str(mp3), "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
            capture_output=True, check=False,
        ).stdout
        pcm = np.frombuffer(raw, dtype=np.float32)
        if pcm.size == 0:
            continue
        # Cắt khoảng lặng đầu/cuối
        non_silent = np.where(np.abs(pcm) > 0.008)[0]
        if non_silent.size > 10:
            pcm = pcm[max(0, int(non_silent[0]) - 600): min(pcm.size, int(non_silent[-1]) + 900)]

        clip_dur = pcm.size / sr
        if clip_dur > slot_dur:
            speed = min(1.38, clip_dur / max(0.4, slot_dur - 0.04))
            if speed > 1.02:
                raw_fast = subprocess.run(
                    ["ffmpeg", "-v", "error", "-f", "f32le", "-ac", "1", "-ar", str(sr), "-i", "-",
                     "-af", f"atempo={speed:.3f}", "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
                    input=pcm.tobytes(), capture_output=True, check=False,
                ).stdout
                if raw_fast:
                    pcm = np.frombuffer(raw_fast, dtype=np.float32)

        pos = max(0, int(float(s["start"]) * sr))
        end_pos = min(total_samples, pos + pcm.size)
        if end_pos > pos:
            voice_track[pos:end_pos] += pcm[: end_pos - pos]

    # Chuẩn hoá biên độ giọng đọc
    peak = float(np.max(np.abs(voice_track))) if voice_track.size else 0.0
    if peak > 0.01:
        voice_track = voice_track / peak * 0.88

    # Tạo âm nền: lấy kênh trầm/ambience từ video gốc (khử giọng trung tâm) + drone trầm tâm linh
    amb_raw = subprocess.run(
        [
            "ffmpeg", "-v", "error", "-i", str(src),
            "-af", "pan=mono|c0=0.5*c0-0.5*c1,lowpass=f=280,highpass=f=35,volume=1.5",
            "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"
        ],
        capture_output=True, check=False,
    ).stdout
    amb = np.frombuffer(amb_raw, dtype=np.float32)
    if amb.size < total_samples:
        amb = np.pad(amb, (0, total_samples - amb.size))
    else:
        amb = amb[:total_samples]

    # Thêm lớp dark drone nhẹ (55Hz + 110Hz u ám)
    t_arr = np.arange(total_samples, dtype=np.float32) / sr
    drone = (
        0.025 * np.sin(2 * np.pi * 55.0 * t_arr)
        + 0.015 * np.sin(2 * np.pi * 82.4 * t_arr)
        + 0.010 * np.sin(2 * np.pi * 110.0 * t_arr) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.18 * t_arr))
    ).astype(np.float32)

    mixed = np.clip(voice_track + amb * 0.35 + drone, -0.98, 0.98)[: int(duration * sr)]
    out_m4a = work / "faithful_audio.m4a"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "f32le", "-ac", "1", "-ar", str(sr), "-i", "-",
            "-c:a", "aac", "-b:a", "160k", str(out_m4a),
        ],
        input=mixed.tobytes(), check=True,
    )
    return out_m4a


def _load_fonts(scale: float = 1.0) -> Tuple[Any, Any, Any, Any]:
    sz_med = max(18, int(round(38 * scale)))
    sz_bold = max(18, int(round(40 * scale)))
    sz_sp = max(12, int(round(21 * scale)))
    sz_sub = max(12, int(round(23 * scale)))
    for path in (
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/HelveticaNeue.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ):
        if Path(path).is_file():
            try:
                if "AppleSDGothicNeo" in path:
                    return (
                        ImageFont.truetype(path, sz_med, index=3),
                        ImageFont.truetype(path, sz_bold, index=6),
                        ImageFont.truetype(path, sz_sp, index=6),
                        ImageFont.truetype(path, sz_sub, index=3),
                    )
                if "NotoSansCJK" in path:
                    bold_cjk = path.replace("Regular", "Bold")
                    b_path = bold_cjk if Path(bold_cjk).is_file() else path
                    return (
                        ImageFont.truetype(path, sz_med, index=0),
                        ImageFont.truetype(b_path, sz_bold, index=0),
                        ImageFont.truetype(b_path, sz_sp, index=0),
                        ImageFont.truetype(path, sz_sub, index=0),
                    )
                if path.endswith(".ttc"):
                    return (
                        ImageFont.truetype(path, sz_med, index=1),
                        ImageFont.truetype(path, sz_bold, index=4),
                        ImageFont.truetype(path, sz_sp, index=1),
                        ImageFont.truetype(path, sz_sub, index=0),
                    )
                bold_p = path.replace("Regular", "Bold").replace("DejaVuSans.ttf", "DejaVuSans-Bold.ttf")
                f_med = ImageFont.truetype(path, sz_med)
                f_bold = ImageFont.truetype(bold_p if Path(bold_p).is_file() else path, sz_bold)
                f_sp = ImageFont.truetype(bold_p if Path(bold_p).is_file() else path, sz_sp)
                f_sub = ImageFont.truetype(path, sz_sub)
                return f_med, f_bold, f_sp, f_sub
            except Exception:
                continue
    default = ImageFont.load_default()
    return default, default, default, default


def _render_subtitle_patch(
    w: int,
    band_h: int,
    text: str,
    speaker: str,
    fonts: Tuple[Any, Any, Any, Any],
    highlights: Optional[List[str]] = None,
    plaque: bool = False,
    hide_sub: bool = False,
) -> Tuple[np.ndarray, np.ndarray]:
    """Vẽ sẵn mảng (rgb, alpha) kích thước (band_h, w) cho một câu phụ đề (hỗ trợ hộp highlight đỏ thẫm & bảng gỗ, đa ngôn ngữ EN/DE/KO/JA)."""
    pil = Image.new("RGBA", (w, band_h), (0, 0, 0, 0))
    if hide_sub or not (text or "").strip():
        arr = np.array(pil)
        return arr[:, :, :3].astype(np.float32), (arr[:, :, 3:4].astype(np.float32)) / 255.0

    f_med, f_bold, f_sp, _ = fonts
    scale = w / 1080.0
    draw = ImageDraw.Draw(pil)

    use_font = f_bold if (speaker or plaque or highlights) else f_med
    max_w = int(w * (0.78 if plaque else 0.85))
    norm_text = " ".join(text.split())

    hl_spans: List[Tuple[int, int]] = []
    for hl in (highlights or []):
        hl_c = " ".join(str(hl).split())
        if len(hl_c) >= 2:
            pos = norm_text.lower().find(hl_c.lower())
            if pos >= 0:
                hl_spans.append((pos, pos + len(hl_c)))

    lines: List[str] = []
    line_ranges: List[Tuple[int, int]] = []
    # Nếu là tiếng Nhật (ít khoảng trắng) thì ngắt dòng theo ký tự; ngược lại ngắt theo từ
    has_cjk_no_space = sum(1 for ch in norm_text if ord(ch) > 0x3000) > 6 and norm_text.count(" ") < 3
    if has_cjk_no_space:
        cur = ""
        cur_c0 = 0
        for idx_ch, ch in enumerate(norm_text):
            test = cur + ch
            bbox = draw.textbbox((0, 0), test, font=use_font)
            if not cur or (bbox[2] - bbox[0] <= max_w):
                if not cur:
                    cur_c0 = idx_ch
                cur = test
            else:
                lines.append(cur)
                line_ranges.append((cur_c0, cur_c0 + len(cur)))
                cur = ch
                cur_c0 = idx_ch
        if cur:
            lines.append(cur)
            line_ranges.append((cur_c0, cur_c0 + len(cur)))
    else:
        words = norm_text.split(" ") if norm_text else []
        cur = ""
        cur_c0 = 0
        cursor = 0
        for word in words:
            w_len = len(word)
            if not cur:
                cur = word
                cur_c0 = cursor
            else:
                test = cur + " " + word
                bbox = draw.textbbox((0, 0), test, font=use_font)
                if bbox[2] - bbox[0] <= max_w:
                    cur = test
                else:
                    lines.append(cur)
                    line_ranges.append((cur_c0, cur_c0 + len(cur)))
                    cur = word
                    cur_c0 = cursor
            cursor += w_len + 1
        if cur:
            lines.append(cur)
            line_ranges.append((cur_c0, cur_c0 + len(cur)))

    line_h = int(round(56 * scale))
    total_h = len(lines) * line_h
    center_y = int(band_h * 0.48)
    start_y = center_y - total_h // 2

    if plaque and lines:
        pad_x = int(round(42 * scale))
        pad_y = int(round(28 * scale))
        max_lw = max(draw.textbbox((0, 0), ln, font=use_font)[2] for ln in lines)
        bx0 = max(int(w * 0.06), (w - max_lw) // 2 - pad_x)
        bx1 = min(int(w * 0.94), (w + max_lw) // 2 + pad_x)
        by0 = max(6, start_y - pad_y)
        by1 = min(band_h - 6, start_y + total_h + pad_y - 6)
        draw.rectangle((bx0, by0, bx1, by1), fill=(94, 60, 34, 244), outline=(212, 168, 76, 255), width=4)
        draw.rectangle((bx0 + 8, by0 + 8, bx1 - 8, by1 - 8), outline=(22, 14, 10, 235), width=2)

    if speaker:
        start_y += int(round(20 * scale))
        sp_text = "   ".join(list(speaker.upper()))
        sb = draw.textbbox((0, 0), sp_text, font=f_sp)
        sx = (w - (sb[2] - sb[0])) // 2
        sy = max(4, start_y - int(round(44 * scale)))
        draw.text((sx + 2, sy + 2), sp_text, font=f_sp, fill=(0, 0, 0, 185))
        draw.text((sx, sy), sp_text, font=f_sp, fill=(216, 166, 86, 255))

    for i, line in enumerate(lines):
        lb = draw.textbbox((0, 0), line, font=use_font)
        lx = (w - (lb[2] - lb[0])) // 2
        ly = start_y + i * line_h
        lc0, lc1 = line_ranges[i]
        for hc0, hc1 in hl_spans:
            ov0 = max(lc0, hc0) - lc0
            ov1 = min(lc1, hc1) - lc0
            if ov1 > ov0:
                p0 = draw.textbbox((0, 0), line[:ov0], font=use_font)[2] if ov0 > 0 else 0
                p1 = draw.textbbox((0, 0), line[:ov1], font=use_font)[2]
                draw.rectangle(
                    (lx + p0 - 8, ly - 3, lx + p1 + 8, ly + int(round(46 * scale))),
                    fill=(156, 35, 24, 248),
                )
        for dx, dy in [(-2, 0), (2, 0), (0, -2), (0, 2), (0, 3)]:
            draw.text((lx + dx, ly + dy), line, font=use_font, fill=(0, 0, 0, 185))
        draw.text((lx, ly), line, font=use_font, fill=(246, 246, 248, 255))

    arr = np.array(pil)
    rgb = arr[:, :, :3].astype(np.float32)
    alpha = (arr[:, :, 3:4].astype(np.float32)) / 255.0
    return rgb, alpha


def _render_title_card_patch(
    w: int, band_h: int, title_main: str, title_sub: str, fonts: Tuple[Any, Any, Any, Any]
) -> Tuple[np.ndarray, Any]:
    """Vẽ lại toàn bộ Title Card đa ngôn ngữ (EN/DE/KO/JA) kèm đường viền trang trí vàng cổ điển."""
    scale = w / 1080.0
    pil = Image.new("RGBA", (w, band_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(pil)

    f_main = fonts[1]
    for path in (
        "/System/Library/Fonts/AppleSDGothicNeo.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/System/Library/Fonts/HelveticaNeue.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ):
        if Path(path).is_file():
            try:
                idx = 6 if "AppleSDGothicNeo" in path else (4 if "HelveticaNeue" in path else 0)
                f_main = (
                    ImageFont.truetype(path, max(32, int(round(68 * scale))), index=idx)
                    if path.endswith(".ttc")
                    else ImageFont.truetype(path, max(32, int(round(68 * scale))))
                )
                break
            except Exception:
                continue
    f_sub = fonts[3]

    cy = band_h // 2
    line_y = cy - int(round(80 * scale))
    half_line = int(round(250 * scale))
    gap_line = int(round(28 * scale))
    diamond_r = max(4, int(round(9 * scale)))
    draw.line([(w // 2 - half_line, line_y), (w // 2 - gap_line, line_y)], fill=(216, 172, 92, 185), width=max(1, int(round(2 * scale))))
    draw.line([(w // 2 + gap_line, line_y), (w // 2 + half_line, line_y)], fill=(216, 172, 92, 185), width=max(1, int(round(2 * scale))))
    draw.polygon(
        [(w // 2, line_y - diamond_r), (w // 2 + diamond_r, line_y), (w // 2, line_y + diamond_r), (w // 2 - diamond_r, line_y)],
        fill=(216, 172, 92, 225),
    )

    main_clean = " ".join((title_main or "FOLKLORE").upper().split())
    mb = draw.textbbox((0, 0), main_clean, font=f_main)
    mx = (w - (mb[2] - mb[0])) // 2
    my = cy - int(round(58 * scale))
    for dx, dy in [(-3, 0), (3, 0), (0, -3), (0, 3), (0, 5)]:
        draw.text((mx + dx, my + dy), main_clean, font=f_main, fill=(0, 0, 0, 210))
    draw.text((mx, my), main_clean, font=f_main, fill=(246, 238, 214, 255))

    if title_sub:
        spaced = "   ".join(list(title_sub.upper()))
        tb = draw.textbbox((0, 0), spaced, font=f_sub)
        while (tb[2] - tb[0]) > w * 0.90 and "  " in spaced:
            spaced = spaced.replace("  ", " ", 1)
            tb = draw.textbbox((0, 0), spaced, font=f_sub)
        tx = (w - (tb[2] - tb[0])) // 2
        ty = cy + int(round(42 * scale))
        draw.text((tx + 2, ty + 2), spaced, font=f_sub, fill=(0, 0, 0, 195))
        draw.text((tx, ty), spaced, font=f_sub, fill=(218, 176, 98, 240))

    arr = np.array(pil)
    return arr[:, :, :3].astype(np.float32), (arr[:, :, 3:4].astype(np.float32)) / 255.0


def _render_header_patch(w: int, band_h: int, font_sp: Any, curio_mode: bool = False) -> Tuple[np.ndarray, np.ndarray]:
    """Vẽ nhãn series cố định ở đỉnh khung hình (y=130..185)."""
    scale = w / 1080.0
    pil = Image.new("RGBA", (w, band_h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(pil)
    hdr = "•   Y I N - Y A N G   C U R I O   S H O P   •" if curio_mode else "•   D A R K   F O L K L O R E   A R C H I V E S   •"
    hb = draw.textbbox((0, 0), hdr, font=font_sp)
    hx = (w - (hb[2] - hb[0])) // 2
    hy = max(2, (band_h - (hb[3] - hb[1])) // 2)
    draw.text((hx + 1, hy + 1), hdr, font=font_sp, fill=(0, 0, 0, 160))
    draw.text((hx, hy), hdr, font=font_sp, fill=(212, 174, 104, 175))
    arr = np.array(pil)
    return arr[:, :, :3].astype(np.float32), (arr[:, :, 3:4].astype(np.float32)) / 255.0


def clean_subtitle_band(rgb: np.ndarray, y1: int, y2: int, x_pad: int, alpha_row: np.ndarray) -> None:
    """Xoá chữ tiếng Việt trong dải rgb[y1:y2, :] trực tiếp (in-place)."""
    w = rgb.shape[1]
    roi = rgb[y1:y2, :].astype(np.float32)
    left_col = np.median(roi[:, :x_pad, :], axis=1)
    right_col = np.median(roi[:, w - x_pad :, :], axis=1)
    grad = left_col[:, None, :] * (1.0 - alpha_row) + right_col[:, None, :] * alpha_row

    # Kiểm tra xem có vật thể dọc (như mũ cao) cắt qua dải phụ đề không
    top_diff = float(np.percentile(np.abs(roi[:20, x_pad:-x_pad, :] - grad[:20, x_pad:-x_pad, :]), 95))
    bot_diff = float(np.percentile(np.abs(roi[-20:, x_pad:-x_pad, :] - grad[-20:, x_pad:-x_pad, :]), 95))
    if max(top_diff, bot_diff) < 18.0:
        rgb[y1:y2, :] = np.clip(grad, 0, 255).astype(np.uint8)
        return

    lum = 0.299 * roi[:, :, 0] + 0.587 * roi[:, :, 1] + 0.114 * roi[:, :, 2]
    bright = lum > 140
    bright[:, :x_pad] = False
    bright[:, w - x_pad :] = False
    if not np.any(bright):
        return
    mask_pil = Image.fromarray((bright * 255).astype(np.uint8)).filter(ImageFilter.MaxFilter(15))
    mask = np.array(mask_pil) > 0
    cleaned = roi.copy()
    for x in range(x_pad, w - x_pad):
        col_m = mask[:, x]
        if not np.any(col_m):
            continue
        valid_y = np.where(~col_m)[0]
        if valid_y.size >= 2:
            m_idx = np.where(col_m)[0]
            for c in range(3):
                cleaned[col_m, x, c] = np.interp(m_idx, valid_y, roi[valid_y, x, c])
        else:
            cleaned[col_m, x, :] = grad[col_m, x, :]
    rgb[y1:y2, :] = np.clip(cleaned, 0, 255).astype(np.uint8)


def clean_title_card_band(rgb: np.ndarray, ty1: int, ty2: int, pad: int, alpha_row: np.ndarray) -> None:
    """Xoá sạch toàn bộ cụm chữ Title Card gốc trước khi lật ngang khung hình."""
    w = rgb.shape[1]
    roi = rgb[ty1:ty2, :].astype(np.float32)
    left_c = np.median(roi[:, :pad, :], axis=1)
    right_c = np.median(roi[:, w - pad :, :], axis=1)
    grad = left_c[:, None, :] * (1.0 - alpha_row) + right_c[:, None, :] * alpha_row
    rgb[ty1:ty2, :] = np.clip(grad, 0, 255).astype(np.uint8)


def apply_visual_restyle(
    rgb: np.ndarray,
    t: float,
    stage_ramp: np.ndarray,
    orb_seeds: Tuple[np.ndarray, np.ndarray, np.ndarray],
) -> np.ndarray:
    """Biến đổi toàn diện khung hình để chống trùng lặp TikTok mà vẫn giữ trọn hoạt cảnh @bachquytoanthu:
    1. Lật ngang (mirror left <-> right) toàn bộ bối cảnh sau khi đã xoá chữ gốc.
    2. Chuyển động camera động (Ken Burns zoom 1.06x..1.10x + pan mượt theo thời gian).
    3. Đổi bảng màu: sông/trời rêu nâu -> Midnight Indigo-Teal; thuyền/áo đỏ -> Vàng Hổ Phách; áo xanh -> Đỏ Thẫm;
       giữ nguyên đầu lâu/khuôn mặt trắng kem và nét vẽ đen.
    4. Vẽ thêm lớp hiệu ứng Canvas: đom đóm ma trơi (spirit wisps), mưa xiên và khóm lau sậy tiền cảnh đung đưa.
    """
    h, w, _ = rgb.shape
    scale_x = w / 1080.0
    scale_y = h / 1920.0

    # 1. Lật ngang khung hình
    work = rgb[:, ::-1, :]

    # 2. Camera zoom & pan mượt
    zoom = 1.07 + 0.03 * float(np.sin(t * 0.35))
    nh, nw = int(round(h * zoom)), int(round(w * zoom))
    dx = int(round((nw - w) * (0.5 + 0.32 * float(np.cos(t * 0.27)))))
    dy = int(round((nh - h) * (0.55 + 0.20 * float(np.sin(t * 0.41)))))
    x0 = max(0, min(nw - w, dx))
    y0 = max(0, min(nh - h, dy))
    # Crop trực tiếp từ khung gốc tương đương rồi phóng to về (w, h) để tối ưu tốc độ
    cw = max(64, int(round(w / zoom)))
    ch = max(64, int(round(h / zoom)))
    cx0 = max(0, min(w - cw, int(round(x0 / zoom))))
    cy0 = max(0, min(h - ch, int(round(y0 / zoom))))
    cropped = work[cy0 : cy0 + ch, cx0 : cx0 + cw, :]
    work = np.asarray(Image.fromarray(cropped).resize((w, h), Image.Resampling.BILINEAR), dtype=np.uint8)

    # 3. Đổi bảng màu (Midnight Indigo-Teal + đổi màu thuyền/trang phục)
    f = work.astype(np.float32)
    r, g, b = f[:, :, 0], f[:, :, 1], f[:, :, 2]
    lum = 0.299 * r + 0.587 * g + 0.114 * b
    sat = np.maximum(np.maximum(r, g), b) - np.minimum(np.minimum(r, g), b)

    pale_mask = np.clip((lum - 140.0) / 35.0, 0.0, 1.0) * np.clip((52.0 - sat) / 30.0, 0.0, 1.0)
    red_mask = np.clip((r - g - 28.0) / 35.0, 0.0, 1.0) * np.clip((r - 95.0) / 40.0, 0.0, 1.0) * stage_ramp
    blue_mask = (
        np.clip((b - r - 60.0) / 22.0, 0.0, 1.0)
        * np.clip((b - g - 24.0) / 20.0, 0.0, 1.0)
        * np.clip((64.0 - r) / 18.0, 0.0, 1.0)
        * stage_ramp
    )

    env_r = r * 0.54 + b * 0.10
    env_g = g * 0.88 + b * 0.12 + 5.0
    env_b = b * 1.32 + g * 0.26 + 14.0

    nr = env_r * (1.0 - red_mask) + (r * 1.02 + 12.0) * red_mask
    ng = env_g * (1.0 - red_mask) + (r * 0.68 + g * 0.25) * red_mask
    nb = env_b * (1.0 - red_mask) + (b * 0.45) * red_mask

    nr = nr * (1.0 - blue_mask) + (b * 0.95 + 22.0) * blue_mask
    ng = ng * (1.0 - blue_mask) + (g * 0.48) * blue_mask
    nb = nb * (1.0 - blue_mask) + (b * 0.58 + 10.0) * blue_mask

    f[:, :, 0] = nr * (1.0 - pale_mask) + r * pale_mask
    f[:, :, 1] = ng * (1.0 - pale_mask) + g * pale_mask
    f[:, :, 2] = nb * (1.0 - pale_mask) + b * pale_mask

    out = np.clip(f, 0, 255).astype(np.uint8)

    # 4. Lớp hiệu ứng Canvas (đom đóm ma trơi, mưa đêm, lau sậy tiền cảnh)
    pil = Image.fromarray(out)
    draw = ImageDraw.Draw(pil, "RGBA")
    ox_base, oy_base, o_rad = orb_seeds
    for k in range(len(ox_base)):
        bx = float((ox_base[k] + np.sin(t * 0.65 + k) * 34.0 * scale_x) % w)
        by = float(680.0 * scale_y + (oy_base[k] - t * (19.0 + (k % 7)) * scale_y) % (1180.0 * scale_y))
        rad = float(o_rad[k])
        alpha_o = int(62 + 44 * np.sin(t * 2.1 + k))
        draw.ellipse((bx - rad * 2.8, by - rad * 2.8, bx + rad * 2.8, by + rad * 2.8), fill=(240, 190, 95, alpha_o // 4))
        draw.ellipse((bx - rad, by - rad, bx + rad, by + rad), fill=(255, 232, 168, alpha_o))

    rain_w = max(1, int(round(2 * scale_x)))
    for k in range(24):
        rx = int((k * 97 * scale_x + t * 190 * scale_x) % (w + 120 * scale_x) - 60 * scale_x)
        ry = int((k * 173 * scale_y + t * 680 * scale_y) % (1350 * scale_y) + 520 * scale_y)
        draw.line([(rx, ry), (rx - int(14 * scale_x), ry + int(52 * scale_y))], fill=(175, 205, 230, 36), width=rain_w)

    reed_w = max(2, int(round(5 * scale_x)))
    for side in (-1, 1):
        base_x = int(50 * scale_x) if side == -1 else w - int(50 * scale_x)
        for blade in range(-3, 4):
            bx0 = base_x + int(blade * 16 * scale_x)
            sway = int((12 * np.sin(t * 1.4 + blade * 0.7) - side * (22 - blade * 5)) * scale_x)
            bh = int((135 + (abs(blade) % 3) * 40) * scale_y)
            draw.line([(bx0, h), (bx0 + sway, h - bh)], fill=(5, 10, 16, 215), width=reed_w)

    return np.asarray(pil, dtype=np.uint8).copy()


def render_faithful_video(src: Optional[Path], script: Dict[str, Any], audio_path: Path, out_mp4: Path, work: Path) -> Path:
    """Dựng video hoàn chỉnh giữ nguyên 100% cốt truyện & mạch phân đoạn của @bachquytoanthu / @taphoaamduong,
    nhưng thay thế toàn bộ nhân vật, bối cảnh và đạo cụ bằng đồ họa 2D Dark-Folklore / Yin-Yang Curio Shop mới.
    """
    try:
        from bkt_web.dark_folklore_stage import render_dynamic_folklore_frame
    except ImportError:
        from dark_folklore_stage import render_dynamic_folklore_frame  # type: ignore

    curio_mode = bool(script.get("curio_mode"))
    if script.get("duration"):
        dur = float(script["duration"])
    elif src and src.is_file():
        _, _, _, dur = probe_video(src)
    else:
        dur = max(12.0, float((script.get("segments") or [{}])[-1].get("end", 30.0)))

    w, h = 1080, 1920
    anim_fps = 15.0
    total_frames = int(dur * anim_fps)
    scale_y = h / 1920.0
    scale_x = w / 1080.0
    if curio_mode:
        y1, y2 = int(round(205 * scale_y)), int(round(825 * scale_y))
    else:
        y1, y2 = int(round(245 * scale_y)), int(round(590 * scale_y))
    band_h = y2 - y1

    ty1, ty2 = int(round(880 * scale_y)), int(round(1120 * scale_y))
    tband_h = ty2 - ty1

    hy1, hy2 = int(round(130 * scale_y)), int(round(186 * scale_y))
    hband_h = hy2 - hy1

    fonts = _load_fonts(scale_x)
    hdr_rgb, hdr_a = _render_header_patch(w, hband_h, fonts[2], curio_mode=curio_mode)
    segments = script["segments"]
    patches: List[Tuple[float, float, np.ndarray, np.ndarray]] = []
    for idx, s in enumerate(segments):
        hide_sub = bool(curio_mode and (s.get("scene") == "curio_counter" or idx == 0))
        p_rgb, p_a = _render_subtitle_patch(
            w,
            band_h,
            s["text"],
            s.get("speaker", ""),
            fonts,
            highlights=s.get("highlights"),
            plaque=bool(s.get("plaque")),
            hide_sub=hide_sub,
        )
        next_s = float(segments[idx + 1]["start"]) if idx + 1 < len(segments) else dur
        end_t = min(float(s["end"]) + 0.15, next_s - 0.02)
        patches.append((float(s["start"]), max(float(s["start"]) + 0.4, end_t), p_rgb, p_a))

    title_win = script.get("title_window")
    title_main = script.get("title_card_main") or "ANTU BANYU"
    title_sub = script.get("title_card_sub") or ""
    tc_patch = _render_title_card_patch(w, tband_h, title_main, title_sub, fonts) if (title_win and not curio_mode) else None

    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    enc_cmd = [
        "ffmpeg", "-y", "-v", "error",
        "-f", "rawvideo", "-pix_fmt", "rgb24", "-s", f"{w}x{h}", "-r", f"{anim_fps:.4f}", "-i", "-",
        "-i", str(audio_path),
        "-map", "0:v:0", "-map", "1:a:0",
        "-vf", "fps=30",
        "-c:v", "libx264", "-preset", "veryfast", "-threads", "2", "-crf", "20", "-pix_fmt", "yuv420p",
        "-c:a", "copy", "-shortest", str(out_mp4),
    ]
    try:
        from bkt_web.autopilot.proc import lower_priority as _lower_prio
    except Exception:
        _lower_prio = None

    enc = subprocess.Popen(enc_cmd, stdin=subprocess.PIPE, preexec_fn=_lower_prio)
    seg_ptr = 0
    n_segs = len(patches)

    try:
        assert enc.stdin is not None
        for frame_idx in range(total_frames):
            t = frame_idx / anim_fps
            # 1. Vẽ hoàn toàn mới sân khấu 2D Dark-Folklore / Yin-Yang Curio Shop
            rgb = render_dynamic_folklore_frame(t, w, h, script)

            # 2. Vẽ nhãn series ở đỉnh
            hroi = rgb[hy1:hy2, :].astype(np.float32)
            rgb[hy1:hy2, :] = np.clip(hroi * (1.0 - hdr_a) + hdr_rgb * hdr_a, 0, 255).astype(np.uint8)

            # 3. Vẽ phụ đề tiếng Anh đang hoạt động tại thời điểm t
            while seg_ptr < n_segs and patches[seg_ptr][1] < t:
                seg_ptr += 1
            if seg_ptr < n_segs:
                s_start, s_end, p_rgb, p_a = patches[seg_ptr]
                if s_start <= t <= s_end:
                    fade = min(1.0, (t - s_start) / 0.15, (s_end - t) / 0.15)
                    fade = max(0.0, fade)
                    a = p_a * fade
                    roi = rgb[y1:y2, :].astype(np.float32)
                    rgb[y1:y2, :] = np.clip(roi * (1.0 - a) + p_rgb * a, 0, 255).astype(np.uint8)

            # 4. Nếu đang trong khung giờ Title Card, vẽ Title Card tiếng Anh mới
            in_title = bool(title_win and tc_patch and (title_win[0] - 0.35 <= t <= title_win[1] + 0.35))
            if in_title and tc_patch is not None:
                tc_rgb, tc_a = tc_patch
                tfade = min(1.0, (t - (title_win[0] - 0.35)) / 0.35, ((title_win[1] + 0.35) - t) / 0.35)
                ta = tc_a * max(0.0, tfade)
                troi = rgb[ty1:ty2, :].astype(np.float32)
                rgb[ty1:ty2, :] = np.clip(troi * (1.0 - ta) + tc_rgb * ta, 0, 255).astype(np.uint8)

            enc.stdin.write(rgb.tobytes())
            time.sleep(0.002)
    finally:
        if enc.stdin:
            enc.stdin.close()
        enc.wait()

    if enc.returncode != 0 or not out_mp4.is_file() or out_mp4.stat().st_size < 50_000:
        raise RuntimeError("Lỗi ghép video faithful remake")
    return out_mp4


def translate_carousel_slides(slide_paths: List[Path], lang: str = "en", title_hint: str = "") -> Dict[str, Any]:
    """Đọc toàn bộ bộ ảnh slide (như kênh @taphoaamduong) qua Gemini Vision, trích xuất nội dung từng slide
    và dịch sang ngôn ngữ đích kèm cụm từ highlight đỏ thẫm & phân cảnh 2D tương ứng.
    """
    import base64

    lang_name = LANG_NAMES.get(lang, "English")
    n_slides = len(slide_paths)
    prompt = (
        f"You are adapting a {n_slides}-slide Vietnamese dark-folklore / spiritual curio-shop photo carousel "
        f"(style: 'Tiệm Tạp Hóa Âm Dương' / 'Yin-Yang Curio Shop') into a voiced animated 2D video in {lang_name}.\n"
        f"Original post title hint: {title_hint}\n"
        f"Read the Vietnamese text on all {n_slides} slide images in order (index 0 to {n_slides - 1}) and return strict JSON:\n"
        "{\n"
        '  "title": "<Compelling hook title in target language, <= 75 chars>",\n'
        '  "slides": [\n'
        "    {\n"
        '      "i": 0,\n'
        '      "vi": "<Original Vietnamese text on slide>",\n'
        f'      "text": "<Natural, atmospheric {lang_name} narration for this slide (1-2 sentences, 14-34 words)>",\n'
        '      "highlights": ["<exact 3-8 word substring of text to highlight in crimson box>"],\n'
        '      "plaque": false,\n'
        '      "scene": "<one of: curio_counter | curio_host_incense | curio_grave_ritual | curio_water_burial | curio_host_altar | curio_host_urn | curio_host_staff>"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "Rules:\n"
        "1. Slide 0 MUST have `scene: \"curio_counter\"` and its `text` should be the hook title written on the shopkeeper's scroll (10-18 words).\n"
        "2. Every slide 1..N-1 MUST have 1 or 2 exact substrings in `highlights` (matching `text` word-for-word) unless `plaque` is true.\n"
        "3. Set `plaque: true` on section-heading slides or the final moral/closing slide (where the original uses a brown wooden frame).\n"
        "4. Match `scene` to the visual illustration on each slide (`curio_grave_ritual` for burial/exhumation in a field, `curio_water_burial` for river/boat/water burial, `curio_host_altar` for altar + kneeling mourner, `curio_host_urn` for holding a cremation urn, `curio_host_staff` for holding a bamboo staff, `curio_host_incense` for holding burning incense)."
    )
    parts: List[Dict[str, Any]] = [{"text": prompt}]
    for sp in slide_paths:
        mime = "image/png" if sp.suffix.lower() == ".png" else "image/jpeg"
        parts.append({"inline_data": {"mime_type": mime, "data": base64.b64encode(sp.read_bytes()).decode()}})

    data = gemini.generate_json(parts, timeout=210, rounds=2)
    raw_slides = data.get("slides") or []
    by_i = {int(item.get("i", idx)): item for idx, item in enumerate(raw_slides) if isinstance(item, dict)}

    default_scenes = (
        "curio_counter",
        "curio_host_incense",
        "curio_host_staff",
        "curio_grave_ritual",
        "curio_host_incense",
        "curio_water_burial",
        "curio_host_altar",
        "curio_host_urn",
        "curio_host_staff",
    )
    segments: List[Dict[str, Any]] = []
    for i in range(n_slides):
        got = by_i.get(i) or {}
        txt = str(got.get("text") or title_hint or f"Slide {i + 1}").strip()
        vi = str(got.get("vi") or "").strip()
        scene = str(got.get("scene") or ("curio_counter" if i == 0 else default_scenes[i % len(default_scenes)])).strip()
        if not scene.startswith("curio_"):
            scene = "curio_counter" if i == 0 else default_scenes[i % len(default_scenes)]
        hls = [str(x).strip() for x in (got.get("highlights") or []) if str(x).strip()]
        plaque = bool(got.get("plaque")) and i > 0
        segments.append(
            {
                "i": i,
                "vi": vi,
                "text": txt,
                "speaker": "",
                "highlights": hls,
                "plaque": plaque,
                "scene": "curio_counter" if i == 0 else scene,
            }
        )

    return {
        "title": str(data.get("title") or title_hint or "Yin-Yang Curio Shop").strip()[:90],
        "curio_mode": True,
        "segments": segments,
    }


def build_carousel_remake(
    slide_paths: List[Path],
    out_mp4: Path,
    work: Path,
    lang: str = "en",
    bgm_path: Optional[Path] = None,
    title_hint: str = "",
) -> Dict[str, Any]:
    """Biến một bài đăng dạng ảnh trượt (Photo Mode carousel như @taphoaamduong) thành video 2D hoàn chỉnh
    có lồng tiếng TTS từng slide, highlight chữ đỏ thẫm, hoạt cảnh Chủ Tiệm Hồ Linh và âm nền tâm linh.
    """
    work.mkdir(parents=True, exist_ok=True)
    script_cache = work / f"curio_script_{lang}.json"
    if script_cache.is_file():
        script = json.loads(script_cache.read_text(encoding="utf-8"))
    else:
        script = translate_carousel_slides(slide_paths, lang=lang, title_hint=title_hint)
        script_cache.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")

    tts_dir = work / "tts_curio"
    tts_dir.mkdir(parents=True, exist_ok=True)
    segments = script["segments"]

    async def _gen_tts():
        sem = asyncio.Semaphore(4)
        tasks = []
        for s in segments:
            mp3 = tts_dir / f"slide_{s['i']:03d}.mp3"
            if not (mp3.is_file() and mp3.stat().st_size > 200):
                tasks.append(_tts_one(s["i"], s["text"], "", lang, mp3, sem))
        if tasks:
            await asyncio.gather(*tasks)

    asyncio.run(_gen_tts())

    sr = 24000
    pcm_clips: List[np.ndarray] = []
    cursor_t = 0.25
    for s in segments:
        mp3 = tts_dir / f"slide_{s['i']:03d}.mp3"
        pcm = np.zeros(int(sr * 3.0), dtype=np.float32)
        if mp3.is_file():
            raw = subprocess.run(
                ["ffmpeg", "-v", "error", "-i", str(mp3), "-f", "f32le", "-ac", "1", "-ar", str(sr), "-"],
                capture_output=True, check=False,
            ).stdout
            arr = np.frombuffer(raw, dtype=np.float32)
            if arr.size > 0:
                non_silent = np.where(np.abs(arr) > 0.008)[0]
                if non_silent.size > 10:
                    arr = arr[max(0, int(non_silent[0]) - 500) : min(arr.size, int(non_silent[-1]) + 800)]
                pcm = arr
        dur_s = max(2.8, pcm.size / sr + 0.48)
        s["start"] = round(cursor_t, 3)
        s["end"] = round(cursor_t + dur_s - 0.12, 3)
        cursor_t += dur_s
        pcm_clips.append(pcm)

    total_dur = round(cursor_t + 0.5, 2)
    script["duration"] = total_dur
    script_cache.write_text(json.dumps(script, ensure_ascii=False, indent=2), encoding="utf-8")

    total_samples = int(total_dur * sr) + sr
    voice_track = np.zeros(total_samples, dtype=np.float32)
    for s, pcm in zip(segments, pcm_clips):
        pos = int(float(s["start"]) * sr)
        end_pos = min(total_samples, pos + pcm.size)
        if end_pos > pos:
            voice_track[pos:end_pos] += pcm[: end_pos - pos]

    peak = float(np.max(np.abs(voice_track))) if voice_track.size else 0.0
    if peak > 0.01:
        voice_track = voice_track / peak * 0.88

    # Nhạc nền tâm linh (nếu có bgm gốc thì lọc dải trầm ấm, cộng thêm tiếng chuông/drone cổ phong)
    amb = np.zeros(total_samples, dtype=np.float32)
    if bgm_path and bgm_path.is_file():
        amb_raw = subprocess.run(
            [
                "ffmpeg", "-v", "error", "-stream_loop", "-1", "-t", f"{total_dur:.2f}", "-i", str(bgm_path),
                "-af", "lowpass=f=900,highpass=f=45,volume=0.22",
                "-f", "f32le", "-ac", "1", "-ar", str(sr), "-",
            ],
            capture_output=True, check=False,
        ).stdout
        arr_a = np.frombuffer(amb_raw, dtype=np.float32)
        if arr_a.size > 0:
            amb[: min(total_samples, arr_a.size)] = arr_a[:total_samples]

    t_arr = np.arange(total_samples, dtype=np.float32) / sr
    drone = (
        0.024 * np.sin(2 * np.pi * 55.0 * t_arr)
        + 0.014 * np.sin(2 * np.pi * 82.4 * t_arr)
        + 0.010 * np.sin(2 * np.pi * 110.0 * t_arr) * (0.6 + 0.4 * np.sin(2 * np.pi * 0.22 * t_arr))
    ).astype(np.float32)

    mixed = np.clip(voice_track + amb + drone, -0.98, 0.98)[: int(total_dur * sr)]
    audio_path = work / "curio_audio.m4a"
    subprocess.run(
        [
            "ffmpeg", "-y", "-v", "error",
            "-f", "f32le", "-ac", "1", "-ar", str(sr), "-i", "-",
            "-c:a", "aac", "-b:a", "160k", str(audio_path),
        ],
        input=mixed.tobytes(), check=True,
    )

    render_faithful_video(None, script, audio_path, out_mp4, work)
    return script



