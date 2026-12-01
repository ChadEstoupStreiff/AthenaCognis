<img src="../assets/banner.png" alt="AthenaCognis Logo"/>

# AthenaCognis

<p align="center">
  <img src="https://img.shields.io/badge/Document_Management-555?style=flat-square" alt="Document Management"/>
  <img src="https://img.shields.io/badge/Knowledge_Base-555?style=flat-square" alt="Knowledge Base"/>
  <img src="https://img.shields.io/badge/AI_Extraction-555?style=flat-square" alt="AI Extraction"/>
  <img src="https://img.shields.io/badge/Full--text_Search-555?style=flat-square" alt="Full-text Search"/>
  <img src="https://img.shields.io/badge/Task_Management-555?style=flat-square" alt="Task Management"/>
  <img src="https://img.shields.io/badge/Research_Bibliography-555?style=flat-square" alt="Research Bibliography"/>
  <img src="https://img.shields.io/badge/Time_Tracking-555?style=flat-square" alt="Time Tracking"/>
  <img src="https://img.shields.io/badge/Note--taking-555?style=flat-square" alt="Note-taking"/>
  <img src="https://img.shields.io/badge/Mail_Client-555?style=flat-square" alt="Mail Client"/>
  <img src="https://img.shields.io/badge/Activity_Journal-555?style=flat-square" alt="Activity Journal"/>
  <br/>
  <img src="https://img.shields.io/badge/Python-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python"/>
  <img src="https://img.shields.io/badge/FastAPI-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI"/>
  <img src="https://img.shields.io/badge/Angular-DD0031?style=flat-square&logo=angular&logoColor=white" alt="Angular"/>
  <img src="https://img.shields.io/badge/MariaDB-003545?style=flat-square&logo=mariadb&logoColor=white" alt="MariaDB"/>
  <img src="https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white" alt="Docker"/>
  <br/>
  <img src="https://img.shields.io/badge/Ollama-000000?style=flat-square&logoColor=white" alt="Ollama"/>
  <img src="https://img.shields.io/badge/OpenAI-412991?style=flat-square&logo=openai&logoColor=white" alt="OpenAI"/>
  <img src="https://img.shields.io/badge/Mistral_AI-FF7000?style=flat-square&logoColor=white" alt="Mistral AI"/>
  <img src="https://img.shields.io/badge/Gemini-8E75B2?style=flat-square&logo=googlegemini&logoColor=white" alt="Gemini"/>
  <img src="https://img.shields.io/badge/Groq-F55036?style=flat-square&logoColor=white" alt="Groq"/>
  <img src="https://img.shields.io/badge/DeepSeek-4D6BFE?style=flat-square&logoColor=white" alt="DeepSeek"/>
  <img src="https://img.shields.io/badge/Claude-CC785C?style=flat-square&logo=anthropic&logoColor=white" alt="Claude"/>
  <img src="https://img.shields.io/badge/OpenAI--compatible-555?style=flat-square&logoColor=white" alt="OpenAI-compatible"/>
  <br/>
  <img src="https://img.shields.io/badge/Self--Hosted-2ea44f?style=flat-square" alt="Self-Hosted"/>
  <img src="https://img.shields.io/badge/Local_AI-7B2FBE?style=flat-square" alt="Local AI"/>
  <img src="https://img.shields.io/badge/Open_Source-❤-e05d44?style=flat-square" alt="Open Source"/>
  <img src="https://img.shields.io/badge/License-MIT-blue?style=flat-square" alt="MIT License"/>
</p>

**AthenaCognis** is a self-hosted, AI-powered document management and knowledge assistant.
Drop any file in, and it is summarised, OCR'd or transcribed, searchable and linked to your projects, people,
tasks, time, mail and research papers. It reads your mail, gathers what you did from your tools into a daily
journal, and lets an assistant act on all of it, in one web app that keeps your data on your own machine.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="screenshots/01-home-today-dark.png">
  <img src="screenshots/01-home-today-light.png" alt="Home: today's hours, tasks due, pinned and recent files" width="1000">
</picture>

