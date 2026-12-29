"""Small windows with one message: a question, a warning, About, one line of the activity."""

from __future__ import annotations

from collections.abc import Callable

from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton

from grande_alpha.execution.situation import may_trade
from grande_alpha.ui.picture_window import FOOT, PictureWindow, quiet
from grande_alpha.ui.themes import fit_screen


class MessageWindow(PictureWindow):
    """`note` is a text under the few words, `more` one behind Details. `answers` are button texts, the slip first;
    `answer` is the chosen one. While real money trades, STOP stands there too and takes the question back."""

    def __init__(self, owner, title: str, large: str, line: str = "", *, note: str = "", more: str = "",
                 answers: tuple[str, ...] = (), night: bool = False, stop: bool = True) -> None:
        super().__init__(owner, title, night=night)
        stop = stop and may_trade(self.owner._status, self.owner._last_worker_status)
        self.stop_button.setVisible(stop)
        self.stop_button.clicked.connect(self.reject)
        self.answer = ""
        self.large.setText(large)
        self.line.setText(line)
        self.note.setText(note)
        if note:
            self.note.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        buttons = [QPushButton(text) for text in answers]
        for button, text in zip(buttons, answers, strict=True):
            button.clicked.connect(lambda _checked=False, text=text: self._choose(text))
        self.set_actions(*buttons, self.details_button)
        if buttons:
            buttons[0].setObjectName("primary")
        self.details_button.setVisible(bool(more))
        self.sheet.box.addWidget(quiet(more, "note"))
        self.sheet.box.addStretch()
        view = {"kind": "live", "at": None} if night else {"kind": "print", "light": "point", "at": None}
        self.setMinimumWidth(340)
        fit_screen(self, 520, 340)
        self.show_view(view, f"{large}. {line}")
        sky = 80 if night else 150  # A print is bright above its land, where words would fade.
        self.resize(self.width(), self._place_words(340 - FOOT) + sky + (FOOT if buttons or stop else 20))

    def _choose(self, text: str) -> None:
        self.answer = text
        self.accept()


def ask(owner, title: str, large: str, line: str, answers: tuple[str, ...], then: Callable[[str], None], *, night: bool = False) -> None:
    """Go on with one of the answers; closing the window gives none. Not modal: every STOP stays within reach."""
    window = MessageWindow(owner, title, large, line, answers=answers, night=night)
    window.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
    window.finished.connect(lambda _result: then(window.answer))
    window.show()
