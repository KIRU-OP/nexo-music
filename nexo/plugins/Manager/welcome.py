import asyncio
import html
import logging
import os
import subprocess

from PIL import Image, ImageDraw, ImageFont
from pyrogram import enums, filters
from pyrogram.errors import TopicClosed
from pyrogram.types import (
    ChatMemberUpdated,
    InlineKeyboardButton,
    InlineKeyboardMarkup,
    Message,
)

from nexo import app
from nexo.mongo.welcomedb import bump, cool, is_on, set_state

LOGGER = logging.getLogger(__name__)

# ───────────────────────── PATHS ─────────────────────────
TEMPLATE_PATH = "nexo/assets/vivaan/welcome_template.mp4"   # animated 1280 x 720 template
FALLBACK_PIC = "nexo/assets/upic.png"
FONT_PATH = "nexo/assets/vivaan/Arimo.ttf"
DOWNLOAD_DIR = "downloads"

# ───────────────────────── BUTTONS ─────────────────────────
BTN_VIEW = "ᴠɪᴇᴡ ᴘʀᴏғɪʟᴇ"
BTN_ADD = "ᴀᴅᴅ ᴍᴇ ᴛᴏ ʏᴏᴜʀ ɢʀᴏᴜᴘ"

# ───────────────────────── CAPTION ─────────────────────────
CAPTION_TXT = """\
🦚 ᴡᴇʟᴄᴏᴍᴇ ᴛᴏ {chat_title}

👤 Nᴀᴍᴇ : {mention}
🆔 Iᴅ : {uid}
🔗 Usᴇʀɴᴀᴍᴇ : {uname}
👥 Mᴇᴍʙᴇʀs : {count}

✨ ᴡᴇ ᴀʀᴇ ɢʟᴀᴅ ᴛᴏ ʜᴀᴠᴇ ʏᴏᴜ ᴡɪᴛʜ ᴜs."""

# ───────────────────────── VIDEO LAYOUT (design size 1672 x 941) ─────────────────────────
# The overlay is drawn at design size, then scaled to the video size by ffmpeg.
CANVAS_SIZE = (1672, 941)
VIDEO_SIZE = (1280, 720)

# Avatar sits inside the gold ring of the template.
AVATAR_SIZE = 424
AVATAR_POS = (1070, 258)

# Each field: (text start x, baseline y).
TEXT_RIGHT_EDGE = 910
FIELDS = {
    "name": (332, 418),
    "id": (290, 552),
    "username": (384, 686),
}
TEXT_COLOR = (255, 255, 255)
FONT_START, FONT_MIN = 36, 22

# Max videos encoded at the same time (increase only on a strong server).
RENDER_LIMIT = asyncio.Semaphore(2)

# ───────────────────────── ANTI-SPAM SETTINGS ─────────────────────────
JOIN_THRESHOLD = 20     # joins inside TIME_WINDOW that count as a raid
TIME_WINDOW = 10        # seconds
COOL_MINUTES = 5        # base pause after a raid
WELCOME_LIMIT = 5       # welcome cards kept per chat

last_messages: dict[int, list] = {}


# ───────────────────────── HELPERS ─────────────────────────
def _cooldown_minutes(burst: int, threshold: int = JOIN_THRESHOLD, base: int = COOL_MINUTES) -> int:
    """Pause length grows with raid size, capped at 60 minutes."""
    if burst < threshold:
        return 0
    return min(60, base + (burst - threshold) * 2)


def _circle(img: Image.Image, size: int = AVATAR_SIZE) -> Image.Image:
    """Centre-crop to a square, resize and clip to a circle (no distortion)."""
    img = img.convert("RGBA")
    side = min(img.size)
    left, top = (img.width - side) // 2, (img.height - side) // 2
    img = img.crop((left, top, left + side, top + side)).resize((size, size), Image.LANCZOS)

    # Supersampled mask gives a smooth, anti-aliased edge.
    scale = 4
    mask = Image.new("L", (size * scale, size * scale), 0)
    ImageDraw.Draw(mask).ellipse((0, 0, size * scale - 1, size * scale - 1), fill=255)
    img.putalpha(mask.resize((size, size), Image.LANCZOS))
    return img


def _fit_text(draw: ImageDraw.ImageDraw, text: str, max_w: int) -> tuple[ImageFont.FreeTypeFont, str]:
    """Shrink the font to fit; if still too wide at the minimum size, truncate with an ellipsis."""
    for size in range(FONT_START, FONT_MIN - 1, -2):
        font = ImageFont.truetype(FONT_PATH, size)
        if draw.textlength(text, font=font) <= max_w:
            return font, text

    font = ImageFont.truetype(FONT_PATH, FONT_MIN)
    while len(text) > 1 and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return font, text + "…"


