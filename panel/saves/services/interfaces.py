from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol, TypedDict


class WebDAVPreset(TypedDict):
    name: str
    label: str
    origin: str


@dataclass(frozen=True)
class CommandResult:
    ok: bool
    detail: str
    output: str = ""


class SnapshotStore(Protocol):
    def read(self, path: Path) -> bytes:
        ...

    def write(self, path: Path, data: bytes) -> bytes:
        ...
