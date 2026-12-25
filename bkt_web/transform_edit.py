"""Edit chuyển hoá theo thể loại: python -m bkt_web.transform_edit <src.mp4> <script.json> <out.mp4> [seed].

Kịch bản JSON: layout "card" (video bo góc trên nền mờ), "ghost" (khung giữa toàn chiều ngang + từ khoá theo nhịp đọc)
hoặc "full" (toàn màn hình); mỗi đoạn là clip [đầu, cuối, tốc độ] hoặc freeze (dừng hình), tuỳ chọn zoom, kèm danh sách
lớp phủ và câu đọc "say". Bỏ tiếng gốc, thay giọng TTS + nhạc tự tổng hợp (transform_music.py, theo mood)."""
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path

HERE = Path(__file__).resolve().parent


def fpath(p) -> str:
    """Đường dẫn file làm giá trị option trong filter ffmpeg: nháy đơn (tầng đồ thị) + \\: (tầng option) cho ổ "C:" Windows."""
    return "'" + str(p).replace("\\", "/").replace(":", "\\:").replace("'", r"'\\\''") + "'" if p else ""


FONT = fpath(os.environ.get("TOKMATRIX_TRANSFORM_FONT") or next(
    (f for f in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "/System/Library/Fonts/AppleSDGothicNeo.ttc",
                 "C:/Windows/Fonts/malgunbd.ttf")
     if Path(f).is_file()), ""))
FONT_JA = fpath(next(
    (f for f in ("/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc", "C:/Windows/Fonts/YuGothB.ttc",
                 "/System/Library/Fonts/ヒラギノ角ゴシック W6.ttc")
     if Path(f).is_file()), "")) or FONT
_JA_CHARS = re.compile(r"[\u3040-\u30ff\u4e00-\u9fff]")
_KO_CHARS = re.compile(r"[\uac00-\ud7af]")


def font_for(text: str) -> str:
    return FONT_JA if (_JA_CHARS.search(text) and not _KO_CHARS.search(text)) else FONT


# Xeon (card Intel) đặt TOKMATRIX_RENDER_ENCODER=qsv: encode bằng QuickSync, bộ lọc vẫn chạy CPU
VENC = (["-c:v", "h264_qsv", "-preset", "veryfast", "-global_quality", "20", "-pix_fmt", "nv12"]
        if os.environ.get("TOKMATRIX_RENDER_ENCODER") == "qsv"
        else ["-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-pix_fmt", "yuv420p"])
_NT = os.environ.get("TOKMATRIX_FFMPEG_THREADS", "").strip()
FTHREADS = ["-filter_complex_threads", _NT, "-threads", _NT] if _NT.isdigit() else []
W, H = 1080, 1920
CARD_W, CARD_X, CARD_Y = 1000, 40, 500
GHOST_Y, GHOST_H = 380, 1300
RED = "0xE5484D"


def run(cmd, timeout=600):
    r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
    if r.returncode != 0:
        raise RuntimeError(r.stderr[-2000:])


def probe_dur(path):
    out = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", path],
                         capture_output=True, text=True, timeout=30).stdout.strip()
    if not out or out == "N/A":
        raise RuntimeError(f"không đọc được thời lượng: {path}")
    return float(out)


def rounded_mask(path, w, h, r):
    expr = (f"if(gt(abs(X-W/2)\\,W/2-{r})*gt(abs(Y-H/2)\\,H/2-{r})\\,"
            f"if(lte(hypot(abs(X-W/2)-(W/2-{r})\\,abs(Y-H/2)-(H/2-{r}))\\,{r})\\,255\\,0)\\,255)")
    run(["ffmpeg", "-v", "error", "-y", "-f", "lavfi", "-i", f"color=white:s={w}x{h},format=gray",
         "-vf", f"geq=lum='{expr}'", "-frames:v", "1", path])


