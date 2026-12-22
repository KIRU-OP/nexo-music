# NEXO MUSIC

NEXO MUSIC is a Telegram group voice-chat music bot written in Python. It combines Telegram bot commands, assistant sessions, voice-chat streaming, media integrations, and database-backed features.

This README focuses on **how to install, configure, run, and understand the project**. Commands and terminal output below are examples; actual logs can differ by host and enabled integrations.

## Contents

- [Project overview](#project-overview)
- [How it works](#how-it-works)
- [Requirements](#requirements)
- [Installation](#installation)
- [Environment configuration](#environment-configuration)
- [Run the bot](#run-the-bot)
- [Docker](#docker)
- [Commands](#commands)
- [Project structure](#project-structure)
- [Troubleshooting](#troubleshooting)
- [Security](#security)

## Project overview

Main capabilities provided by the repository include:

- Audio playback in Telegram group voice chats.
- Queue and playlist handling.
- Playback controls such as pause, resume, skip, and stop.
- Assistant account support for voice-chat operations.
- Media integrations and provider-specific search/download modules.
- Group administration, utility commands, and a paginated help menu.
- Optional integrations configured through environment variables.

Available providers and optional features depend on upstream services, credentials, and network availability.

## How it works

The high-level playback path looks like this:

```mermaid
flowchart TD
    A[Telegram user sends play command] --> B[Bot command handler]
    B --> C[Search and resolve media]
    C --> D[Build audio stream]
    D --> E[Assistant joins group voice chat]
    E --> F[Stream audio]
    F --> G[Playback controls and queue]
    G -->|Next track| C
    G -->|Stop| H[End playback session]
```

Typical startup path:

```mermaid
flowchart TD
    A[Start process] --> B[Load .env configuration]
    B --> C[Check Kurigram dependency]
    C --> D[Initialize NEXO]
    D --> E[Connect Telegram and database]
    E --> F[Start bot handlers]
```

## Requirements

- Ubuntu or Debian (recommended) or another supported Linux environment.
- Python 3.12 or newer.
- Git, FFmpeg, and Python virtual-environment support.
- Telegram API credentials from [my.telegram.org](https://my.telegram.org).
- A bot token from [@BotFather](https://t.me/BotFather).
- MongoDB connection URI.
- A valid Telegram assistant session string.

## Installation

### 1. Install system packages

```bash
sudo apt update
sudo apt install -y git ffmpeg python3 python3-venv python3-pip
```

Expected result: Git, FFmpeg, and Python tooling are installed. Verify:

```bash
python3 --version
ffmpeg -version
git --version
```

Example output (versions vary):

```text
Python 3.12.x
ffmpeg version ...
git version ...
```

### 2. Clone the repository

```bash
git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
```

### 3. Create a virtual environment

```bash
python3 -m venv venv
source venv/bin/activate
```

Your shell prompt will normally show the active environment, for example:

```text
(venv) user@server:~/nexo-music$
```

### 4. Install Python dependencies

```bash
python -m pip install --upgrade pip setuptools wheel
pip install -r requirements.txt
```

The repository pins compatible versions for key Telegram voice-chat dependencies in `requirements.txt`.

## Environment configuration

Create your local environment file:

```bash
cp sample.env .env
nano .env
```

Set the required values:

```dotenv
API_ID=your_telegram_api_id
API_HASH=your_telegram_api_hash
OWNER_ID=your_numeric_telegram_user_id
BOT_TOKEN=your_bot_token
STRING_SESSION=your_assistant_session_string
MONGO_DB_URI=your_mongodb_connection_uri
LOGGER_ID=your_log_chat_id
```

Optional limits:

```dotenv
QUEUE_LIMIT=10
PLAYLIST_FETCH_LIMIT=10
```

Other integrations can be configured using the variables documented in `sample.env`. Leave optional credentials empty if you do not use that integration. Do not copy example/shared keys from templates into a production deployment; use credentials issued for your own account.

| Variable | Purpose |
|---|---|
| `API_ID`, `API_HASH` | Telegram application credentials |
| `BOT_TOKEN` | BotFather token |
| `OWNER_ID` | Numeric owner user ID |
| `STRING_SESSION` | Assistant Telegram session |
| `MONGO_DB_URI` | MongoDB connection |
| `LOGGER_ID` | Log destination chat ID |
| `QUEUE_LIMIT` | Queue capacity |
| `PLAYLIST_FETCH_LIMIT` | Playlist fetch limit |
| `API_URL`, `API_KEY` | Optional external API |
| `YT_API_KEY`, `ZEFRON_API_KEY` | Optional media API credentials |

## Run the bot

With the virtual environment active, run:

```bash
bash start
```

The startup script checks the required Kurigram raw type before launching the application.

Example of the kind of output you may see (illustrative only):

```text
[INFO] Loading NEXO MUSIC
[INFO] Checking Telegram dependencies
[INFO] Starting application
```

To stop a foreground process, press `Ctrl+C`.

For a direct Python launch (for debugging):

```bash
python -m nexo
```

## Docker

Build the image from the repository root:

```bash
docker build -t nexo-music .
```

Run it using your local `.env` file:

```bash
docker run -d \
  --name nexo-music \
  --restart unless-stopped \
  --env-file .env \
  nexo-music
```

Check container status and logs:

```bash
docker ps
docker logs -f nexo-music
```

Example status:

```text
CONTAINER ID   IMAGE        STATUS
...            nexo-music   Up ...
```

Stop or restart:

```bash
docker stop nexo-music
docker start nexo-music
```

## Commands

Use `/help` in Telegram for the live, language-aware command menu. The menu is generated by the bot and is the authoritative list because commands and permissions may depend on configuration.

Some documented playback controls include:

| Command | Action |
|---|---|
| `/pause` | Pause the current stream |
| `/resume` | Resume playback |
| `/skip` | Skip the current track |
| `/end` | Stop playback and clear the queue |
| `/player` | Open player information |
| `/queue` | Show queued tracks |
| `/help` | Open help |

Linked-channel variants and permission requirements are described in the bot's help menu.

## Project structure

Important paths:

```text
nexo-music/
├── nexo/                 # Main bot application and modules
├── strings/              # Language strings and help text
├── config.py             # Environment loading and configuration
├── sample.env            # Environment variable template
├── requirements.txt      # Python dependencies
├── Dockerfile            # Docker image definition
└── start                 # Startup and dependency check script
```

The exact module layout may evolve as the project is updated.

## Troubleshooting

### Python or package errors

Confirm that the virtual environment is active and that the expected interpreter is being used:

```bash
which python
python --version
python -m pip check
```

### FFmpeg not found

```bash
which ffmpeg
ffmpeg -version
```

Install it on Debian/Ubuntu if missing:

```bash
sudo apt install -y ffmpeg
```

### Telegram login or assistant session errors

- Recheck `API_ID` and `API_HASH`.
- Confirm the bot token is valid.
- Generate and configure a valid assistant session.
- Do not post session strings or authentication logs containing secrets publicly.

### Voice chat does not start

- Confirm the assistant account can access the group.
- Check that the bot and assistant have the permissions required by the group.
- Verify server connectivity and inspect the relevant application logs.

### MongoDB connection errors

- Check the URI and database credentials.
- Confirm network access and database allow-list settings.
- Verify that the database service is reachable from the server.

## Security

- Keep `.env` private. Never commit it.
- Never publish bot tokens, API keys, MongoDB credentials, or Telegram session strings.
- Restrict access to server logs and backups.
- Rotate any credential that has been exposed.
- Use your own API credentials for optional third-party services.

## Community

- Support group: https://t.me/kiru_bots
- Updates channel: https://t.me/about_deadly_venom
- Developer: https://t.me/ll_deadly_venom_ll

## License

See [LICENSE](LICENSE) for license details.
