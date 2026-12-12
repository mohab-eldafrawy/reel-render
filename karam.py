#!/usr/bin/env python3
"""
karam.py - the «كرم وكريم» reel template.

Beige background, navy line-art icons that appear one at a time (one every
~2 s) with a short sound, two-word Arabic captions that change with them,
gold for the numbers, brand wordmark at the bottom.

  python3 karam.py --scene scenes/stopper.json --icons assets/icons.png \
                   --fontsdir fonts --out out/reel.mp4

A scene is JSON:
  {
    "brand": "لبنى ستور",
    "beats": [{"icon": "droplet", "text": "حوضك بيسد؟"}, ...]
  }
Each beat may set "sec" (default 2.0) and "gold": true (caption in gold).

The icons file is a sprite sheet: 4 columns of 512px tiles, in ICONS order.
Captions go through libass (HarfBuzz + bidi) so Arabic shapes and reads right.
"""
import argparse
import array
import json
import math
import os
import re
import subprocess
import sys
import wave

BG = "#EDE3D2"
INK = "#12263F"
GOLD = "#C08A2E"

# sprite sheet order: 4 columns x 4 rows of 512px tiles
ICONS = [
    "droplet", "bug", "circle-dot", "shield-check",
    "ruler-2", "bath", "hand-stop", "sparkles",
    "tag", "coins", "gift", "heart",
    "bookmark", "message-circle", "star", "droplet-off",
]
TILE = 512
COLS = 4

ICON_SIZE = 600          # on-screen icon box
ICON_Y = 300             # top of the icon box
SLIDE = 46               # icons slide up this many px as they fade in
RULE_Y = 1030            # gold rule under the icon
CAPTION_Y = 1215         # caption centre
BRAND_Y = 1620           # wordmark centre
FPS = 30


def ass_colour(hexstr, alpha="00"):
    h = hexstr.lstrip("#")
    return "&H{}{}{}{}".format(alpha, h[4:6], h[2:4], h[0:2]).upper()


def ass_time(seconds):
    seconds = max(0.0, float(seconds))
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return "{}:{:02d}:{:05.2f}".format(h, m, s)


def probe_seconds(path):
    """Length of an audio/video file in seconds, via ffprobe."""
    out = subprocess.run(
        ["ffprobe", "-v", "error", "-show_entries", "format=duration",
         "-of", "default=nw=1:nk=1", path],
        capture_output=True, text=True, check=True)
    return float(out.stdout.strip())


def two_word_chunks(text, size=2):
    words = text.split()
    return [" ".join(words[i:i + size]) for i in range(0, len(words), size)] or [text]


def escape_ass(text):
    return text.replace("\\", "\\\\").replace("{", "(").replace("}", ")")


def gold_numbers(text, gold_hex):
    """Latin digits (prices, counts) get the gold accent."""
    def repl(m):
        return "{\\c" + ass_colour(gold_hex) + "&}" + m.group(0) + "{\\c" + ass_colour(INK) + "&}"
    return re.sub(r"\d+(?:[.,]\d+)?", repl, text)


def plan(beats, default_sec):
    """Attach t0/end to every beat and give every beat its caption chunks."""
    t = 0.0
    planned = []
    for beat in beats:
        sec = float(beat.get("sec", default_sec))
        entry = dict(beat)
        entry["t0"] = round(t, 3)
        entry["t1"] = round(t + sec, 3)
        entry["sec"] = sec
        entry["chunks"] = two_word_chunks(beat.get("text", ""))
        planned.append(entry)
        t += sec
    return planned, round(t, 3)


