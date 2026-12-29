"""Build the page of the phone app from src/: dist/index.html for the app, dist/demo/index.html with a made-up engine for a browser."""

import base64
import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = ("sky", "tools", "host", "words", "state", "forms", "rule", "today", "paper", "live", "others", "picture", "main")
MAX_BYTES = 142_800  # More than a quarter is the painter, a seventh the font.


def source(name: str) -> str:
    """One file without its comments and indentation. Comments stand on lines of their own or after two spaces."""
    text = (HERE / "src" / name).read_text(encoding="utf-8")
    text = re.sub(r"^\s*/\*.*?\*/$", "", text, flags=re.MULTILINE | re.DOTALL)
    text = re.sub(r"(^\s*|  )//.*$", "", text, flags=re.MULTILINE)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def load_engine() -> None:
    """Take the engine beside this page, wherever another one is installed."""
    scripts = HERE.parents[1] / "scripts"
    package = importlib.util.spec_from_file_location("grande_alpha", scripts / "__init__.py", submodule_search_locations=[str(scripts)])
    sys.modules["grande_alpha"] = importlib.util.module_from_spec(package)
    package.loader.exec_module(sys.modules["grande_alpha"])


def engine() -> str:
    """What the made-up engine of the demo takes from the real one."""
    load_engine()
    from rehearsal import rehearsal

    from grande_alpha.interfaces.phone_view import for_phone

    return for_phone(json.dumps(rehearsal()))


def page(*names: str) -> str:
    scripts = "\n".join(f"<script>\n{source(f'{name}.js')}\n</script>" for name in names)
    font = "data:font/woff2;base64," + base64.b64encode((HERE / "src" / "ysabeau-office.woff2").read_bytes()).decode()
    return source("page.html").replace("{{style}}", source("style.css")).replace("{{font}}", font).replace("{{scripts}}", scripts) + "\n"


def main() -> None:
    for target, names in (("index.html", SCRIPTS), ("demo/index.html", ("demo", *SCRIPTS))):
        built = page(*names).replace("{{engine}}", engine()).encode()
        if target == "index.html" and len(built) > MAX_BYTES:
            raise SystemExit(f"The app's page has {len(built)} bytes; the limit is {MAX_BYTES}")
        path = HERE / "dist" / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(built)
        print(f"{path}: {len(built)} bytes")


if __name__ == "__main__":
    main()
