from __future__ import annotations

import ctypes
import ctypes.util
import logging
import os
import selectors
import struct
import threading
import time
from pathlib import Path
from typing import Callable

from saves.services.parser import LUDUSAVI_HIDDEN_DIRS, is_ignored_file

logger = logging.getLogger(__name__)

# Linux inotify constants
IN_CLOSE_WRITE = 0x00000008
IN_MOVED_FROM = 0x00000040
IN_MOVED_TO = 0x00000080
IN_CREATE = 0x00000100
IN_DELETE = 0x00000200
IN_DELETE_SELF = 0x00000400
IN_MOVE_SELF = 0x00000800
IN_Q_OVERFLOW = 0x00004000
IN_ISDIR = 0x40000000
IN_NONBLOCK = 0o0004000
IN_CLOEXEC = 0o2000000

WATCH_MASK = (
    IN_CLOSE_WRITE
    | IN_MOVED_FROM
    | IN_MOVED_TO
    | IN_CREATE
    | IN_DELETE
    | IN_DELETE_SELF
    | IN_MOVE_SELF
)
EVENT_HEADER_STRUCT = struct.Struct("iIII")


class InotifyUnavailableError(RuntimeError):
    """Levantada quando inotify não está disponível no sistema operacional."""


class InotifyTreeWatcher:
    """Monitor recursivo de diretório baseado em inotify nativo do Linux (sem dependências externas)."""

    def __init__(self, root: Path):
        self.root = root.resolve()
        self._libc = self._load_libc()
        self._fd = self._libc.inotify_init1(IN_NONBLOCK | IN_CLOEXEC)
        if self._fd < 0:
            err = ctypes.get_errno()
            raise InotifyUnavailableError(
                f"inotify_init1 falhou (errno={err}): {os.strerror(err)}"
            )
        self._wd_to_path: dict[int, Path] = {}
        self._path_to_wd: dict[Path, int] = {}
        self._selector = selectors.DefaultSelector()
        self._selector.register(self._fd, selectors.EVENT_READ)
        self.overflowed = False
        self._add_tree(self.root)

    @staticmethod
    def _load_libc():
        lib_name = ctypes.util.find_library("c") or "libc.so.6"
        try:
            libc = ctypes.CDLL(lib_name, use_errno=True)
        except OSError as exc:
            raise InotifyUnavailableError(f"libc indisponível: {exc}") from exc
        if not hasattr(libc, "inotify_init1") or not hasattr(libc, "inotify_add_watch"):
            raise InotifyUnavailableError("Syscalls inotify ausentes na libc.")
        libc.inotify_init1.argtypes = [ctypes.c_int]
        libc.inotify_init1.restype = ctypes.c_int
        libc.inotify_add_watch.argtypes = [
            ctypes.c_int,
            ctypes.c_char_p,
            ctypes.c_uint32,
        ]
        libc.inotify_add_watch.restype = ctypes.c_int
        libc.inotify_rm_watch.argtypes = [ctypes.c_int, ctypes.c_int]
        libc.inotify_rm_watch.restype = ctypes.c_int
        return libc

    def _add_watch(self, directory: Path) -> None:
        resolved = directory.resolve()
        if resolved in self._path_to_wd or not resolved.is_dir():
            return
        wd = self._libc.inotify_add_watch(
            self._fd, os.fsencode(str(resolved)), WATCH_MASK
        )
        if wd < 0:
            err = ctypes.get_errno()
            logger.warning(
                "Não foi possível observar %s via inotify (errno=%s: %s)",
                resolved,
                err,
                os.strerror(err),
            )
            return
        self._wd_to_path[wd] = resolved
        self._path_to_wd[resolved] = wd

    def _is_watched_hidden_dir(name: str) -> bool:
        low = name.lower()
        return low == ".memcard-conflicts" or low in LUDUSAVI_HIDDEN_DIRS

    def _add_tree(self, base: Path) -> None:
        if not base.is_dir():
            return
        self._add_watch(base)
        for dirpath, dirnames, _ in os.walk(base):
            dirnames[:] = sorted(
                d
                for d in dirnames
                if not d.startswith(".") or self._is_watched_hidden_dir(d)
            )
            for dname in dirnames:
                self._add_watch(Path(dirpath) / dname)

    def _remove_tree_watches(self, target_dir: Path) -> None:
        resolved = target_dir.resolve(strict=False)
        stale_wds = [
            wd
            for wd, path in self._wd_to_path.items()
            if path == resolved or resolved in path.parents
        ]
        for wd in stale_wds:
            self._remove_watch(wd)

    def _remove_watch(self, wd: int) -> None:
        path = self._wd_to_path.pop(wd, None)
        if path is not None:
            self._path_to_wd.pop(path, None)
        try:
            self._libc.inotify_rm_watch(self._fd, wd)
        except Exception:
            pass

    @property
    def watch_count(self) -> int:
        return len(self._wd_to_path)

    def poll_events(self, timeout: float) -> list[str]:
        """Aguarda eventos por até `timeout` segundos e retorna caminhos relativos relevantes."""
        events = self._selector.select(timeout=max(0.0, timeout))
        if not events:
            return []

        raw = bytearray()
        while True:
            try:
                chunk = os.read(self._fd, 65536)
                if not chunk:
                    break
                raw.extend(chunk)
            except BlockingIOError:
                break

        changed_paths: list[str] = []
        offset = 0
        total = len(raw)
        while offset + EVENT_HEADER_STRUCT.size <= total:
            wd, mask, _cookie, length = EVENT_HEADER_STRUCT.unpack_from(raw, offset)
            offset += EVENT_HEADER_STRUCT.size
            name_bytes = bytes(raw[offset : offset + length]).rstrip(b"\x00")
            offset += length

            if mask & IN_Q_OVERFLOW or wd == -1:
                logger.warning("Fila inotify estourou (IN_Q_OVERFLOW); agendando varredura completa.")
                self.overflowed = True
                changed_paths.append("*")
                continue

            base_dir = self._wd_to_path.get(wd)
            if mask & (IN_DELETE_SELF | IN_MOVE_SELF):
                removed_path = base_dir
                self._remove_watch(wd)
                if removed_path == self.root and self.root.is_dir():
                    self._add_tree(self.root)
                    changed_paths.append("*")
                continue
            if base_dir is None:
                continue

            name = os.fsdecode(name_bytes) if name_bytes else ""
            if not name:
                continue
            if name.startswith(".") and not self._is_watched_hidden_dir(name):
                continue

            full_path = base_dir / name
            if mask & IN_ISDIR:
                if mask & (IN_CREATE | IN_MOVED_TO):
                    self._add_tree(full_path)
                    try:
                        rel_dir = full_path.relative_to(self.root).as_posix()
                        changed_paths.append(rel_dir)
                    except ValueError:
                        pass
                elif mask & (IN_DELETE | IN_MOVED_FROM):
                    self._remove_tree_watches(full_path)
                    try:
                        rel_dir = full_path.relative_to(self.root).as_posix()
                        changed_paths.append(rel_dir)
                    except ValueError:
                        pass
                continue

            # Ignora IN_CREATE de arquivo comum; espera IN_CLOSE_WRITE / IN_MOVED_TO / IN_DELETE
            if not (mask & (IN_CLOSE_WRITE | IN_MOVED_TO | IN_MOVED_FROM | IN_DELETE)):
                continue

            try:
                rel_posix = full_path.relative_to(self.root).as_posix()
            except ValueError:
                continue
            if is_ignored_file(rel_posix):
                continue
            changed_paths.append(rel_posix)

        return changed_paths

    def close(self) -> None:
        try:
            self._selector.close()
        except Exception:
            pass
        if self._fd >= 0:
            try:
                os.close(self._fd)
            except OSError:
                pass
            self._fd = -1
        self._wd_to_path.clear()
        self._path_to_wd.clear()

    def __enter__(self) -> "InotifyTreeWatcher":
        return self

    def __exit__(self, exc_type, exc, tb) -> None:
        self.close()


