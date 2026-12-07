"""Background music for the product tour, synthesized from code.

    python music.py <tour.json> <out.wav>      (inside the yollab-demo-ffmpeg image)

The track is written here note by note, so it is ours: no samples, no stock
music, nothing to license. It is a calm, warm "product video" bed at 96 bpm:
soft pads, a plucked arpeggio, a round bass and a light pulse. It follows the
video it is made for: <tour.json> (from render.mjs) gives the length and the
chapter starts. The intro is pads only, every chapter start gets a soft
riser into a fresh phrase, and the end resolves on the home chord and fades.
"""

import json
import sys
import wave

import numpy as np

SR = 44100
BPM = 96
BEAT = 60 / BPM
BAR = 4 * BEAT
rng = np.random.default_rng(7)  # fixed seed: the same track every time

meta = json.load(open(sys.argv[1]))
DURATION = float(meta["duration"])
CHAPTERS = [float(c["start"]) for c in meta["chapters"]]
N = int((DURATION + 0.5) * SR)
left = np.zeros(N, np.float32)
right = np.zeros(N, np.float32)


def hz(midi):
    return 440.0 * 2 ** ((midi - 69) / 12)


def add(sig, t0, pan=0.0, gain=1.0):
    """Mix a mono signal in at t0 seconds; pan -1 (left) … 1 (right)."""
    i = int(t0 * SR)
    if i >= N:
        return
    sig = sig[: N - i] * gain
    left[i : i + len(sig)] += sig * np.cos((pan + 1) * np.pi / 4)
    right[i : i + len(sig)] += sig * np.sin((pan + 1) * np.pi / 4)


def env_adsr(n, a, r):
    e = np.ones(n, np.float32)
    na, nr = min(n, int(a * SR)), min(n, int(r * SR))
    if na:
        e[:na] = np.linspace(0, 1, na) ** 2
    if nr:
        e[n - nr :] *= np.linspace(1, 0, nr) ** 2
    return e


def pad(midi, dur):
    """A warm, slightly detuned pad: a few soft harmonics per voice."""
    n = int(dur * SR)
    t = np.arange(n) / SR
    out = np.zeros(n, np.float32)
    for detune in (-0.07, 0.0, 0.07):
        f = hz(midi + detune)
        for h, amp in ((1, 1.0), (2, 0.32), (3, 0.12), (4, 0.05)):
            out += amp * np.sin(2 * np.pi * f * h * t + rng.uniform(0, 6.28))
    wobble = 1 + 0.08 * np.sin(2 * np.pi * 0.23 * t + rng.uniform(0, 6.28))
    return out * wobble * env_adsr(n, min(1.2, dur / 3), min(1.4, dur / 2.5)) / 6


def pluck(midi, dur=0.9):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = hz(midi)
    tone = np.sin(2 * np.pi * f * t) + 0.35 * np.sin(2 * np.pi * 2 * f * t) * np.exp(-t * 9)
    return tone * np.exp(-t * 5.5) * env_adsr(n, 0.004, 0.05)


def bass(midi, dur):
    n = int(dur * SR)
    t = np.arange(n) / SR
    f = hz(midi)
    tone = np.sin(2 * np.pi * f * t) + 0.18 * np.sin(2 * np.pi * 2 * f * t)
    return tone * np.exp(-t * 1.6) * env_adsr(n, 0.01, 0.12)


def kick():
    n = int(0.35 * SR)
    t = np.arange(n) / SR
    f = 46 + 70 * np.exp(-t * 28)
    return np.sin(2 * np.pi * np.cumsum(f) / SR) * np.exp(-t * 11)


def shaker():
    n = int(0.09 * SR)
    noise = rng.standard_normal(n).astype(np.float32)
    noise = np.diff(noise, prepend=0)  # tilt towards highs
    return noise * np.exp(-np.arange(n) / SR * 55)


def riser(dur=1.6):
    """Filtered noise swelling into a chapter start."""
    n = int(dur * SR)
    noise = rng.standard_normal(n).astype(np.float32)
    k = 24
    smooth = np.convolve(noise, np.ones(k) / k, mode="same")
    shaped = noise - smooth  # high-passed
    return shaped * np.linspace(0, 1, n) ** 3


