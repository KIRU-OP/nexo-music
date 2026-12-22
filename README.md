<!-- NEXO MUSIC | Professional README -->

<div align="center">

<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=700&size=27&pause=900&color=7C3AED&center=true&vCenter=true&width=650&lines=NEXO+MUSIC;Telegram+Voice+Chat+Music+Bot;Built+for+your+community." alt="NEXO MUSIC animated heading" />

<p><strong>A powerful, self-hosted music experience for Telegram group voice chats.</strong></p>

<p>
  <a href="https://github.com/KIRU-OP/nexo-music/stargazers"><img src="https://img.shields.io/github/stars/KIRU-OP/nexo-music?style=for-the-badge&logo=github&color=7c3aed" alt="Stars"></a>
  <a href="https://github.com/KIRU-OP/nexo-music/network/members"><img src="https://img.shields.io/github/forks/KIRU-OP/nexo-music?style=for-the-badge&logo=github&color=2563eb" alt="Forks"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/KIRU-OP/nexo-music?style=for-the-badge&color=16a34a" alt="License"></a>
  <img src="https://img.shields.io/badge/Python-3.12%2B-3776ab?style=for-the-badge&logo=python&logoColor=white" alt="Python">
</p>

[Features](#features) · [Installation](#installation) · [Configuration](#configuration) · [Deployment](#deployment) · [Support](#support)

</div>

---

## About NEXO

NEXO MUSIC is a Python-based Telegram bot for streaming music in group voice chats. It brings together playback controls, queue handling, assistant clients, and integrations with supported media platforms.

The project is intended for self-hosting on a Linux VPS or with Docker. Configure the required Telegram and database credentials, install dependencies, and launch the application.

## Features

<table>
<tr>
<td width="50%">

### 🎵 Music playback
Play supported audio in Telegram group voice chats, with track search and stream handling.

### 📃 Queue management
Manage upcoming tracks and configure queue and playlist limits.

### 🎛️ Playback controls
Pause, resume, skip, inspect the player, and stop playback using bot commands.

</td>
<td width="50%">

### 🤖 Assistant clients
Use configured Telegram assistant sessions for voice-chat operations.

### 🔌 Media integrations
Repository modules include integrations for YouTube, Spotify, Apple Music, SoundCloud, Telegram, Resso, and Carbon.

### 🧩 Extra utilities
Help panels, group tools, admin functions, and optional API-backed features.

</td>
</tr>
</table>

<sub>Provider availability depends on upstream services, credentials, network conditions, and the current implementation.</sub>

## How it works

```mermaid
flowchart LR
    U([Telegram user]) -->|Play request| B[ NEXO bot ]
    B --> S[Search / resolve track]
    S --> A[Prepare audio stream]
    A --> V[Assistant joins voice chat]
    V --> P([Music playback])
    P --> Q{Playback action}
    Q -->|Next| S
    Q -->|Pause / Resume| P
    Q -->|Stop| X([Session ended])
```

## Technology

| Component | Technology |
|---|---|
| Language | Python |
| Telegram client | Kurigram |
| Voice chat | PyTgCalls / NTgCalls |
| Audio processing | FFmpeg |
| Database | MongoDB / Motor |
| Deployment | Linux VPS / Docker |

## Installation

### Requirements

- Ubuntu or Debian Linux server
- Python 3.12+
- Git and FFmpeg
- Telegram API ID and API hash
- Bot token from [@BotFather](https://t.me/BotFather)
- MongoDB connection URI
- Telegram assistant session string

### 1. Install system dependencies

```bash
sudo apt update
sudo apt install -y git ffmpeg python3 python3-venv python3-pip
```

Verify the tools:

```bash
python3 --version
ffmpeg -version
git --version
```

### 2. Clone NEXO MUSIC

```bash
git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
```

### 3. Create and activate a virtual environment

```bash
python3 -m venv venv
source venv/bin/activate
```

### 4. Install requirements

```bash
python -m pip install --upgrade pip setuptools wheel
pip install -r requirements.txt
```

## Configuration

Create your local environment file:

```bash
cp sample.env .env
nano .env
```

Add your own credentials:

```dotenv
API_ID=your_api_id
API_HASH=your_api_hash
OWNER_ID=your_numeric_user_id
BOT_TOKEN=your_bot_token
STRING_SESSION=your_assistant_session
MONGO_DB_URI=your_mongodb_uri
LOGGER_ID=your_log_chat_id

QUEUE_LIMIT=10
PLAYLIST_FETCH_LIMIT=10
```

### Core variables

| Variable | Description |
|---|---|
| `API_ID` / `API_HASH` | Telegram application credentials |
| `BOT_TOKEN` | Token from BotFather |
| `OWNER_ID` | Numeric Telegram user ID of the owner |
| `STRING_SESSION` | Assistant account session string |
| `MONGO_DB_URI` | MongoDB connection URI |
| `LOGGER_ID` | Optional log destination |
| `QUEUE_LIMIT` | Maximum queue size |
| `PLAYLIST_FETCH_LIMIT` | Maximum playlist fetch count |

See [`sample.env`](sample.env) for the full list of supported configuration variables. Optional integrations can be left unset when unused.

## Run NEXO

Activate the environment and start the bot:

```bash
source venv/bin/activate
bash start
```

The startup script checks the required Kurigram integration before launching NEXO.

Example terminal session (illustrative; actual output varies):

```console
$ bash start
Checking Telegram dependencies...
Starting NEXO MUSIC...
```

For direct debugging:

```bash
python -m nexo
```

## Deployment

### Docker

Build the image:

```bash
docker build -t nexo-music .
```

Run the container with your configured environment:

```bash
docker run -d \
  --name nexo-music \
  --restart unless-stopped \
  --env-file .env \
  nexo-music
```

View logs and container status:

```bash
docker ps
docker logs -f nexo-music
```

Stop or restart:

```bash
docker stop nexo-music
docker start nexo-music
```

### Ubuntu / Debian VPS

Follow the [installation](#installation) steps, configure `.env`, and run `bash start` from the project directory with the virtual environment activated.

## Bot commands

Open the live help panel with:

```text
/help
```

Common playback controls documented by the project:

| Command | Description |
|---|---|
| `/pause` | Pause the current stream |
| `/resume` | Resume playback |
| `/skip` | Skip the current track |
| `/end` | Stop playback and clear the queue |
| `/player` | View player information |
| `/queue` | View queued tracks |
| `/help` | Open the help menu |

Use the in-bot help panel for the complete command list, aliases, and permission requirements.

## Project structure

```text
nexo-music/
├── nexo/                 # Bot application and feature modules
├── strings/              # Language strings and help text
├── config.py             # Environment configuration
├── sample.env            # Configuration template
├── requirements.txt      # Python dependencies
├── Dockerfile            # Docker build instructions
└── start                 # Startup script
```

## Troubleshooting

<details>
<summary><strong>Python dependency or version errors</strong></summary>

Check the active interpreter and installed packages:

```bash
which python
python --version
python -m pip check
```

</details>

<details>
<summary><strong>FFmpeg is missing</strong></summary>

```bash
sudo apt install -y ffmpeg
ffmpeg -version
```

</details>

<details>
<summary><strong>Telegram authentication fails</strong></summary>

Check `API_ID`, `API_HASH`, `BOT_TOKEN`, and the assistant session. Make sure the values belong to the intended Telegram accounts.

</details>

<details>
<summary><strong>Voice chat does not connect</strong></summary>

Check assistant access to the group, required group permissions, and VPS network connectivity.

</details>

<details>
<summary><strong>MongoDB connection fails</strong></summary>

Verify the MongoDB URI, credentials, network access rules, and database availability.

</details>

## Security

- Never commit your `.env` file.
- Never publish bot tokens, session strings, API keys, or database credentials.
- Use private, access-controlled storage for backups and logs.
- Rotate credentials immediately if they are exposed.
- Use your own credentials for third-party services.

## Support

- **Community:** https://t.me/kiru_bots
- **Updates:** https://t.me/about_deadly_venom
- **Developer:** https://t.me/ll_deadly_venom_ll

## License

See [LICENSE](LICENSE) for license details.

---

<div align="center">

**NEXO MUSIC** · Made for Telegram voice chats.

</div>
