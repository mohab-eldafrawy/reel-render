#!/usr/bin/env python3
"""
reel-render: build a vertical 1080x1920 MP4 with Arabic text burned in.

Text is drawn through ffmpeg's libass filter, which does real Arabic shaping
and bidi (HarfBuzz/fribidi), so letters join and read right-to-left.

  python3 render.py --text "..." --out out/reel.mp4 [--image URL_OR_PATH]
                    [--style dark|beige|navy|white] [--seconds 8]
                    [--music URL_OR_PATH] [--brand "..."] [--fontsdir fonts]
"""
import argparse
import os
import subprocess
import sys

PALETTES = {
    "dark":  {"bg": "#0E1A2B", "text": "#FFFFFF", "accent": "#E8B44A"},
    "beige": {"bg": "#EDE3D2", "text": "#12263F", "accent": "#9C6B1F"},
    "navy":  {"bg": "#0B2545", "text": "#FFFFFF", "accent": "#F0C36D"},
    "white": {"bg": "#FFFFFF", "text": "#101010", "accent": "#B03A2E"},
}

VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv", ".m4v")


def ass_colour(hexstr, alpha="00"):
    h = hexstr.lstrip("#")
    return "&H{}{}{}{}".format(alpha, h[4:6], h[2:4], h[0:2]).upper()


# usable text width in px (1080 minus the left/right margins in the ASS style)
USABLE = 940
# chars per px of font size for this Arabic face, measured on real renders
CHAR_RATIO = 0.30
MAX_FONT = 132
MIN_FONT = 54


def wrap(text, width):
    """Wrap each paragraph (split on real newlines or the literal '|') to `width` chars."""
    lines = []
    for para in text.replace("|", "\n").split("\n"):
        para = " ".join(para.split())
        if not para:
            continue
        cur = ""
        for word in para.split(" "):
            cand = (cur + " " + word).strip()
            if len(cand) <= width or not cur:
                cur = cand
            else:
                lines.append(cur)
                cur = word
        if cur:
            lines.append(cur)
    return lines


def font_size(lines):
    longest = max((len(l) for l in lines), default=1)
    return max(MIN_FONT, min(MAX_FONT, int(USABLE / (CHAR_RATIO * longest))))


VALIGN = {"top": 8, "center": 5, "bottom": 2}


def build_ass(text, style, font_name, brand, seconds, valign="center"):
    pal = PALETTES[style]
    lines = wrap(text, int(USABLE / (CHAR_RATIO * MIN_FONT)))
    if not lines:
        lines = [" "]
    size = font_size(lines)
    body = "\\N".join(l.replace("{", "(").replace("}", ")") for l in lines)
    main = "{\\fad(260,260)}" + body
    events = [
        "Dialogue: 0,0:00:00.00,{},Main,,0,0,0,,{}".format(ass_time(seconds), main)
    ]
    if brand:
        b = brand.replace("{", "(").replace("}", ")")
        events.append(
            "Dialogue: 1,0:00:00.00,{},Brand,,0,0,0,,{{\\fad(400,400)}}{}".format(
                ass_time(seconds), b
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
Style: Main,{font},{size},{text},&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,4,2,{align},70,70,{marginv},1
Style: Brand,{font},{bsize},{accent},&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,0,0,1,2,0,2,70,70,190,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
""".format(
        font=font_name,
        size=size,
        bsize=max(44, int(size * 0.5)),
        align=VALIGN[valign],
        marginv=340 if valign == "top" else (300 if valign == "bottom" else 0),
        text=ass_colour(pal["text"]),
        accent=ass_colour(pal["accent"]),
    )
    return header + "\n".join(events) + "\n"


def ass_time(seconds):
    seconds = max(0.1, float(seconds))
    h = int(seconds // 3600)
    m = int((seconds % 3600) // 60)
    s = seconds % 60
    return "{}:{:02d}:{:05.2f}".format(h, m, s)


def run(cmd):
    print("+ " + " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--text", required=True)
    ap.add_argument("--out", default="out/reel.mp4")
    ap.add_argument("--image", default="", help="background image or clip (URL or path)")
    ap.add_argument("--style", default="dark", choices=sorted(PALETTES))
    ap.add_argument("--seconds", type=float, default=8)
    ap.add_argument("--music", default="")
    ap.add_argument("--brand", default="")
    ap.add_argument("--fontsdir", default="fonts")
    ap.add_argument("--font", default="Noto Naskh Arabic")
    ap.add_argument("--valign", default="center", choices=["top", "center", "bottom"])
    ap.add_argument("--scrim", type=float, default=0.45, help="darkening over a photo/clip background")
    ap.add_argument("--workdir", default="build")
    args = ap.parse_args()

    os.makedirs(os.path.dirname(os.path.abspath(args.out)) or ".", exist_ok=True)
    os.makedirs(args.workdir, exist_ok=True)
    pal = PALETTES[args.style]
    dur = args.seconds

    ass_path = os.path.join(args.workdir, "subs.ass")
    with open(ass_path, "w", encoding="utf-8") as fh:
        fh.write(build_ass(args.text, args.style, args.font, args.brand, dur, args.valign))

    ass_filter = "ass={}:fontsdir={}".format(ass_path, args.fontsdir)

    cmd = ["ffmpeg", "-y", "-hide_banner", "-loglevel", "warning"]

    is_clip = bool(args.image) and args.image.lower().split("?")[0].endswith(VIDEO_EXT)
    if is_clip:
        cmd += ["-stream_loop", "-1", "-t", str(dur), "-i", args.image]
    elif args.image:
        cmd += ["-loop", "1", "-i", args.image]
    else:
        cmd += ["-f", "lavfi", "-i",
                "color=c={}:s=1080x1920:r=30:d={}".format(pal["bg"], dur)]

    audio_index = 1
    if args.music:
        cmd += ["-i", args.music]
    else:
        cmd += ["-f", "lavfi", "-i", "anullsrc=channel_layout=stereo:sample_rate=44100"]
        audio_index = 1 if not (is_clip or args.image) else 1

    scrim = ("format=rgba,drawbox=x=0:y=0:w=iw:h=ih:color=black@{:.2f}:t=fill,"
             "format=yuv420p").format(max(0.0, min(0.85, args.scrim)))
    if is_clip:
        vf = ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
              "crop=1080:1920,setsar=1,fps=30,setpts=PTS-STARTPTS,{},{}[v]").format(scrim, ass_filter)
    elif args.image:
        vf = ("[0:v]scale=1080:1920:force_original_aspect_ratio=increase,"
              "crop=1080:1920,setsar=1,fps=30,{},{}[v]").format(scrim, ass_filter)
    else:
        vf = "[0:v]format=yuv420p,{}[v]".format(ass_filter)

    if args.music:
        af = "volume=0.35,afade=t=in:st=0:d=0.8,afade=t=out:st={}:d=1.2".format(
            max(0.0, dur - 1.2))
    else:
        af = "anullsrc=channel_layout=stereo:sample_rate=44100"

    cmd += ["-filter_complex", vf, "-map", "[v]"]
    if args.music:
        cmd += ["-map", "1:a", "-af", af]
    else:
        cmd += ["-map", "1:a", "-af", "volume=0"]
    cmd += ["-t", str(dur), "-r", "30",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "23",
            "-pix_fmt", "yuv420p", "-c:a", "aac", "-b:a", "96k",
            "-movflags", "+faststart", args.out]

    run(cmd)
    print("wrote {}".format(args.out), flush=True)


if __name__ == "__main__":
    main()
