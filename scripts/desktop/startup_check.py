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
    from grande_alpha.ui.file_window import FileWindow
    from grande_alpha.ui.session_window import SessionWindow
    from grande_alpha.ui.stop_seal import StopSeal
    from grande_alpha.ui.themes import apply_application_theme

    def narrow(dialog):
        dialog.resize(370, 650)
        for _ in range(3):
            app.processEvents()
        return dialog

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
        if not window.home.isVisible() or window._worker_seen or window._tasks:
            raise RuntimeError("Desktop startup did not remain local and idle")
        for page in narrow(window).frame.pages.values():
            window.frame.stack.setCurrentWidget(page)
            app.processEvents()
            if page.area is not None and page.area.horizontalScrollBar().maximum():
                raise RuntimeError(f"The page {page.title.text()} overflows at narrow width")
        window.frame.show_page("home")
        selected = strategy_profile("ema_momentum", interval_seconds=300, fast_ema=7)
        window._show_setup()
        window.paper_strategy.set_profile(selected)
        setup, picker = narrow(window.setup_dialog), window.paper_strategy
        if (setup.pages.widget(0).horizontalScrollBar().maximum() or not picker.edit.isVisible()
                or picker.geometry().right() > setup.width() or picker.edit.geometry().right() > picker.width()):
            raise RuntimeError("The rule of paper overflows at narrow width")
        window._show_setup("broker")
        setup.show_details(True)
        if narrow(setup).pages.widget(1).horizontalScrollBar().maximum():
            raise RuntimeError("The files of the live page overflow at narrow width")
        window._choose_candidate()
        chooser = narrow(setup.findChild(FileWindow))
        if app.activeModalWidget() is not None or not chooser.findChild(StopSeal).isEnabled():
            raise RuntimeError("The window for files must open without blocking STOP")
        chooser.reject()
        setup.reject()
        window._edit_candidate(new=True)
        editor = narrow(window._candidate_editor)
        if window.paper_strategy.profile != selected or editor.strategy.profile.name != "qqq_momentum":
            raise RuntimeError("Paper and broker profiles must be independent")
        chosen = strategy_profile("opening_breakout", interval_seconds=300, opening_range_minutes=20)
        editor.inputs["allowed_symbols"].setText("TQQQ")
        editor.strategy.set_profile(chosen)
        narrow(editor)
        if (any(editor.tabs.widget(page).horizontalScrollBar().maximum() for page in (0, 1))
                or editor._document()["strategy"] != chosen.as_dict() or editor._document()["scope"]["night"]):
            raise RuntimeError("The packaged setup form overflows at narrow width, lost its rule or trades it at night")
        editor.strategy.edit.click()
        page = window.strategy_page
        app.processEvents()
        if not page.isVisible() or editor.isVisible() or window.review_button.isEnabled() or page.area.horizontalScrollBar().maximum():
            raise RuntimeError("The page Strategy did not open for the form, or overflows at narrow width")
        page.slides[0].steps.setValue(30)
        if page.profile().config.opening_range_minutes != 30 or editor.strategy.profile != chosen:
            raise RuntimeError("A slider changed the original profile")
        window.frame.go_back()
        if editor.strategy.profile != chosen or not editor.isVisible():
            raise RuntimeError("Going back changed the broker strategy, or lost its form")
        editor.reject()
        window._show_strategy_comparison()
        comparison = narrow(window._strategy_dialog)
        if comparison.run_button.isVisible() or comparison.save_rule.isVisible() or window._tasks:
            raise RuntimeError("The strategy comparison unexpectedly started work on opening")
        comparison.show_details(True)
        pick = comparison.strategy
        pick.edit.click()
        app.processEvents()
        window.play_strategy_page.cards.chosen.emit("ema_momentum")
        window.play_strategy_page.done.click()
        if pick.for_bars(300).interval_seconds != 300 or pick.for_bars(60).interval_seconds != 60:
            raise RuntimeError("An unchanged rule does not follow the bars of the prices")
        pick.set_profile(selected)
        if narrow(comparison).sheet.width() > 370 or pick.for_bars(300) != selected:
            raise RuntimeError("Prices changed an edited rule")
        comparison.reject()

        async def check_records():
            window._show_trade_history()
            trades = window._trades_dialog
            trades.resize(370, 620)
            await trades._task
            if trades._loaded is not None or trades.export_button.isEnabled():
                raise RuntimeError("Trade history found trades in an empty folder")
            trades.reject()
            window._show_paper_journal()
            journal = window._journal_dialog
            await journal._task
            if journal._snapshot is None or journal._snapshot['session'] is not None or journal.export_button.isEnabled():
                raise RuntimeError("The packaged paper journal did not open empty and read-only")
            journal.reject()

        asyncio.run(check_records())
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
