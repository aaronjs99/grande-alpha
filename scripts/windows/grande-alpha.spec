# PyInstaller settings of the Windows download: the desktop, a console program for the command line, and the licence
# texts of everything that is packed with them. build.ps1 runs this in an environment with the installed package.
import re
import sys
from importlib.metadata import distribution, packages_distributions
from pathlib import Path

from PyInstaller.utils.hooks import collect_all, collect_data_files, collect_submodules

ROOT = Path(SPECPATH).parents[1]
# Qt's virtual keyboard is offered under the GPL only, and it pulls in Qt Quick. The rest is never used by GRANDE.
UNUSED = re.compile(r"virtualkeyboard|Qt6(Quick|Qml|Pdf)|opengl32sw|imageformats[\\/](?!qico|qsvg)", re.IGNORECASE)
LICENCE = re.compile(r"(licen[cs]e|copying|notice|authors)", re.IGNORECASE)

datas, binaries, hidden = collect_all("keyring")
datas += [(str(ROOT / "scripts/assets/app-icon.png"), "grande_alpha/assets"), (str(ROOT / "scripts/assets/fonts"), "grande_alpha/assets/fonts"),
          *collect_data_files("rfc3987_syntax")]
hidden += [*collect_submodules("grande_alpha"),
           "mcp.client.auth.oauth2", "mcp.client.streamable_http", "mcp.shared.auth"]


def program(script, name, console):
    found = Analysis([str(ROOT / "scripts" / script)], datas=datas, binaries=binaries, hiddenimports=hidden,
                     excludes=["matplotlib", "IPython", "black", "nbformat", "tkinter"])
    found.binaries = [entry for entry in found.binaries if not UNUSED.search(entry[0])]
    return found, EXE(PYZ(found.pure), found.scripts, exclude_binaries=True, name=name, console=console,
                      icon=str(ROOT / "assets/brand/grande-alpha.ico"))


def licences(*programs):
    """The licence files of Python, Qt, the typeface, PyInstaller and every installed package that a program really contains."""
    owners = packages_distributions()
    packed = {re.split(r"[.\\/]", entry[0])[0] for found in programs for entry in (*found.pure, *found.binaries, *found.datas)}
    names = {name for module in packed for name in owners.get(module, ())} | {"pyinstaller"}
    names -= {name for name in names if name == "grande-alpha" or name.lower().startswith(("pyside6", "shiboken6"))}
    texts = [(f"Python-{sys.version.split()[0]}.txt", Path(sys.base_prefix) / "LICENSE.txt"),
             *((f"{'Ysabeau-Office' if path.name == 'OFL.txt' else 'Qt'}/{path.name}", path) for path in (ROOT / "assets/licences").iterdir())]
    for name in sorted(names, key=str.lower):
        package = distribution(name)
        own = [path for path in package.files or () if ".dist-info" in str(path) and LICENCE.match(path.name)]
        if not own:
            raise SystemExit(f"{name} {package.version} is packed, but its licence text was not found")
        texts += [(f"{name}-{package.version}/{index}-{path.name}", path.locate()) for index, path in enumerate(own, 1)]
    return [(f"licences/{target}", str(source), "DATA") for target, source in texts]


desktop, window = program("app.py", "GRANDEAlpha", console=False)
command_line, console = program("cli.py", "grande-alpha-cli", console=True)
COLLECT(window, console, desktop.binaries, desktop.datas, command_line.binaries, command_line.datas,
        licences(desktop, command_line), name="GRANDEAlpha")
