"""Pipeline state foundation: atomic writes, input hashing, stage sentinels, project lock.

This module is the resumability foundation for agent-driven pipelines
(educational-chapter and future callers). Every stage:

  1. Computes an input hash from its declared inputs (files + config values).
  2. Compares it against the sentinel at ``<project>/meta/stages/<stage>.done.json``.
  3. Skips work when the hash matches; runs and writes a fresh sentinel otherwise.

Design notes
------------
* Sentinels are **separate** from Backlot ``checkpoint_*.json`` files. Backlot
  checkpoints drive the human stage rail (script → scene_plan → assets → …)
  and are validated against strict schemas. Sentinels are agent-facing
  idempotency markers with no schema requirements — they can be created for
  any stage name a pipeline defines. Both systems coexist.
* Every JSON/text write in this module is atomic (temp file + ``os.replace``)
  so a killed process cannot leave a half-written file behind.
* The project lock is a small file at ``<project>/.pipeline.lock`` recording
  ``{pid, host, acquired_at, stage_hint}``. It uses ``O_CREAT | O_EXCL`` for
  atomic acquisition on both Windows and POSIX. Stale locks (dead PID or
  older than ``stale_after_seconds``) are auto-cleared on acquisition.
"""

from __future__ import annotations

import errno
import hashlib
import json
import os
import platform
import socket
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Iterable, Optional

# ─────────────────────────────────────────────────────────────────────────────
# Constants
# ─────────────────────────────────────────────────────────────────────────────

STAGES_DIRNAME = "meta/stages"
LOCK_FILENAME = ".pipeline.lock"
DEFAULT_STALE_LOCK_SECONDS = 30 * 60  # 30 minutes
FILE_HASH_MAX_BYTES = 8 * 1024 * 1024  # cap per-file hashing at 8 MB


# ─────────────────────────────────────────────────────────────────────────────
# Atomic writes
# ─────────────────────────────────────────────────────────────────────────────

