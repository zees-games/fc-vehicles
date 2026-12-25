"""Cuts the game sounds from the source recordings.

Usage: python3 -I tools/build_sounds.py <downloads> <out_addon>
<downloads> holds <freesound id>.ogg, the hq preview of each recording in SOURCES.
Loops take the steadiest window and crossfade its tail into its head; one-shots
start at the first loud transient. Output is mono Vorbis for positional playback.
"""
import os
import subprocess
import sys

import numpy as np

RATE = 44100
# name: (freesound id, kind, seconds)
SOURCES = {
    "tank_idle": (572294, "loop", 8.0),
    "tank_load": (405086, "loop", 6.0),
    "tank_tracks": (329800, "loop", 7.0),
    "jet_idle": (333104, "loop", 8.0),
    "jet_load": (104883, "loop", 8.0),
    "diesel_idle": (128160, "loop", 8.0),
    "diesel_load": (186934, "loop", 8.0),
    "boat_idle": (715171, "loop", 8.0),
    "boat_load": (637744, "loop", 8.0),
    "bike_idle": (510231, "loop", 6.0),
    "bike_load": (724077, "loudloop", 6.0),
    "cannon": (239135, "shot", 3.0),
    "mg": (165394, "shot", 0.28),
    "jet_cannon": (854186, "shot", 0.28),
    "horn": (637923, "shot", 1.6),
    "explosion": (592000, "shot", 6.0),
    "missile": (854476, "shot", 4.0),
}


def decode(path):
    raw = subprocess.run(
        ["ffmpeg", "-v", "error", "-i", path, "-ac", "1", "-ar", str(RATE), "-f", "f32le", "-"],
        check=True, capture_output=True, timeout=120).stdout
    return np.frombuffer(raw, dtype=np.float32).copy()


def encode(samples, path):
    subprocess.run(
        ["ffmpeg", "-v", "error", "-y", "-f", "f32le", "-ar", str(RATE), "-ac", "1", "-i", "-",
         "-c:a", "libvorbis", "-q:a", "5", "-map_metadata", "-1", path],
        input=samples.astype(np.float32).tobytes(), check=True, timeout=120)


def loop(samples, seconds, loud):
    fade = int(0.5 * RATE)
    length = min(int(seconds * RATE), len(samples) - fade)
    block = RATE // 10
    best_score, best_start = None, 0
    for start in range(0, len(samples) - length - fade + 1, RATE // 4):
        window = samples[start:start + length + fade]
        usable = window[:len(window) // block * block].reshape(-1, block)
        level = np.sqrt((usable ** 2).mean(axis=1)) + 1e-9
        # Steadiness first; a load loop also favours the revved, loud part.
        score = np.std(level) / level.mean() - (4.0 * level.mean() if loud else 0.0)
        if best_score is None or score < best_score:
            best_score, best_start = score, start
    window = samples[best_start:best_start + length + fade].copy()
    ramp = np.linspace(0.0, 1.0, fade, dtype=np.float32)
    out = window[:length].copy()
    out[:fade] = out[:fade] * np.sqrt(ramp) + window[length:] * np.sqrt(1.0 - ramp)
    out *= 0.14 / (np.sqrt((out ** 2).mean()) + 1e-9)
    return np.clip(out, -0.95, 0.95)


def shot(samples, seconds):
    peak = np.abs(samples).max()
    onset = int(np.argmax(np.abs(samples) > 0.25 * peak))
    start = max(0, onset - int(0.01 * RATE))
    out = samples[start:start + int(seconds * RATE)].copy()
    fade = min(len(out) // 3, int(0.4 * RATE))
    out[-fade:] *= np.linspace(1.0, 0.0, fade, dtype=np.float32) ** 2
    return out * (0.9 / (np.abs(out).max() + 1e-9))


def main():
    downloads, addon = sys.argv[1], sys.argv[2]
    out_dir = os.path.join(addon, "sounds")
    os.makedirs(out_dir, exist_ok=True)
    for name, (sound_id, kind, seconds) in SOURCES.items():
        samples = decode(os.path.join(downloads, "%d.ogg" % sound_id))
        cut = shot(samples, seconds) if kind == "shot" else loop(samples, seconds, kind == "loudloop")
        encode(cut, os.path.join(out_dir, name + ".ogg"))
        print(name, round(len(cut) / RATE, 2))


if __name__ == "__main__":
    main()
