"""Durable application state.

Three properties matter more than anything else here, because losing a
presenter's script minutes before they go live is unacceptable:

1. **Atomic writes.** Data is written to a sibling temp file, flushed to the
   platter, then moved into place with :func:`os.replace`. A crash mid-save
   leaves either the old file or the new one, never a truncated one and never
   none.
2. **A backup generation.** The previous good state is kept as ``.bak`` and
   used automatically if the primary file is unreadable.
3. **Loud failure.** When both copies are unusable the loader says so via
   :attr:`LoadResult.problem` instead of silently returning empty state. The
   file that could not be read is set aside as ``.damaged`` by the next save
   instead of being overwritten or rotated over a good backup.
"""

from __future__ import annotations

import contextlib
import json
import math
import os
import shutil
import tempfile
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime, timezone
from enum import Enum
from pathlib import Path
from typing import Any, TypeVar

from ..core.settings import RehearsalRun, ScriptSlot, Settings
from . import paths

T = TypeVar("T")

SCHEMA_VERSION = 2

#: A saved script larger than this is almost certainly a mistake; refuse to
#: grow the state file without bound.
MAX_SLOT_CHARS = 4_000_000
MAX_SLOTS = 200
MAX_RECENT_FILES = 12
MAX_REHEARSALS = 20


class LoadProblem(Enum):
    """Why a load did not return the primary file's contents."""

    NONE = "none"
    MISSING = "missing"
    RECOVERED_FROM_BACKUP = "recovered_from_backup"
    CORRUPT = "corrupt"
    UNREADABLE = "unreadable"


def _utc_now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


@dataclass
class AppData:
    """Everything that survives a restart."""

    settings: Settings = field(default_factory=Settings)
    slots: dict[str, ScriptSlot] = field(default_factory=dict)
    last_text: str = ""
    recent_files: list[str] = field(default_factory=list)
    rehearsals: list[RehearsalRun] = field(default_factory=list)
    #: The file on disk could not be read, so :func:`save` must not replace it.
    set_original_aside: bool = field(default=False, compare=False)

    # ── Slot helpers ──────────────────────────────────────────────────────────
    def save_slot(self, name: str, text: str) -> bool:
        """Store ``text`` under ``name``. Returns False if it was rejected."""
        name = name.strip()
        if not name or len(text) > MAX_SLOT_CHARS:
            return False
        if name not in self.slots and len(self.slots) >= MAX_SLOTS:
            return False
        self.slots[name] = ScriptSlot(name=name, text=text, updated_at=_utc_now())
        return True

    def delete_slot(self, name: str) -> bool:
        return self.slots.pop(name, None) is not None

    def remember_file(self, path: str) -> None:
        """Push ``path`` to the front of the recent-files list."""
        self.recent_files = [path] + [p for p in self.recent_files if p != path]
        del self.recent_files[MAX_RECENT_FILES:]

    def add_rehearsal(self, run: RehearsalRun) -> None:
        self.rehearsals.insert(0, run)
        del self.rehearsals[MAX_REHEARSALS:]

    # ── Serialisation ─────────────────────────────────────────────────────────
    def to_dict(self) -> dict[str, Any]:
        return {
            "version": SCHEMA_VERSION,
            "saved_at": _utc_now(),
            "settings": self.settings.to_dict(),
            "slots": {
                name: {"text": slot.text, "updated_at": slot.updated_at}
                for name, slot in self.slots.items()
            },
            "last_text": self.last_text,
            "recent_files": list(self.recent_files),
            "rehearsals": [
                {
                    "finished_at": r.finished_at,
                    "duration_seconds": r.duration_seconds,
                    "word_count": r.word_count,
                    "chapter_seconds": [list(pair) for pair in r.chapter_seconds],
                }
                for r in self.rehearsals
            ],
        }

    @classmethod
    def from_dict(cls, data: Any) -> AppData:
        """Rebuild from untrusted JSON, tolerating anything malformed."""
        if not isinstance(data, dict):
            return cls()

        version = data.get("version")
        if not isinstance(version, int) or version < SCHEMA_VERSION:
            data = migrate(data)

        return cls(
            settings=Settings.from_dict(data.get("settings")),
            slots=_slots_from(data.get("slots")),
            last_text=data.get("last_text") if isinstance(data.get("last_text"), str) else "",
            recent_files=[p for p in _as_list(data.get("recent_files")) if isinstance(p, str)][
                :MAX_RECENT_FILES
            ],
            rehearsals=_rehearsals_from(data.get("rehearsals")),
        )


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _slots_from(value: Any) -> dict[str, ScriptSlot]:
    if not isinstance(value, dict):
        return {}
    slots: dict[str, ScriptSlot] = {}
    for name, payload in value.items():
        if not isinstance(name, str) or len(slots) >= MAX_SLOTS:
            continue
        if isinstance(payload, str):  # v1 shape: name → text
            text, updated = payload, ""
        elif isinstance(payload, dict) and isinstance(payload.get("text"), str):
            text = payload["text"]
            stamp = payload.get("updated_at")
            updated = stamp if isinstance(stamp, str) else ""
        else:
            continue
        slots[name] = ScriptSlot(name=name, text=text[:MAX_SLOT_CHARS], updated_at=updated)
    return slots


def _rehearsals_from(value: Any) -> list[RehearsalRun]:
    runs: list[RehearsalRun] = []
    for item in _as_list(value)[:MAX_REHEARSALS]:
        if not isinstance(item, dict):
            continue
        try:
            duration = float(item.get("duration_seconds", 0.0))
            if not math.isfinite(duration):
                continue
            chapters = tuple(
                (str(pair[0]), float(pair[1]))
                for pair in _as_list(item.get("chapter_seconds"))
                if isinstance(pair, (list, tuple)) and len(pair) == 2
            )
            runs.append(
                RehearsalRun(
                    finished_at=str(item.get("finished_at", "")),
                    duration_seconds=duration,
                    word_count=int(item.get("word_count", 0)),
                    chapter_seconds=chapters,
                )
            )
        except (TypeError, ValueError, OverflowError):  # int(inf) overflows
            continue
    return runs