# D major, I–vi–IV–V with a sus colour: Dmaj9 · Bm7 · Gmaj7 · Asus4→A
PROG = [
    (50, [62, 66, 69, 73, 76]),
    (47, [62, 66, 69, 71, 74]),
    (43, [62, 66, 67, 71, 74]),
    (45, [62, 64, 69, 71, 76]),
]
ARP = [0, 2, 1, 3, 2, 4, 3, 1]  # chord-tone order, eighth notes

first = CHAPTERS[0] if CHAPTERS else 4.0
end_tail = DURATION - 6.0
bars = int(np.ceil(DURATION / BAR)) + 1
for b in range(bars):
    t0 = b * BAR
    if t0 >= DURATION:
        break
    root, chord = PROG[(b // 2) % len(PROG)] if t0 < end_tail else PROG[0]
    # pads: one chord every two bars, held with overlap
    if b % 2 == 0:
        for note in chord[:4]:
            add(pad(note, 2 * BAR + 1.2), t0, pan=rng.uniform(-0.5, 0.5), gain=0.55)
    if t0 + BAR <= first:  # intro: pads only
        continue
    tail = t0 >= end_tail
    # bass: root on 1, fifth-ish push on the "and" of 3
    add(bass(root, 1.6 * BEAT), t0, gain=0.55)
    if not tail:
        add(bass(root + 7 if root < 48 else root - 5, 1.0 * BEAT), t0 + 2.5 * BEAT, gain=0.38)
    # arpeggio: eighth notes, an octave up, ping-pong
    for i, idx in enumerate(ARP):
        if tail and i >= 4:
            break
        at = t0 + i * BEAT / 2
        vel = 0.30 if i % 2 == 0 else 0.22
        add(pluck(chord[idx] + 12), at, pan=-0.45 if i % 2 == 0 else 0.45, gain=vel)
    if tail:
        continue
    # light pulse: soft kick on 1 and 3, shaker on the off-beats
    for beat in (0, 2):
        add(kick(), t0 + beat * BEAT, gain=0.42)
    for i in range(4):
        add(shaker(), t0 + (i + 0.5) * BEAT, pan=0.3, gain=0.05)

for c in CHAPTERS[1:]:
    add(riser(), max(0.0, c - 1.6), gain=0.05)

# A last, long home chord under the fade-out.
for note in PROG[0][1]:
    add(pad(note, 7.0), end_tail, pan=rng.uniform(-0.4, 0.4), gain=0.45)

# Small room: feedback delay network-ish reverb from a decaying noise tail.
ir_len = int(2.2 * SR)
ir = rng.standard_normal(ir_len).astype(np.float32) * np.exp(-np.arange(ir_len) / SR * 3.2)
ir /= np.sqrt((ir ** 2).sum())
size = 1 << int(np.ceil(np.log2(N + ir_len)))
IR = np.fft.rfft(ir, size)
wet_l = np.fft.irfft(np.fft.rfft(left, size) * IR, size)[:N].astype(np.float32)
IR = np.fft.rfft(np.roll(ir, 113), size)  # a slightly different tail for width
wet_r = np.fft.irfft(np.fft.rfft(right, size) * IR, size)[:N].astype(np.float32)
left = left + 0.28 * wet_l
right = right + 0.28 * wet_r

# Fades, then normalise (loudness is set when the video is muxed).
fade = np.ones(N, np.float32)
fin, fout = int(2.0 * SR), int(5.0 * SR)
fade[:fin] = np.linspace(0, 1, fin) ** 2
fade[N - fout :] = np.linspace(1, 0, fout) ** 1.5
left *= fade
right *= fade
peak = max(np.abs(left).max(), np.abs(right).max(), 1e-9)
stereo = np.stack([left, right], axis=1) / peak * 0.9
with wave.open(sys.argv[2], "wb") as w:
    w.setnchannels(2)
    w.setsampwidth(2)
    w.setframerate(SR)
    w.writeframes((stereo * 32767).astype("<i2").tobytes())
print(f"music: {DURATION:.1f}s, {len(CHAPTERS)} chapters -> {sys.argv[2]}")
