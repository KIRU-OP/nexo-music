<!-- NEXO MUSIC | Official documentation -->

<div align="center">

<img src="https://readme-typing-svg.demolab.com?font=JetBrains+Mono&weight=700&size=27&pause=900&color=7C3AED&center=true&vCenter=true&width=650&lines=NEXO+MUSIC;Telegram+Voice+Chat+Music+Bot" alt="NEXO MUSIC" />

<p><strong>A self-hosted Telegram music bot for group voice chats.</strong></p>

<p>
  <a href="https://github.com/KIRU-OP/nexo-music/stargazers"><img src="https://img.shields.io/github/stars/KIRU-OP/nexo-music?style=for-the-badge&logo=github" alt="Stars"></a>
  <a href="https://github.com/KIRU-OP/nexo-music/network/members"><img src="https://img.shields.io/github/forks/KIRU-OP/nexo-music?style=for-the-badge&logo=github" alt="Forks"></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/KIRU-OP/nexo-music?style=for-the-badge" alt="License"></a>
</p>

[Features](#features) · [Installation](#installation) · [Configuration](#configuration) · [Commands](#commands) · [Deployment](#deployment)

</div>

---

## Overview

NEXO MUSIC is a Python-based Telegram bot designed for music playback in group voice chats. It combines media search, playback controls, queue management, assistant sessions, and optional utilities in one self-hosted application.

## Features

- Audio and video playback in Telegram group voice chats
- Media search and supported provider integrations
- Queue management and interactive player controls
- Assistant account support
- Group settings and utility commands
- Optional integrations configurable through environment variables

*Available services depend on configuration and third-party provider availability.*

## Requirements

- Ubuntu/Debian or a compatible Linux environment
- Python 3.12
- Git and FFmpeg
- Telegram API credentials and bot token
- Assistant session string
- MongoDB database

## Installation

Install system dependencies:

```bash
sudo apt update
sudo apt install -y git ffmpeg python3.12 python3.12-venv
```

Clone the repository and install Python requirements:

```bash
git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
python3.12 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Configuration

Create your environment file:

```bash
cp sample.env .env
nano .env
```

Add your own credentials:

```dotenv
API_ID=your_api_id
API_HASH=your_api_hash
BOT_TOKEN=your_bot_token
OWNER_ID=your_telegram_user_id
STRING_SESSION=your_assistant_session
MONGO_DB_URI=your_mongodb_uri
LOGGER_ID=your_log_chat_id
```

At least one assistant session is required. Optional settings and integrations are documented in `sample.env`.

## Start

```bash
bash start
```

Or run the application directly:

```bash
python -m nexo
```

## Commands

| Command | Purpose |
|---|---|
| `/play` | Play music |
| `/vplay` | Play video |
| `/queue` | View the queue |
| `/player` | Open player controls |
| `/pause` · `/resume` | Control playback |
| `/skip` · `/end` | Skip or stop playback |
| `/help` | View available commands |

Use `/help` in the running bot for the complete command list, aliases, and permission requirements.

## Deployment

**Docker**

```bash
docker build -t nexo-music .
docker run -d --name nexo-music --restart unless-stopped --env-file .env nexo-music
```

### Ubuntu / Debian VPS setup

Run each step in order after connecting to your VPS over SSH.

**1. Update system packages**

```bash
sudo apt update && sudo apt upgrade -y
```

**2. Install required packages**

```bash
sudo apt install -y git ffmpeg python3 python3-venv python3-pip
```

**3. Clone NEXO MUSIC**

```bash
git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
```

**4. Create and activate a virtual environment**

```bash
python3 -m venv venv
source venv/bin/activate
```

**5. Install project dependencies**

```bash
python -m pip install --upgrade pip setuptools wheel
python -m pip install -r requirements.txt
```

**6. Create the configuration file**

```bash
cp sample.env .env
nano .env
```

Fill in the required Telegram, assistant-session, and MongoDB values, then save the file. Keep these credentials private.

**7. Start the bot**

```bash
bash start
```

Keep the process running in your VPS session or configure a service manager to manage it. For startup errors, check the terminal output and the [Troubleshooting](#troubleshooting) guidance if available.

**Note:** Use a Python version supported by the current project dependencies. The repository Dockerfile is based on Python 3.12; check dependency compatibility before choosing a different interpreter.

## Project structure

```text
nexo-music/
├── nexo/           # Application, plugins, platforms and utilities
├── strings/        # Text and language resources
├── config.py       # Runtime configuration
├── sample.env      # Environment template
├── requirements.txt
├── Dockerfile
├── start
└── LICENSE
```

## Security

- Never publish your `.env`, bot token, session string, or API keys.
- Do not commit private logs or credentials.
- Restrict access to your server and database.
- Redact sensitive information before sharing error logs.

## Contributing

Contributions are welcome. Keep pull requests focused, test changes before submitting, and document any new configuration requirements. Never include secrets or private user data.

## Links

- [Community](https://t.me/kiru_bots)
- [Updates](https://t.me/about_deadly_venom)
- [Report an issue](https://github.com/KIRU-OP/nexo-music/issues)

## License

Distributed under the MIT License. See [LICENSE](LICENSE) for details.

---

<div align="center">

**NEXO MUSIC** · Telegram Voice Chat Music Bot

</div>
