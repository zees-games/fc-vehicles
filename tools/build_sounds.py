"""Cuts the game sounds from the source recordings.

Usage: python3 -I tools/build_sounds.py <downloads> <out_addon> [name ...]
Names limit the run to those outputs (and need only their downloads).
<downloads> holds <freesound id>.ogg, the hq preview of each recording in SOURCES.
Loops take the steadiest window and crossfade its tail into its head; one-shots
start at the first loud transient. A source's optional fourth and fifth fields are the
second to start reading at and the playback speed. SPOOLS are starts and stops that have no
recording of their own: the vehicle's idle loop swept up or down in pitch. Output is mono Vorbis for positional playback.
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
    "diesel_load": (680686, "loudloop", 8.0, 2.0),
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
    "tank_start": (542582, "shot", 7.0, 2.0),
    "diesel_start": (500193, "shot", 3.4, 0.8),
    "diesel_stop": (500193, "shot", 3.4, 14.7),
    "bike_start": (119774, "shot", 2.6, 0.4),
    "bike_stop": (362940, "shot", 3.0, 46.5),
    "boat_start": (637203, "shot", 5.0),
    "door_open": (556690, "shot", 1.2, 0.4),
    "door_close": (556690, "shot", 1.0, 4.4),
    "hatch": (718445, "shot", 1.4),
    "tyres_dirt": (521272, "loop", 7.0),
    "tyres_road": (198523, "loop", 7.0, 70.0),
    "water": (512126, "loop", 8.0),
    "splash": (442773, "shot", 2.0),
    "afterburner": (829068, "loop", 3.0, 1.9),
    "flyby": (805169, "shot", 6.0),
    "reload_mg": (881369, "shot", 6.0),
    "reload_cannon": (616492, "shot", 1.2, 0.0, 0.6),
    "damage": (332056, "shot", 1.0),
    "heli_rotor": (854493, "loop", 2.2),
    "heli_idle": (329614, "loop", 8.0, 55.0),
    "heli_load": (329614, "loudloop", 8.0, 85.0),
    "heli_start": (329614, "shot", 7.0, 14.0),
}
# name: (idle loop it is made from, seconds, pitch at the start, pitch at the end)
SPOOLS = {
    "jet_start": ("jet_idle", 5.0, 0.3, 1.0),
    "jet_stop": ("jet_idle", 5.0, 1.0, 0.25),
    "tank_stop": ("tank_idle", 3.5, 1.0, 0.35),
    "boat_stop": ("boat_idle", 2.0, 1.0, 0.45),
    "heli_stop": ("heli_idle", 6.0, 1.0, 0.25),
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


def spool(samples, seconds, first, last):
    count = int(seconds * RATE)
    at = np.cumsum(np.linspace(first, last, count)) % (len(samples) - 1)
    out = np.interp(at, np.arange(len(samples)), samples).astype(np.float32)
    # Up: swells in and hands over to the loop. Down: dies away with the pitch.
    if last > first:
        out *= np.linspace(0.1, 1.0, count, dtype=np.float32)
        out[-RATE // 2:] *= np.linspace(1.0, 0.0, RATE // 2, dtype=np.float32)
    else:
        out *= np.linspace(1.0, 0.0, count, dtype=np.float32) ** 1.5
    return out * (0.6 / (np.abs(out).max() + 1e-9))


def main():
    downloads, addon = sys.argv[1], sys.argv[2]
    out_dir = os.path.join(addon, "sounds")
    os.makedirs(out_dir, exist_ok=True)
    wanted = sys.argv[3:]
    for name, (sound_id, kind, seconds, *rest) in SOURCES.items():
        if wanted and name not in wanted:
            continue
        samples = decode(os.path.join(downloads, "%d.ogg" % sound_id))
        samples = samples[int((rest[0] if rest else 0.0) * RATE):]
        if len(rest) > 1:
            samples = np.interp(
                np.arange(0, len(samples) - 1, rest[1]), np.arange(len(samples)), samples).astype(np.float32)
        cut = shot(samples, seconds) if kind == "shot" else loop(samples, seconds, kind == "loudloop")
        encode(cut, os.path.join(out_dir, name + ".ogg"))
        print(name, round(len(cut) / RATE, 2))
    for name, (source, seconds, first, last) in SPOOLS.items():
        if wanted and name not in wanted:
            continue
        cut = spool(decode(os.path.join(out_dir, source + ".ogg")), seconds, first, last)
        encode(cut, os.path.join(out_dir, name + ".ogg"))
        print(name, round(len(cut) / RATE, 2))


if __name__ == "__main__":
    main()
