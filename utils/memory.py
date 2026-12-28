"""Hand memory that image rendering freed back to the operating system."""

import ctypes
import gc
import sys
import time

_libc = ctypes.CDLL("libc.so.6") if sys.platform.startswith("linux") else None


def _memory_status() -> dict[str, int]:
    """Resident memory in MB, split into program data and mapped files."""
    values = {}
    with open("/proc/self/status", encoding="ascii") as status:
        for line in status:
            name, _, rest = line.partition(":")
            if name in ("RssAnon", "RssFile"):
                values[name] = int(rest.split()[0]) // 1024
    return values


def _cgroup_memory() -> dict[str, int]:
    """What the container is charged for: program data versus page cache, in MB."""
    try:
        with open("/sys/fs/cgroup/memory.stat", encoding="ascii") as stat:
            return {
                name: int(value) // 1_048_576
                for name, value in (line.split() for line in stat)
                if name in ("anon", "file")
            }
    except OSError:
        return {}


_last_report = 0.0


def trim_memory(log_threshold_mb: int = 10) -> None:
    global _last_report
    if _libc is None:
        return
    before = _memory_status()
    gc.collect()
    _libc.malloc_trim(0)
    after = _memory_status()
    if before.get("RssAnon", 0) - after.get("RssAnon", 0) >= log_threshold_mb:
        print(f"[memory] trimmed {before} -> {after} (MB)", flush=True)
    if time.monotonic() - _last_report >= 1800:
        _last_report = time.monotonic()
        print(f"[memory] process {after} container {_cgroup_memory()} (MB)", flush=True)
