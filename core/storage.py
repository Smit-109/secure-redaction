"""Filesystem quarantine, symlink checks, private temp dirs, and atomic writes."""

from __future__ import annotations

import hashlib
import os
import shutil
import stat
import tempfile
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from core.errors import ErrorCode, RedactionError


def validate_input_file(path: Path, *, max_bytes: int, allow_symlinks: bool = False) -> Path:
    """Validate an untrusted input path without following symlinks into arbitrary targets."""
    if not path.parts:
        raise RedactionError(ErrorCode.INVALID_INPUT_PATH, "Empty input path")

    # Check every existing component for symlinks when allow_symlinks is False
    if not allow_symlinks:
        # Check the target path itself via lstat before resolving
        try:
            st = os.lstat(path)
        except FileNotFoundError as exc:
            raise RedactionError(
                ErrorCode.INVALID_INPUT_PATH, f"Input file does not exist: {path.name}"
            ) from exc
        except OSError as exc:
            raise RedactionError(ErrorCode.INVALID_INPUT_PATH, f"Cannot stat input file: {exc}") from exc

        if stat.S_ISLNK(st.st_mode):
            raise RedactionError(
                ErrorCode.SYMLINK_REJECTED,
                "Symbolic link inputs are rejected by default for safety",
            )
        # Also verify no parent directory component is a symlink
        cur = Path(path.anchor) if path.is_absolute() else Path(".")
        for part in path.parts[:-1]:
            if part in ("", path.anchor, "."):
                continue
            cur = cur / part
            try:
                pst = os.lstat(cur)
            except OSError:
                continue
            if stat.S_ISLNK(pst.st_mode):
                raise RedactionError(
                    ErrorCode.SYMLINK_REJECTED,
                    "Input path traverses a symbolic link directory",
                )
    else:
        try:
            st = os.stat(path)
        except FileNotFoundError as exc:
            raise RedactionError(
                ErrorCode.INVALID_INPUT_PATH, f"Input file does not exist: {path.name}"
            ) from exc

    if not stat.S_ISREG(st.st_mode):
        raise RedactionError(ErrorCode.INVALID_INPUT_PATH, "Input path must be a regular file")
    if st.st_size <= 0:
        raise RedactionError(ErrorCode.MALFORMED_PDF, "Input file is empty")
    if st.st_size > max_bytes:
        raise RedactionError(
            ErrorCode.RESOURCE_LIMIT_EXCEEDED,
            f"Input file exceeds max allowed size ({st.st_size} > {max_bytes} bytes)",
            details={"size_bytes": st.st_size, "max_bytes": max_bytes},
        )
    return path.resolve()


def validate_output_path(path: Path) -> Path:
    """Validate an output path (dangling symlinks and parent ancestors) and ensure parent exists."""
    if os.path.lexists(path):
        st = os.lstat(path)
        if stat.S_ISLNK(st.st_mode):
            raise RedactionError(
                ErrorCode.SYMLINK_REJECTED, "Refusing to overwrite symbolic link output path"
            )
        if stat.S_ISDIR(st.st_mode):
            raise RedactionError(ErrorCode.INVALID_INPUT_PATH, "Output path cannot be a directory")
    parent = path.parent if path.parent != Path("") else Path(".")
    cur = Path(parent.anchor) if parent.is_absolute() else Path(".")
    for part in parent.parts:
        if part in ("", parent.anchor, "."):
            continue
        cur = cur / part
        if os.path.lexists(cur):
            pst = os.lstat(cur)
            if stat.S_ISLNK(pst.st_mode):
                raise RedactionError(
                    ErrorCode.SYMLINK_REJECTED,
                    "Output parent directory traverses a symbolic link",
                )
    parent.mkdir(parents=True, exist_ok=True)
    return path


def sha256_file(path: Path) -> str:
    """Compute SHA-256 hex digest of a regular file without symlink following."""
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(path, flags)
    h = hashlib.sha256()
    try:
        while True:
            chunk = os.read(fd, 1024 * 1024)
            if not chunk:
                break
            h.update(chunk)
    finally:
        os.close(fd)
    return h.hexdigest()


@contextmanager
def private_workdir(prefix: str = "sredact_") -> Iterator[Path]:
    """Create a 0700 private temporary workspace and remove it unconditionally on exit."""
    tmpdir = Path(tempfile.mkdtemp(prefix=prefix))
    try:
        os.chmod(tmpdir, 0o700)
        yield tmpdir
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def quarantine_copy(src: Path, workdir: Path, filename: str = "source.bin") -> Path:
    """Copy validated source file into private read-only quarantine inside workdir."""
    dest = workdir / filename
    flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
    in_fd = os.open(src, flags)
    try:
        with open(dest, "wb") as out_f:
            while True:
                chunk = os.read(in_fd, 1024 * 1024)
                if not chunk:
                    break
                out_f.write(chunk)
    finally:
        os.close(in_fd)
    os.chmod(dest, 0o400)
    return dest


def atomic_promote(temp_file: Path, dest_path: Path) -> Path:
    """Atomically promote a verified temp file to dest_path via same-filesystem stage + os.replace."""
    validate_output_path(dest_path)
    dest_dir = dest_path.parent if dest_path.parent != Path("") else Path(".")
    stage_fd, stage_name = tempfile.mkstemp(prefix=".sredact_stage_", dir=str(dest_dir))
    stage_path = Path(stage_name)
    try:
        os.chmod(stage_path, 0o600)
        with os.fdopen(stage_fd, "wb") as out_f, open(temp_file, "rb") as in_f:
            shutil.copyfileobj(in_f, out_f, length=1024 * 1024)
            out_f.flush()
            os.fsync(out_f.fileno())
        os.replace(stage_path, dest_path)
    except Exception as exc:
        if stage_path.exists():
            stage_path.unlink(missing_ok=True)
        raise RedactionError(ErrorCode.ATOMIC_EXPORT_FAILED, f"Failed atomic export: {exc}") from exc
    return dest_path


def atomic_write_bytes(dest_path: Path, data: bytes) -> Path:
    """Atomically write bytes to dest_path."""
    validate_output_path(dest_path)
    dest_dir = dest_path.parent if dest_path.parent != Path("") else Path(".")
    stage_fd, stage_name = tempfile.mkstemp(prefix=".sredact_stage_", dir=str(dest_dir))
    stage_path = Path(stage_name)
    try:
        os.chmod(stage_path, 0o600)
        with os.fdopen(stage_fd, "wb") as out_f:
            out_f.write(data)
            out_f.flush()
            os.fsync(out_f.fileno())
        os.replace(stage_path, dest_path)
    except Exception as exc:
        if stage_path.exists():
            stage_path.unlink(missing_ok=True)
        raise RedactionError(ErrorCode.ATOMIC_EXPORT_FAILED, f"Failed atomic write: {exc}") from exc
    return dest_path
