# Deploying AthenaCognis with Docker

AthenaCognis ships as prebuilt images on Docker Hub. You do **not** need to clone the
source repository — just the files below and Docker.

## Prerequisites

- [Docker](https://docs.docker.com/engine/install/) and [Docker Compose](https://docs.docker.com/compose/install/)
- At least **8 GB RAM** allocated to Docker
- A storage path on your host for persistent data (files, database, AI model caches)

> A GPU is optional. The app runs on CPU alone; local AI tasks (OCR, transcription,
> summarisation) will simply be slower.

## 1. Create a project folder

```bash
mkdir athenacognis && cd athenacognis
```

## 2. Add `docker-compose.yml`

```yaml
services:
  back_db:
    image: mariadb:10.6
    container_name: back_db
    command: --max-allowed-packet=128M
    restart: unless-stopped
    environment:
      MYSQL_ROOT_PASSWORD: ${DATABASE_PASSWORD}
      MYSQL_DATABASE: superdiary
    volumes:
      - ${DATA_PATH}/back/db:/var/lib/mysql
      - ${LOCAL_PATH}:/local:ro
    hostname: back_db
    networks:
      - appnet

  pma:
    image: phpmyadmin/phpmyadmin:latest
    container_name: pma
    restart: unless-stopped
    environment:
      PMA_HOST: back_db
      PMA_USER: root
      PMA_PASSWORD: ${DATABASE_PASSWORD}
    ports:
      - "${PMA_PORT}:80"
    hostname: pma
    networks:
      - appnet

  ollama:
    image: docker.io/ollama/ollama:latest
    container_name: ollama
    restart: unless-stopped
    environment:
      - OLLAMA_KEEP_ALIVE=1h
      - OLLAMA_HOST=0.0.0.0
    volumes:
      - ${DATA_PATH}/ollama:/root/.ollama
    deploy:
      resources:
        limits:
          cpus: '4.'
    tty: true
    hostname: ollama
    networks:
      - appnet

  grobid:
    image: grobid/grobid:0.9.1-crf
    container_name: grobid
    restart: unless-stopped
    init: true
    ulimits:
      core: 0
    hostname: grobid
    environment:
      JAVA_OPTS: "-Xms256m -Xmx2g -XX:+UseSerialGC -XX:MinHeapFreeRatio=10 -XX:MaxHeapFreeRatio=30"
    deploy:
      resources:
        limits:
          memory: 3g
    networks:
      - appnet

  # Web search engine for the assistant's web_search tool (JSON API, no API key).
  # Internal only: no host port; the backend reaches it at http://searxng:8080.
  searxng:
    image: docker.io/searxng/searxng:latest
    container_name: searxng
    restart: unless-stopped
    environment:
      SEARXNG_SECRET: ${SEARXNG_SECRET:-change-me}
    configs:
      - source: searxng_settings
        target: /etc/searxng/settings.yml
    hostname: searxng
    networks:
      - appnet

  # Remote access (Settings > Remote access): idle until enabled in Settings.
  tailscale:
    image: tailscale/tailscale:stable
    container_name: tailscale
    restart: unless-stopped
    entrypoint:
      - tailscaled
      - --tun=userspace-networking
      - --statedir=/var/lib/tailscale
      - --socket=/var/run/tailscale/tailscaled.sock
    volumes:
      - ${DATA_PATH}/tailscale:/var/lib/tailscale
      - tailscale_socket:/var/run/tailscale
    hostname: tailscale
    networks:
      - appnet

  back:
    image: chadesdev/athenacognis-back:${ATHENACOGNIS_VERSION:-latest}
    container_name: back
    restart: unless-stopped
    deploy:
      resources:
        limits:
          cpus: '4.'
    volumes:
      - ${DATA_PATH}/shared:/shared
      - .env:/.env
      # Optional: your own LLM prompts, re-read on change (see step 3).
      # - ./prompts.yaml:/prompts.yaml:ro
      - ${DATA_PATH}/whisper_cache:/root/.cache
      - ${DATA_PATH}/paddle:/root/.paddle
      - ${DATA_PATH}/paddleocr:/root/.paddleocr
      - ${DATA_PATH}/ollama:/ollama
      - ${DATA_PATH}/back/db:/mysql
      # Local file changes data source (folders picked on the Activity page).
      - ${LOCAL_PATH}:/local:ro
      # tailscaled LocalAPI socket (remote access settings).
      - tailscale_socket:/var/run/tailscale
    depends_on:
      - back_db
      - searxng
    ports:
      - "${BACK_PORT}:80"
    hostname: back
    # Reach host services (ActivityWatch) on Linux too; built in on Docker Desktop.
    extra_hosts:
      - "host.docker.internal:host-gateway"
    networks:
      - appnet

  front:
    image: chadesdev/athenacognis-front:${ATHENACOGNIS_VERSION:-latest}
    container_name: front
    restart: unless-stopped
    depends_on:
      - back
    ports:
      - "${FRONT_PORT:-8401}:80"
    volumes:
      - ${DATA_PATH}/shared:/shared:ro
    hostname: front
    networks:
      - appnet

networks:
  appnet:
    driver: bridge

volumes:
  # tailscaled socket shared by the tailscale and back containers.
  tailscale_socket:

# SearXNG settings (needs Docker Compose 2.23+). Reference: https://docs.searxng.org/admin/settings/
configs:
  searxng_settings:
    content: |
      use_default_settings: true
      server:
        secret_key: "set-by-SEARXNG_SECRET"
        limiter: false
        public_instance: false
        image_proxy: false
      search:
        safe_search: 0
        formats:
          - html
          - json
```

## 3. (Optional) Customise `prompts.yaml`

The backend image ships the default LLM prompts. To edit them, download `prompts.yaml` next to
`docker-compose.yml` and uncomment its mount in the `back` service:

```bash
curl -fsSL -o prompts.yaml https://raw.githubusercontent.com/ChadEstoupStreiff/athenacognis/main/prompts.yaml
```

The backend re-reads it when it changes. A mounted copy replaces the image's prompts, so after an
update, merge in the new version's prompts.

## 4. Add `.env`

> **Shortcut:** skip steps 4 and 5 — the [launcher](#6-optional-double-click-launcher-instead-of-steps-4--5)
> asks these values and writes `.env` for you.

Create a `.env` file next to `docker-compose.yml`:

```dotenv
# Docker Compose project name
PROJECT_NAME=athenacognis

# Absolute path on the host for all persistent data (files, database, models, caches)
DATA_PATH=/data/athenacognis

# Host folder mounted read-only at /local; the Activity page watches folders inside it
LOCAL_PATH=/home/me

# Host ports
BACK_PORT=8400
FRONT_PORT=8401
PMA_PORT=8402

# MariaDB root password
DATABASE_PASSWORD=change_me

# Secret of the internal SearXNG search engine (any random string)
SEARXNG_SECRET=change-me-too

# Optional: pin a specific release instead of always pulling :latest
ATHENACOGNIS_VERSION=latest
```

Fill in `DATA_PATH` with a real path on your host (it will be created if it doesn't
exist) and set a strong `DATABASE_PASSWORD`.

## 5. Start the application

```bash
docker compose up -d
```

Docker will pull the images from Docker Hub on first run. The frontend will be
available at `http://localhost:<FRONT_PORT>` (e.g. `http://localhost:8401`).

## 6. (Optional) Double-click launcher instead of steps 4 & 5

If you'd rather not hand-write `.env` or type Docker commands, grab the
launcher script for your OS and drop it in the same folder as
`docker-compose.yml`:

| File | Platform | Download |
|------|----------|----------|
| `start.sh` | Linux & macOS | [raw link](https://raw.githubusercontent.com/ChadEstoupStreiff/athenacognis/main/start.sh) |
| `start.bat` | Windows | [raw link](https://raw.githubusercontent.com/ChadEstoupStreiff/athenacognis/main/start.bat) |
| `stop.sh` | Linux & macOS | [raw link](https://raw.githubusercontent.com/ChadEstoupStreiff/athenacognis/main/stop.sh) |
| `stop.bat` | Windows | [raw link](https://raw.githubusercontent.com/ChadEstoupStreiff/athenacognis/main/stop.bat) |

```bash
# Linux / macOS example
curl -fsSL -o start.sh https://raw.githubusercontent.com/ChadEstoupStreiff/athenacognis/main/start.sh
curl -fsSL -o stop.sh https://raw.githubusercontent.com/ChadEstoupStreiff/athenacognis/main/stop.sh
chmod +x start.sh stop.sh
```

Double-clicking it will:

1. Check Docker is installed — if not, open the Docker download page for you.
2. Check for `.env` — if it's missing (skipping step 4 above), ask a few
   questions (project name, data folder, folder the app may read, ports,
   database password — press Enter to accept the defaults, invalid answers
   are asked again) and write a commented `.env` for you.
3. Start the stack detached (`docker compose up -d`).
4. Wait for it to come up and open `http://localhost:<FRONT_PORT>` in your
   browser. If it doesn't come up in time, it tells you something's wrong
   and to check `.env` and the container logs.

Closing the window afterwards does **not** stop the app — see
[Stopping](#stopping) below.

> **Linux / macOS note:** run it from a terminal with `./start.sh` (or
> `bash start.sh`). On Linux, most file managers only run a `.sh` file on
> double-click once it's marked executable and "allowed to run as a program"
> (Properties → Permissions, varies by desktop environment).

## 7. (Optional) Install a local LLM model

Go to **Settings → Providers**, enter a model name under Ollama (e.g.
`llama3.2:8b`) and click **Install**. Browse available models at
[ollama.com/library](https://ollama.com/library).

## Network exposure

Only the web front is meant to be opened from other machines. `BACK_PORT` (FastAPI) and
`PMA_PORT` (phpMyAdmin) are published on the host too and have **no authentication**: anyone
reaching them can read and change every file, setting and API key. The web front has no login
either. Keep the host on a trusted network, or bind these
ports to localhost (e.g. `"127.0.0.1:${BACK_PORT}:80"`) or firewall them.

### Remote access with Tailscale

To open the app from a phone or laptop away from home, use **Settings > Remote access**
(off by default). The `tailscale` container joins your private
[Tailscale](https://tailscale.com) network and forwards only the web front: the backend,
phpMyAdmin and the database stay unreachable from the tailnet, and nothing is exposed to the
internet.

1. Click **Enable remote access**, then sign in on the Tailscale page it opens (or paste an
   auth key from the admin console before enabling).
2. On the phone, install the Tailscale app, sign in with the same account and open the address
   shown in Settings (`https://<device-name>.<tailnet>.ts.net`).
3. For HTTPS (needed for passkeys and installing the app), turn on **MagicDNS** and **HTTPS
   certificates** in the Tailscale admin console, DNS page. Without them the app is served over
   plain HTTP, still encrypted by Tailscale.

Passkeys are tied to the address they were created on: register one again from the Tailscale
address. Sign-in state lives in `${DATA_PATH}/tailscale`.

## Updating

```bash
docker compose pull
docker compose up -d
```

Set `ATHENACOGNIS_VERSION` in `.env` to pin to a specific release, or leave it as
`latest` to always get the newest build. Mounted your own `prompts.yaml` (step 3)? Merge in the new
version's prompts. New database columns are added at start; existing data is kept.

The Settings "new version" check compares the installed git commit with GitHub, so it only works on
a cloned install (`.git` mounted at `/repo/.git`).

## Stopping

Double-click the `stop` script for your OS (`stop.sh` on Linux & macOS, `stop.bat` on Windows), or:

```bash
docker compose down
```

Started with a launcher? The launcher uses the project name `athenacognis_<PROJECT_NAME>`, so from
a terminal run `docker compose -p athenacognis_<PROJECT_NAME> down` instead (the `stop` script does
this for you).

Your data stays on disk under `DATA_PATH` and is untouched by `down`.

## Data & backups

Everything persistent lives under `DATA_PATH` on the host:

| Path | Contents |
|------|----------|
| `DATA_PATH/back/db` | MariaDB data files |
| `DATA_PATH/shared` | Uploaded documents and generated previews |
| `DATA_PATH/ollama` | Local LLM models |
| `DATA_PATH/whisper_cache`, `DATA_PATH/paddle`, `DATA_PATH/paddleocr` | Model caches for transcription/OCR |

Back up `DATA_PATH` to back up the whole application (stop the stack first for a consistent
database copy). Also keep your `.env` and any edits to `prompts.yaml`.

## Troubleshooting

- **Port already in use**: change `BACK_PORT` / `FRONT_PORT` / `PMA_PORT` in `.env`.
- **Containers keep restarting**: check logs with `docker compose logs -f back`.
- **Out of memory**: local AI tasks (OCR, transcription, embeddings) are memory
  hungry; make sure Docker has at least 8 GB RAM available.
- **`prompts.yaml not found`** in the `back` logs: the image predates the bundled prompts; run
  `docker compose pull`, or mount `prompts.yaml` (step 3).
- **Database access denied**: `DATABASE_PASSWORD` changed after the database was created; restore
  the old value.
- **ActivityWatch unreachable**: it must run on the host on port 5600; `extra_hosts` maps
  `host.docker.internal` on Linux.
