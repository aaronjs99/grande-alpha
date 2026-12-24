"""Save a complete text file or leave the destination as it was."""

from __future__ import annotations

import os
import tempfile
from pathlib import Path


def write_text_atomic(path: Path, text: str, *, overwrite: bool = False) -> None:
    """Write ``text`` in one step; without ``overwrite`` an existing file is never replaced."""
    if not path.parent.is_dir():
        raise FileNotFoundError(f"Folder does not exist: {path.parent}")
    descriptor, temporary = tempfile.mkstemp(prefix=f".{path.name}.", suffix=".pending", dir=path.parent)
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
            os.link(temporary, path)
    except FileExistsError as error:
        raise FileExistsError(f"{path.name} already exists; choose a new file name") from error
    finally:
        Path(temporary).unlink(missing_ok=True)
