# reel-render

قالب ريل عمودي 1080×1920 بيطلع فيديو MP4 بنص عربي واضح، من غير أي سيرفر وأي فلوس.
كل حاجة بتشتغل على GitHub Actions، والملف النهائي بينزل على لينك تحميل عام.

A free, serverless render path for vertical (Reels / Shorts / TikTok) videos with
Arabic text burned in: one GitHub Actions run in, one public MP4 link out.

## What it does

1. Takes Arabic text, an optional background image or clip URL, and a colour style.
2. Draws the text with ffmpeg's **libass** filter, which shapes Arabic properly
   (HarfBuzz + bidi), so letters join and read right to left. `drawtext` cannot do
   this, which is why the text goes through a generated `.ass` subtitle file.
3. Renders 1080×1920, H.264, 30 fps, `+faststart`, AAC audio.
4. Publishes the file as a **release asset** on this repo. Because the repo is
   public, the link downloads with no login:
   `https://github.com/<owner>/<repo>/releases/download/reel-<run_id>/reel.mp4`

Nothing secret is stored here: no keys, no tokens, no customer data. The workflow
uses the run's own `GITHUB_TOKEN` to create the release.

## Run it by hand

Actions → **render-reel** → *Run workflow*, fill in the inputs, run.
The job summary at the end prints the video link.

## Inputs

| input | required | default | meaning |
|---|---|---|---|
| `text` | yes | — | Arabic text. Use `|` for a line break. |
| `image_url` | no | empty | Background image (jpg/png) or video clip (mp4/mov) URL. Empty = solid colour. |
| `style` | no | `dark` | `dark`, `beige`, `navy`, `white`. |
| `valign` | no | `center` | `center`, `top`, `bottom`. |
| `seconds` | no | `8` | Length in seconds (3–30). |
| `brand` | no | empty | Small footer line, e.g. the shop name. |
| `music_url` | no | empty | mp3/m4a URL. Empty = silent track. |
| `font` | no | `noto` | `noto` (Noto Naskh Arabic) or `amiri`. |

## Call it from the bot

The workflow is `workflow_dispatch`, so anything that can make an authenticated
GitHub API call can trigger it. Use a **fine-grained token** limited to this one
repo with `Actions: read and write` + `Contents: read and write`, stored as a
secret in the bot (Cloudflare secret, never in code).

```js
const OWNER = "mohab-eldafrawy", REPO = "reel-render", TOKEN = env.GITHUB_TOKEN;
const gh = (path, init = {}) => fetch(`https://api.github.com/repos/${OWNER}/${REPO}${path}`, {
  ...init,
  headers: {
    Authorization: `Bearer ${TOKEN}`,
    Accept: "application/vnd.github+json",
    "User-Agent": "lubna-store-bot",
    "Content-Type": "application/json",
    ...(init.headers || {}),
  },
});

// 1. trigger
await gh("/actions/workflows/render.yml/dispatches", {
  method: "POST",
  body: JSON.stringify({ ref: "main", inputs: {
    text: "حامل لابتوب معدني|299 جنيه والتوصيل على العميل",
    image_url: "https://example.com/photo.jpg",
    style: "dark", seconds: "8", brand: "لبنى ستور",
  }}),
});

// 2. find the run that was just created and wait for it
async function waitForVideo(startedAfterMs) {
  for (let i = 0; i < 60; i++) {
    const runs = await (await gh("/actions/workflows/render.yml/runs?per_page=5")).json();
    const run = runs.workflow_runs.find(r => Date.parse(r.created_at) >= startedAfterMs - 15000);
    if (run && run.status === "completed") {
      if (run.conclusion !== "success") throw new Error("render failed: " + run.html_url);
      // 3. the release tag is reel-<run_id>
      const rel = await (await gh(`/releases/tags/reel-${run.id}`)).json();
      return rel.assets[0].browser_download_url;
    }
    await new Promise(r => setTimeout(r, 5000));
  }
  throw new Error("render timed out");
}
```

A run takes roughly 1–2 minutes, almost all of it `apt-get` and the x264 encode.

## Notes

- Links are release assets, so they keep working. Old runs pile up as releases;
  delete them in the Releases tab when you want to tidy up.
- The repo has to stay **public** for the free minutes and the no-login download
  link. Never put private data in an input: the text and URLs you send are stored
  in the run log and in the release notes.
- Background images and clips are fetched by ffmpeg at render time, so the URL
  must be publicly reachable (a direct image link, not a web page).
- `render.py` also runs on a normal machine with ffmpeg and a TTF in `fonts/`:
  `python3 render.py --text "..." --image photo.jpg --out out/reel.mp4`