def tts(text, path, voice, rate, words=None):
    import asyncio
    import edge_tts

    async def go():
        if words is not None:
            words.clear()
        with open(path, "wb") as f:
            async for ch in edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary").stream():
                if ch["type"] == "audio":
                    f.write(ch["data"])
                elif ch["type"] == "WordBoundary" and words is not None:
                    words.append((ch["text"], ch["offset"] / 10_000_000.0))

    for k in range(3):
        try:
            asyncio.run(go())
            return probe_dur(path)
        except Exception:
            if k == 2:
                raise
            time.sleep(3)


def _norm(w):
    return "".join(c for c in str(w).lower() if c.isalnum())


def word_at(words, phrase, default=0.0):
    keys = [_norm(x) for x in str(phrase).split() if len(_norm(x)) > 1]
    for k in keys:
        for w, t in words:
            if _norm(w) == k:
                return t
    return default


class Ov:
    """Dựng chuỗi drawtext/drawbox cho lớp phủ; chữ đi qua textfile để khỏi phải escape."""

    def __init__(self, tmp, accent, card_h):
        self.tmp, self.accent, self.card_h, self.n = tmp, accent, card_h, 0

    def tf(self, text):
        self.n += 1
        p = Path(self.tmp) / f"t{self.n}.txt"
        p.write_text(text, encoding="utf-8")
        return fpath(p)

    def text(self, text, size, color, x, y, fade=0.0, extra="", shadow=True, enable=""):
        a = f":alpha='min(1,t/{fade})'" if fade else ""
        sh = ":shadowcolor=black@0.6:shadowx=0:shadowy=3" if shadow else ""
        en = f":enable='{enable}'" if enable else ""
        fn = font_for(text)
        ff = f"fontfile={fn}:" if fn else ""
        return (f"drawtext={ff}textfile={self.tf(text)}:fontsize={size}:fontcolor={color}:"
                f"expansion=none:line_spacing=10:text_align=C:x={x}:y={y}{sh}{a}{en}{extra}")

    def box(self, x, y, w, h, color, enable=""):
        en = f":enable='{enable}'" if enable else ""
        return f"drawbox=x={x}:y={y}:w={w}:h={h}:color={color}:t=fill{en}"

    def build(self, o):
        t = o["type"]
        A = self.accent
        below = CARD_Y + self.card_h
        if t == "header":
            return [self.text(o["title"].upper(), 50, "white", "(w-text_w)/2", 150),
                    self.text(o.get("sub", ""), 32, A, "(w-text_w)/2", 222)]
        if t == "panel":
            return [self.box(CARD_X, 300, CARD_W, 170, "0x101010@0.9"), self.box(CARD_X, 300, 10, 170, f"{A}@1"),
                    self.text(o["label"], 34, A, CARD_X + 50, 322, 0.2).replace("text_align=C:", ""),
                    self.text(o["title"], 56, "white", CARD_X + 50, 372, 0.25).replace("text_align=C:", "")]
        if t == "pill":
            y = o.get("y", below + 40)
            return [self.text(o["text"], 42, "0x111111", "(w-text_w)/2", y + 24, 0.3, f":box=1:boxcolor={A}@1:boxborderw=26",
                              shadow=False)]
        if t == "dots":
            out, n, i = [], o["n"], o["i"]
            for k in range(1, n + 1):
                x = W / 2 + (k - (n + 1) / 2) * 58
                out.append(self.text("●", 46 if k == i else 32, A if k <= i else "white@0.35", f"{x}-text_w/2",
                                     f"{below + 190}-text_h/2"))
            return out
        if t == "big":
            en = o.get("enable", "")
            return [self.text(o["text"], o.get("size", 76), o.get("color", "white"), "(w-text_w)/2", o.get("y", 190),
                              0.0 if en else 0.3, enable=en)]
        if t == "credit":
            return [self.text(o.get("text", ""), 30, "white@0.85", 65, H - 150, 0.0,
                              ":box=1:boxcolor=black@0.8:boxborderw=14", shadow=False).replace("text_align=C:", "")]
        if t == "sub":
            return [self.text(o["text"], o.get("size", 44), A, "(w-text_w)/2", o.get("y", 330), 0.5)]
        if t == "cta":
            return [self.text(o["text"], 34, "white@0.85", "(w-text_w)/2", H - 150)]
        if t == "badge":
            return [self.text(o["text"], 40, "white", CARD_X + 40, CARD_Y + 30, 0.0,
                              f":box=1:boxcolor={RED}@0.95:boxborderw=16", shadow=False).replace("text_align=C:", "")]
        if t == "countdown":
            d = o["dur"] / 3
            y = CARD_Y + self.card_h / 2
            return [self.text(str(3 - k), 260, "white", "(w-text_w)/2", f"{y}-text_h/2", 0.0,
                              ":borderw=10:bordercolor=black@0.6", enable=f"between(t,{k * d},{(k + 1) * d})") for k in range(3)]
        if t == "dim":
            return [self.box(CARD_X, CARD_Y, CARD_W, self.card_h, "black@0.35")]
        if t == "factbox":
            y, h = o.get("y", below + 30), o.get("h", 330)
            return [self.box(CARD_X, y, CARD_W, h, "0x101010@0.92"), self.box(CARD_X, y, CARD_W, 8, f"{A}@1"),
                    self.text(o["title"], 40, A, "(w-text_w)/2", y + 34, 0.2),
                    self.text(o["body"], 42, "white", "(w-text_w)/2", y + 100, 0.35)]
        if t == "bar":
            y = o.get("y", below + 150)
            frac = max(0.0, min(1.0, o["value"] / max(1, o["max"])))
            bw = 720
            x0 = (W - bw) // 2
            return [self.text(o["label"], 40, "white", "(w-text_w)/2", y - 60),
                    self.box(x0, y, bw, 34, "white@0.25"),
                    f"drawbox=x={x0}:y={y}:w='{bw * frac}*min(1,t/0.8)':h=34:color={A}@1:t=fill",
                    self.text(f"{o['value']}/{o['max']}", 46, A, "(w-text_w)/2", y + 52, 0.8)]
        if t == "poll":
            y = o.get("y", below + 40)
            out = [self.text(o["q"], 54, "white", "(w-text_w)/2", y, 0.2)]
            for k, opt in enumerate(o["options"]):
                by = y + 90 + k * 120
                out += [self.box(CARD_X + 60, by, CARD_W - 120, 96, "0x101010@0.9"),
                        self.box(CARD_X + 60, by, 12, 96, f"{A if k == 0 else RED}@1"),
                        self.text(opt, 44, "white", "(w-text_w)/2", by + 24, 0.3 + 0.2 * k)]
            return out
        if t == "lower":
            y = o.get("y", 1380)
            return [self.box(0, y - 30, W, 330, "black@0.45"),
                    self.text(o["label"], 36, A, 70, y, 0.2).replace("text_align=C:", ""),
                    self.text(o["title"], 64, "white", 70, y + 52, 0.25).replace("text_align=C:", "")]
        if t == "chip":
            return [self.text(o["text"], 44, "0x111111", 70, o.get("y", 1560), 0.4, f":box=1:boxcolor={A}@1:boxborderw=22",
                              shadow=False).replace("text_align=C:", "")]
        if t == "topband":
            return [self.box(0, 0, W, 420, "black@0.45")]
        raise ValueError(f"lớp phủ lạ: {t}")


