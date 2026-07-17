# Klip Video

Klip is a local-first AI video clipper for personal use. It transcribes a long video, asks AI to
rank its strongest self-contained moments, and renders the clips you choose for social media.

The web interface, storage, previews, subtitle styling, and FFmpeg rendering can all run locally on
your Mac. OpenAI is used only for transcription and highlight ranking.

## Features

- Upload a local video or import a public URL with `yt-dlp`.
- Low-cost transcription with `gpt-4o-mini-transcribe`.
- Structured highlight ranking with `gpt-5.6-terra`.
- Optional higher-quality transcription retry with `gpt-4o-transcribe`.
- Editable clip timing and free source-video preview.
- TikTok/Reels/Shorts 9:16 and YouTube 16:9 output.
- Crop-to-fill with left, center, or right focus.
- Full-video layout with a blurred background.
- Top, middle, or bottom subtitle placement.
- Clean, Bold Social, and Boxed subtitle presets.
- Custom subtitle font, size, colors, bold, outline, background, and opacity.
- Apply one subtitle style to every clip in a project.
- Local monthly AI budget guardrail and usage estimates.
- Source finalization and full-project deletion controls.

## How it works

1. The source video is stored privately, locally by default.
2. FFmpeg extracts and splits the audio around natural pauses.
3. OpenAI transcribes each audio section.
4. Local filtering narrows the candidates before AI ranking.
5. You preview, adjust, and style the selected moments.
6. FFmpeg renders only the clips you request.

Previewing, styling, rendering, downloading, and deleting are local operations and do not make new
OpenAI requests. API charges occur during transcription and highlight ranking, including an optional
high-quality reanalysis.

## Requirements

- macOS with Python 3.10 or newer; Python 3.12 is recommended.
- Homebrew `ffmpeg-full` and `ffprobe` for burned captions.
- An OpenAI API key with API billing enabled.
- About 10 GB of free disk space for safe processing of long videos.

Cloudflare R2 is optional. It is useful if you later want object storage, but it is unnecessary for
a private, single-user installation.

## Quick start

Install the system dependencies:

```bash
brew install ffmpeg-full
brew install python@3.12
```

Create the environment and install Klip:

```bash
/opt/homebrew/bin/python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e ".[dev]"
```

Create your private configuration:

```bash
cp .env.example .env
```

At minimum, set these values in `.env`:

```dotenv
OPENAI_API_KEY=your_api_key
STORAGE_BACKEND=local
```

Never commit `.env`; it is excluded by `.gitignore`.

Start the application:

```bash
source .venv/bin/activate
klip-video
```

Open [http://127.0.0.1:8787](http://127.0.0.1:8787).

## Using Klip

1. Upload a video or provide a URL that you have permission to process.
2. Wait for transcription and AI ranking to finish.
3. Review the proposed clips and adjust their start and end times.
4. Choose 9:16 or 16:9 and crop or blurred-background layout.
5. Select or customize the subtitle style and placement.
6. Preview the approximate framing and subtitle example.
7. Render and download the finished MP4.
8. Use **Finalize & delete source** to keep rendered clips while removing the large source video.

The regular **Delete** action removes the project, source, rendered clips, and transcript records.
Historical usage records remain so the monthly budget estimate stays accurate.

## Local data and security

- `.env` stores private credentials and remains on your machine.
- `data/objects/` stores source videos and rendered clips in local-storage mode.
- The SQLite database stores projects, transcript candidates, render settings, and usage estimates.
- Temporary audio and render files live under the configured work directory and are cleaned after
  successful jobs.
- The server binds to `127.0.0.1` by default and is not exposed publicly.

The OpenAI key is used only by the backend. It is not returned to the browser or stored in SQLite.

## Optional Cloudflare R2 storage

Set `STORAGE_BACKEND=r2` and configure the R2 values from `.env.example`. The bucket should remain
private. For browser uploads from the local app, configure bucket CORS for
`http://127.0.0.1:8787` and `http://localhost:8787` with `GET`, `PUT`, and `HEAD` allowed.

## Budget behavior

The default local guardrail is US$10 per calendar month. Klip estimates upcoming transcription and
ranking charges and blocks a job that would exceed the remaining configured budget. This is a local
safety mechanism, not a replacement for the OpenAI Usage Dashboard.

Pricing assumptions are configurable in `.env` so they can be updated without code changes.

## Development

Run the checks:

```bash
ruff check app tests
pytest
```

Project layout:

```text
app/                 FastAPI backend, pipeline, storage, and FFmpeg helpers
app/static/          Local web interface
tests/               Unit and real local FFmpeg tests
.env.example         Safe configuration template
pyproject.toml       Package metadata and development dependencies
```

Automated tests do not call OpenAI or consume API credit.

## Current limitations

- Candidate timing follows pause boundaries instead of word-level timestamps.
- Captions are distributed evenly across words within each clip.
- Subtitle preview is an approximate example; the rendered MP4 is authoritative.
- Cropping uses manual focus rather than active-speaker face tracking.
- Restarting the server interrupts active background jobs, which must then be retried.
- Finished clips are downloaded for manual posting; direct social-platform publishing is excluded.

Only process videos you have permission to download, edit, and redistribute.
