<!-- NEXO MUSIC | Project Documentation -->

<div align="center">

<img src="https://capsule-render.vercel.app/api?type=waving&height=190&color=0:0F172A,50:312E81,100:6D28D9&text=NEXO%20MUSIC&fontColor=FFFFFF&fontSize=48&fontAlignY=38&desc=Telegram%20Group%20Voice%20Chat%20Music%20Bot&descAlignY=59&descSize=16" width="100%" alt="NEXO MUSIC" />

<p>
  <strong>A self-hosted music bot built for Telegram group voice chats.</strong><br/>
  Search, stream and manage playback with an interactive player.
</p>

<p>
  <a href="https://github.com/KIRU-OP/nexo-music/stargazers"><img src="https://img.shields.io/github/stars/KIRU-OP/nexo-music?style=for-the-badge&logo=github&label=STARS&color=7C3AED" alt="GitHub stars"/></a>
  <a href="https://github.com/KIRU-OP/nexo-music/network/members"><img src="https://img.shields.io/github/forks/KIRU-OP/nexo-music?style=for-the-badge&logo=github&label=FORKS&color=4F46E5" alt="GitHub forks"/></a>
  <a href="LICENSE"><img src="https://img.shields.io/github/license/KIRU-OP/nexo-music?style=for-the-badge&label=LICENSE&color=0F766E" alt="License"/></a>
  <a href="https://github.com/KIRU-OP/nexo-music/commits/master"><img src="https://img.shields.io/github/last-commit/KIRU-OP/nexo-music/master?style=for-the-badge&label=UPDATED&color=334155" alt="Last commit"/></a>
</p>

<p>
  <a href="#overview">Overview</a> ·
  <a href="#features">Features</a> ·
  <a href="#installation">Installation</a> ·
  <a href="#configuration">Configuration</a> ·
  <a href="#deployment">Deployment</a>
</p>

</div>

---

## Overview

**NEXO MUSIC** is an open-source Telegram bot designed to bring music playback to group voice chats. It combines media search, streaming, queue handling and in-chat controls in one self-hosted application.

The project is intended for users who want to deploy and manage their own Telegram music bot on a VPS or compatible server.

## Features

| Feature | Description |
| :--- | :--- |
| **Voice Chat Playback** | Play audio in Telegram group voice chats. |
| **Media Search** | Find tracks and start playback from supported sources. |
| **Queue Management** | Add tracks and manage the playback queue. |
| **Interactive Controls** | Control playback through Telegram buttons and commands. |
| **Assistant Accounts** | Connect assistant sessions for voice chat operations. |
| **Bot Utilities** | Access additional tools and status information through the bot. |

## Technology

<p>
  <img src="https://img.shields.io/badge/Python-0F172A?style=flat-square&logo=python&logoColor=3776AB" alt="Python"/>
  <img src="https://img.shields.io/badge/Pyrogram-0F172A?style=flat-square&logo=telegram&logoColor=26A5E4" alt="Telegram"/>
  <img src="https://img.shields.io/badge/PyTgCalls-0F172A?style=flat-square&logo=webrtc&logoColor=FFFFFF" alt="PyTgCalls"/>
  <img src="https://img.shields.io/badge/MongoDB-0F172A?style=flat-square&logo=mongodb&logoColor=47A248" alt="MongoDB"/>
  <img src="https://img.shields.io/badge/FFmpeg-0F172A?style=flat-square&logo=ffmpeg&logoColor=007808" alt="FFmpeg"/>
</p>

## Requirements

- Ubuntu or Debian VPS (or a compatible Linux environment)
- Python 3.12
- Git and FFmpeg
- Telegram API ID and API hash
- Telegram bot token
- Assistant account session string
- MongoDB connection URI

## Installation

### 1. Install system packages

```bash
sudo apt update
sudo apt install -y git ffmpeg python3.12 python3.12-venv python3-pip
```

### 2. Clone the repository

```bash
git clone https://github.com/KIRU-OP/nexo-music.git
cd nexo-music
```

### 3. Create the virtual environment

```bash
python3.12 -m venv venv
source venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -r requirements.txt
```

## Configuration

Create your environment file from the supplied template:

```bash
cp sample.env .env
nano .env
```

Add the required credentials:

```dotenv
API_ID=your_api_id
API_HASH=your_api_hash
BOT_TOKEN=your_bot_token
OWNER_ID=your_telegram_user_id
LOGGER_ID=your_log_chat_id
STRING_SESSION=your_assistant_session
MONGO_DB_URI=your_mongodb_connection_uri
```

Refer to **`sample.env`** for the complete list of supported settings and optional integrations.

> **Security:** Never publish your bot token, API credentials, assistant session or database URI. Keep your `.env` file private.

## Deployment

After completing the installation and configuration steps, start NEXO MUSIC:

```bash
bash start
```

Keep the process running on your server. Check the terminal output for startup errors and verify that the bot responds in Telegram.

### Docker

A Dockerfile is included in the repository. Build the image and run the container:

```bash
docker build -t nexo-music .
docker run -d \
  --name nexo-music \
  --restart unless-stopped \
  --env-file .env \
  nexo-music
```

## Usage

Open your bot in Telegram and use:

```
/start
/help
```

Use **`/help`** to view the commands and controls available in your current deployment.

## Project Links

<p>
  <a href="https://github.com/KIRU-OP/nexo-music">Repository</a> ·
  <a href="https://github.com/KIRU-OP/nexo-music/issues">Issues</a> ·
  <a href="https://t.me/kiru_bots">Community</a> ·
  <a href="https://t.me/about_deadly_venom">Updates</a>
</p>

## License

Distributed under the **MIT License**. See the [LICENSE](LICENSE) file for details.

---

<div align="center">

<sub>Built for Telegram communities · Maintained by <a href="https://github.com/KIRU-OP">KIRU-OP</a></sub>

<img src="https://capsule-render.vercel.app/api?type=waving&section=footer&height=100&color=0:6D28D9,50:312E81,100:0F172A" width="100%" alt=""/>

</div>
