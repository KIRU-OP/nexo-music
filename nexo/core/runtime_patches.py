import asyncio
import inspect
import re
from typing import Any, Dict, List, Optional, Set

from ntgcalls import FFmpegError
from pytgcalls import ffmpeg as pytgcalls_ffmpeg
from pytgcalls.types import Cache as PytgCallsCache


_PATCHES_APPLIED = False
_SUPPORTED_FLAGS: Dict[str, Set[str]] = {}
_SUPPORTED_FLAGS_LOCKS: Dict[str, asyncio.Lock] = {}


async def _terminate_and_reap(proc: asyncio.subprocess.Process, communicate_task: "asyncio.Task[tuple[bytes, bytes]]") -> None:
    """Stop a subprocess and always finish its communicate task."""
    if proc.returncode is None:
        try:
            proc.terminate()
        except ProcessLookupError:
            pass

    try:
        await asyncio.wait_for(asyncio.shield(communicate_task), timeout=3)
    except asyncio.TimeoutError:
        if proc.returncode is None:
            try:
                proc.kill()
            except ProcessLookupError:
                pass
        await asyncio.shield(communicate_task)


async def _communicate_with_timeout(
    proc: asyncio.subprocess.Process,
    timeout: float,
) -> tuple[bytes, bytes]:
    """Communicate without abandoning a child on timeout or cancellation."""
    task = asyncio.create_task(proc.communicate())
    try:
        return await asyncio.wait_for(asyncio.shield(task), timeout=timeout)
    except BaseException:
        cleanup_task = asyncio.create_task(_terminate_and_reap(proc, task))
        try:
            await asyncio.shield(cleanup_task)
        except asyncio.CancelledError:
            # The cleanup task remains scheduled and owns the process/task refs.
            pass
        raise


async def _get_supported_flags(executable: str) -> Set[str]:
    cached = _SUPPORTED_FLAGS.get(executable)
    if cached is not None:
        return cached

    lock = _SUPPORTED_FLAGS_LOCKS.setdefault(executable, asyncio.Lock())
    async with lock:
        cached = _SUPPORTED_FLAGS.get(executable)
        if cached is not None:
            return cached

        try:
            proc = await asyncio.create_subprocess_exec(
                executable,
                "-h",
                "full",
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except FileNotFoundError as exc:
            raise FFmpegError(f"{executable} not installed") from exc

        stdout, _ = await _communicate_with_timeout(proc, timeout=20)

        supported = set(re.findall(r"(?m)^ *(-\w+).*?\s+", stdout.decode("utf-8")))
        supported.add("-i")
        _SUPPORTED_FLAGS[executable] = supported
        return supported


async def cached_cleanup_commands(
    commands: List[str],
    process_name: Optional[str] = None,
    blacklist: Optional[List[str]] = None,
) -> List[str]:
    if not commands:
        return commands

    supported = await _get_supported_flags(process_name or commands[0])
    blocked = set(blacklist or [])
    new_commands = []
    ignore_next = False

    for value in commands:
        if len(value) > 0:
            if value[0] == "-":
                ignore_next = value not in supported or value in blocked

            if not ignore_next:
                new_commands.append(value)
            elif value[0] != "-":
                ignore_next = False

    return new_commands


def patch_pytgcalls_cache_put() -> None:
    put = getattr(PytgCallsCache, "put", None)
    if not callable(put):
        return

    try:
        params = inspect.signature(put).parameters
    except (TypeError, ValueError):
        params = {}

    if len(params) >= 4:
        return

    original_put = put

    def compatible_put(self, chat_id: int, data: Any, persistent: bool = False) -> None:
        result = original_put(self, chat_id, data)
        if persistent:
            try:
                entry = getattr(self, "_store", {}).get(chat_id)
                if entry is not None and hasattr(entry, "time"):
                    entry.time = 0
            except Exception:
                pass
        return result

    PytgCallsCache.put = compatible_put


def apply_runtime_patches() -> None:
    global _PATCHES_APPLIED
    if _PATCHES_APPLIED:
        return

    pytgcalls_ffmpeg.cleanup_commands = cached_cleanup_commands
    patch_pytgcalls_cache_put()
    _PATCHES_APPLIED = True
