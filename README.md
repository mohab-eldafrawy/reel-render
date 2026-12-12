# reel-render

قالب ريل عمودي 1080×1920 بنص عربي واضح، بيشتغل على GitHub Actions، من غير أي سيرفر.
الفيديو بيطلع كـ**artifact خاص** (مش لينك عام) وبيتنزّل بالتوكن بس، وبينتهي بعد يوم.

A private, serverless render path for vertical (Reels / Shorts / TikTok) videos with
Arabic text burned in, an Egyptian voice-over, and a downloadable MP4 at the end.

## Modes

**`static`** — one block of Arabic text over a photo/clip or a solid colour.
**`icons`** — the «كرم وكريم» template: beige canvas, navy line-art icons that appear
one at a time (one every ~2 s) with a short sound, two-word captions that change with
them, gold numbers, brand wordmark at the bottom.

## Inputs

| input | default | meaning |
|---|---|---|
| `mode` | `static` | `static` or `icons` |
| `scene` | `stopper` | icons mode: a name in `scenes/` or a path |
| `text` | — | static mode: Arabic text, `|` for a line break |
| `image_url` | — | static mode: background image/clip URL (empty = solid colour) |
| `style` | `dark` | static mode: `dark`, `beige`, `navy`, `white` |
| `valign` | `center` | static mode: `center`, `top`, `bottom` |
| `seconds` | `8` | static mode: length (3–30) |
| `brand` | — | footer line / wordmark |
| `music_url` | — | static mode: mp3/m4a URL |
| `font` | `noto` | static mode: `noto` or `amiri` |
| `voice` | `off` | `off`, `auto` (read the scene captions / the text), or the exact Arabic line |
| `cut_silence` | `false` | cut silent gaps with auto-editor (ffmpeg fallback) |

## How it works

1. **Text** is drawn through ffmpeg's **libass** filter, which shapes Arabic properly
   (HarfBuzz + bidi). `drawtext` cannot do this, which is why the text goes through a
   generated `.ass` subtitle file.
2. **Icons** come from `assets/icons.svg` — a 4×4 grid of line-art icons (Tabler, MIT),
   rasterised to `build/icons.png` with `rsvg-convert` at the start of each run. The
   sprite is staged on a small canvas so the icons animate cheaply, then composited once.
3. **Sound** is generated, not shipped: `karam.py` writes a 44.1 kHz WAV with one short
   pop per beat (pure Python `wave`), so there are no audio assets to lose.
4. **Voice-over** (`voice.py`): edge-tts, `ar-EG-ShakirNeural` (Egyptian male) or
   `ar-EG-SalmaNeural`. The service drops long requests, so the script is split into
   sentences, retried, and joined. The voice is sped up (max 1.4×) to fit the video,
   mixed over the icon sounds (ducked to 0.32), then loudness-normalised to −14 LUFS.
5. **Output**: `out/reel.mp4`, 1080×1920, H.264 + AAC, `+faststart`, uploaded as a
   workflow artifact that expires in a day.

Nothing secret lives in this repo. Fonts (Noto Naskh Arabic, Amiri, Almarai) are
downloaded from the Google Fonts repository at run time.

## Privacy

- **No releases.** The video leaves as an artifact, which GitHub only serves to an
  authenticated token holder. There is no public link to a video, ever.
- **Keep this repository private.** Then the run log — which contains the text and any
  voice-over line you pass in — is private too. On a public repo the log is public.
- **Media**: pass a short-lived signed URL from private storage (or a file inside this
  private repo). Never a public image link for client or project material.
- Artifacts expire after `retention-days: 1`; the bot downloads and forwards the file,
  so nothing needs to linger.

## Call it from the bot

Use a **fine-grained token** limited to this one repo with `Actions: read and write`
(and `Contents: read`), stored as a secret in the bot — never in code.

```js
const OWNER = "mohab-eldafrawy", REPO = "reel-render", TOKEN = env.GITHUB_TOKEN;
const gh = (path, init = {}) => fetch(`https://api.github.com/repos/${OWNER}/${REPO}${path}`, {
  ...init,
  headers: {
    Authorization: `Bearer ${TOKEN}`,
    Accept: "application/vnd.github+json",
    "User-Agent": "lubna-store-bot",
    ...(init.headers || {}),
  },
});

// 1. trigger
const startedAt = Date.now();
await gh("/actions/workflows/render.yml/dispatches", {
  method: "POST",
  body: JSON.stringify({ ref: "main", inputs: {
    mode: "icons", scene: "stopper", voice: "auto",
  }}),
});

// 2. find the run, wait, then download the artifact zip
async function waitForVideo() {
  for (let i = 0; i < 60; i++) {
    const runs = await (await gh("/actions/workflows/render.yml/runs?per_page=5")).json();
    const run = runs.workflow_runs.find(r => Date.parse(r.created_at) >= startedAt - 15000);
    if (run && run.status === "completed") {
      if (run.conclusion !== "success") throw new Error("render failed: " + run.html_url);
      const arts = await (await gh(`/actions/runs/${run.id}/artifacts`)).json();
      const art = arts.artifacts.find(a => a.name === "reel");
      // 3. the zip (a 302 to a signed URL); unzip in memory, then send reel.mp4
      const zip = await gh(`/actions/artifacts/${art.id}/zip`);
      return zip.arrayBuffer();
    }
    await new Promise(r => setTimeout(r, 5000));
  }
  throw new Error("render timed out");
}
```

A run takes about 1–2 minutes: fonts + sprite, the encode, the voice, the normalise.

## Local use

```bash
# static
python3 render.py --text "حامل لابتوب معدني — 299 جنيه" --image photo.jpg --out out/reel.mp4
# icons template + voice
python3 karam.py --scene scenes/stopper.json --icons build/icons.png --fontsdir fonts --out out/reel.mp4
python3 voice.py --video out/reel.mp4 --scene scenes/stopper.json --out out/voiced.mp4
```

Needs ffmpeg with libass, `edge-tts`, `ffmpeg-normalize`, and the fonts in `fonts/`.
`cut_silence.py` is a plain-ffmpeg stand-in for auto-editor when its binary cannot run
(it needs glibc ≥ 2.38).

## Adding a product

Add `scenes/<name>.json`:

```json
{
  "brand": "لبنى ستور",
  "beats": [
    {"icon": "droplet", "text": "حوضك بيسد؟"},
    {"icon": "tag", "text": "79 جنيه", "gold": true},
    {"icon": "heart", "text": "تابع", "sec": 1.4}
  ]
}
```

Icons available (index order in `assets/icons.svg`): `droplet`, `bug`, `circle-dot`,
`shield-check`, `ruler-2`, `bath`, `hand-stop`, `sparkles`, `tag`, `coins`, `gift`,
`heart`, `bookmark`, `message-circle`, `star`, `droplet-off`.