def atomic_write_bytes(path: Path, data: bytes) -> None:
    """Write bytes to ``path`` atomically.

    Writes to ``path.tmp`` first, fsyncs, then ``os.replace`` to the final
    path. If the process dies mid-write, the final path either does not
    exist yet or still contains the previous version — never a corrupt
    partial file.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    # Best-effort clean any stale temp from a prior crash.
    try:
        if tmp.exists():
            tmp.unlink()
    except OSError:
        pass
    # ``O_BINARY`` prevents Windows from translating ``\n`` to ``\r\n`` on
    # write. It does not exist on POSIX, so guard the attribute lookup.
    flags = os.O_WRONLY | os.O_CREAT | os.O_TRUNC
    if hasattr(os, "O_BINARY"):
        flags |= os.O_BINARY
    fd = os.open(str(tmp), flags, 0o644)
    try:
        os.write(fd, data)
        # Ask the OS to flush this file to disk before the rename.
        # os.fsync on Windows is a no-op for some file systems but harmless.
        try:
            os.fsync(fd)
        except OSError:
            pass
    finally:
        os.close(fd)
    os.replace(str(tmp), str(path))


def atomic_write_text(path: Path, text: str, *, encoding: str = "utf-8") -> None:
    """Write UTF-8 text to ``path`` atomically."""
    atomic_write_bytes(Path(path), text.encode(encoding))


def atomic_write_json(path: Path, obj: Any, *, indent: int = 2) -> None:
    """Serialize ``obj`` to JSON and atomically write to ``path``.

    ``ensure_ascii=False`` because we may store lesson text with unicode.
    """
    text = json.dumps(obj, indent=indent, ensure_ascii=False, sort_keys=False)
    atomic_write_text(Path(path), text)


# ─────────────────────────────────────────────────────────────────────────────
# Input hashing
# ─────────────────────────────────────────────────────────────────────────────

def compute_file_hash(path: Path) -> str:
    """Return a stable SHA-256 hex digest for ``path``'s content.

    Reads at most ``FILE_HASH_MAX_BYTES`` — enough to fingerprint textbook
    JSON, teaching plans, and images while keeping large media files cheap
    to hash. Returns a marker string for missing files so the hash remains
    deterministic even before an upstream stage has produced the file.
    """
    p = Path(path)
    if not p.exists():
        return f"missing:{p.as_posix()}"
    if p.is_dir():
        # Hash contents recursively (sorted by relative path) for stable digest.
        h = hashlib.sha256()
        for child in sorted(p.rglob("*")):
            if child.is_file():
                rel = child.relative_to(p).as_posix()
                h.update(rel.encode("utf-8"))
                h.update(b"\0")
                h.update(compute_file_hash(child).encode("ascii"))
                h.update(b"\0")
        return h.hexdigest()
    h = hashlib.sha256()
    size = p.stat().st_size
    h.update(str(size).encode("ascii"))
    h.update(b"\0")
    with open(p, "rb") as fh:
        remaining = FILE_HASH_MAX_BYTES
        while remaining > 0:
            chunk = fh.read(min(65536, remaining))
            if not chunk:
                break
            h.update(chunk)
            remaining -= len(chunk)
    return h.hexdigest()


def _normalize_for_hash(value: Any) -> Any:
    """Return a JSON-stable representation of ``value`` for hashing.

    * ``Path`` → its POSIX string (never the raw ``str(Path)`` which differs
      between Windows and POSIX).
    * ``set`` / ``frozenset`` → sorted list.
    * ``dict`` → dict with sorted keys applied recursively.
    * ``tuple`` → list.
    * Other primitives pass through.
    """
    if isinstance(value, Path):
        return value.as_posix()
    if isinstance(value, dict):
        return {k: _normalize_for_hash(value[k]) for k in sorted(value)}
    if isinstance(value, (list, tuple)):
        return [_normalize_for_hash(v) for v in value]
    if isinstance(value, (set, frozenset)):
        return [_normalize_for_hash(v) for v in sorted(value, key=repr)]
    return value


def compute_inputs_hash(
    inputs: dict[str, Any],
    *,
    file_keys: Optional[Iterable[str]] = None,
) -> str:
    """Compute a deterministic hash over stage inputs.

    ``file_keys`` names the input keys whose values are paths to files or
    directories whose *content* participates in the hash. Every other input
    is hashed by its normalized value. Keys not present in ``inputs`` are
    ignored.

    The result is a hex sha256 digest. Same inputs → same hash on any host.
    """
    file_keys = set(file_keys or [])
    payload: dict[str, Any] = {}
    for k, v in inputs.items():
        if k in file_keys and v is not None:
            payload[k] = {
                "path": Path(v).as_posix(),
                "content_hash": compute_file_hash(Path(v)),
            }
        else:
            payload[k] = _normalize_for_hash(v)
    canonical = json.dumps(payload, sort_keys=True, ensure_ascii=False, default=str)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


# ─────────────────────────────────────────────────────────────────────────────
# Stage sentinels
# ─────────────────────────────────────────────────────────────────────────────

def sentinel_path(project_dir: Path, stage: str) -> Path:
    """Return the sentinel path for ``stage`` under ``project_dir``."""
    return Path(project_dir) / STAGES_DIRNAME / f"{stage}.done.json"


def read_sentinel(project_dir: Path, stage: str) -> Optional[dict[str, Any]]:
    """Return the sentinel dict for ``stage`` or ``None`` if missing/corrupt.

    A JSON parse failure is treated as a missing sentinel (the stage will
    re-run) rather than a hard error — that gives us self-healing behavior
    after a machine crash that corrupted a file some other way than through
    :func:`atomic_write_json`.
    """
    p = sentinel_path(project_dir, stage)
    if not p.is_file():
        return None
    try:
        return json.loads(p.read_text(encoding="utf-8"))
    except (json.JSONDecodeError, OSError):
        return None


def write_sentinel(
    project_dir: Path,
    stage: str,
    *,
    inputs_hash: str,
    status: str = "completed",
    outputs: Optional[dict[str, Any]] = None,
    warnings: Optional[list[str]] = None,
    errors: Optional[list[str]] = None,
    started_at: Optional[float] = None,
    ended_at: Optional[float] = None,
    extra: Optional[dict[str, Any]] = None,
) -> Path:
    """Write the sentinel for ``stage``.

    Fields are intentionally minimal — a stage sentinel records only what
    idempotent resumption needs. Richer per-stage reports live elsewhere
    (``meta/stages/<stage>.report.json`` is a future extension).
    """
    now = time.time()
    payload: dict[str, Any] = {
        "version": "1.0",
        "stage": stage,
        "status": status,
        "inputs_hash": inputs_hash,
        "started_at": started_at if started_at is not None else now,
        "ended_at": ended_at if ended_at is not None else now,
        "outputs": outputs or {},
        "warnings": list(warnings or []),
        "errors": list(errors or []),
    }
    if extra:
        payload["extra"] = extra
    p = sentinel_path(project_dir, stage)
    atomic_write_json(p, payload)
    return p


def stage_is_current(
    project_dir: Path,
    stage: str,
    inputs_hash: str,
    *,
    required_outputs: Optional[Iterable[Path]] = None,
) -> bool:
    """Return ``True`` iff a completed sentinel matches ``inputs_hash``.

    ``required_outputs``: when provided, every path must exist for the stage
    to be considered current. This defends against the case where a
    sentinel is present but the on-disk artifacts were manually deleted.
    """
    s = read_sentinel(project_dir, stage)
    if not s:
        return False
    if s.get("status") != "completed":
        return False
    if s.get("inputs_hash") != inputs_hash:
        return False
    if required_outputs:
        for out in required_outputs:
            if not Path(out).exists():
                return False
    return True


def invalidate_stage(project_dir: Path, stage: str) -> bool:
    """Remove the sentinel for ``stage``. Returns ``True`` if one was removed."""
    p = sentinel_path(project_dir, stage)
    if not p.is_file():
        return False
    try:
        p.unlink()
        return True
    except OSError:
        return False


def invalidate_downstream(
    project_dir: Path,
    stage: str,
    ordered_stages: list[str],
) -> list[str]:
    """Invalidate ``stage`` and every stage that comes after it in ``ordered_stages``.

    Use when a stage is manually re-run: any later stage's sentinel is
    definitionally stale because its inputs (a predecessor's outputs)
    are about to change. Returns the list of stages actually invalidated.
    """
    if stage not in ordered_stages:
        return []
    removed: list[str] = []
    for downstream in ordered_stages[ordered_stages.index(stage):]:
        if invalidate_stage(project_dir, downstream):
            removed.append(downstream)
    return removed


def list_stage_sentinels(project_dir: Path) -> list[dict[str, Any]]:
    """Return every sentinel currently on disk under ``project_dir``.

    Used by the ``status`` CLI. Corrupt sentinels are reported as
    ``{stage, status: "unreadable"}`` rather than skipped, so an operator
    can see them.
    """
    root = Path(project_dir) / STAGES_DIRNAME
    if not root.is_dir():
        return []
    out: list[dict[str, Any]] = []
    for p in sorted(root.glob("*.done.json")):
        stage_name = p.name[: -len(".done.json")]
        try:
            payload = json.loads(p.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            out.append({"stage": stage_name, "status": "unreadable", "path": str(p)})
            continue
        out.append({
            "stage": stage_name,
            "status": payload.get("status"),
            "inputs_hash": payload.get("inputs_hash"),
            "started_at": payload.get("started_at"),
            "ended_at": payload.get("ended_at"),
            "outputs": payload.get("outputs") or {},
            "warnings": payload.get("warnings") or [],
            "errors": payload.get("errors") or [],
            "path": str(p),
        })
    return out


# ─────────────────────────────────────────────────────────────────────────────
# Cross-platform project lock
# ─────────────────────────────────────────────────────────────────────────────

def _pid_is_alive(pid: int) -> bool:
    """Return True if a process with ``pid`` is still alive on this host.

    Best-effort: on POSIX we use ``os.kill(pid, 0)``; on Windows we call
    ``OpenProcess`` via ``ctypes``. If we cannot decide we conservatively
    return True — better to preserve a running run than to steal its lock.
    """
    if pid <= 0:
        return False
    if platform.system() == "Windows":
        try:
            import ctypes  # local import to avoid startup cost elsewhere
            PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
            STILL_ACTIVE = 259
            kernel32 = ctypes.windll.kernel32
            handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
            if not handle:
                # Access denied usually means the process exists but we
                # can't inspect it — treat as alive.
                last_error = kernel32.GetLastError()
                # ERROR_INVALID_PARAMETER (87) → PID does not exist.
                return last_error != 87
            try:
                exit_code = ctypes.c_ulong(0)
                if not kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                    return True
                return exit_code.value == STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return True
    else:
        try:
            os.kill(pid, 0)
            return True
        except ProcessLookupError:
            return False
        except PermissionError:
            # Process exists but is owned by another user.
            return True
        except OSError:
            return True


@dataclass
class LockInfo:
    pid: int
    host: str
    acquired_at: float
    stage_hint: Optional[str] = None
    raw: dict[str, Any] = field(default_factory=dict)


class ProjectLockError(RuntimeError):
    """Raised when the project lock cannot be acquired."""


class ProjectLock:
    """Cross-platform project-level lock.

    Only one pipeline run may operate on a project directory at a time.
    A stale lock (dead PID **or** older than ``stale_after_seconds``) is
    auto-cleared on ``acquire()``. Stale-by-time is a safety net for the
    rare case where a lock survives a hard reboot on the same PID.
    """

    def __init__(
        self,
        project_dir: Path,
        *,
        stale_after_seconds: float = DEFAULT_STALE_LOCK_SECONDS,
        stage_hint: Optional[str] = None,
    ) -> None:
        self.project_dir = Path(project_dir)
        self.stale_after_seconds = float(stale_after_seconds)
        self.stage_hint = stage_hint
        self._path = self.project_dir / LOCK_FILENAME
        self._acquired = False

    @property
    def path(self) -> Path:
        return self._path

    def is_locked(self) -> bool:
        info = self.read_info()
        if info is None:
            return False
        return not self._is_stale(info)

    def read_info(self) -> Optional[LockInfo]:
        if not self._path.is_file():
            return None
        try:
            data = json.loads(self._path.read_text(encoding="utf-8"))
        except (json.JSONDecodeError, OSError):
            return None
        return LockInfo(
            pid=int(data.get("pid") or 0),
            host=str(data.get("host") or ""),
            acquired_at=float(data.get("acquired_at") or 0.0),
            stage_hint=data.get("stage_hint"),
            raw=data,
        )

    def _is_stale(self, info: LockInfo) -> bool:
        # Stale if age exceeds threshold OR if it's ours-host and the PID is dead.
        age = time.time() - info.acquired_at
        if age > self.stale_after_seconds:
            return True
        if info.host == socket.gethostname() and not _pid_is_alive(info.pid):
            return True
        return False

    def acquire(self) -> "ProjectLock":
        """Acquire the lock atomically. Recovers from stale locks."""
        self.project_dir.mkdir(parents=True, exist_ok=True)
        payload = {
            "version": "1.0",
            "pid": os.getpid(),
            "host": socket.gethostname(),
            "acquired_at": time.time(),
            "stage_hint": self.stage_hint,
        }
        body = json.dumps(payload, indent=2).encode("utf-8")

        lock_flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
        if hasattr(os, "O_BINARY"):
            lock_flags |= os.O_BINARY

        for _ in range(2):
            try:
                fd = os.open(str(self._path), lock_flags, 0o644)
            except OSError as exc:
                if exc.errno != errno.EEXIST:
                    raise
                info = self.read_info()
                if info is None or self._is_stale(info):
                    # Best-effort steal.
                    try:
                        self._path.unlink()
                    except OSError:
                        pass
                    continue
                raise ProjectLockError(
                    f"Project {self.project_dir} is locked by "
                    f"pid={info.pid} host={info.host} "
                    f"stage={info.stage_hint or '?'} "
                    f"acquired_at={info.acquired_at:.0f}"
                )
            else:
                try:
                    os.write(fd, body)
                    try:
                        os.fsync(fd)
                    except OSError:
                        pass
                finally:
                    os.close(fd)
                self._acquired = True
                return self

        raise ProjectLockError(
            f"Could not acquire lock for {self.project_dir} after stale recovery"
        )

    def release(self) -> None:
        if not self._acquired:
            return
        try:
            if self._path.is_file():
                self._path.unlink()
        except OSError:
            pass
        self._acquired = False

    def __enter__(self) -> "ProjectLock":
        return self.acquire()

    def __exit__(self, exc_type, exc, tb) -> None:
        self.release()
