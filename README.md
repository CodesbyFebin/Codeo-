# CODEO 2.0 RC1 — GitHub to video

A browser studio and Python backend for evidence-based repository storyboards, MP4/WebM rendering, synchronized narration, SQLite job history, authenticated downloads, and SHA-256 artifact receipts.

**Status:** tested release candidate, not a hosted production certification. The Blender path generates real 3D backgrounds and overlays storyboard text before FFmpeg encoding; it is not a full animation engine for arbitrary repository code. External AI and Sarvam integrations are configurable, but require live credentials and verification. No repository code or generated code is executed.

## Run locally

Requires Python 3.10+, `ffmpeg`, `ffprobe`, fonts (DejaVu), and Pillow. For narrated English, FFmpeg must include the `flite` filter; for H.264 and WebM install FFmpeg with `libx264`, `libvpx-vp9`, and `libopus`. Blender is optional.

```sh
python3 -m venv .venv && source .venv/bin/activate
pip install -r requirements-server.txt
python server/server.py
```

Open `http://127.0.0.1:8765/studio/`. Select a real public GitHub repo or explicitly labelled fixture, duration, renderer and narration, then render. The 12-chapter timeline uses measured GitHub fields, not a fabricated quality score.

## Options

- `pan` or `fade`: Pillow + FFmpeg, H.264 where available. `blender`: trusted Blender workbench scene backgrounds + Pillow + FFmpeg (install Blender on a host with headless graphics support).
- `none`, `flite` (offline English), or `sarvam` (configured provider). Narration is scheduled and time-fit per scene; overly long narration fails explicitly. Captions contain the spoken text when narration is enabled.
- Optional `ai: true`: server-configured OpenAI-compatible chat completion endpoint, validated 12-string JSON narration plan. Not an autonomous multi-agent code-execution system; output factual accuracy may require review. Non-English narration requires configured AI generation/translation plus Sarvam.
- Optional `webm: true`: real VP9/Opus conversion in addition to MP4. All completed renders include SRT, storyboard JSON, poster PNG, SHA-256 receipt.

## Security and persistence

Anonymous local mode accepts localhost only. Non-loopback bind **requires** operator-provisioned bearer keys in `CODEO_API_KEYS_JSON`, mapped to owner IDs; use a unique cryptographically random token of at least 32 characters per owner. Keys entered into the browser are kept only in the current page. Jobs and downloads are owner-isolated; unauthorized owners receive 404. SQLite persists completed and queued jobs; interrupted jobs are recovered once; persistent failures are surfaced. One worker and at most four outstanding render jobs globally, 100 retained jobs per owner, 12 POSTs/minute per owner. Delete completed/failed jobs through history. Single server instance per data directory; not a horizontally scaled queue.

## Docker / Hostinger VPS

Copy `.env.example` to `.env`; replace the placeholder with strong random credentials (never commit `.env`).

```sh
cp .env.example .env
# Edit .env privately before starting.
docker compose up -d --build
```

See [deployment guide](docs/DEPLOYMENT.md). Default container does not include Blender; use the host installation for Blender or explicitly extend and validate the image. No public deployment should proceed without HTTPS, rate limits and resource monitoring. GitHub Pages hosts only the frontend; set a trusted server origin in the Connect panel. The backend must set the exact `CODEO_FRONTEND_ORIGIN` for access from Pages. See [API](docs/API.md).

## Verification

```sh
python -m unittest discover -s tests -v
python tools/check_studio_js.py
PYTHONPATH=. python tools/http_smoke.py
pip install playwright
python -m playwright install chromium
python tools/browser_smoke.py
```

See [release verification](docs/VERIFICATION.md). No benchmark score is assigned. The inherited archive's additional templates, audio beds, benchmark manifests, agent placeholders and engine exports are experimental reference material; the public PR intentionally excludes those assets pending provenance and license review. Manim, Remotion, Three.js, GSAP and HyperFrames rendering remain unverified. See [known limitations](docs/DEPLOYMENT.md).