def render_segment(src, seg, out, sc, card_h, ov, masks):
    cw, ch, cx, cy = sc["content_crop"]
    if seg.get("freeze") is not None:
        t0, dur = seg["freeze"], seg["dur"]
        seek = ["-ss", f"{t0}", "-t", "0.5"]
        head = (f"[0:v]trim=end_frame=1,setpts=PTS-STARTPTS,fps=30,"
                f"loop=loop={int(dur * 30)}:size=1:start=0,setpts=N/30/TB,trim=duration={dur}")
    else:
        a, b, sp = seg["clip"]
        sp = max(0.05, sp)
        dur_c = max(0.1, b - a)
        seek = ["-ss", f"{a}", "-t", f"{dur_c:.3f}"]
        head = f"[0:v]trim=0:{dur_c:.3f},setpts=(PTS-STARTPTS)/{sp},fps=30"
    chain = [head + f",crop={cw}:{ch}:{cx}:{cy}[c0]"]
    cur = "c0"
    for k, (by, bh) in enumerate(sc.get("blur_bands", [])):
        chain.append(f"[{cur}]split[s{k}a][s{k}b];[s{k}b]crop={cw}:{bh}:0:{by},gblur=sigma=14:steps=3[s{k}c];"
                     f"[s{k}a][s{k}c]overlay=0:{by}[b{k}]")
        cur = f"b{k}"
    if seg.get("zoom"):
        zx, zy, zw, zh = seg["zoom"]
        chain.append(f"[{cur}]crop={zw}:{zh}:{zx}:{zy},scale={cw}:{ch}:flags=lanczos[z]")
        cur = "z"
    if seg.get("kenburns"):
        z0, z1 = seg["kenburns"]
        d = seg["dur"] if seg.get("freeze") is not None else (seg["clip"][1] - seg["clip"][0]) / seg["clip"][2]
        n = max(1, int(d * 30))
        chain.append(f"[{cur}]zoompan=z='{z0}+({z1}-{z0})*min(on/{n},1)':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
                     f":d=1:s={cw}x{ch}:fps=30[kb]")
        cur = "kb"
    grade = "eq=contrast=1.08:saturation=1.15:brightness=0.02,colorbalance=rs=0.03:bs=-0.02,unsharp=5:5:0.5:5:5:0"
    if sc.get("grade") == "doc":
        grade = ("eq=contrast=1.16:saturation=0.78:brightness=-0.01,colorbalance=rs=-0.05:gs=0.0:bs=0.07:rh=0.07:bh=-0.06,"
                 "noise=alls=7:allf=t,vignette=PI/5,unsharp=5:5:0.4:5:5:0")
    if sc.get("layout") == "ghost":
        chain.append(f"[{cur}]scale={W}:{GHOST_H}:force_original_aspect_ratio=increase,crop={W}:{GHOST_H},{grade},"
                     f"pad={W}:{H}:0:{GHOST_Y}:black[base]")
    elif sc.get("layout") == "full":
        chain.append(f"[{cur}]scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},{grade}[base]")
    else:
        chain.append(f"[{cur}]split=2[ga][gb];"
                     f"[ga]scale=270:480:force_original_aspect_ratio=increase,crop=270:480,gblur=sigma=8,scale={W}:{H},"
                     f"eq=brightness=-0.3:saturation=1.1[bg];"
                     f"[gb]scale={CARD_W + 24}:{card_h + 24}:flags=lanczos,{grade},crop={CARD_W}:{card_h}:12:12,format=rgba[c1];[1:v]format=gray[m];[c1][m]alphamerge[card];"
                     f"[bg][card]overlay={CARD_X}:{CARD_Y}:shortest=1[base]")
    layers = []
    for o in seg.get("overlays", []):
        if o["type"] == "countdown":
            o = dict(o, dur=seg["dur"])
        layers += ov.build(o)
    chain.append("[base]" + (",".join(layers) if layers else "null") + "[v]")
    run(["ffmpeg", "-v", "error", "-y", *FTHREADS, *seek, "-i", src, "-loop", "1", "-i", masks["card"],
         "-filter_complex", ";".join(chain), "-map", "[v]", "-an", *VENC, out])


