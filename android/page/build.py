"""Build the page of the phone app from src/: dist/index.html for the app, dist/demo/index.html with a made-up engine for a browser."""

import re
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = ("tools", "host", "words", "state", "forms", "today", "paper", "live", "others", "main")
MAX_BYTES = 90_000


def source(name: str) -> str:
    """One file without its comments and indentation. Comments stand on lines of their own or after two spaces."""
    text = (HERE / "src" / name).read_text(encoding="utf-8")
    text = re.sub(r"^\s*/\*.*?\*/$", "", text, flags=re.MULTILINE | re.DOTALL)
    text = re.sub(r"(^\s*|  )//.*$", "", text, flags=re.MULTILINE)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def page(*names: str) -> str:
    scripts = "\n".join(f"<script>\n{source(f'{name}.js')}\n</script>" for name in names)
    return source("page.html").replace("{{style}}", source("style.css")).replace("{{scripts}}", scripts) + "\n"


def main() -> None:
    for target, names in (("index.html", SCRIPTS), ("demo/index.html", ("demo", *SCRIPTS))):
        built = page(*names).encode()
        if target == "index.html" and len(built) > MAX_BYTES:
            raise SystemExit(f"The app's page has {len(built)} bytes; the limit is {MAX_BYTES}")
        path = HERE / "dist" / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(built)
        print(f"{path}: {len(built)} bytes")


if __name__ == "__main__":
    main()
