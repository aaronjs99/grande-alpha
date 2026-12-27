"""Exercise the packaged desktop with disposable data and no external connections."""

from __future__ import annotations

import argparse
import asyncio
import json
import os
import sys
import tempfile
from importlib.resources import as_file, files
from pathlib import Path


def check_desktop() -> dict:
    # This diagnostic must never open an operator window, worker or broker session.
    os.environ["QT_QPA_PLATFORM"] = "offscreen"
    from PySide6.QtGui import QIcon
    from PySide6.QtWidgets import QApplication

    from grande_alpha.strategy.registry import strategy_profile
    from grande_alpha.ui.session_window import SessionWindow
    from grande_alpha.ui.themes import apply_application_theme

    app = QApplication([])
    apply_application_theme("light")
    with as_file(files("grande_alpha.assets").joinpath("app-icon.png")) as icon_path:
        icon = QIcon(str(icon_path))
        if icon.isNull():
            raise RuntimeError("The packaged app icon is missing")
        app.setWindowIcon(icon)
    with tempfile.TemporaryDirectory(prefix="grande-desktop-check-") as scratch:
        window = SessionWindow(Path(scratch), auto_probe=False)
        window.status_timer.stop()
        window.show()
        for _ in range(3):
            app.processEvents()
        if not window.desk.isVisible() or window._worker_seen or window._tasks:
            raise RuntimeError("Desktop startup did not remain local and idle")
        selected = strategy_profile("ema_momentum", interval_seconds=300, fast_ema=7)
        window._show_setup()
        window.paper_strategy.set_profile(selected)
        window.setup_dialog.resize(370, 650)
        for _ in range(3):
            app.processEvents()
        if window.setup_tabs.widget(0).horizontalScrollBar().maximum():
            raise RuntimeError("The paper strategy selector overflows at narrow width")
        window.setup_dialog.reject()
        window._edit_candidate(new=True)
        editor = window._candidate_editor
        editor.resize(370, 650)
        for _ in range(3):
            app.processEvents()
        if editor.tabs.widget(0).horizontalScrollBar().maximum() != 0:
            raise RuntimeError("The packaged setup form overflows at narrow width")
        editor.tabs.setCurrentIndex(1)
        if window.paper_strategy.profile != selected or editor.strategy.profile.name != "qqq_momentum":
            raise RuntimeError("Paper and broker profiles must be independent")
        editor.strategy.set_profile(selected)
        for _ in range(3):
            app.processEvents()
        if (editor.tabs.widget(1).horizontalScrollBar().maximum()
                or editor._document()["strategy"] != selected.as_dict()):
            raise RuntimeError("The ETF rule is clipped or missing from the setup")
        editor.strategy.edit.click()
        settings = editor.strategy._editor
        if settings is None or app.activeModalWidget() is not None or window.review_button.isEnabled():
            raise RuntimeError("The rule editor must open without blocking STOP")
        settings.fields["fast_ema"].setText("9")
        if settings.read().config.fast_ema != 9 or editor.strategy.profile != selected:
            raise RuntimeError("Unsaved settings changed the original profile")
        settings.reject()
        if editor.strategy.profile != selected or editor.strategy._editor is not None:
            raise RuntimeError("Cancelled settings changed the broker strategy")
        editor.reject()
        window._show_strategy_comparison()
        comparison = window._strategy_dialog
        comparison.resize(370, 620)
        for _ in range(3):
            app.processEvents()
        if comparison.run_button.isEnabled() or comparison.save_rule.isEnabled() or window._tasks:
            raise RuntimeError("The strategy comparison unexpectedly started work on opening")
        pick = comparison.strategy
        pick.suggest_interval(300)
        pick.combo.setCurrentIndex(pick.combo.findData("ema_momentum"))
        if pick.profile.interval_seconds != 300:
            raise RuntimeError("The comparison ignored the cache interval")
        pick.set_profile(selected)
        pick.suggest_interval(60 if selected.interval_seconds == 300 else 300)
        if pick.profile != selected:
            raise RuntimeError("A cache change modified an explicit profile")
        comparison.reject()
        window._show_trade_history()
        trades = window._trades_dialog
        trades.resize(370, 620)
        for _ in range(3):
            app.processEvents()
        if trades._task is not None or trades.export_button.isEnabled() or window._tasks:
            raise RuntimeError("Trade history unexpectedly loaded a file on opening")
        trades.reject()

        async def check_journal():
            window._show_paper_journal()
            journal = window._journal_dialog
            await journal._task
            if journal._snapshot is None or journal._snapshot['session'] is not None or journal.export_button.isEnabled():
                raise RuntimeError("The packaged paper journal did not open empty and read-only")
            journal.reject()

        asyncio.run(check_journal())
        window._closing = True
        window.close()
        app.processEvents()
        if any(Path(scratch).iterdir()):
            raise RuntimeError("Desktop check unexpectedly wrote runtime data")
    return {"ok": True, "desktop_created": True, "worker_started": False,
            "broker_connected": False, "model_requested": False}


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Check GRANDE desktop using disposable data")
    parser.add_argument("--report", type=Path)
    arguments = parser.parse_args(argv)
    try:
        report = check_desktop()
    except Exception as error:
        report = {"ok": False, "error_type": type(error).__name__, "detail": str(error)[:2000]}
    if arguments.report is not None:
        arguments.report.parent.mkdir(parents=True, exist_ok=True)
        arguments.report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if sys.stdout is not None:
        print(json.dumps(report))
    return 0 if report["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