def render(src, sc, out, seed=1):
    """Dựng video theo kịch bản engine (dict). Trả thời lượng giây; lỗi ffmpeg/TTS → RuntimeError."""
    cw, ch = sc["content_crop"][:2]
    # Trần chiều cao card ở 1020px để nguồn dọc 9:16 không đẩy overlay (pill/factbox/bar/poll) ra ngoài màn 1920px
    card_h = min(1020, max(2, round(CARD_W * ch / max(2, cw) / 2) * 2))
    voice, rate = sc.get("voice", "en-GB-RyanNeural"), sc.get("voice_rate", "+0%")
    with tempfile.TemporaryDirectory() as tmp:
        masks = {"card": f"{tmp}/card.png"}
        rounded_mask(masks["card"], CARD_W, card_h, 36)
        ov = Ov(tmp, sc.get("accent", "0xE8B948"), card_h)
        clips, voices = [], []
        for i, seg in enumerate(sc["segments"]):
            seg = dict(seg)
            vdur = 0.0
            words = []
            if seg.get("say"):
                vp = f"{tmp}/v{i}.mp3"
                vdur = tts(seg["say"], vp, voice, rate, words)
                voices.append((vp, len(clips)))
            seg["overlays"] = [
                dict(o, enable=f"gte(t,{0.15 + word_at(words, o['at_word']):.2f})") if o.get("at_word") else o
                for o in seg.get("overlays", [])
            ]
            need = vdur + 0.45 if vdur else 0
            if seg.get("freeze") is not None:
                seg["dur"] = max(seg.get("dur", 1.5), need)
            elif need:
                a, b, sp = seg["clip"]
                sp = max(0.05, sp)
                if (b - a) / sp < need:
                    seg["clip"] = [a, b, max(0.05, (b - a) / need)]
            p = f"{tmp}/seg{i}.mp4"
            render_segment(src, seg, p, sc, card_h, ov, masks)
            clips.append(p)
        lst = Path(tmp) / "list.txt"
        lst.write_text("".join("file '" + c.replace("'", r"'\''") + "'\n" for c in clips))
        video = f"{tmp}/video.mp4"
        run(["ffmpeg", "-v", "error", "-y", "-f", "concat", "-safe", "0", "-i", str(lst), "-c", "copy", video])
        dur = probe_dur(video)
        music = f"{tmp}/music.wav"
        from bkt_web import transform_music
        transform_music.write(music, transform_music.make(dur, seed, sc.get("mood", "lofi")))
        mvol = sc.get("music_vol", 0.5)
        vin = []
        if voices:
            starts, acc = [], 0.0
            for c in clips:
                starts.append(acc)
                acc += probe_dur(c)
            vf = []
            for n, (vp, ci) in enumerate(voices):
                vin += ["-i", vp]
                ms = int((starts[ci] + 0.15) * 1000)
                vf.append(f"[{n + 2}:a]aresample=48000,adelay={ms}|{ms},apad[v{n}]")
            mix = "".join(f"[v{n}]" for n in range(len(voices)))
            graph = (";".join(vf) + f";{mix}amix=inputs={len(voices)}:normalize=0:duration=longest,atrim=0:{dur:.3f},"
                     f"volume=1.6,asplit[vo1][vo2];[1:a]volume={mvol}[m];"
                     "[m][vo1]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=350[md];"
                     "[md][vo2]amix=inputs=2:normalize=0,loudnorm=I=-14:TP=-1.5:LRA=11[aout]")
        else:
            graph = f"[1:a]volume={mvol},atrim=0:{dur:.3f},loudnorm=I=-14:TP=-1.5:LRA=11[aout]"
        run(["ffmpeg", "-v", "error", "-y", "-i", video, "-i", music, *vin, "-filter_complex", graph,
             "-map", "0:v", "-map", "[aout]", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k",
             "-shortest", "-movflags", "+faststart", out])
    return probe_dur(out)


if __name__ == "__main__":
    d = render(sys.argv[1], json.loads(Path(sys.argv[2]).read_text(encoding="utf-8")), sys.argv[3],
               int(sys.argv[4]) if len(sys.argv) > 4 else 1)
    print(f"ok {sys.argv[3]} {d:.1f}s")
