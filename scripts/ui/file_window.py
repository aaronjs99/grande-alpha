"""The one window for files. That of Windows holds up every other window while it is open, and STOP with them."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from PySide6.QtCore import QEvent, Qt
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import (
    QComboBox,
    QDialogButtonBox,
    QFileDialog,
    QHBoxLayout,
    QHeaderView,
    QLineEdit,
    QListView,
    QSizePolicy,
    QSplitter,
    QToolButton,
    QTreeView,
    QWidget,
)

from grande_alpha.ui.picture_window import PictureWindow, bring_up, quiet, stop_seal
from grande_alpha.ui.themes import fit_screen, stylesheet


class FileWindow(QFileDialog):
    """Stands beside the other windows, never modal, and says in itself what is wrong with a choice.

    An existing file is replaced only after a second press, and never where `replace` is false or it is `keep`.
    """

    def __init__(self, window: PictureWindow, title: str, start: Path, kinds: str, *, save: bool, several: bool,
                 replace: bool, keep: Path | None) -> None:
        super().__init__(window, title, str(start.parent if save else start), kinds)
        self._window, self._save, self._may, self._keep, self._existing = window, save, replace, keep, None
        option, mode = QFileDialog.Option, QFileDialog.FileMode
        self.setOptions(option.DontUseNativeDialog | option.DontConfirmOverwrite | option.ReadOnly)
        self.setFileMode(mode.AnyFile if save else mode.ExistingFiles if several else mode.ExistingFile)
        self.setAcceptMode(QFileDialog.AcceptMode.AcceptSave if save else QFileDialog.AcceptMode.AcceptOpen)
        self.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.setMinimumSize(340, 420)
        kind = ("fileTypeLabel", "fileTypeCombo") if ";;" not in kinds else ()
        for name in ("newFolderButton", "listModeButton", "detailModeButton", "backButton", "forwardButton", *kind):
            self.findChild(QWidget, name).hide()
        words = QFileDialog.DialogLabel
        for label, text in ((words.LookIn, "Folder"), (words.FileName, "Name"), (words.FileType, "Kind"), (words.Accept, self._act)):
            self.setLabelText(label, text)
        up = self.findChild(QToolButton, "toParentButton")
        up.setText("Up")
        up.setMaximumSize(80, 80)  # Qt keeps its place for an arrow.
        up.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)
        up.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        table = self.findChild(QTreeView, "treeView")
        table.header().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        table.header().hide()
        for column in range(1, table.model().columnCount()):
            table.hideColumn(column)
        between = self.findChild(QSplitter)
        between.setSizes((170, 510))
        between.setHandleWidth(0)
        self.status = quiet()
        self._name = self.findChild(QLineEdit, "fileNameEdit")
        self._name.setAccessibleName("Name")
        self.findChild(QComboBox, "lookInCombo").setAccessibleName("Folder")
        self._suffix = start.suffix if save else ""
        self._name.textChanged.connect(self._renamed)
        self._name.setText(start.name if save else "")
        self._renamed()
        box, grid = self.findChild(QDialogButtonBox), self.layout()
        box.setOrientation(Qt.Orientation.Horizontal)
        box.setSizePolicy(QSizePolicy.Policy.Maximum, QSizePolicy.Policy.Fixed)
        for button in box.buttons():
            button.setIcon(QIcon())
        first = box.button(QDialogButtonBox.StandardButton.Save if save else QDialogButtonBox.StandardButton.Open)
        first.setObjectName("primary")
        first.style().polish(first)
        grid.setContentsMargins(20, 18, 20, 18)
        grid.addWidget(self._name, 2, 1, 1, 2)
        grid.addWidget(self.status, grid.rowCount(), 0, 1, 3)
        foot = QHBoxLayout()
        foot.addWidget(box)
        foot.addStretch()
        foot.addWidget(stop_seal(self, window.owner))
        grid.addLayout(foot, grid.rowCount(), 0, 1, 3)
        grid.setColumnStretch(1, 1)
        if window._night:
            self.setStyleSheet(stylesheet("night"))
        fit_screen(self, 680, 560)
        window.installEventFilter(self)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self.findChild(QListView, "sidebar").setVisible(self.width() >= 560)

    @property
    def _act(self) -> str:
        return "Save" if self._save else "Open"

    def _renamed(self) -> None:
        self._existing = None
        self.status.setText("" if self._name.text().strip() else "Enter a name" if self._save else "Choose a file")
        self.setLabelText(QFileDialog.DialogLabel.Accept, self._act)

    def _typed(self) -> list[Path]:
        """What stands in the field. Only for several files Qt is asked, because it also returns what is marked in the list."""
        if self.fileMode() == QFileDialog.FileMode.ExistingFiles:
            return [Path(name) for name in dict.fromkeys(self.selectedFiles())]
        if not (name := self._name.text().strip().strip('"')):
            return []
        path = Path(self.directory().absolutePath()) / name
        return [path if path.is_dir() or path.name.lower().endswith(self._suffix.lower()) else path.with_name(f"{path.name}{self._suffix}")]

    def accept(self) -> None:
        """Qt's own answers here would be message boxes that hold up every window."""
        try:
            self._accept_typed()
        except (OSError, ValueError):  # Too long, or with a sign that no name may have.
            self.status.setText("This name cannot be used")

    def _accept_typed(self) -> None:
        files = self._typed()
        if not self._name.text().strip() or not files:
            self._renamed()
        elif folder := next((path for path in files if path.is_dir()), None):
            self.setDirectory(str(folder.resolve()))
            self._name.clear()
        elif not self._save and (missing := next((path for path in files if not path.is_file()), None)):
            self.status.setText(f"Not found: {missing.name}")
        elif self._save and not files[0].parent.is_dir():
            self.status.setText("This folder does not exist")
        elif self._save and files[0].exists() and (not self._may or self._kept(files[0])):
            self.status.setText("This file stays as it is, choose a new name")
        elif self._save and files[0].exists() and self._existing != files[0]:
            self._existing = files[0]
            self.status.setText("This file exists")
            self.setLabelText(QFileDialog.DialogLabel.Accept, "Replace")
        else:
            self.files, self.overwrite = files, self._existing is not None
            self.done(QFileDialog.DialogCode.Accepted)

    def _kept(self, path: Path) -> bool:
        return self._keep is not None and (path.resolve() == self._keep.resolve() or self._keep.exists() and path.samefile(self._keep))

    def eventFilter(self, watched, event) -> bool:
        """It goes with the window that asked."""
        if watched is self._window and event.type() == QEvent.Type.Hide and not event.spontaneous():
            self.reject()
        return super().eventFilter(watched, event)


