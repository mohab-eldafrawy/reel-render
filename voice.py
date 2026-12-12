#!/usr/bin/env python3
"""
voice.py - put an Egyptian voice-over on a rendered reel.

  python3 voice.py --video out/reel.mp4 --scene scenes/stopper.json \
                   --out out/reel_voiced.mp4
  python3 voice.py --video out/reel.mp4 --text "جملة عن المنتج والسعر" --out out/final.mp4

What it does:
  1. builds the narration (from the scene's captions, or --text),
  2. speaks it with edge-tts, one sentence per request (the service drops long
     requests), retrying each piece,
  3. fits the voice to the video length (atempo, max 1.4x) and mixes it over the
     reel's existing sound, ducking the icon pops so they never cover the words,
  4. loudness-normalises the result (ffmpeg-normalize, -14 LUFS) when available.
"""
import argparse
import json
import os
import re
import subprocess
import sys
import time

DEFAULT_VOICE = "ar-EG-ShakirNeural"


def run(cmd, **kw):
    return subprocess.run(cmd, check=True, capture_output=True, text=True, **kw)


def duration(path):
    out = run(["ffprobe", "-v", "error", "-show_entries", "format=duration",
               "-of", "default=nw=1:nk=1", path]).stdout.strip()
    return float(out)


def scene_text(scene_path):
    with open(scene_path, encoding="utf-8") as fh:
        scene = json.load(fh)
    bits = [b.get("text", "").strip() for b in scene.get("beats", []) if b.get("text")]
    return ". ".join(bits) + "."


def split_sentences(text, max_chars=70):
    parts = re.split(r"(?<=[.!?؟])\s+", " ".join(text.split()))
    out, cur = [], ""
    for p in parts:
        if not p:
            continue
        if len(cur) + len(p) + 1 <= max_chars:
            cur = (cur + " " + p).strip()
        else:
            if cur:
                out.append(cur)
            cur = p
    if cur:
        out.append(cur)
    return out


def synth_piece(piece, voice, rate, path, tries=6):
    for attempt in range(1, tries + 1):
        p = subprocess.run(
            [sys.executable, "-m", "edge_tts", "--voice", voice, "--rate", rate,
             "--text", piece, "--write-media", path],
            capture_output=True, text=True)
        if p.returncode == 0 and os.path.exists(path) and os.path.getsize(path) > 2000:
            return True
        print("  retry {} for piece ({} bytes)".format(attempt, len(piece)), flush=True)
        time.sleep(2.0 * attempt)
    return False


def build_voice(text, voice, rate, workdir):
    workdir = os.path.abspath(workdir)
    os.makedirs(workdir, exist_ok=True)
    pieces = split_sentences(text)
    made = []
    for i, piece in enumerate(pieces):
        path = os.path.join(workdir, "p{:02d}.mp3".format(i))
        if not synth_piece(piece, voice, rate, path):
            raise RuntimeError("edge-tts failed on piece {}: {}".format(i, piece[:40]))
        made.append(path)
    silence = os.path.join(workdir, "gap.wav")
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", "anullsrc=r=24000:cl=mono", "-t", "0.18", silence])
    listing = os.path.join(workdir, "list.txt")
    with open(listing, "w") as fh:
        for i, path in enumerate(made):
            fh.write("file '{}'\n".format(path))
            if i < len(made) - 1:
                fh.write("file '{}'\n".format(silence))
    vo = os.path.join(workdir, "vo.mp3")
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat",
         "-safe", "0", "-i", listing, "-ar", "24000", "-ac", "1", vo])
    print("voice: {} pieces, {:.2f}s".format(len(made), duration(vo)), flush=True)
    return vo


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--video", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--scene", default="")
    ap.add_argument("--text", default="")
    ap.add_argument("--voice", default=DEFAULT_VOICE)
    ap.add_argument("--rate", default="+10%")
    ap.add_argument("--sfx-volume", type=float, default=0.32)
    ap.add_argument("--delay-ms", type=int, default=400)
    ap.add_argument("--target-lufs", type=float, default=-14.0)
    ap.add_argument("--workdir", default="build/voice")
    ap.add_argument("--no-normalize", action="store_true")
    args = ap.parse_args()

    text = args.text.strip()
    if not text and args.scene:
        text = scene_text(args.scene)
    if not text:
        sys.exit("nothing to say: pass --text or --scene")

    video_len = duration(args.video)
    try:
        vo = build_voice(text, args.voice, args.rate, args.workdir)
    except Exception as exc:  # the TTS service is not ours to rely on
        print("VOICE FAILED, shipping the reel without it: {}".format(exc), file=sys.stderr)
        os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
        import shutil
        shutil.copyfile(args.video, args.out)
        return
    vo_len = duration(vo)

    room = max(1.0, video_len - args.delay_ms / 1000.0 - 0.3)
    tempo = 1.0
    if vo_len > room:
        tempo = min(1.4, vo_len / room)
        print("voice is {:.2f}s for {:.2f}s of room: speeding up x{:.2f}".format(
            vo_len, room, tempo), flush=True)

    chain = "[1:a]{}adelay={}:all=1[vo]".format(
        "atempo={:.3f},".format(tempo) if tempo > 1.001 else "", args.delay_ms)
    graph = "[0:a]volume={:.2f}[sfx];{};[sfx][vo]amix=inputs=2:duration=first:normalize=0[a]".format(
        args.sfx_volume, chain)
    mixed = os.path.join(args.workdir, "mixed.mp4")
    run(["ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
         "-i", args.video, "-i", vo, "-filter_complex", graph,
         "-map", "0:v", "-map", "[a]", "-c:v", "copy",
         "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-shortest", mixed])
    print("mixed {:.2f}s".format(duration(mixed)), flush=True)

    if args.no_normalize:
        os.replace(mixed, args.out)
        return
    try:
        run([sys.executable, "-m", "ffmpeg_normalize", mixed, "-o", args.out,
             "-t", str(args.target_lufs), "-tp", "-1.5"])
        print("normalised to {:.1f} LUFS -> {}".format(args.target_lufs, args.out),
              flush=True)
    except subprocess.CalledProcessError as exc:
        print("ffmpeg-normalize failed, keeping the un-normalised mix: {}".format(
            exc.stderr[-300:]), file=sys.stderr)
        os.replace(mixed, args.out)


if __name__ == "__main__":
    main()