def build_ass(planned, total, brand, font, caption_size, brand_size):
    ink = ass_colour(INK)
    gold = ass_colour(GOLD)
    events = []
    for beat in planned:
        chunks = beat["chunks"]
        step = beat["sec"] / len(chunks)
        for i, chunk in enumerate(chunks):
            start = beat["t0"] + i * step
            end = min(beat["t1"], start + step)
            body = escape_ass(chunk)
            if beat.get("gold"):
                body = "{\\c" + gold + "&}" + body + "{\\c" + ink + "&}"
            else:
                body = gold_numbers(body, GOLD)
            events.append(
                "Dialogue: 1,{},{},Cap,,0,0,0,,{{\\pos(540,{})\\fad(110,110)}}{}".format(
                    ass_time(start), ass_time(end), CAPTION_Y, body
                )
            )
    if brand:
        events.append(
            "Dialogue: 0,{},{},Brand,,0,0,0,,{{\\pos(540,{})\\fad(500,500)}}{}".format(
                ass_time(0.3), ass_time(total), BRAND_Y, escape_ass(brand)
            )
        )
    header = """[Script Info]
ScriptType: v4.00+
PlayResX: 1080
PlayResY: 1920
WrapStyle: 2
ScaledBorderAndShadow: yes
YCbCr Matrix: TV.709

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,{font},{cap},{ink},&H00FFFFFF,&H00FFFFFF,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,60,60,0,1
Style: Brand,{font},{brand},{ink},&H00FFFFFF,&H00FFFFFF,&H00000000,1,0,0,0,100,100,0,0,1,0,0,5,60,60,0,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""".format(font=font, cap=caption_size, brand=brand_size, ink=ink)
    return header + "\n".join(events) + "\n"


def make_sfx(path, planned, total, rate=44100):
    """One short pop per beat, built from scratch so there are no audio assets."""
    frames = int(total * rate)
    buf = array.array("h", bytes(2 * frames))
    for beat in planned:
        gold = bool(beat.get("gold"))
        base = 1046.5 if gold else 784.0
        start = int(beat["t0"] * rate)
        length = int(0.22 * rate)
        for k in range(length):
            t = k / rate
            env = math.exp(-26.0 * t)
            value = 0.30 * env * math.sin(2 * math.pi * base * t)
            if gold:
                value += 0.11 * env * math.sin(2 * math.pi * base * 1.5 * t)
            if k < 48:  # a tiny click so the pop cuts through
                value += 0.12 * (1 - k / 48.0)
            idx = start + k
            if idx < frames:
                mixed = buf[idx] / 32767.0 + value
                buf[idx] = int(max(-1.0, min(1.0, mixed)) * 32767)
    with wave.open(path, "wb") as fh:
        fh.setnchannels(1)
        fh.setsampwidth(2)
        fh.setframerate(rate)
        fh.writeframes(buf.tobytes())


def media_beats(planned, spec):
    """Which beats (0-based) get the background media."""
    if spec:
        want = [int(x) for x in re.split(r"[,\s]+", spec.strip()) if x]
        return [i for i in (w - 1 for w in want) if 0 <= i < len(planned)]
    return [i for i, b in enumerate(planned) if b.get("media")]