def watch_saves_loop(
    root: Path,
    *,
    on_change: Callable[[list[str]], None],
    on_periodic: Callable[[], None],
    debounce_seconds: float = 5.0,
    periodic_interval: float = 300.0,
    stop_event: threading.Event | None = None,
) -> None:
    """Loop contínuo que combina eventos inotify (com debounce) + varredura periódica."""
    stop = stop_event or threading.Event()
    debounce = max(0.1, float(debounce_seconds))
    interval = max(1.0, float(periodic_interval))

    watcher: InotifyTreeWatcher | None = None
    try:
        watcher = InotifyTreeWatcher(root)
        logger.info(
            "Monitoramento em tempo real (inotify) ativo em %s (%d pasta(s), debounce=%.1fs, fallback=%.0fs).",
            root,
            watcher.watch_count,
            debounce,
            interval,
        )
    except InotifyUnavailableError as exc:
        logger.warning(
            "inotify indisponível (%s). Usando apenas polling a cada %.0fs.",
            exc,
            interval,
        )

    last_periodic = time.monotonic()
    pending_paths: list[str] = []
    pending_since: float | None = None

    try:
        while not stop.is_set():
            now = time.monotonic()
            next_periodic_in = max(0.0, interval - (now - last_periodic))

            if watcher is None:
                stop.wait(timeout=min(1.0, next_periodic_in))
                if stop.is_set():
                    break
                if time.monotonic() - last_periodic >= interval:
                    on_periodic()
                    last_periodic = time.monotonic()
                continue

            if pending_since is not None:
                debounce_left = max(0.0, debounce - (now - pending_since))
                poll_timeout = min(0.5, debounce_left, next_periodic_in)
            else:
                poll_timeout = min(1.0, next_periodic_in)

            events = watcher.poll_events(timeout=poll_timeout)
            if events:
                pending_paths.extend(events)
                pending_since = time.monotonic()

            now = time.monotonic()
            if pending_since is not None and (now - pending_since) >= debounce:
                batch = sorted(set(pending_paths))
                pending_paths.clear()
                pending_since = None
                try:
                    on_change(batch)
                except Exception:
                    logger.exception("Erro ao processar lote inotify (%d item(ns))", len(batch))

            if (now - last_periodic) >= interval:
                pending_paths.clear()
                pending_since = None
                try:
                    on_periodic()
                except Exception:
                    logger.exception("Erro na varredura periódica de manutenção")
                last_periodic = time.monotonic()
    finally:
        if watcher is not None:
            watcher.close()
