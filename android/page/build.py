"""Build the page of the phone app from src/: dist/index.html for the app, dist/demo/index.html with a made-up engine for a browser."""

import base64
import importlib.util
import json
import re
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = ("sky", "tools", "host", "words", "state", "forms", "rule", "picture", "home", "practice", "strategy", "limits", "activity", "settings", "main")
PAGES = {"index.html": SCRIPTS, "demo/index.html": ("demo", *SCRIPTS)}
MAX_BYTES = 200_000  # A tenth is the font.
# What the oldest web view of the app, Chromium 83, does not know. The number is the first version that does.
TOO_NEW = {
    "style": {
        r"(?<!grid-)gap\s*:": "gap outside a grid (84); write grid-gap in a grid and margins elsewhere", r":(is|where)\(": ":is and :where (88)", r":has\(": ":has (105)",
        r"(?<!:focus:not\():focus-visible": ":focus-visible (86), other than in :focus:not(:focus-visible)", r"(?<![\w-])inset(-[\w-]+)?\s*:": "inset (87)", r"aspect-ratio": "aspect-ratio (88)",
        r"\d[dsl]v[hw]\b": "dvh, svh and lvh (108)", r"color-mix\(": "color-mix (111)", r"overflow(-[xy])?\s*:\s*clip": "overflow:clip (90)", r"(?<![\w-])(translate|rotate|scale)\s*:": "translate, rotate and scale as properties (104)",
        r"@(layer|container|scope|property)\b": "@layer, @container, @scope and @property", r"(^|[{;])\s*&": "nesting (112)"},
    "script": {
        r"\.replaceAll\(": "replaceAll (85)", r"(\|\||&&|\?\?)=": "||=, &&= and ??= (85)", r"\.at\(": ".at() (92)", r"Object\.hasOwn\b": "Object.hasOwn (93)", r"structuredClone": "structuredClone (98)",
        r"\.roundRect\(": "roundRect (99)", r"\.(findLast|findLastIndex|toSorted|toReversed|toSpliced)\(": "findLast and toSorted (97, 110)", r"(?<![\w-])inert\b": "inert (102)"},
}


def source(name: str) -> str:
    """One file without its comments and indentation. Comments stand on lines of their own or after two spaces."""
    text = (HERE / "src" / name).read_text(encoding="utf-8")
    text = re.sub(r"(^\s*|  )/\*.*?\*/$", "", text, flags=re.MULTILINE | re.DOTALL)
    text = re.sub(r"(^\s*|  )//.*$", "", text, flags=re.MULTILINE)
    return "\n".join(line.strip() for line in text.splitlines() if line.strip())


def refuse_too_new(text: str, kind: str, name: str) -> None:
    """Stop when a file uses what the oldest web view lacks: there the page would look broken, or not run at all."""
    for pattern, what in TOO_NEW[kind].items():
        if found := re.search(pattern, text, re.MULTILINE):
            raise SystemExit(f"{name}: {what} is too new for Chromium 83, at: {text[max(0, found.start() - 30):found.end() + 20]!r}")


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
    built = source("page.html").replace("{{style}}", source("style.css")).replace("{{font}}", font).replace("{{scripts}}", scripts) + "\n"
    return built.replace("{{engine}}", engine()) if "demo" in names else built


def main() -> None:
    refuse_too_new(source("style.css"), "style", "style.css")
    for name in SCRIPTS:
        refuse_too_new(source(f"{name}.js"), "script", f"{name}.js")
    for target in sys.argv[1:] or PAGES:  # Gradle asks for the app's page alone: the demo needs the whole engine.
        names = PAGES[target]
        built = page(*names).encode()
        if target == "index.html" and len(built) > MAX_BYTES:
            raise SystemExit(f"The app's page has {len(built)} bytes; the limit is {MAX_BYTES}")
        path = HERE / "dist" / target
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(built)
        print(f"{path}: {len(built)} bytes")


if __name__ == "__main__":
    main()