def build_filter(planned, ass_path, fontsdir, icon_count, media_idx=(), media_input=None):
    """Icons are staged on a small transparent canvas (one at a time), then the
    whole stage is composited once onto the 1080x1920 frame."""
    stage_w, stage_h = ICON_SIZE, ICON_SIZE + SLIDE
    parts = []
    parts.append("[1:v]split={}{}".format(
        icon_count, "".join("[i{}]".format(i) for i in range(icon_count))))
    for i, beat in enumerate(planned):
        idx = ICONS.index(beat["icon"])
        col, row = idx % COLS, idx // COLS
        parts.append(
            "[i{i}]crop={t}:{t}:{x}:{y},scale={s}:{s},format=rgba,"
            "fade=t=in:st={fi:.3f}:d=0.26:alpha=1,"
            "fade=t=out:st={fo:.3f}:d=0.20:alpha=1[ic{i}]".format(
                i=i, t=TILE, x=col * TILE, y=row * TILE, s=ICON_SIZE,
                fi=beat["t0"] + 0.05, fo=beat["t1"] - 0.20)
        )
    parts.append("[2:v]format=rgba,colorchannelmixer=aa=0[stage0]")
    prev = "stage0"
    for i, beat in enumerate(planned):
        y_expr = "{sl}*(1-min(1\\,max(0\\,(t-{t:.3f}))/0.34))".format(
            sl=SLIDE, t=beat["t0"] + 0.05)
        out = "stage{}".format(i + 1)
        parts.append(
            "[{p}][ic{i}]overlay=x=0:y={y}:enable='between(t\\,{a:.3f}\\,{b:.3f})'[{o}]".format(
                p=prev, i=i, y=y_expr, a=beat["t0"], b=beat["t1"], o=out)
        )
        prev = out
    parts.insert(0, "[0:v]format=yuv420p[bg]")
    base = "bg"
    if media_idx and media_input is not None:
        windows = [(planned[i]["t0"], planned[i]["t1"]) for i in media_idx]
        a = min(w[0] for w in windows)
        b = max(w[1] for w in windows)
        scrim = "0x{}@0.62".format(BG.lstrip("#"))
        parts.append(
            "[{i}:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,"
            "setsar=1,fps={fps},format=rgba,"
            "fade=t=in:st={a:.3f}:d=0.30:alpha=1,fade=t=out:st={b:.3f}:d=0.30:alpha=1,"
            "drawbox=x=0:y=0:w=iw:h=ih:color={scrim}:t=fill[med]".format(
                i=media_input, fps=FPS, a=a, b=b - 0.30, scrim=scrim))
        parts.append("[bg][med]overlay=0:0[bgmed]")
        base = "bgmed"
    rule = "drawbox=x=430:y={}:w=220:h=7:color=0x{}@1:t=fill".format(
        RULE_Y, GOLD.lstrip("#"))
    parts.append(
        "[{b}][{p}]overlay=x=(W-w)/2:y={y}[vst]".format(b=base, p=prev, y=ICON_Y))
    parts.append("[vst]{},ass={}:fontsdir={}[vout]".format(rule, ass_path, fontsdir))
    return ";".join(parts)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--scene", required=True, help="scene JSON path")
    ap.add_argument("--icons", default="assets/icons.png", help="sprite sheet PNG")
    ap.add_argument("--out", default="out/reel.mp4")
    ap.add_argument("--fontsdir", default="fonts")
    ap.add_argument("--font", default="Almarai")
    ap.add_argument("--beat-seconds", type=float, default=2.0)
    ap.add_argument("--caption-size", type=int, default=128)
    ap.add_argument("--brand-size", type=int, default=64)
    ap.add_argument("--media-url", default="", help="screenshot/clip used as the background on some beats")
    ap.add_argument("--media-beats", default="", help="1-based beat numbers that get the media, e.g. 6,11")
    ap.add_argument("--voice-track", default="",
                    help="real recorded voice-over (ogg/mp3/m4a/wav); replaces any TTS")
    ap.add_argument("--voice-gain", type=float, default=1.0)
    ap.add_argument("--sfx-gain", type=float, default=0.18,
                    help="the per-beat pops sit this far under the voice")
    ap.add_argument("--tail", type=float, default=0.6,
                    help="seconds of video kept after the voice ends")
    ap.add_argument("--preset", default="veryfast")
    ap.add_argument("--crf", default="21")
    ap.add_argument("--workdir", default="build")
    args = ap.parse_args()

    with open(args.scene, encoding="utf-8") as fh:
        scene = json.load(fh)
    beats = scene["beats"]
    brand = scene.get("brand", "")
    planned, total = plan(beats, args.beat_seconds)

    # a real voice-over drives the length: if it runs past the scene, every
    # beat is stretched by the same factor so the captions stay with the icons
    voice_sec = 0.0
    stretched = False
    if args.voice_track:
        voice_sec = probe_seconds(args.voice_track)
        want = voice_sec + args.tail
        if want > total + 0.05:
            factor = want / total
            beats = [dict(b, sec=round(float(b.get("sec", args.beat_seconds)) * factor, 3))
                     for b in beats]
            planned, total = plan(beats, args.beat_seconds)
            if total < want:
                planned[-1]["sec"] = round(planned[-1]["sec"] + (want - total), 3)
                planned[-1]["t1"] = round(planned[-1]["t0"] + planned[-1]["sec"], 3)
                total = round(planned[-1]["t1"], 3)
            stretched = True
            print("voice is {:.2f}s, beats stretched x{:.2f} to {:.2f}s".format(
                voice_sec, factor, total), flush=True)
        else:
            print("voice is {:.2f}s, scene already {:.2f}s".format(voice_sec, total), flush=True)

    unknown = [b["icon"] for b in planned if b["icon"] not in ICONS]
    if unknown:
        sys.exit("unknown icon(s): {}".format(", ".join(sorted(set(unknown)))))

    os.makedirs(args.workdir, exist_ok=True)
    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    ass_path = os.path.join(args.workdir, "subs.ass")
    sfx_path = os.path.join(args.workdir, "sfx.wav")
    with open(ass_path, "w", encoding="utf-8") as fh:
        fh.write(build_ass(planned, total, brand, args.font,
                           args.caption_size, args.brand_size))
    make_sfx(sfx_path, planned, total)

    idx = media_beats(planned, args.media_beats) if args.media_url else []
    graph = build_filter(planned, ass_path, args.fontsdir, len(planned),
                         media_idx=idx, media_input=(4 if args.media_url else None))
    if idx:
        print("media on beats: {}".format(", ".join(str(i + 1) for i in idx)), flush=True)

    voice_input = None
    if args.voice_track:
        voice_input = 5 if args.media_url else 4
        graph += (";[3:a]volume={sg:.2f},aformat=sample_fmts=fltp:channel_layouts=stereo[sfx];"
                  "[{v}:a]loudnorm=I=-16:TP=-1.5:LRA=11,aresample=44100,volume={vg:.2f},"
                  "aformat=sample_fmts=fltp:channel_layouts=stereo,apad,atrim=0:{t:.3f}[vc];"
                  "[vc][sfx]amix=inputs=2:duration=first:dropout_transition=0,"
                  "alimiter=limit=0.95[aout]"
                  ).format(sg=args.sfx_gain, v=voice_input, vg=args.voice_gain, t=total)
        audio_map = "[aout]"
    else:
        audio_map = "3:a"
    cmd = [
        "ffmpeg", "-y", "-hide_banner", "-loglevel", "warning",
        "-f", "lavfi", "-i", "color=c=0x{}:s=1080x1920:r={}:d={}".format(BG.lstrip("#"), FPS, total),
        "-loop", "1", "-framerate", str(FPS), "-i", args.icons,
        "-f", "lavfi", "-i", "color=c=0x{}:s={}x{}:r={}:d={}".format(
            BG.lstrip("#"),
            ICON_SIZE, ICON_SIZE + SLIDE, FPS, total),
        "-i", sfx_path,
        ] + (["-loop", "1", "-framerate", str(FPS), "-i", args.media_url] if args.media_url else []) + \
            (["-i", args.voice_track] if args.voice_track else []) + [
        "-filter_complex", graph,
        "-map", "[vout]", "-map", audio_map,
        "-t", str(total), "-r", str(FPS),
        "-c:v", "libx264", "-preset", args.preset, "-crf", args.crf,
        "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "128k",
        "-movflags", "+faststart", args.out,
    ]
    print("+ " + " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)
    print("wrote {} ({:.1f}s, {} beats)".format(args.out, total, len(planned)), flush=True)
    print("reel-meta " + json.dumps({
        "video_seconds": total,
        "beats": len(planned),
        "voice_seconds": round(voice_sec, 2),
        "stretched": stretched,
    }), flush=True)


if __name__ == "__main__":
    main()
