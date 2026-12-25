"""Nhạc nền tự tổng hợp (không dùng bản ghi của ai): python -m bkt_web.transform_music <out.wav> <giây> [seed] [mood]."""
import sys
import wave

import numpy as np

SR = 48000


def note_hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def env(n, attack, decay):
    t = np.arange(n) / SR
    return np.minimum(1, t / max(attack, 1e-4)) * np.exp(-t / decay)


def lowpass(x, k):
    return np.convolve(x, np.ones(k) / k, mode="same")


MOODS = {
    # bpm, hợp âm (gốc midi, quãng), mức arpeggio, mức trống
    "lofi": ((82, 96), None, 0.07, 1.0),
    "tense": ((98, 112), [[(45, [0, 3, 7, 10]), (41, [0, 4, 7]), (48, [0, 4, 7]), (40, [0, 4, 7])],
                          [(50, [0, 3, 7]), (46, [0, 4, 7]), (45, [0, 4, 7]), (45, [0, 4, 7])]], 0.05, 1.15),
    "calm": ((68, 78), [[(48, [0, 4, 7, 11]), (52, [0, 3, 7, 10]), (53, [0, 4, 7, 11]), (55, [0, 4, 7, 9])]], 0.06, 0.45),
    "drive": ((112, 124), [[(45, [0, 3, 7]), (41, [0, 4, 7]), (48, [0, 4, 7]), (43, [0, 4, 7])]], 0.06, 1.3),
}


def make(seconds, seed, mood="lofi"):
    rng = np.random.default_rng(seed)
    bpm_rng, mood_progs, arp_lvl, drum_lvl = MOODS[mood]
    bpm = rng.uniform(*bpm_rng)
    beat = 60 / bpm
    key = int(rng.integers(-3, 4))  # dịch giọng để mỗi video một bản
    progs = [
        [(53, [0, 4, 7, 11]), (52, [0, 3, 7, 10]), (50, [0, 3, 7, 10]), (48, [0, 4, 7, 11])],
        [(48, [0, 4, 7, 11]), (45, [0, 3, 7, 10]), (53, [0, 4, 7, 11]), (55, [0, 4, 7, 10])],
        [(50, [0, 3, 7, 10]), (55, [0, 4, 7, 10]), (48, [0, 4, 7, 11]), (57, [0, 3, 7, 10])],
    ]
    progs = mood_progs or progs
    prog = progs[int(rng.integers(len(progs)))]
    n = int(seconds * SR) + SR
    out = np.zeros((n, 2))
    bar = 4 * beat
    t_bar = 0.0
    i = 0
    while t_bar < seconds + bar:
        root, ivs = prog[i % len(prog)]
        root += key
        s = int(t_bar * SR)
        ln = int(bar * SR)
        if s >= n:
            break
        ln = min(ln, n - s)
        tt = np.arange(ln) / SR
        # pad mềm
        pad = sum(np.sin(2 * np.pi * note_hz(root + 12 + iv) * tt * (1 + d)) for iv in ivs for d in (-0.002, 0.002))
        pad *= np.minimum(1, tt / 0.6) * np.minimum(1, (bar - tt) / 0.4) * 0.035
        out[s:s + ln, 0] += pad
        out[s:s + ln, 1] += pad
        # bass
        bl = min(int(beat * 2 * SR), ln)
        for k in (0, 2):
            bs = s + int(k * beat * SR)
            if bs + bl <= n:
                tb = np.arange(bl) / SR
                out[bs:bs + bl] += (np.sin(2 * np.pi * note_hz(root - 12) * tb) * env(bl, 0.01, 0.5) * 0.16)[:, None]
        # arpeggio móc dây, nốt móc
        pattern = rng.permutation(len(ivs)).tolist() * 2
        for k in range(8):
            ps = s + int(k * beat / 2 * SR)
            pl = int(0.9 * SR)
            if ps + pl > n:
                continue
            tp = np.arange(pl) / SR
            f = note_hz(root + 24 + ivs[pattern[k % len(pattern)]])
            tone = (np.sin(2 * np.pi * f * tp) + 0.35 * np.sin(4 * np.pi * f * tp)) * env(pl, 0.003, 0.28) * arp_lvl
            pan = 0.5 + 0.35 * np.sin(k)
            out[ps:ps + pl, 0] += tone * (1 - pan)
            out[ps:ps + pl, 1] += tone * pan
        # trống
        for k in range(4):
            bs = s + int(k * beat * SR)
            if k in (0, 2):
                kl = int(0.35 * SR)
                if bs + kl <= n:
                    tk = np.arange(kl) / SR
                    f = 45 + 70 * np.exp(-tk / 0.03)
                    out[bs:bs + kl] += (np.sin(2 * np.pi * np.cumsum(f) / SR) * env(kl, 0.002, 0.12) * 0.42 * drum_lvl)[:, None]
            else:
                cl = int(0.2 * SR)
                if bs + cl <= n:
                    nz = rng.standard_normal(cl)
                    nz = nz - lowpass(nz, 9)
                    out[bs:bs + cl] += (nz * env(cl, 0.001, 0.05) * 0.09 * drum_lvl)[:, None]
            for h in (0, 1):
                hs = bs + int(h * beat / 2 * SR)
                hl = int(0.06 * SR)
                if hs + hl <= n:
                    nz = rng.standard_normal(hl)
                    nz = nz - lowpass(nz, 3)
                    out[hs:hs + hl] += (nz * env(hl, 0.0005, 0.015) * 0.03)[:, None]
        t_bar += bar
        i += 1
    out = out[: int(seconds * SR)]
    for c in range(2):  # chất lo-fi: cắt bớt treble
        out[:, c] = lowpass(out[:, c], 5)
    fade = int(1.5 * SR)
    out[-fade:] *= np.linspace(1, 0, fade)[:, None]
    out[: int(0.05 * SR)] *= np.linspace(0, 1, int(0.05 * SR))[:, None]
    out /= max(1e-6, np.abs(out).max()) / 0.85
    return out


def write(path, data):
    pcm = (np.clip(data, -1, 1) * 32767).astype("<i2")
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(SR)
        w.writeframes(pcm.tobytes())


if __name__ == "__main__":
    secs = float(sys.argv[2])
    seed = int(sys.argv[3]) if len(sys.argv) > 3 else 1
    mood = sys.argv[4] if len(sys.argv) > 4 else "lofi"
    data = make(secs, seed, mood)
    assert data.shape == (int(secs * SR), 2) and np.abs(data).max() <= 0.86
    write(sys.argv[1], data)
    print("ok", sys.argv[1], secs, "s seed", seed)
