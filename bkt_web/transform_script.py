"""Kịch bản edit chuyển hoá cho reup: phân tích video → agent Antigravity viết JSON → kiểm tra → kịch bản engine.

Agent chỉ viết nội dung (đoạn cắt, chữ, lời đọc) theo schema gọn; bố cục/đồ hoạ do code dựng theo mẫu
đã duyệt của từng thể loại (transform_edit). Agent không trả lời hoặc JSON hỏng → caller dùng render dự phòng.
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

BASE = Path(__file__).resolve().parent
WORK_ROOT = BASE / "storage" / "transform_work"

# topic_group (raise_config) → thể loại edit
GENRES = {"EAT": "cooking", "COOKING": "cooking", "DASHCAM": "dashcam", "POLICE": "police", "DOKU": "doku", "AUTO": "auto",
          "VLOG": "vlog", "COMEDY": "vlog", "GAMESHOW": "vlog"}  # vlog/comedy/gameshow: giữ lời thoại gốc, dựng ở vlog_edit
MOOD = {"cooking": "lofi", "dashcam": "tense", "police": "tense", "doku": "calm", "auto": "drive", "general": "calm"}
ACCENT = {"cooking": "0xE8B948", "dashcam": "0xE8B948", "police": "0x4F9DFF", "doku": "0xD9A441", "auto": "0xF5C518",
          "general": "0xE8B948"}
# Mỗi acc một giọng cố định trong nhóm của nước (theo số kênh): giữa các acc khác nhau, trong một acc không đổi.
VOICES = {
    "DE": ["de-DE-ConradNeural", "de-DE-KillianNeural", "de-DE-FlorianMultilingualNeural", "de-DE-KatjaNeural",
           "de-DE-AmalaNeural", "de-DE-SeraphinaMultilingualNeural"],
    "GB": ["en-GB-RyanNeural", "en-GB-ThomasNeural", "en-GB-SoniaNeural", "en-GB-LibbyNeural", "en-GB-MaisieNeural"],
    "KR": ["ko-KR-InJoonNeural", "ko-KR-SunHiNeural", "ko-KR-HyunsuMultilingualNeural"],
    "US": ["en-US-AndrewNeural"], "JP": ["ja-JP-KeitaNeural"], "FR": ["fr-FR-HenriNeural"],
}


def voice_for(country: str, channel_id: int = 0) -> str:
    pool = VOICES.get((country or "").upper()) or VOICES["GB"]
    return pool[abs(int(channel_id or 0)) % len(pool)]
LANG = {"GB": "en", "US": "en", "DE": "de", "KR": "ko", "JP": "ja", "FR": "fr"}
WORDS = {
    "en": {"step": "STEP", "chapter": "CHAPTER", "round": "ROUND", "verdict": "VERDICT", "fact": "DID YOU KNOW?",
           "replay": "REPLAY 0.5×", "pause": "PAUSE", "your": "Your verdict?", "source": "Source", "retold": "retold"},
    "de": {"step": "SCHRITT", "chapter": "KAPITEL", "round": "RUNDE", "verdict": "URTEIL", "fact": "WUSSTEST DU?",
           "replay": "ZEITLUPE 0.5×", "pause": "PAUSE", "your": "Deine Meinung?", "source": "Quelle", "retold": "neu erzählt"},
    "ko": {"step": "단계", "chapter": "챕터", "round": "라운드", "verdict": "결론", "fact": "알고 계셨나요?",
           "replay": "슬로모션 0.5×", "pause": "멈춤", "your": "여러분의 생각은?", "source": "출처", "retold": "재구성"},
    "ja": {"step": "ステップ", "chapter": "チャプター", "round": "ラウンド", "verdict": "結論", "fact": "知ってた？",
           "replay": "スロー再生 0.5×", "pause": "ストップ", "your": "あなたはどう思う？", "source": "出典", "retold": "再構成"},
}
SEG_TYPES = {"hero", "step", "freeze", "replay", "verdict", "fact", "outro"}

GUIDES = {
    "cooking": "Recipe video. Open with the FINISHED dish (hero, from the last seconds). Then 5–8 'step' segments in "
               "cooking order, each = one action, title like 'Squeeze the tofu dry', pill = exact ingredient + amount "
               "ONLY if shown/said in the video. End with 'outro' (save the recipe). Skip waiting/repeated shots; "
               "long actions may use speed 1.2–1.8.",
    "dashcam": "'Who's at fault?' game. hero (most dramatic 2s). For each incident (1–2 rounds): 'step' build-up "
               "(2–5s before the incident), 'freeze' at the moment just before impact/near-miss, 'replay' of the "
               "incident (speed 0.5, zoom box around it), 'verdict' (who was at fault and the simple road rule). "
               "Only judge what is clearly visible; if unclear, say it's a close call. End with 'outro' poll "
               "(options like '1 · The SUV', '2 · The cyclist').",
    "police": "Police report. hero (tensest moment). 3–4 'step' chapters (e.g. the stop / the reason / the check / the "
              "result) summarising what actually happens. Optional 'fact' only if it is a well-known, generally true "
              "law fact for that country (otherwise omit). End with 'outro' poll (fair / too strict).",
    "doku": "'Explained in 60 seconds'. hero (most striking shot). 3–5 'step' chapters, each with a big 'number' "
            "(year, size, count…) and 'number_caption'. Numbers/facts MUST be visible or said in the video, or very "
            "widely known about the shown place/topic; never invent. End with 'outro' question.",
    "auto": "Car file. hero (best car shot). 3–4 'step' chapters (story / delivery / technology / rarity…), pill = key "
            "spec ONLY if shown or said. Optional 'bar' on one step (rating 1–10 with label). End with 'outro' poll.",
    "general": "Story recap for any other topic (DIY, life, animals…). hero (most striking shot). 3–6 'step' chapters "
               "retelling what happens in order, each with a short title. Only facts visible or said in the video. "
               "End with 'outro' question.",
}

SCHEMA = {
    "type": "object",
    "required": ["title", "subtitle", "cta", "content_box", "segments"],
    "properties": {
        "title": {"type": "string", "description": "video title, ≤ 34 chars"},
        "subtitle": {"type": "string", "description": "≤ 40 chars"},
        "cta": {"type": "string", "description": "follow call-to-action, ≤ 44 chars"},
        "content_box": {"type": "array", "items": {"type": "number"}, "minItems": 4, "maxItems": 4,
                        "description": "[x%, y%, w%, h%] of the real footage inside the frame. Crop TIGHT: EXCLUDE the "
                                       "source's titles, channel names, logos/watermarks (also small corner icons), "
                                       "dashcam timestamps/speed text, black/blurred bars and caption strips. Losing a "
                                       "little footage at the edges is fine."},
        "text_bands": {"type": "array", "items": {"type": "array", "items": {"type": "number"}},
                       "description": "[[y%, h%], …] burned-in subtitle/caption strips INSIDE content_box to blur. "
                                      "Burned-in subtitles are VERY common (news, interviews, doku, TV clips): scan ALL "
                                      "27 timeline frames; any text line that appears at the same height in several "
                                      "frames MUST get a band covering every line of it (+2% margin). Empty only if no "
                                      "frame shows such text."},
        "segments": {"type": "array", "minItems": 4, "maxItems": 12, "items": {
            "type": "object", "required": ["type", "say"],
            "properties": {
                "type": {"enum": sorted(SEG_TYPES)},
                "clip": {"type": "array", "items": {"type": "number"}, "description": "[start_s, end_s] (not for freeze/fact)"},
                "at": {"type": "number", "description": "freeze/fact: second of the frame to hold"},
                "speed": {"type": "number", "description": "0.5–1.8, default 1 (replay default 0.5)"},
                "zoom": {"type": "array", "items": {"type": "number"}, "description": "replay: [x%, y%, w%, h%] of content_box"},
                "title": {"type": "string", "description": "≤ 30 chars"},
                "pill": {"type": "string", "description": "≤ 34 chars"},
                "number": {"type": "string", "description": "doku: big figure ≤ 8 chars"},
                "number_caption": {"type": "string", "description": "≤ 34 chars"},
                "fact": {"type": "string", "description": "fact body, ≤ 3 lines separated by \\n"},
                "bar": {"type": "object", "description": "{label, value, max}"},
                "question": {"type": "string", "description": "outro, ≤ 30 chars"},
                "options": {"type": "array", "items": {"type": "string"}, "description": "outro poll, 2 items ≤ 22 chars"},
                "say": {"type": "string", "description": "narration for this segment, 1 short sentence (≤ 16 words)"},
                "big": {"type": "string", "description": "1–3 key words (≤ 22 chars) shown huge on screen the moment "
                                                         "the narration says them; take them from 'say'"},
            }}},
    },
}


# ------------------------------------------------------------------ phân tích video

def _run(cmd: List[str], timeout: int = 300) -> str:
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-800:])
    return r.stdout + r.stderr


def probe(src: str) -> Dict[str, Any]:
    out = _run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height,duration",
                "-show_entries", "format=duration", "-of", "json", src])
    d = json.loads(out[out.index("{"):])
    if not d.get("streams"):
        raise ValueError(f"file nguồn không có luồng hình: {src}")
    st = d["streams"][0]
    f_dur = float(d.get("format", {}).get("duration") or 0)
    s_dur = float(st["duration"]) if st.get("duration") not in (None, "N/A", "") else f_dur
    dur = min(s_dur, f_dur) if (s_dur > 0 and f_dur > 0) else max(s_dur, f_dur)
    if dur <= 0:
        raise ValueError(f"thời lượng nguồn không hợp lệ: {src}")
    return {"w": int(st["width"]), "h": int(st["height"]), "duration": dur}


def analyze(src: str, work: Path, font: str) -> Dict[str, Any]:
    """Điểm chuyển cảnh + bảng khung hình có mốc giờ + khung tham chiếu có lưới % (agent mở bằng công cụ đọc file)."""
    work.mkdir(parents=True, exist_ok=True)
    info = probe(src)
    log = _run(["ffmpeg", "-hide_banner", "-i", src, "-vf", "scale=320:-2,select='gt(scene,0.28)',showinfo", "-an", "-f", "null", "-"])
    info["scene_cuts"] = [round(float(x), 2) for x in re.findall(r"pts_time:([0-9.]+)", log)][:60]
    step = max(1.0, info["duration"] / 27) if info["duration"] >= 1.0 else max(0.05, info["duration"] / 2)
    ff = f"fontfile={font}:" if font else ""
    grid = work / "timeline.jpg"
    _run(["ffmpeg", "-v", "error", "-y", "-i", src, "-vf",
          f"fps=1/{step:.3f},scale=216:384:force_original_aspect_ratio=decrease,pad=216:384:(ow-iw)/2:(oh-ih)/2,"
          f"drawtext={ff}text='%{{pts\\:hms}}':x=6:y=6:fontsize=22:fontcolor=yellow:box=1:boxcolor=black@0.6,"
          "tile=9x3:padding=4:color=white", "-frames:v", "1", str(grid)])
    lines = ",".join(f"drawbox=x=iw*{k / 10}:y=0:w=2:h=ih:color=red@0.7,drawbox=x=0:y=ih*{k / 10}:w=iw:h=2:color=red@0.7"
                     for k in range(1, 10))
    labels = ",".join(f"drawtext={ff}text='{k * 10}':x=w*{k / 10}+4:y=4:fontsize=26:fontcolor=red:box=1:boxcolor=white@0.7,"
                      f"drawtext={ff}text='{k * 10}':x=4:y=h*{k / 10}+4:fontsize=26:fontcolor=red:box=1:boxcolor=white@0.7"
                      for k in range(1, 10))
    ref = work / "frame_grid.jpg"
    _run(["ffmpeg", "-v", "error", "-y", "-ss", f"{info['duration'] * 0.4:.2f}", "-i", src, "-frames:v", "1", "-vf",
          f"scale=540:-2,{lines},{labels}", str(ref)])
    info["timeline"], info["frame_grid"] = str(grid), str(ref)
    return info


# ------------------------------------------------------------------ yêu cầu gửi agent

def build_prompt(genre: str, lang: str, info: Dict[str, Any], source_title: str = "", min_total: float = 0,
                 attached: bool = False) -> str:
    length = (f"total output at least {int(min_total) + 2}s (monetised channel: videos must be over one minute)"
              if min_total >= 55 else "total output 25–50s")
    if info.get("target"):  # Xeon: dài hơn nguồn 5–10s, kể lại trọn câu chuyện của nguồn
        lo, hi = info["target"]
        length = (f"total output {lo:.0f}–{hi:.0f}s, i.e. 5–10s LONGER than the source: retell the whole source story "
                  f"in order (do not drop the ending), add freeze/replay/fact beats on key moments")
    said = (info.get("transcript") or "").strip()
    said = (f"What is said in the source (subtitles, [s] = second; base the narration on THIS content, retell it in "
            f"your own words in '{lang}', do not translate line by line):\n{said[:4000]}\n\n") if said else ""
    return (
        f"You are a professional short-video editor. Plan a TRANSFORMATIVE re-edit of one source video for a TikTok "
        f"channel in language '{lang}'. All on-screen text and narration ('say') MUST be in '{lang}'.\n\n"
        f"Genre: {genre}. {GUIDES[genre]}\n\n"
        f"Source video: duration {info['duration']:.2f}s, {info['w']}x{info['h']}, title: {source_title or 'n/a'}.\n"
        f"Detected scene cuts (s): {info['scene_cuts']}\n" + said
        + ("LOOK AT the two attached images before answering:\n  1. first image" if attached else
           f"OPEN AND LOOK AT these two images with your file-reading tool before answering:\n  1. {info['timeline']}")
        + " — 27 frames with timestamps (yellow) across the whole video.\n  2. "
        + ("second image" if attached else info["frame_grid"])
        + " — one full frame with red % gridlines (0–100 on both axes) to measure content_box and text_bands.\n\n"
        "Rules: clips must lie inside the video and not overlap the same moment twice (except freeze/replay of an "
        f"incident); {length}; narration short and natural, like a TikTok creator; never invent facts, "
        "names, numbers or places that are not visible/said or widely known; no emojis; no hashtags.\n\n"
        f"Return ONE JSON object matching this JSON schema:\n{json.dumps(SCHEMA, ensure_ascii=False)}"
    )


QUEUE_NOTE = "Reup: kịch bản edit chuyển hoá"  # chatgpt_web bỏ qua việc mang ghi chú này (nó không xem được ảnh)


def ask_gemini(prompt: str, images: List[str]) -> Dict[str, Any]:
    """Gemini web (2 tài khoản trên VNC, tự xoay + đếm hạn mức ngày) kèm ảnh. Không có phiên rảnh/lỗi → RuntimeError."""
    import base64
    from bkt_web import chatgpt_web
    parts: List[Dict[str, Any]] = [{"text": prompt}]
    for path in images:
        parts.append({"inline_data": {"mime_type": "image/jpeg", "data": base64.b64encode(Path(path).read_bytes()).decode()}})
    return chatgpt_web.ask_parts_json(parts, preferred=chatgpt_web.GEMINI_NAMES)


def plan_with_llm(genre: str, lang: str, info: Dict[str, Any], source_title: str, min_total: float,
                  timeout_s: int = 900) -> Dict[str, Any]:
    """Thứ tự nguồn theo TOKMATRIX_TRANSFORM_LLM (mặc định gemini,antigravity); nguồn đầu lỗi thì thử nguồn sau."""
    import os
    errors = []
    for src in [x.strip() for x in os.environ.get("TOKMATRIX_TRANSFORM_LLM", "gemini,antigravity").split(",") if x.strip()]:
        try:
            if src == "gemini":
                plan = ask_gemini(build_prompt(genre, lang, info, source_title, min_total, attached=True),
                                  [info["timeline"], info["frame_grid"]])
            elif src == "antigravity":
                plan = request_script(build_prompt(genre, lang, info, source_title, min_total), lang, timeout_s=timeout_s)
            else:
                continue
            if isinstance(plan, dict) and plan.get("segments"):
                plan["_source"] = src
                return plan
            errors.append(f"{src}: JSON thiếu segments")
        except Exception as exc:  # noqa: BLE001 — thử nguồn kế tiếp
            errors.append(f"{src}: {str(exc)[:160]}")
    raise RuntimeError("không nguồn AI nào viết được kịch bản — " + " | ".join(errors))


def request_script(prompt: str, lang: str, timeout_s: int = 900, poll_s: int = 10) -> Dict[str, Any]:
    """Gửi việc 'matrix' vào hàng đợi Antigravity rồi chờ JSON. Hết giờ/thất bại → RuntimeError."""
    from bkt_web import script_routes as routes
    res = routes.enqueue_script(routes.EnqueueScriptRequest(video_type="matrix", lang=lang[:5], prompt=prompt,
                                                            notes=QUEUE_NOTE))
    task_id = res["task_ids"][0]
    deadline = time.time() + timeout_s
    while time.time() < deadline:
        task = routes.get_script_task(task_id)["task"]
        if task["status"] == "completed" and task.get("script_json"):
            raw = task["script_json"]
            return json.loads(raw) if isinstance(raw, str) else raw
        if task["status"] == "failed":
            raise RuntimeError(f"agent báo lỗi: {task.get('error_message')}")
        time.sleep(poll_s)
    try:
        routes.fail_script_task(task_id, "hết giờ chờ (reup dùng render dự phòng)")
    except Exception:
        pass
    raise RuntimeError(f"agent không trả lời sau {timeout_s}s ({task_id})")


# ------------------------------------------------------------------ kiểm tra + chuyển sang kịch bản engine

def _cut(s: Any, n: int) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip()
    return s if len(s) <= n else s[: n - 1].rstrip() + "…"


def _even(v: float) -> int:
    return max(2, int(round(v / 2)) * 2)


def to_engine(plan: Dict[str, Any], genre: str, country: str, info: Dict[str, Any], min_total: float = 0,
              channel_id: int = 0, layout: str = "card") -> Dict[str, Any]:
    """Kiểm tra JSON của agent, kẹp giá trị về khoảng an toàn rồi dựng kịch bản engine. JSON hỏng → ValueError.
    layout "ghost" (Xeon, kiểu Codex đã qua bot trùng): hình full ngang, hook giây 0, chữ khoá theo giọng, ghi nguồn."""
    if genre not in GUIDES:
        raise ValueError(f"thể loại lạ: {genre}")
    lang = LANG.get(country, "en")
    words = WORDS.get(lang, WORDS["en"])
    W, H, D = info["w"], info["h"], info["duration"]
    box = plan.get("content_box") or [0, 0, 100, 100]
    if len(box) != 4:
        raise ValueError("content_box phải có 4 số")
    x, y, w, h = [max(0.0, min(100.0, float(v))) for v in box]
    w, h = min(w, 100 - x), min(h, 100 - y)
    if w < 30 or h < 20:  # agent khoanh quá nhỏ: thà lấy cả khung
        x, y, w, h = 0, 0, 100, 100
    # agent hay khoanh rộng, lọt logo/góc chữ của nguồn: thu thêm 3% mỗi phía
    x, y, w, h = x + w * 0.03, y + h * 0.03, w * 0.94, h * 0.94
    cw, ch, cx, cy = _even(W * w / 100), _even(H * h / 100), int(W * x / 100), int(H * y / 100)
    ghost = layout == "ghost"
    if genre == "doku" and not ghost:  # thẻ vuông 1:1 giữa vùng hình
        side = min(cw, ch)
        cx, cy, cw, ch = cx + (cw - side) // 2, cy + (ch - side) // 2, side, side
    bands = []
    for b in plan.get("text_bands") or []:
        try:
            by, bh = float(b[0]), float(b[1])
        except (TypeError, ValueError, IndexError):
            continue
        py = int(H * by / 100) - cy
        ph = int(H * bh / 100)
        bh_px = (min(ph, ch - py) // 2) * 2
        if 0 <= py < ch and bh_px >= 4:
            bands.append([py, bh_px])
    title, sub, cta = _cut(plan.get("title"), 34), _cut(plan.get("subtitle"), 40), _cut(plan.get("cta"), 44)
    raw = [s for s in plan.get("segments") or [] if isinstance(s, dict) and s.get("type") in SEG_TYPES]
    if not 4 <= len(raw) <= 14:
        raise ValueError(f"cần 4–14 đoạn hợp lệ, có {len(raw)}")
    n_steps = sum(1 for s in raw if s["type"] == "step") or 1
    step_word = words["step"] if genre == "cooking" else words["round"] if genre == "dashcam" else words["chapter"]
    def fit(text, size):  # chữ lớn ~0.55 em/ký tự, khung rộng ~980px
        longest = max((len(line) for line in str(text).split("\n")), default=1)
        return int(max(48, min(size, 980 / (0.55 * max(1, longest)))))

    big_size = fit(title, 84)
    author = _cut(info.get("author"), 30)
    credit = f"{words.get('source', 'Source')}: {author} · {words.get('retold', 'retold')}" if author else ""
    out, i_step, kb = [], 0, 0

    def clip_of(s, default_speed=1.0):
        c = s.get("clip") or []
        if len(c) < 2:  # agent hay bỏ clip ở outro: lấy 2.5s quanh "at", không có thì 2.5s cuối nguồn
            at = float(s["at"]) if isinstance(s.get("at"), (int, float)) else D - 2.5
            at = max(0.0, min(at, D - 2.5))
            c = [at, at + 2.5]
        a, b = float(c[0]), float(c[1])
        a, b = max(0.0, min(a, D - 0.5)), max(0.0, min(b, D))
        if b - a < 0.6:
            raise ValueError(f"đoạn quá ngắn {c}")
        sp = float(s.get("speed") or default_speed)
        return [round(a, 2), round(b, 2), max(0.4, min(2.0, sp))]

    for s in raw:
        t = s["type"]
        seg: Dict[str, Any] = {"say": _cut(s.get("say"), 140)}
        head = [{"type": "header", "title": title, "sub": sub}]
        if t in ("freeze", "fact"):
            at_raw = s.get("at")
            at_f = float(at_raw) if isinstance(at_raw, (int, float)) else D / 2
            seg["freeze"] = round(max(0.0, min(at_f, D - 0.1)), 2)
            seg["dur"] = 1.8 if t == "freeze" else 3.5
        else:
            seg["clip"] = clip_of(s, 0.5 if t == "replay" else 1.0)
        if genre == "doku" and not ghost:
            z0, z1 = (1.04, 1.16) if kb % 2 == 0 else (1.16, 1.04)
            kb += 1
            seg["kenburns"] = [z0, z1]
        if t == "hero":
            ov = [{"type": "big", "text": title, "size": big_size, "y": 170}, {"type": "sub", "text": sub, "y": 370}]
            if genre != "doku":
                ov.append({"type": "cta", "text": cta})
        elif t == "step":
            i_step += 1
            ov = head + [{"type": "panel", "label": f"{step_word} {i_step} / {n_steps}", "title": _cut(s.get("title"), 30)}]
            if s.get("pill"):
                ov.append({"type": "pill", "text": _cut(s["pill"], 34)})
            if genre == "doku" and s.get("number"):
                ny = 1660 if s.get("pill") else 1540  # pill nằm ngay dưới thẻ vuông (y≈1540): số lớn xuống dưới pill, không đè chữ
                ov += [{"type": "big", "text": _cut(s["number"], 8), "size": 130, "y": ny, "color": ACCENT[genre]},
                       {"type": "big", "text": _cut(s.get("number_caption"), 34), "size": 40, "y": ny + 160}]
            elif isinstance(s.get("bar"), dict):
                b = s["bar"]
                try:
                    ov.append({"type": "bar", "label": _cut(b.get("label"), 24), "value": int(b["value"]), "max": max(1, int(b.get("max") or 10))})
                except (KeyError, TypeError, ValueError):
                    pass
            elif genre != "doku":
                ov.append({"type": "dots", "n": n_steps, "i": i_step})
        elif t == "freeze":
            ov = head + [{"type": "panel", "label": words["pause"], "title": _cut(s.get("title"), 30)}, {"type": "dim"},
                         {"type": "countdown"}]
        elif t == "replay":
            ov = head + [{"type": "panel", "label": f"{step_word} {max(i_step, 1)} · REPLAY", "title": _cut(s.get("title"), 30)},
                         {"type": "badge", "text": words["replay"]}]
            z = s.get("zoom")
            if isinstance(z, list) and len(z) == 4:
                zx, zy, zw, zh = [max(0.0, min(100.0, float(v))) for v in z]
                if 25 <= zw <= 100:
                    zw_px = _even(cw * zw / 100)
                    zh_px = _even(zw_px * ch / cw)  # giữ đúng tỉ lệ khung
                    zx_px = min(int(cw * zx / 100), cw - zw_px)
                    zy_px = min(int(ch * zy / 100), ch - zh_px)
                    if zh_px <= ch:
                        seg["zoom"] = [max(0, zx_px), max(0, zy_px), zw_px, zh_px]
        elif t == "verdict":
            ov = head + [{"type": "panel", "label": words["verdict"], "title": _cut(s.get("title"), 30)}]
            if s.get("pill"):
                ov.append({"type": "pill", "text": _cut(s["pill"], 34)})
        elif t == "fact":
            body = "\n".join(_cut(line, 36) for line in str(s.get("fact") or "").split("\n")[:3] if line.strip())
            if not body:
                continue
            ov = head + [{"type": "dim"}, {"type": "factbox", "title": words["fact"], "body": body}]
        else:  # outro
            q = _cut(s.get("question") or title, 30)
            ov = [{"type": "dim"}, {"type": "big", "text": q, "size": fit(q, 76), "y": 170}]
            opts = [_cut(o, 22) for o in (s.get("options") or []) if str(o).strip()][:2]
            if len(opts) == 2:
                ov.append({"type": "poll", "q": words["your"], "options": opts})
            elif genre != "doku":
                ov.append({"type": "cta", "text": cta})
        if ghost:  # bỏ khuôn thể loại: câu hook ở đoạn đầu, sau đó chữ khoá to hiện đúng lúc giọng đọc tới
            kw = _cut(s.get("big") or s.get("number") or s.get("title") or "", 22)
            ov = [{"type": "credit", "text": credit}] if credit else []
            if not out:
                ov += [{"type": "sub", "text": sub.upper(), "size": 40, "y": 95},
                       {"type": "big", "text": title, "size": big_size, "y": 160}]
            elif kw:
                ov.append({"type": "big", "text": kw, "size": fit(kw, 104), "y": 200, "at_word": kw})
        seg["overlays"] = ov
        out.append(seg)
    est = sum((sg["clip"][1] - sg["clip"][0]) / sg["clip"][2] if "clip" in sg else sg["dur"] for sg in out)
    if min_total and est < min_total:  # kịch bản ngắn (nấu ăn bỏ đoạn chờ): làm chậm đều hình cho đủ, chậm nhất 0.6x
        k = max(0.6, est / min_total)
        for sg in out:
            if "clip" in sg:
                sg["clip"][2] = round(max(0.4, sg["clip"][2] * k), 3)
            else:
                sg["dur"] = round(sg["dur"] / k, 2)
        est = sum((sg["clip"][1] - sg["clip"][0]) / sg["clip"][2] if "clip" in sg else sg["dur"] for sg in out)
    if est < max(8.0, min_total * 0.8):  # giọng đọc còn kéo dài thêm khi dựng; kiểm tra lại sau render
        raise ValueError(f"tổng thời lượng quá ngắn ({est:.1f}s, cần ~{min_total:.0f}s)")
    voice = voice_for(country, channel_id)
    sc = {"layout": "card", "content_crop": [cw, ch, cx, cy], "voice": voice, "voice_rate": "+4%",
          "mood": MOOD[genre], "accent": ACCENT[genre], "segments": out}
    if bands:
        sc["blur_bands"] = bands
    if genre == "doku" and not ghost:
        sc["grade"] = "doc"
    if ghost:
        sc.update(layout="ghost", music_vol=0.25)  # nhạc nhỏ dưới giọng đọc
    return sc


def read_vtt(path: str) -> str:
    """Phụ đề VTT → "[giây] câu" mỗi dòng, bỏ thẻ và dòng lặp (phụ đề tự động YouTube lặp từng dòng)."""
    out, last, t, in_cue = [], "", 0, False
    for line in Path(path).read_text(encoding="utf-8-sig", errors="replace").splitlines():
        if not line.strip():
            in_cue = False
            continue
        m = re.match(r"(?:(\d+):)?(\d+):(\d+)[.,]\d+\s+-->", line)
        if m:
            t = int(m.group(1) or 0) * 3600 + int(m.group(2)) * 60 + int(m.group(3))
            in_cue = True
            continue
        if not in_cue:
            continue
        text = re.sub(r"<[^>]+>", "", line).strip()
        if not text or text == last:
            continue
        out.append(f"[{t}] {text}")
        last = text
    return "\n".join(out)


def genre_for(topic_group: str) -> Optional[str]:
    head = str(topic_group or "").split(",")[0].strip().upper().split("_")[0]
    return GENRES.get(head, "general")  # chủ đề chưa có mẫu riêng (DIY…) vẫn dựng công thức mới, không chia 2 khung


def make_transformed(src: str, out: str, topic_group: str, country: str, source_title: str = "", seed: int = 1,
                     timeout_s: int = 900, min_total: float = 0, channel_id: Optional[int] = None,
                     transcript: str = "", extend_s: Optional[Tuple[float, float]] = None, layout: str = "card",
                     author: str = "") -> Dict[str, Any]:
    """Một video: phân tích → agent viết kịch bản → kiểm tra → dựng. Lỗi bất kỳ → exception (caller dùng dự phòng).
    transcript: phụ đề nguồn (read_vtt) để lời đọc bám nội dung; extend_s=(5, 10): dài hơn nguồn 5–10s (Xeon)."""
    from bkt_web import transform_edit
    genre = genre_for(topic_group)
    if not genre:
        raise ValueError(f"chưa có mẫu edit cho chủ đề {topic_group!r}")
    if min_total >= 61:
        min_total = max(float(min_total), 62.0)  # AGENTS.md: acc ĐÃ BKT (min_duration_sec >= 61) yêu cầu >= 62s
    if genre == "vlog":  # vlog hài: cái hài nằm ở lời thoại gốc, không thay bằng giọng đọc
        from bkt_web import vlog_edit
        return vlog_edit.make(src, out, country, source_title, transcript=transcript, min_total=min_total, channel_id=int(channel_id or 0))
    country = (country or "GB").upper()
    import secrets
    work = WORK_ROOT / f"{Path(src).stem[:60]}_{int(time.time())}_{secrets.token_hex(4)}"
    try:
        info = analyze(src, work, transform_edit.FONT)
        info["transcript"], info["author"] = transcript, author
        if extend_s:
            lo = max(float(min_total or 0), info["duration"] + extend_s[0])
            hi = max(lo + 5.0, info["duration"] + extend_s[1])
            info["target"] = (lo, hi)
            min_total = max(float(min_total or 0), lo)
        plan = plan_with_llm(genre, LANG.get(country, "en"), info, source_title, min_total, timeout_s=timeout_s)
        (work / "plan.json").write_text(json.dumps(plan, ensure_ascii=False, indent=1), encoding="utf-8")
        # reup truyền seed = số kênh * 1000 + thứ tự video → lấy lại số kênh để chọn giọng cố định của acc
        sc = to_engine(plan, genre, country, info, min_total, channel_id if channel_id is not None else seed // 1000, layout)
        (work / "engine.json").write_text(json.dumps(sc, ensure_ascii=False, indent=1), encoding="utf-8")
        dur = transform_edit.render(src, sc, out, seed)
        if min_total and dur < min_total:
            Path(out).unlink(missing_ok=True)
            raise ValueError(f"video dựng {dur:.1f}s ngắn hơn yêu cầu {min_total:.0f}s")
        # Trần "nguồn + 10s" chỉ là yêu cầu gửi AI: chặn cứng đã huỷ 1049 video 13–15/11 (giọng đọc luôn kéo dài hơn)
        return {"genre": genre, "duration": dur, "work": str(work), "segments": len(sc["segments"]), "voice": sc["voice"],
                "llm": plan.get("_source", "")}
    finally:
        shutil.rmtree(work, ignore_errors=True)
