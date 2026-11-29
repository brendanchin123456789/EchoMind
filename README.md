# EchoMind

EchoMind is a local web app for transcribing lectures, YouTube videos, and microphone recordings offline, generating summaries, and asking follow-up questions with citations back to the transcript.

Built with FastAPI, React 19, SQLite, ChromaDB, and OpenAI Whisper.

![EchoMind dark mode workspace](docs/screenshots/workspace-dark.png)

## Screenshots

| New recording (Dark) | Workspace (Light) |
| --- | --- |
| ![New recording screen](docs/screenshots/ingestion-dark.png) | ![Light mode workspace](docs/screenshots/workspace-light.png) |

## What it does

- Accepts local `.mp3` / `.mp4` uploads (up to 500 MB), single public YouTube links (up to 3 hours via `yt-dlp`), and browser microphone recordings.
- Runs OpenAI Whisper (`base` model) offline on CPU so raw audio never leaves your laptop. Temp audio files are deleted after transcription.
- Queues long transcription jobs in the background (SQLite `web_jobs`) so you can keep browsing old sessions while a file processes.
- Splits transcripts into 500-character chunks (50-character overlap), embeds them locally with `all-MiniLM-L6-v2`, and stores each session in its own ChromaDB collection under `data/chroma/`.
- Generates structured summaries and streams Q&A answers with `[1]` transcript citations. If the transcript does not contain the answer, it replies `"I couldn't find that in this transcript."` instead of making things up.
- Uses a multi-model Gemini fallback chain in `modules/rag_engine.py`, and automatically falls back to local Ollama (`qwen2.5:3b` on `localhost:11434`) if cloud endpoints are busy or your internet drops.
- Supports multiple local accounts (bcrypt password hashing, login lockout, HttpOnly session cookies, optional Google sign-in, and CLI password reset), pinned/recent session search, and dark/light themes.

## Setup (Windows)

Requires Python 3.11+ (tested on 3.14.3) and `ffmpeg` / `ffprobe` on `PATH`.

```powershell
git clone https://github.com/brendanchin123456789/EchoMind.git
cd EchoMind

python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install --upgrade pip
pip install -r requirements.txt

# Install FFmpeg (reopen terminal after installing)
winget install --id Gyan.FFmpeg -e

# Set up your local .env
Copy-Item .env.example .env
# Add your GEMINI_API_KEY in .env

# Optional: install local offline backup model in Ollama
ollama pull qwen2.5:3b

# Launch at http://localhost:5173
python launch.py
```

After setup, you can double-click `Start EchoMind.cmd` to start the server in the background and open `http://localhost:5173`, and `Stop EchoMind.cmd` to shut it down.

`launch.py` creates an on-demand Windows Task Scheduler job (`EchoMind-fyp`) running `pythonw.exe run_server.py` with logs in `data/logs/server.log`. To delete that task later:

```powershell
schtasks /Delete /TN EchoMind-fyp /F
```

### macOS / Linux (or foreground run)

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
python api.py
```

The app runs locally on `http://127.0.0.1:5173`.

## Configuration (`.env`)

`.env` is gitignored and only read by the backend.

| Variable | Default | Notes |
| --- | --- | --- |
| `GEMINI_API_KEY` | *(required for cloud)* | API key for `google-genai` |
| `GEMINI_MODEL` | `gemini-3.5-flash-lite` | Primary cloud model |
| `GEMINI_FALLBACK_MODEL` | `gemini-3.6-flash,gemini-4-hydrogen,gemini-3.8-flash,gemini-3.1-flash-lite` | Comma-separated backup models |
| `OLLAMA_FALLBACK_MODEL` | `qwen2.5:3b` | Local Ollama backup model (leave blank to disable) |
| `OLLAMA_BASE_URL` | `http://localhost:11434` | Local Ollama URL (loopback only) |
| `ECHOMIND_DATA_DIR` | `./data` | Folder for SQLite DB, ChromaDB, caches, and logs |
| `ECHOMIND_DB_PATH` | `./data/echomind.db` | SQLite database file |
| `GOOGLE_CLIENT_ID` | *(optional)* | Google OAuth web client ID |
| `GOOGLE_CLIENT_SECRET` | *(optional)* | Google OAuth client secret |
| `GOOGLE_REDIRECT_URI` | `http://localhost:5173` | Authorized local origin for Google sign-in |

### Password reset

If you forget a local password, click **Forgot password?** on the sign-in page, enter your username, then run:

```powershell
python -m modules.recovery USERNAME
```

Enter the 6-digit code within 10 minutes to set a new password.

## Project structure

```text
api.py                  FastAPI server (port 5173), auth, SSE chat, job queue
launch.py               Windows Task Scheduler launcher
run_server.py           Background server entry point
Start EchoMind.cmd      Double-click launcher (Windows)
Stop EchoMind.cmd       Double-click stop script (Windows)
app.py                  Earlier Streamlit version (port 8502)
modules/
  auth.py               bcrypt password hashing and login lockout
  hosted_auth.py        Google OAuth mapping
  recovery.py           CLI password reset helper
  database.py           SQLite WAL schema and queries
  audio_processor.py    Uploads, yt-dlp extraction, FFprobe checks, CPU Whisper
  rag_engine.py         Chunking, embeddings, ChromaDB, Gemini + Ollama routing
  web_rag.py            RAGEngine export
  login_component.py    Streamlit auth component (legacy)
  visuals.py            Streamlit UI helpers (legacy)
frontend/auth/          React 19 + Vite + Tailwind source and built web-dist/
docs/screenshots/       UI screenshots used in this README
assets/                 WebGL shader and license for login background
tests/                  55 unit and integration tests
.env.example            Sample config file
requirements.txt        Python dependencies
```

## Running tests

```powershell
python -m unittest discover -s tests -v
```

All 55 tests use temporary databases and mocked API calls.

## Rebuilding the frontend

You do not need Node.js just to run EchoMind because the built files are already in `frontend/auth/web-dist/`. If you edit the React code:

```powershell
cd frontend/auth
npm ci
npm run build:workspace
```

## Credits

The login page background adapts the [React Bits Gradient Waves](https://reactbits.dev/backgrounds/gradient-waves) WebGL shader (`assets/gradient-waves.js`, license in `assets/licenses/react-bits-LICENSE.md`).