def build_video(avatar_path: str, first_name: str, uid: int, username: str, tag: str) -> str:
    """Put avatar + details on the animated template (blocking; run in a thread)."""
    import shutil

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    overlay_path = os.path.join(DOWNLOAD_DIR, f"overlay_{tag}.png")
    video_path = os.path.join(DOWNLOAD_DIR, f"welcome_{tag}.mp4")

    try:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            raise RuntimeError("FFmpeg executable was not found in PATH")

        template_path = os.path.abspath(TEMPLATE_PATH)
        avatar_path = os.path.abspath(avatar_path)

        if not os.path.isfile(template_path):
            raise FileNotFoundError(f"Welcome template not found: {template_path}")
        if not os.path.isfile(avatar_path):
            raise FileNotFoundError(f"Welcome avatar not found: {avatar_path}")
        if not os.path.isfile(FONT_PATH):
            raise FileNotFoundError(f"Welcome font not found: {os.path.abspath(FONT_PATH)}")

        overlay = Image.new("RGBA", CANVAS_SIZE, (0, 0, 0, 0))
        with Image.open(avatar_path) as src:
            avatar = _circle(src)

        overlay.paste(avatar, AVATAR_POS, avatar)
        draw = ImageDraw.Draw(overlay)

        values = {
            "name": first_name or "Member",
            "id": str(uid),
            "username": username or "No Username",
        }
        for key, value in values.items():
            x, y = FIELDS[key]
            font, fitted_value = _fit_text(draw, value, TEXT_RIGHT_EDGE - x)
            draw.text(
                (x, y),
                fitted_value,
                fill=TEXT_COLOR,
                font=font,
                anchor="ls",
            )

        overlay.save(overlay_path, format="PNG")

        width, height = VIDEO_SIZE
        command = [
            ffmpeg,
            "-hide_banner", "-y", "-loglevel", "error",
            "-filter_complex_threads", "1",
            "-i", template_path,
            "-loop", "1", "-framerate", "30", "-i", overlay_path,
            "-filter_complex",
            (
                f"[1:v]scale={width}:{height}:flags=lanczos[ov];"
                "[0:v][ov]overlay=0:0:shortest=1,"
                "format=yuv420p[out]"
            ),
            "-map", "[out]",
            "-an",
            "-c:v", "libx264",
            "-preset", "veryfast",
            "-crf", "23",
            "-threads", "2",
            "-pix_fmt", "yuv420p",
            "-movflags", "+faststart",
            "-shortest",
            video_path,
        ]

        result = subprocess.run(
            command,
            check=False,
            capture_output=True,
            text=True,
            timeout=120,
        )
        if result.returncode != 0:
            error = (result.stderr or result.stdout or "No FFmpeg diagnostics").strip()
            raise RuntimeError(
                f"FFmpeg exited with code {result.returncode}: {error[-4000:]}"
            )

        if not os.path.isfile(video_path) or os.path.getsize(video_path) == 0:
            raise RuntimeError("FFmpeg completed without producing a valid welcome video")

        return video_path

    except Exception:
        try:
            if os.path.exists(video_path):
                os.remove(video_path)
        except OSError:
            LOGGER.warning("Could not remove failed welcome video: %s", video_path)
        raise

    finally:
        try:
            if os.path.exists(overlay_path):
                os.remove(overlay_path)
        except OSError:
            LOGGER.warning("Could not remove welcome overlay: %s", overlay_path)


def _button(text: str, *, style: str | None = None, **kwargs) -> InlineKeyboardButton:
    """Inline button with an optional color: "primary" (blue), "success" (green), "danger" (red).

    Colored buttons (Bot API 9.4+) need a Pyrogram fork that accepts `style`.
    On a build without it, this quietly falls back to a normal button.
    """
    if style:
        try:
            return InlineKeyboardButton(text, style=style, **kwargs)
        except TypeError:
            pass
    return InlineKeyboardButton(text, **kwargs)


def build_caption(chat_title: str, user, username: str, count: int) -> str:
    """Fill CAPTION_TXT (HTML-safe)."""
    mention = f'<a href="tg://user?id={user.id}">{html.escape(user.first_name or "Member")}</a>'
    return CAPTION_TXT.format(
        chat_title=html.escape(chat_title or ""),
        mention=mention,
        uid=user.id,
        uname=html.escape(username),
        count=count,
    )


def build_keyboard(user_id: int, bot_username: str) -> InlineKeyboardMarkup:
    return InlineKeyboardMarkup([
        [_button(BTN_VIEW, style="primary", url=f"tg://openmessage?user_id={user_id}")],
        [_button(BTN_ADD, style="danger", url=f"https://t.me/{bot_username}?startgroup=true")],
    ])


async def _is_admin(client, m: Message) -> bool:
    """True for owners/admins, including anonymous admins posting as the group."""
    if m.sender_chat and m.sender_chat.id == m.chat.id:
        return True
    if not m.from_user:
        return False
    member = await client.get_chat_member(m.chat.id, m.from_user.id)
    return member.status in (enums.ChatMemberStatus.ADMINISTRATOR, enums.ChatMemberStatus.OWNER)


async def _bot_username(client) -> str:
    me = client.me or await client.get_me()
    return me.username


