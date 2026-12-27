"""Save a complete text file or leave the destination as it was."""

from __future__ import annotations

import os
import secrets
from pathlib import Path


def open_pending(folder: Path) -> tuple[int, str]:
    """Create a private file to fill and rename into place.

    Not tempfile.mkstemp: on Windows it retries for hours in a folder that refuses new files.
    """
    path = str(folder / f".saving-{secrets.token_hex(8)}.pending")
    return os.open(path, os.O_RDWR | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0), 0o600), path


def write_text_atomic(path: Path, text: str, *, overwrite: bool = False) -> None:
    """Write ``text`` in one step; without ``overwrite`` an existing file is never replaced."""
    if not path.parent.is_dir():
        raise FileNotFoundError(f"Folder does not exist: {path.parent}")
    descriptor, temporary = open_pending(path.parent)
    try:
        with os.fdopen(descriptor, "w", encoding="utf-8", newline="") as output:
            output.write(text)
            output.flush()
            os.fsync(output.fileno())
        if overwrite:
            os.replace(temporary, path)
        elif os.name == "nt":
            os.rename(temporary, path)  # Windows refuses an existing destination, on every file system
        else:
            try:
                os.link(temporary, path)
            except PermissionError:  # Android refuses hard links to apps, and FAT drives have none.
                os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))  # Fails if the name is taken.
                os.replace(temporary, path)
    except FileExistsError as error:
        raise FileExistsError(f"{path.name} already exists; choose a new file name") from error
    finally:
        Path(temporary).unlink(missing_ok=True)
