"""A local, read-only conversation."""

from __future__ import annotations

import asyncio

from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QLayout, QLineEdit, QPushButton, QScrollArea, QVBoxLayout, QWidget

from grande_alpha.research.agent_chat import LocalAgentChat, chat_context
from grande_alpha.ui.picture_window import PictureWindow, quiet


class ChatTranscript(QScrollArea):
    """The last messages as plain text that can be selected; it scrolls by itself."""

    def __init__(self):
        super().__init__()
        self.setWidgetResizable(True)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setMinimumSize(0, 100)
        self.setStyleSheet("QScrollArea { background: transparent; }")
        self.content = QWidget()
        self.content.setAutoFillBackground(False)
        self.rows = QVBoxLayout(self.content)
        self.rows.setSizeConstraint(QLayout.SizeConstraint.SetMinAndMaxSize)
        self.rows.setContentsMargins(0, 8, 0, 8)
        self.rows.setSpacing(14)
        self.rows.addStretch()
        self.setWidget(self.content)
        self._entries = []
        self.empty = quiet("Ask about your latest run.")
        self.rows.insertWidget(0, self.empty)

    def add(self, sender: str, text: str) -> None:
        message = QWidget()
        box = QVBoxLayout(message)
        box.setContentsMargins(0, 0, 0, 0)
        box.setSpacing(4)
        body = quiet(text, "")
        body.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        box.addWidget(quiet(sender, "chatSpeaker"))
        box.addWidget(body)
        bar = self.verticalScrollBar()
        follow = bar.value() >= bar.maximum() - 30
        self.empty.hide()
        self.rows.insertWidget(self.rows.count() - 1, message)
        self._entries.append(message)
        if len(self._entries) > 60:
            self._entries.pop(0).deleteLater()
        if follow or sender == "You":
            QTimer.singleShot(0, lambda: bar.setValue(bar.maximum()))

    def clear(self) -> None:
        for message in self._entries:
            message.deleteLater()
        self._entries.clear()
        self.empty.show()


class DeskChatDialog(PictureWindow):
    def __init__(self, owner) -> None:
        super().__init__(owner, "Ask your team", page=True)
        self.service = LocalAgentChat()
        self.messages = []
        self._task: asyncio.Task | None = None
        self.setMinimumSize(340, 400)
        self.resize(540, 640)
        self.large.setText("Ask your team")
        self.model = QLineEdit()
        self.model.setPlaceholderText("Name a local model")
        self.model.setAccessibleName("Installed local Ollama chat model")
        self.model.setToolTip("An installed Ollama model. It gets a short summary of the run and the last four messages. "
                              "It gets no account and no orders, and it cannot change or start anything.")
        self.transcript = ChatTranscript()
        self.transcript.setAccessibleName("Conversation")
        self.transcript.setMinimumHeight(60)  # In a low window the question stays in sight.
        self.status = quiet("Works on this PC. Trading does not need it.")
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("Your question")
        self.entry.setAccessibleName("Message to the local AI")
        self.entry.setMaxLength(2000)
        self.sheet.box.addWidget(self.model)
        self.sheet.box.addWidget(self.transcript, 1)
        self.sheet.box.addWidget(self.status)
        self.sheet.box.addWidget(self.entry)
        self.send_button = QPushButton("Send")
        self.send_button.setObjectName("primary")
        self.send_button.clicked.connect(self.send)
        self.clear_button = QPushButton("Clear")
        self.clear_button.clicked.connect(self.clear)
        self.cancel_button = QPushButton("Cancel")
        self.cancel_button.clicked.connect(self.cancel)
        self.details_button.hide()
        self.set_actions(self.send_button, self.clear_button, self.cancel_button)
        self.send_button.setDefault(True)  # Enter sends; otherwise it would press Clear.
        self.show_view({"kind": "print", "light": "point", "at": None}, "Ask your team")
        self._set_busy(False)

    def showEvent(self, event) -> None:
        super().showEvent(event)
        (self.entry if self.model.text() else self.model).setFocus()

    def send(self) -> None:
        if self._task is not None and not self._task.done():
            return
        text, model = self.entry.text().strip(), self.model.text().strip()
        if not text or not model:
            self.status.setText("Name a local model" if text else "Write a question")
            return
        self.messages.append({"role": "user", "content": text})
        self.messages = self.messages[-6:]
        self.transcript.add("You", text)
        self.entry.clear()
        self._task = self.owner._spawn(self._reply(model))

    async def _reply(self, model: str) -> None:
        self._set_busy(True)
        self.status.setText("Thinking…")
        research = self.owner._status.get("research")
        reachable = self.owner._status.get("worker_reachable") is True
        if not reachable:
            research = self.owner._last_worker_status.get("research")
        try:
            reply = await self.service.reply(model, list(self.messages), chat_context(research, reachable=reachable))
            self.messages.append({"role": "assistant", "content": reply})
            self.messages = self.messages[-6:]
            self.transcript.add("Team", reply)
            self.status.setText("May be wrong")
        except asyncio.CancelledError:
            self.status.setText("Cancelled")
        except Exception as error:
            self.status.setText(f"Local AI does not answer: {error}")
        finally:
            self._set_busy(False)
            self.entry.setFocus()  # Disabling the entry moved the focus away.

    def _set_busy(self, busy: bool) -> None:
        for widget in (self.entry, self.model, self.send_button, self.clear_button):
            widget.setEnabled(not busy)
        self.offer(*((self.cancel_button,) if busy else (self.send_button, self.clear_button)))

    def clear(self) -> None:
        self.messages.clear()
        self.transcript.clear()
        self.status.clear()

    def cancel(self) -> None:
        if self._task is not None and not self._task.done():
            self._task.cancel()

    def reject(self) -> None:
        self.cancel()
        super().reject()