def close_files(window: QWidget) -> None:
    """Close the window in which this one asks for a file: what was asked for is no longer wanted."""
    for files in window.findChildren(FileWindow, options=Qt.FindChildOption.FindDirectChildrenOnly):
        files.close()


def ask_file(window: PictureWindow, title: str, start: Path, kinds: str, then: Callable, *, save: bool = False,
             several: bool = False, replace: bool = True, keep: Path | None = None) -> None:
    """Ask for a file and go on with `then(path)`; with `then(path, overwrite)` to save and `then(paths)` for several."""
    close_files(window)  # It may ask for something else.
    files = FileWindow(window, title, start, kinds, save=save, several=several, replace=replace, keep=keep)
    files.accepted.connect(lambda: then(files.files[0], files.overwrite) if save else then(files.files if several else files.files[0]))
    bring_up(files)


def not_read(error: OSError) -> str:
    """Why a file could not be read, without its path."""
    return ("This file is gone" if isinstance(error, FileNotFoundError) else
            "GRANDE may not read this file" if isinstance(error, PermissionError) else f"This file cannot be read: {error.strerror}")


def not_saved(error: OSError | ValueError) -> str:
    """Why a file could not be written, without the name of the half-written one."""
    if isinstance(error, PermissionError):  # Also where another program holds the file open.
        return "Not saved: not allowed there, choose another name or folder"
    return f"Not saved: {getattr(error, 'strerror', None) or error}"
