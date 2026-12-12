#!/usr/bin/env python3
"""Cut silence/pauses out of a video with plain ffmpeg (auto-editor fallback).

  python3 cut_silence.py in.mp4 out.mp4 [--noise -35dB] [--min-silence 0.35]

Silences detected by ffmpeg's silencedetect are dropped; speech segments are
kept and concatenated. Audio and video stay in sync.
"""
import argparse
import re
import subprocess
import sys


def probe_duration(path):
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True, check=True).stdout.strip()
    return float(out)


def detect(path, noise, min_silence):
    p = subprocess.run(
        ["ffmpeg", "-hide_banner", "-i", path, "-af",
         "silencedetect=noise={}:d={}".format(noise, min_silence),
         "-f", "null", "-"],
        capture_output=True, text=True)
    starts = [float(x) for x in re.findall(r"silence_start: (-?[\d.]+)", p.stderr)]
    ends = [float(x) for x in re.findall(r"silence_end: ([\d.]+)", p.stderr)]
    return starts, ends


def keep_segments(starts, ends, total, pad=0.08):
    segs, cur = [], 0.0
    for i, s in enumerate(starts):
        e = ends[i] if i < len(ends) else total
        if s - cur > 0.05:
            segs.append((max(0.0, cur - pad), min(total, s + pad)))
        cur = max(cur, e)
    if total - cur > 0.05:
        segs.append((max(0.0, cur - pad), total))
    return [(a, b) for a, b in segs if b - a > 0.12]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("src")
    ap.add_argument("dst")
    ap.add_argument("--noise", default="-35dB")
    ap.add_argument("--min-silence", default="0.35")
    ap.add_argument("--crf", default="20")
    args = ap.parse_args()

    total = probe_duration(args.src)
    starts, ends = detect(args.src, args.noise, args.min_silence)
    segs = keep_segments(starts, ends, total)
    if not segs:
        sys.exit("no speech segments found")
    if len(segs) == 1 and segs[0][0] <= 0.01 and segs[0][1] >= total - 0.01:
        print("nothing to cut: {:.2f}s kept".format(total))
        segs = [(0.0, total)]

    parts, labels = [], []
    for i, (a, b) in enumerate(segs):
        parts.append(
            "[0:v]trim=start={:.3f}:end={:.3f},setpts=PTS-STARTPTS[v{}]".format(a, b, i))
        parts.append(
            "[0:a]atrim=start={:.3f}:end={:.3f},asetpts=PTS-STARTPTS[a{}]".format(a, b, i))
        labels.append("[v{}][a{}]".format(i, i))
    graph = ";".join(parts) + ";{}concat=n={}:v=1:a=1[v][a]".format(
        "".join(labels), len(segs))

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", args.src,
           "-filter_complex", graph, "-map", "[v]", "-map", "[a]",
           "-c:v", "libx264", "-preset", "veryfast", "-crf", args.crf,
           "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
           "-movflags", "+faststart", args.dst]
    subprocess.run(cmd, check=True)
    kept = sum(b - a for a, b in segs)
    print("cut {:.2f}s -> {:.2f}s ({} segments, {} silences found)".format(
        total, kept, len(segs), len(starts)))


if __name__ == "__main__":
    main()
