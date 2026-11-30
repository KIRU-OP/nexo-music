from kirugram.compat.pytgcalls import install as _install_pytgcalls_compat

if not _install_pytgcalls_compat():
    raise RuntimeError(
        "Could not initialize PyTgCalls compatibility for Kirugram. "
        "Check the installed Kirugram and PyTgCalls versions."
    )

del _install_pytgcalls_compat

from nexo.core.bot import JARVIS
from nexo.core.dir import dirr
from nexo.core.git import git
from nexo.core.runtime_patches import apply_runtime_patches
from nexo.core.userbot import Userbot
from nexo.misc import dbb, heroku
from nexo.security import drop_sensitive_env_vars

from .logging import LOGGER

dirr()
git()
dbb()
heroku()
apply_runtime_patches()

app = JARVIS()
userbot = Userbot()


from .platforms import *

Apple = AppleAPI()
Carbon = CarbonAPI()
SoundCloud = SoundAPI()
Spotify = SpotifyAPI()
Resso = RessoAPI()
Telegram = TeleAPI()
YouTube = YouTubeAPI()

_removed_sensitive_env = drop_sensitive_env_vars()
if _removed_sensitive_env:
    LOGGER(__name__).info(
        "Security hardening active: stripped %s sensitive env vars from process environment.",
        len(_removed_sensitive_env),
    )