**→ Want to try it now? Jump to [Quick start](#-quick-start) (one double-click on macOS, Windows and Linux).**

- [A day with AthenaCognis](#-a-day-with-athenacognis)
- [Quick start](#-quick-start)
- [Features in detail](#-features-in-detail)
- [AI providers](#-ai-providers)
- [Architecture](#%EF%B8%8F-architecture)
- [Configuration](#%EF%B8%8F-configuration)
- [Privacy and network](#-privacy-and-network)
- [Updating, backups and troubleshooting](#-updating-backups-and-troubleshooting)
- [Development](#%EF%B8%8F-development)
- [Contributing](#-contributing)
- [Why I built it](#-why-i-built-it)

## 🗺️ A day with AthenaCognis

All screenshots are in [`docs/screenshots`](screenshots).

### 1. Start from Home

Home answers "where am I?": hours logged today and this week against your target, tasks due soon, pinned
files, what you added this week and what you opened recently, under a text of the day (quote, motivation
or joke). The **Insights** tab turns the whole library
into numbers: files per type, project and tag, summaries, links and disk usage.

### 2. Capture anything

Drop files anywhere in the window, press <kbd>u</kbd>, or use **+ New**. Each upload gets a date, a project
and tags; names never overwrite an existing file, and exact duplicates (same content) are flagged before
upload. Press <kbd>v</kbd> to record a voice memo: it keeps
recording while you navigate and lands in the library ready for transcription.

In the background, AthenaCognis then extracts text (OCR), describes images, transcribes audio and video,
writes a summary with keywords and builds a preview — with a local model or the cloud provider you chose.

### 3. Find it again

The **Library** searches file names, your notes, summaries and, in deep mode, full document content.
Results stream in as files are examined. Filter by date, type, project and tag (include or exclude), switch
between cards, list and table, and select files for bulk actions.

<img src="screenshots/02-library-search-list-view-dark.png" alt="Library: search bar, filters and file list with AI summaries" width="1000">

Click a file to peek at it without leaving the results: preview, summary, projects, tags, people, location
and notes, all editable in place.

### 4. Read and understand

The viewer renders PDF, images, video, audio, Markdown, HTML, SVG, code, spreadsheets, Word, PowerPoint,
archives and notebooks. The inspector beside it holds the AI summary and keywords, OCR or transcription,
links to related files, your notes and the people involved. For long documents, the AI builds a
**document tree**: a section outline with a summary per section.

<img src="screenshots/03-viewer-pdf-inspector-ai-light.png" alt="Viewer with the AI summary and keywords of a PDF" width="1000">

Files are linked to each other by hand or by the AI (it scores similarity against candidates you pick), and
the **Links** tab draws the graph around the current file.

### 5. Organise the work

**Work** holds your boards: drag tasks across columns, set priority, dates, project, tags, people and
dependencies, then switch to the calendar or timeline view to see what is late.

<img src="screenshots/06-work-board-view-light.png" alt="Kanban board" width="1000">

Each **project** is a hub: overview and TODO, its files (with their summaries), the time spent on it, its
people and its tasks. **People** keeps your contacts with photo, details, notes and every file they are
linked to. Projects and people both have a timeline of their files, tasks, time entries and mail.

### 6. Track your time

Log what you did (project, start, duration, place, attendees). The month grid shows hours and files per
day against your daily target, the day drawer lists entries and files, and **Statistics** breaks hours down
by project and period. An optional progress banner tracks a long goal, like a PhD.

<img src="screenshots/05-time-statistics-last-12-months-light.png" alt="Hours per project, month and day over a year" width="1000">

### 7. Write

**Notes** are dated Markdown files with a live preview, autosave, version history and attached images.
The AI assistant (brief, rewrite,
improve, or your own prompt) is available in every text area of the app.

<img src="screenshots/04-notes-editor-live-preview-light.png" alt="Notes editor with live preview" width="1000">

### 8. Build your state of the art

Tag your papers and **Research** turns them into a bibliography: metadata is found on CrossRef, PubMed,
arXiv, OpenAlex and GROBID, then reviewed field by field. Cite in APA, Vancouver or BibTeX, import and
export Zotero RIS/BibTeX with PDFs, and explore the citation and AI relation map.

<img src="screenshots/09-research-paper-library-light.png" alt="Research paper library" width="1000">

### 9. Ask the assistant

Chat with your documents: attach files and time entries as context, use presets for recurring requests
(report, review, newsletter…), toggle retrieval over the whole library, stop and retry answers.

The assistant is also an agent: it searches files, mail, tasks, time and contacts on its own, and can
create tasks, log time and link files to projects. In **ask first** mode it waits for your approval
before every tool call.

<img src="screenshots/10-assistant-conversation-open-light.png" alt="Assistant conversation" width="1000">

### 10. Handle your mail

**Mail** connects your IMAP or Exchange (EWS) accounts: threads, folders, drafts, an outbox and
signatures. Senders are triaged into people, newsletters and notifications; mark them VIP, muted or
blocked. Folder rules (conditions + actions, or a plain description the AI matches) sort new mail,
mailing lists unsubscribe in one click, and the AI summarises threads, writes digests and drafts replies.

<img src="screenshots/11-mail-thread-view-light.png" alt="Mail thread with sender triage, AI preview and folders" width="1000">

### 11. Let the day write itself

**Activity** gathers what you did from your data sources: ActivityWatch, calendars (ICS), GitHub,
Overleaf, files changed on your disk, mail, and AthenaCognis itself (library, research, tasks, time,
manual entries). On a schedule it writes daily, weekly and monthly summary notes and proposes the day's
time entries, skipping weekends, holidays and off days.

<img src="screenshots/12-activity-daily-summary-light.png" alt="Activity: data sources, daily summary, proposed time entries and generation schedule" width="1000">

### 12. Move fast, tune everything

<kbd>⌘K</kbd> / <kbd>Ctrl K</kbd> opens the command palette (pages, files, actions); <kbd>/</kbd> searches,
<kbd>g</kbd> + letter navigates. **Jobs** shows every background job. **Settings** is one searchable page:
general, sidebar, AI routing per task, providers (keys, custom endpoints, Ollama models), home, mail,
library, time, boards, projects, research, assistant, tags and telemetry. It also tells you when a new
version is out.

## 🚀 Quick start

### Prerequisites

- [Docker](https://docs.docker.com/engine/install/) and [Docker Compose](https://docs.docker.com/compose/install/)
- At least **8 GB RAM** allocated to Docker (Docker Desktop → Settings → Resources)
- A folder on your machine for persistent data

> **Note:** a GPU is optional. The app runs on CPU alone; local AI tasks (OCR, transcription,
> summarisation) are simply slower.

### Double-click launchers

The easiest way. Double-click the launcher for your OS at the repository root:

| Start | Stop | Platform |
|-------|------|----------|
| `start.sh` | `stop.sh` | Linux & macOS |
| `start.bat` | `stop.bat` | Windows |

1. If Docker isn't installed, it opens the Docker download page for you.
2. If `.env` doesn't exist yet, it asks a few questions and writes `.env` for you — no file to copy
   or edit. Press Enter to accept the default shown in `[brackets]`:

   | Question | Default | Written as |
   |----------|---------|------------|
   | Project name | `athenacognis` | `PROJECT_NAME` |
   | Data folder (database, models, uploads) | `~/AthenaCognisData` | `DATA_PATH` |
   | Folder the app may read (Activity page) | your home folder | `LOCAL_PATH` |
   | Web interface / backend / phpMyAdmin ports | `8401` / `8400` / `8402` | `FRONT_PORT`, `BACK_PORT`, `PMA_PORT` |
   | Database password | random | `DATABASE_PASSWORD` |

   Paths must be absolute without spaces; ports must be 1–65535 — invalid answers are asked again.
   To change a value later, edit `.env` and run the launcher again.
3. It starts AthenaCognis detached (`docker compose up -d`).
4. It waits for the app to respond and opens it in your browser. If it doesn't come up, it tells you
   to check your `.env` (bad `DATA_PATH`, a port already in use, etc.) and the container logs.

Closing the window does **not** stop AthenaCognis — it keeps running in the background. Stop it with
the matching `stop` script: it removes the containers and keeps your data (`DATA_PATH`).

> **Linux / macOS note:** run `./start.sh` (or `bash start.sh`) from a terminal. On Linux, most file managers
> only run a `.sh` file on double-click once it is executable.
> Right-click `start.sh` / `stop.sh` → Properties → Permissions → "Allow executing file as program" (varies
> by desktop environment), or run `chmod +x start.sh stop.sh` once from a terminal.

### From a terminal

There are two ways to run AthenaCognis:

- **Docker Hub images** — just a `docker-compose.yml` and `.env`, no source needed. See [DEPLOYMENT.md](DEPLOYMENT.md).
- **Clone & build from source** — steps below.

```bash
git clone https://github.com/ChadEstoupStreiff/athenacognis.git
cd athenacognis
./start.sh          # Linux & macOS (Windows: start.bat) — asks the settings, writes .env, builds and starts
```

The launcher opens `http://localhost:<FRONT_PORT>` once the app is up. Later starts: run `./start.sh`
again; it also pulls the latest version. Stop with `./stop.sh`. Prefer writing `.env` by hand? Copy `.env_ex`
(every variable commented) — see [Configuration](#%EF%B8%8F-configuration).

**Optional — a local LLM:** in **Settings → Providers**, enter a model name (e.g. `llama3.2:8b`) under
Ollama and install it. Browse models at [ollama.com/library](https://ollama.com/library).

**Optional — data sources:** Activity reads [ActivityWatch](https://activitywatch.net) at
`http://host.docker.internal:5600` by default (ActivityWatch runs on the host, not in Docker). GitHub needs
a token and Overleaf a session cookie, both entered on the Activity page.

## 📚 Features in detail

### 📂 Documents
- **Upload anywhere**, drag-and-drop, `u` shortcut or `/upload` link, with date, project and tags per file; conflict-safe naming
- **Duplicate check**, exact duplicates (same size, then same SHA-256) are detected before upload
- **Date-organised storage**, files stored under `YYYY-MM-DD/subfolder/`
- **Three display modes**, cards, list and table, with thumbnails or text snippets
- **Viewer** for PDF, images, Markdown, HTML and SVG (rendered or source), code, audio, video, CSV, spreadsheets, Word, PowerPoint, ZIP trees and Jupyter notebooks
- **File operations**, rename, move (date/subfolder), delete, download, pin; bulk actions on selections
- **Sandboxed HTML**, scripts in uploaded HTML are blocked unless you choose "Run scripts"

### 🔍 Search
- **Three depths:** ⚡ **fast** (file names and notes), 🔍 **normal** (adds AI summaries and keywords), 🧠 **deep** (full content)
- **Streaming results**, files appear as they are examined, with live progress
- **Smart normalisation**, without special characters in the query, punctuation and separators are ignored — `UNet` finds `U-Net`, `u_net`, `U:Net`
- **✨ Semantic boost**, a second pass with `sentence-transformers` embeddings finds conceptually related files even without shared words; embeddings are computed lazily and cached
- **Similarity threshold**, configurable in Settings (default 0.4)
- **Filters**, date range, type, project and tag, each with include/exclude; kept in the URL so searches can be bookmarked
- **ZIP download** of a selection, entries named `<date>_<original_filename>`

### 🧠 AI extraction
- **Summaries and keywords**, stored per file and used by normal and deep search
- **OCR**, PaddleOCR extracts text from images
- **Image captions**, local BLIP or Ollama vision, or cloud vision models
- **Transcription**, local Faster-Whisper (tiny → large-v3) or OpenAI/Groq APIs
- **Document tree**, section outline of a long document with a summary per section (depth, sections and minimum words configurable)
- **Retrieval index**, built in the background, new summaries indexed automatically; coverage shown in Settings → Assistant
- **Per-feature switches**, enable or disable automatic OCR, transcription, summaries and previews
- **Background jobs**, a live queue with status per worker (the runner in the sidebar moves while jobs are busy)

### 🔗 Links between files
- **Manual links** with a strength and a comment
- **AI auto-link**, scores semantic similarity against candidates you pick and proposes links you can adjust
- **Graph**, interactive force-directed graph of the links around a file; click a node to open it

### 📋 Tasks
- **Multiple boards** with colour-coded, reorderable columns and drag-and-drop
- **Tasks**, title, Markdown description, start and due dates, priority (💡 idea, 🟢 low, 🟡 medium, 🟧 high, 🟥 critical, 🐞 bug), project, tags, people, dependencies
- **Three views**, board, calendar and timeline (incoming vs overdue)
- **Filters** by project, tag and priority across views

### 📝 Notes
- **Dated Markdown notes** with live preview and autosave
- **Version history**, snapshots of every note, kept outside your dated folders
- **Note assets**, images stored next to the note and moved with it
- **AI writing assistant** on every text area, with presets and custom prompts
- **Per-file notes**, searched by every search depth
- **Markdown everywhere**, summaries, descriptions, comments and chat messages are rendered

### 🗂️ Projects and 👤 people
- **Projects**, name, description and colour; hub with overview, notes, TODO checklist, files, time, people and tasks
- **Contacts**, name, email, phone, company, role, description, photo (compressed to 256 × 256), notes, linked files, projects and tags
- **Timeline**, files, tasks, time entries and mail of a project or person in date order
- **Tags**, colour-coded, shared by files, tasks, chat context and the research library

### 📅 Time
- **Time entries** with project, date, start, duration, description, location and attendees
- **Month grid** with hours and files per day, and day status against your target (±1 h tolerance)
- **Progress banner**, optional gradient bar for a long goal with title, dates and colours
- **Statistics**, hours by project and by day, week or month over any range

### 📃 Research
- **SOTA tag**, any tag can mark your paper corpus
- **Metadata lookup** on CrossRef, PubMed, arXiv and OpenAlex, plus GROBID extraction from the PDF, reviewed field by field
- **Validation tracking** per paper
- **Citations** in APA, Vancouver and BibTeX
- **Zotero import/export**, RIS and BibTeX, with PDFs
- **Citation & AI relation map**, with timeline layout and shared references outside the library

### 💬 Assistant
- **Sessions** with full history
- **Context**, attach files (summary, OCR, transcription) and time entries
- **Presets**, configurable one-click prompts
- **Live answers**, streamed, with stop and retry
- **Retrieval toggle**, search the library to ground answers
- **Your profile**, optional description injected in the system prompt
- **Tools**, read: search and read files, list projects and tasks, search time entries, find contacts, search and read mail; write: create tasks, log time, link files to projects
- **Ask first**, tool calls wait for your approval (tick the ones to run); or let it run on its own
- **Token limits**, context trimmed to the model's context window

### ✉️ Mail
- **Accounts**, IMAP/SMTP with presets (Gmail, iCloud, Yahoo, Fastmail) or any server, Exchange on-premises via EWS; Microsoft 365 / Outlook.com OAuth not supported yet
- **Threads, folders, drafts, outbox, trash**, with inline images and attachments
- **Signatures** per account
- **Auto-fetch**, every account synced at the interval set in Settings → Mail
- **Triage**, categories (person, newsletter, notification) and sender flags (VIP, normal, muted, blocked) set the priority
- **Folder rules**, condition trees with actions (first match wins), plus AI routing from a rule's plain description; rule log
- **Unsubscribe**, `List-Unsubscribe` and one-click (RFC 8058)
- **AI helpers**, thread summary, digest and reply drafts

### 🛰️ Activity
- **Data sources**, ActivityWatch, ICS calendars (webcal, basic auth), GitHub (events, commits, code), Overleaf (history and comments), local file changes in folders picked inside `LOCAL_PATH`, mail, and AthenaCognis library, research, tasks and time
- **Manual entries**, Markdown day entries split by timed headings with tags, people, durations, tasks and links
- **Generation**, daily, weekly and monthly summary notes; daily runs can also propose time entries
- **Schedule**, runs automatically, skipping weekdays you don't work, holidays, off days and days your agenda marks off
- **Planned sources**, GitLab, MLflow, cloud clusters, Slack, Discord, Microsoft Teams and more AthenaCognis sources (listed as "Incoming")

## 🤖 AI providers

Each task selects its provider and model independently in **Settings → AI routing**. Cloud providers need
an API key in **Settings → Providers** (stored in the database, not in `.env`).

| Task | Local | Cloud |
|------|-------|-------|
| Chat / assistant | Ollama (any model) | Mistral, OpenAI, Gemini, Claude, Groq, DeepSeek, custom |
| Summarisation, document tree | Ollama | Mistral, OpenAI, Gemini, Claude, Groq, DeepSeek, custom |
| Text rewriting | Ollama | Mistral, OpenAI, Gemini, Claude, Groq, DeepSeek, custom |
| Auto-link | Ollama | Mistral, OpenAI, Gemini, Claude, Groq, DeepSeek, custom |
| Mail (summary, digest, replies, routing) | Ollama | Mistral, OpenAI, Gemini, Claude, Groq, DeepSeek, custom |
| Activity generation | Ollama | Mistral, OpenAI, Gemini, Claude, Groq, DeepSeek, custom |
| Semantic search embeddings | `all-MiniLM-L6-v2` (local, CPU) | — |
| OCR (text extraction) | PaddleOCR | — |
| Image caption / vision | Local BLIP, Ollama vision | Mistral, OpenAI, Gemini, Claude, Groq vision models |
| Transcription | Faster-Whisper (tiny → large-v3), Qwen3-ASR (0.6B / 1.7B) | OpenAI, Groq |

**Model lists are live:** Settings fetches each provider's current models with your key, so new models
appear without an update. Ollama lists the models you installed. DeepSeek and custom providers are
text only (no vision).

**Custom providers:** add any OpenAI-compatible endpoint (vLLM, OpenRouter, LM Studio, LocalAI…) in
**Settings → Providers** with a name, base URL, API key and optional context size. Its models are read
from `<base URL>/models`.

## 🏗️ Architecture

| Service | Image | Purpose | Host port |
|---------|-------|---------|-----------|
| `front` | Custom (nginx + Angular 21 / PrimeNG build) | Web UI; proxies `/api` to the backend, serves files read-only; see [front/README.md](../front/README.md) | `FRONT_PORT` |
| `back` | Custom (FastAPI) | REST API, background AI workers, file management | `BACK_PORT` |
| `back_db` | `mariadb:10.6` | Metadata, tasks, links, notes and settings | (internal) |
| `ollama` | `ollama/ollama` | Local LLM inference; models in `DATA_PATH/ollama` | (internal) |
| `grobid` | `grobid/grobid` | Paper metadata and bibliography extraction | (internal) |
| `pma` | `phpmyadmin/phpmyadmin` | Database admin UI | `PMA_PORT` |

**Background workers** (threads in `back`): `OCRManager` (OCR and image captions), `TranscriptionManager`,
`SummarizeManager`, `PreviewManager` (image, text, archive and video previews at low/medium/high quality),
`ChatManager` (streamed answers and assistant tool loop), `EmbeddingManager` (cached embeddings for semantic
search), `DocumentTreeManager`, the retrieval index builder, mail auto-fetch and rules, and
`ActivityGenerationManager` (scheduled summaries and time entries).

| Layer | Technology |
|-------|-----------|
| Frontend | Angular 21, PrimeNG 21, nginx |
| Backend | Python 3, FastAPI, SQLAlchemy |
| Database | MariaDB 10.6 |
| Search | Substring matching with normalisation, streamed as NDJSON; `sentence-transformers` semantic pass |
| AI | Ollama, OpenAI, Mistral AI, Google Gemini, Groq, DeepSeek, Anthropic Claude, OpenAI-compatible endpoints, PaddleOCR, BLIP, Faster-Whisper, Qwen3-ASR |
| Mail | IMAP, SMTP, Exchange Web Services |
| Deployment | Docker, Docker Compose |

<details>
<summary><b>📁 Supported file types</b></summary>

| Category | Formats |
|----------|---------|
| Documents | PDF, DOCX, PPTX, TXT, MD, HTML, EPUB |
| Spreadsheets / data | CSV, XLSX, JSON, JSONL, YAML, TOML |
| Images | JPEG, PNG, WebP, GIF, BMP, TIFF, HEIC, SVG |
| Audio | MP3, WAV, OGG, FLAC, AAC, WMA, M4A |
| Video | MP4, AVI, MOV, MKV, WebM, WMV, FLV, MPEG |
| Code | Python, JavaScript, TypeScript, Go, Rust, Java, C, C++, PHP, Ruby, Swift, Kotlin, R, SQL, Shell, and more |
| Notebooks | Jupyter (.ipynb) |
| Archives | ZIP, TAR, GZ, BZ2, TGZ, 7Z, RAR |

</details>

## ⚙️ Configuration

All core configuration lives in `.env`, written by the launcher on first start (template:
`.env_ex`):

| Variable | Required | Description | Example |
|----------|----------|-------------|---------|
| `PROJECT_NAME` | ✅ | Docker Compose project name | `athenacognis` |
| `DATA_PATH` | ✅ | Absolute host path for all persistent data (files, database, models, caches) | `/data/athenacognis` |
| `LOCAL_PATH` | ✅ | Host folder mounted read-only at `/local`; the Activity page watches folders inside it | `/home/chad` |
| `BACK_PORT` | ✅ | Host port of the FastAPI backend | `8400` |
| `FRONT_PORT` | ✅ | Host port of the web app | `8401` |
| `PMA_PORT` | ✅ | Host port of phpMyAdmin | `8402` |
| `DATABASE_PASSWORD` | ✅ | MariaDB root password (fixed when the database is first created) | `supersecret` |
| `ATHENACOGNIS_VERSION` | ☑️ optional | Docker Hub image tag (Docker Hub install only) | `latest` |

Everything else (API keys, AI routing, mail accounts, data sources, schedules) is set in **Settings** and
on the **Activity** page, and stored in the database.

**Prompts:** every prompt sent to an LLM lives in [`prompts.yaml`](../prompts.yaml) at the repository root
(chat, summaries, document tree, OCR, research, links, rewriting, mail, activity). The backend re-reads it
when it changes: edit and save, no restart. The `back` image also ships a default copy at
`/prompts.yaml`; `docker-compose.yml` mounts the repository's file over it. Override its location with the `PROMPTS_PATH` environment
variable. The answer style rule placed before every request is also editable in **Settings → AI routing**.

## 🔒 Privacy and network

- **No login.** The web front, `BACK_PORT` (FastAPI) and `PMA_PORT` (phpMyAdmin) have no authentication:
  anyone reaching them can read and change every file, setting and API key. Keep the host on a trusted
  network, or bind those ports to localhost. See [DEPLOYMENT.md](DEPLOYMENT.md#network-exposure).
- **What leaves your machine:**
  - content sent to the cloud AI providers you route tasks to (none if you use Ollama and local models only);
  - metadata lookups for Research (CrossRef, PubMed, arXiv, OpenAlex);
  - mail servers, GitHub, Overleaf and calendar URLs you configure;
  - the update check: the installed commit compared with GitHub's API;
  - the text of the day on Home, fetched from public quote/joke APIs;
  - **telemetry, only if you opt in.**
- **Telemetry** is opt-in (asked once, changeable in **Settings → Telemetry**). It sends counters only, at
  most once a day, under a random ID: number of files, projects, tags, tasks, notes, summaries, links,
  contacts, hours, chat messages, papers… and disk usage rounded to the MB. Never file names, content,
  prompts, keys or the research subject itself. It goes to `telemetryathenacognis.chades.fr` through the
  front's nginx; the server and dashboard are in [`telemetry/`](../telemetry).
- **Read-only host access:** `LOCAL_PATH` is mounted read-only, and `.git` read-only for the update check.

## 🔄 Updating, backups and troubleshooting

**Update:** run the launcher again (`git pull --ff-only`, then rebuild). Docker Hub installs:
`docker compose pull && docker compose up -d`. Database columns added by a new version are created at
start; existing data is kept.

**Back up** `DATA_PATH`; it holds everything:

| Path | Contents |
|------|----------|
| `DATA_PATH/back/db` | MariaDB data files (metadata, settings, keys, mail) |
| `DATA_PATH/shared` | Documents, notes, previews |
| `DATA_PATH/ollama` | Local LLM models |
| `DATA_PATH/whisper_cache`, `paddle`, `paddleocr` | Transcription and OCR model caches |

Stop the stack first for a consistent database copy.

**Troubleshooting**

- **App doesn't come up:** `docker compose -p athenacognis_<PROJECT_NAME> logs -f back`.
- **Port in use:** change `FRONT_PORT` / `BACK_PORT` / `PMA_PORT` in `.env`, run the launcher again.
- **Database access denied:** `DATABASE_PASSWORD` changed after the database was created. Restore the old
  value, or change the password inside MariaDB.
- **Out of memory / slow:** give Docker at least 8 GB; use smaller local models (Whisper `small`, a 1–3B
  Ollama model) or route heavy tasks to a cloud provider. GROBID is capped at 3 GB.
- **ActivityWatch unreachable:** make sure it runs on the host and listens on port 5600; on Linux,
  `host.docker.internal` comes from `extra_hosts` in `docker-compose.yml`.
- **Gmail / iCloud / Yahoo refuse your password:** create an app password (help links in the account form).

## 🛠️ Development

```
back/        FastAPI app (src/views = routes, src/controllers = logic and workers, src/db = models), pytest tests
front/       Angular 21 + PrimeNG 21 UI, see front/README.md
telemetry/   Opt-in telemetry server and dashboard (own docker-compose.yml)
prompts.yaml LLM prompts, hot-reloaded
docs/        This README, deployment guide, screenshots
```

**Backend** (Python 3, from `back/`):

```bash
pip install -r requirements.txt
pytest                 # tests in back/tests, src on the path
ruff check src tests
mypy src
```

**Front:** Node 24, `npm ci`, then `BACKEND_URL=http://localhost:8400 npm start`. Details and
`npm run check` in [front/README.md](../front/README.md).

**Rebuild after changes:** `docker compose up -d --build back` (or `front`). `prompts.yaml` edits need no
rebuild. Building `back` without Compose needs the repository root as a second context (it bundles
`prompts.yaml`): `docker build --build-context repo=. back`.

## 🤝 Contributing

Issues and pull requests are welcome on
[GitHub](https://github.com/ChadEstoupStreiff/athenacognis).

- One feature or fix per PR, branched from `main`.
- Backend: typed functions with docstrings, `ruff check` and `mypy` clean, a pytest test for new logic
  and a regression test for bug fixes.
- Front: `npm run check` must pass.
- Changed a prompt? Keep the output contracts (JSON keys, marker lines) the backend parses.

## 💡 Why I built it

I'm currently doing a PhD after obtaining a DevOps engineer degree. Before that, I was an AI & DevOps intern at a startup, my managers were genuinely happy with my output, but they often struggled to follow what I was actually working on. The problem wasn't the work itself; it was me. I've never been great at writing reports, summarising progress, or communicating what I've built.

Starting a PhD made that gap feel even more urgent. Research demands exactly the kind of structured communication I'd always avoided. So I did what any developer would do: I built a tool to solve the problem.

AthenaCognis started as a personal system to organise and track my own work, documents, tasks, notes, time, research papers, in one place, with AI doing the heavy lifting on summaries and reports so I don't have to. What began as a workaround for my own weaknesses turned into something genuinely powerful that saves me a significant amount of time and has noticeably improved how I communicate my work. It lets me focus on what I actually enjoy: research and building things.

I've open-sourced it because the problem it solves isn't unique to me, and if it ends up being useful to other researchers and engineers, that's a nice bonus. (A widely-used open-source tool that supports scientific work also makes for a pretty solid PhD contribution, not going to lie.)

You can visit my website for more of me: [https://chades.fr](https://chades.fr) :)

## 🎓 License

MIT License © Chad Estoup-Streiff