# ───────────────────────── /welcome COMMAND ─────────────────────────
@app.on_message(filters.command("welcome") & filters.group)
async def toggle(client, m: Message):
    usage = "**Usage:**\n⦿ /welcome [on|off]\n➤ Vivaan Special Welcome....."
    if len(m.command) != 2 or m.command[1].lower() not in ("on", "off"):
        return await m.reply_text(usage)

    if not await _is_admin(client, m):
        return await m.reply_text("**sᴏʀʀʏ ᴏɴʟʏ ᴀᴅᴍɪɴs ᴄᴀɴ ᴄʜᴀɴɢᴇ ᴡᴇʟᴄᴏᴍᴇ ɴᴏᴛɪғɪᴄᴀᴛɪᴏɴ sᴛᴀᴛᴜs!**")

    flag = m.command[1].lower()
    enabled = await is_on(m.chat.id)
    if flag == "on" and enabled:
        return await m.reply_text("**ᴡᴇʟᴄᴏᴍᴇ ɴᴏᴛɪғɪᴄᴀᴛɪᴏɴ ᴀʟʀᴇᴀᴅʏ ᴇɴᴀʙʟᴇᴅ!**")
    if flag == "off" and not enabled:
        return await m.reply_text("**ᴡᴇʟᴄᴏᴍᴇ ɴᴏᴛɪғɪᴄᴀᴛɪᴏɴ ᴀʟʀᴇᴀᴅʏ ᴅɪsᴀʙʟᴇᴅ!**")

    await set_state(m.chat.id, flag)
    state = "ᴇɴᴀʙʟᴇᴅ" if flag == "on" else "ᴅɪsᴀʙʟᴇᴅ"
    await m.reply_text(f"**{state} ᴡᴇʟᴄᴏᴍᴇ ɪɴ {m.chat.title}**")


# ───────────────────────── NEW MEMBER HANDLER ─────────────────────────
@app.on_chat_member_updated(filters.group, group=-3)
async def welcome(client, update: ChatMemberUpdated):
    old, new = update.old_chat_member, update.new_chat_member
    cid = update.chat.id

    # Only genuine joins: LEFT/BANNED/new -> MEMBER.
    if not (new and new.status == enums.ChatMemberStatus.MEMBER):
        return
    if old and old.status not in (enums.ChatMemberStatus.LEFT, enums.ChatMemberStatus.BANNED):
        return

    # Runs only when an admin has explicitly enabled /welcome (never auto-enabled).
    if not await is_on(cid):
        return

    # Raid protection.
    burst = await bump(cid, TIME_WINDOW)
    if burst >= JOIN_THRESHOLD:
        minutes = _cooldown_minutes(burst)
        await cool(cid, minutes)
        try:
            await client.send_message(
                cid,
                f"**ᴍᴀssɪᴠᴇ ᴊᴏɪɴ ᴅᴇᴛᴇᴄᴛᴇᴅ (x{burst}). "
                f"ᴡᴇʟᴄᴏᴍᴇ ᴍᴇssᴀɢᴇs ᴅɪsᴀʙʟᴇᴅ ғᴏʀ {minutes} ᴍɪɴᴜᴛᴇs.**",
            )
        except TopicClosed:
            pass
        return

    user = new.user
    tag = f"{abs(cid)}_{user.id}"   # unique per chat + user, so files never clash
    avatar = video = None
    try:
        # Profile photo with a safe fallback if missing or the download fails.
        avatar = FALLBACK_PIC
        if user.photo:
            try:
                avatar = await client.download_media(
                    user.photo.big_file_id, file_name=f"{DOWNLOAD_DIR}/pp_{tag}.png"
                ) or FALLBACK_PIC
            except Exception:
                avatar = FALLBACK_PIC

        username = f"@{user.username}" if user.username else "No Username"

        # Pillow and ffmpeg are blocking, so keep them off the event loop.
        async with RENDER_LIMIT:
            video = await asyncio.to_thread(
                build_video, avatar, user.first_name or "Member", user.id, username, tag
            )

        count = await client.get_chat_members_count(cid)
        bot_username = await _bot_username(client)

        # A silent MP4 sent as an animation auto-plays and loops in Telegram.
        sent = await client.send_animation(
            cid,
            video,
            caption=build_caption(update.chat.title, user, username, count),
            parse_mode=enums.ParseMode.HTML,
            reply_markup=build_keyboard(user.id, bot_username),
        )

        # Keep only the latest WELCOME_LIMIT cards in this chat.
        history = last_messages.setdefault(cid, [])
        history.append(sent)
        if len(history) > WELCOME_LIMIT:
            try:
                await history.pop(0).delete()
            except Exception:
                pass

    except TopicClosed:
        return
    except Exception:
        LOGGER.exception("Welcome video failed in chat %s", cid)
        # Video pipeline failed: fall back to a plain greeting.
        try:
            await client.send_message(cid, f"Welcome, {user.mention}!")
        except TopicClosed:
            return
    finally:
        # Remove temp files, never the bundled assets.
        for path in (avatar, video):
            if path and os.path.exists(path) and "nexo/assets" not in path:
                try:
                    os.remove(path)
                except OSError:
                    pass
