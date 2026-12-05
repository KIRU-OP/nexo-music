import os
from ..logging import LOGGER

BASE_DIR = os.getcwd()
DOWNLOAD_DIR = os.path.join(BASE_DIR, "downloads")
COUPLE_DIR = os.path.join(BASE_DIR, "couples")
CACHE_DIR = os.path.join(BASE_DIR, "cache")


def _cleanup_stale_partial_downloads() -> None:
    removed = 0
    removed_bytes = 0
    try:
        entries = os.listdir(DOWNLOAD_DIR)
    except FileNotFoundError:
        return

    for name in entries:
        if not name.endswith(".downloading"):
            continue
        path = os.path.join(DOWNLOAD_DIR, name)
        if not os.path.isfile(path):
            continue
        try:
            removed_bytes += os.path.getsize(path)
            os.remove(path)
            removed += 1
        except OSError:
            continue

    if removed:
        LOGGER(__name__).info(
            "Removed %s stale partial download files (%s bytes).",
            removed,
            removed_bytes,
        )


def _cache_limit_bytes() -> int:
    try:
        limit_mb = int(os.getenv("NEXO_CACHE_MAX_MB", "64"))
    except (TypeError, ValueError):
        limit_mb = 64
    return max(16, limit_mb) * 1024 * 1024


def prune_cache_dir(protected_paths=()) -> int:
    """Keep generated cache files within a small, configurable disk budget."""
    os.makedirs(CACHE_DIR, exist_ok=True)
    protected = {os.path.abspath(str(path)) for path in protected_paths if path}
    entries = []
    total_bytes = 0

    for root, dirs, files in os.walk(CACHE_DIR):
        dirs[:] = [name for name in dirs if not os.path.islink(os.path.join(root, name))]
        for name in files:
            path = os.path.join(root, name)
            try:
                if os.path.islink(path):
                    continue
                stat = os.stat(path)
            except OSError:
                continue
            total_bytes += stat.st_size
            entries.append((stat.st_mtime, stat.st_size, path))

    limit_bytes = _cache_limit_bytes()
    removed_files = 0
    removed_bytes = 0
    for _, size, path in sorted(entries):
        if total_bytes <= limit_bytes:
            break
        if os.path.abspath(path) in protected or os.path.basename(path).startswith("thumb_"):
            continue
        try:
            os.remove(path)
        except OSError:
            continue
        total_bytes -= size
        removed_files += 1
        removed_bytes += size

    if removed_files:
        LOGGER(__name__).info(
            "Cache cleanup removed %s file(s) (%s bytes); cache limit=%s MB.",
            removed_files,
            removed_bytes,
            limit_bytes // (1024 * 1024),
        )
    return removed_bytes


def dirr():
    for file in os.listdir():
        if file.lower().endswith((".jpg", ".jpeg", ".png")):
            os.remove(file)

    os.makedirs(DOWNLOAD_DIR, exist_ok=True)
    os.makedirs(CACHE_DIR, exist_ok=True)
    os.makedirs(COUPLE_DIR, exist_ok=True)
    _cleanup_stale_partial_downloads()
    prune_cache_dir()

    LOGGER(__name__).info("Directories Updated.")