def migrate(data: dict[str, Any]) -> dict[str, Any]:
    """Bring a pre-2.0 payload up to the current schema.

    The 1.x file was ``{"slots": {name: text}, "last_text": "..."}`` with no
    settings and no version marker.
    """
    migrated = dict(data)
    migrated["version"] = SCHEMA_VERSION
    migrated.setdefault("settings", {})
    migrated.setdefault("slots", {})
    migrated.setdefault("last_text", "")
    return migrated


@dataclass(frozen=True)
class LoadResult:
    """Outcome of :func:`load`, including how well it went."""

    data: AppData
    problem: LoadProblem = LoadProblem.NONE
    detail: str = ""

    @property
    def ok(self) -> bool:
        return self.problem in (LoadProblem.NONE, LoadProblem.MISSING)


def _patiently(action: Callable[[], T]) -> T:
    """Run ``action``, retrying briefly while another program holds the file.

    Virus scanners and sync clients open files for a moment after every change.
    """
    for _attempt in range(4):
        try:
            return action()
        except PermissionError:
            time.sleep(0.05)
    return action()


def _read_json(path: Path) -> dict[str, Any]:
    """Parse a state file. Raises :class:`ValueError` for anything but an object."""
    try:
        payload = json.loads(_patiently(lambda: path.read_text(encoding="utf-8")))
    except RecursionError as exc:
        raise ValueError("the file is nested too deeply") from exc
    if not isinstance(payload, dict):
        raise ValueError("the file does not hold an object")
    return payload


def load(path: Path | None = None) -> LoadResult:
    """Load application state, falling back to the backup and then to defaults."""
    target = path or paths.state_file()
    backup = target.with_suffix(target.suffix + ".bak")

    if not target.exists() and not backup.exists():
        legacy = import_legacy() if path is None else None
        if legacy is not None:
            return LoadResult(legacy, LoadProblem.NONE, "migrated from 1.x")
        return LoadResult(AppData(), LoadProblem.MISSING)

    primary_error = ""
    failure = LoadProblem.UNREADABLE
    if target.exists():
        try:
            return LoadResult(AppData.from_dict(_read_json(target)))
        except ValueError as exc:
            primary_error, failure = str(exc), LoadProblem.CORRUPT
        except OSError as exc:
            primary_error = str(exc)

    data = AppData()
    if backup.exists():
        try:
            data = AppData.from_dict(_read_json(backup))
            failure = LoadProblem.RECOVERED_FROM_BACKUP
        except (OSError, ValueError) as exc:
            primary_error = f"{primary_error} / {exc}"
            failure = LoadProblem.CORRUPT

    data.set_original_aside = target.exists()
    return LoadResult(data, failure, primary_error)


def save(data: AppData, path: Path | None = None) -> None:
    """Write state atomically, rotating the previous copy to ``.bak``.

    Raises :class:`OSError` on failure — callers surface that to the user rather
    than pretending the save succeeded.
    """
    target = path or paths.state_file()
    paths.ensure_dir(target.parent)
    content = data.to_dict()
    payload = json.dumps(content, ensure_ascii=False, indent=2)
    try:
        payload.encode("utf-8")
    except UnicodeEncodeError:
        # Half of a surrogate pair, which text pasted from elsewhere can contain.
        # It has no UTF-8 form, but JSON can still carry it as an escape.
        payload = json.dumps(content, indent=2)

    # The temp file lives in the destination directory so os.replace is a true
    # atomic rename; across filesystems it would silently become a copy. It is
    # opened with delete=False because the path has to outlive the handle.
    handle = tempfile.NamedTemporaryFile(  # noqa: SIM115 — closed via the with-block below
        mode="w",
        encoding="utf-8",
        dir=target.parent,
        prefix=target.name + ".",
        suffix=".tmp",
        delete=False,
    )
    tmp_path = Path(handle.name)
    try:
        with handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())

        if data.set_original_aside:
            if target.exists():
                damaged = target.with_suffix(target.suffix + ".damaged")
                _patiently(lambda: os.replace(target, damaged))
            data.set_original_aside = False
        elif target.exists():
            # A backup that cannot be made must never block the real save.
            with contextlib.suppress(OSError):
                _back_up(target)

        _patiently(lambda: os.replace(tmp_path, target))
    except BaseException:
        tmp_path.unlink(missing_ok=True)
        raise


def _back_up(target: Path) -> None:
    """Make ``target`` the ``.bak`` generation without ever moving it away."""
    backup = target.with_suffix(target.suffix + ".bak")
    staged = target.with_suffix(target.suffix + ".bak.tmp")
    staged.unlink(missing_ok=True)
    try:
        try:
            os.link(target, staged)
        except OSError:  # not every filesystem has hard links
            shutil.copyfile(target, staged)
        os.replace(staged, backup)
    finally:
        # Renaming between two names of the same file does nothing on POSIX.
        staged.unlink(missing_ok=True)


def import_legacy(legacy_path: Path | None = None) -> AppData | None:
    """Read the 1.x ``~/.teleprompter.json`` if it is the only state present."""
    source = legacy_path or paths.LEGACY_SAVE_FILE
    if not source.exists():
        return None
    try:
        return AppData.from_dict(migrate(_read_json(source)))
    except (OSError, ValueError):
        return None
