"""Native desktop search. Indexing and IMAP run outside Qt's event loop."""

import imaplib
import re
import subprocess
import sys
from concurrent.futures import CancelledError
from html import escape
from pathlib import Path
from time import monotonic

from PySide6.QtCore import Qt, QThread, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon, QPixmap
from PySide6.QtWidgets import (
    QApplication,
    QButtonGroup,
    QCheckBox,
    QDialog,
    QFileDialog,
    QFormLayout,
    QFrame,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QScrollArea,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from .workspace import Workspace

STYLE = """
QWidget { color:#1e3049; font-size:14px; }
QWidget#main, QScrollArea, QWidget#results {background:#f4f6fb; border:0}
QFrame#rail {background:#12243e}
#rail QLabel {color:#b4c6df; font-size:13px}
#rail QLabel#brand {color:white; font-size:23px; font-weight:700}
#rail QLabel#section {color:#93b2d8; font-size:11px; font-weight:bold; letter-spacing:1px}
QLabel#heading {font-size:29px; font-weight:700; color:#152643}
QLabel#title {font-size:17px; font-weight:600}
QLabel#muted {color:#526782; font-size:13px}
QLabel#tag {background:#e2f5ee; color:#146b57; border-radius:9px; font-size:12px; padding:4px 10px}
QPushButton {background:#e5edfc; color:#234a92; font-weight:600; padding:10px 15px; border:0; border-radius:9px}
QPushButton:hover {background:#d6e5ff}
QPushButton:checked, QPushButton#primary {background:#265ce4; color:white}
QPushButton#primary:hover {background:#174ac9}
#rail QPushButton {background:#223b5c; color:#f1f6ff; text-align:left; padding:12px}
#rail QPushButton:hover {background:#30527c}
QPushButton:disabled, #rail QPushButton:disabled {background:#dce1ea; color:#677489}
QPushButton:focus, QLineEdit:focus {border:2px solid #759ffb}
QLineEdit, QSpinBox {background:white; border:1px solid #d5deed; border-radius:9px; padding:10px; selection-background-color:#336bea}
QLineEdit#query {font-size:17px; padding:13px}
QFrame#card {background:white; border:1px solid #dce4ef; border-radius:14px}
QDialog {background:#f4f6fb}
QCheckBox {spacing:7px}
"""


def label(text, name="", wrap=False):
    item = QLabel()
    item.setTextFormat(Qt.PlainText)
    item.setText(text)
    item.setObjectName(name)
    item.setWordWrap(wrap)
    return item


def button(text, fn, primary=False):
    b = QPushButton(text)
    b.setCursor(Qt.PointingHandCursor)
    b.setObjectName("primary" if primary else "")
    b.clicked.connect(fn)
    return b


def symbol(path, color="#75d9cf", size=36):
    svg = f'<svg xmlns="http://www.w3.org/2000/svg" width="{size}" height="{size}" viewBox="0 0 24 24"><path d="{path}" stroke="{color}" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" fill="none"/></svg>'
    pix = QPixmap()
    pix.loadFromData(svg.encode(), "SVG")
    return pix


LENS = "M18 10a8 8 0 1 1-16 0 8 8 0 0 1 16 0M16 16l6 6M6 9h8M6 12h5"
MAIL = "M2 5h20v14H2zM2 6l10 7L22 6"
FOLDER = "M2 5h8l2 3h10v12H2z"
FILE = "M5 2h10l4 4v16H5zM9 10h6M9 14h6M9 18h4"


class MailDialog(QDialog):
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Подключить почту")
        self.setMinimumWidth(480)
        form = QFormLayout(self)
        form.setContentsMargins(25, 25, 25, 25)
        form.setSpacing(14)
        form.addRow(label("Получить входящие", "title"))
        self.address, self.host, self.secret = QLineEdit(), QLineEdit(), QLineEdit()
        self.address.setPlaceholderText("name@example.org")
        self.host.setPlaceholderText("imap.example.org")
        self.secret.setEchoMode(QLineEdit.Password)
        self.port = QSpinBox()
        self.port.setRange(1, 65535)
        self.port.setValue(993)
        self.limit = QSpinBox()
        self.limit.setRange(1, 10000)
        self.limit.setValue(500)
        form.addRow("Адрес почты", self.address)
        form.addRow("Сервер IMAP", self.host)
        form.addRow("Пароль приложения", self.secret)
        form.addRow("Порт IMAPS", self.port)
        form.addRow("Лимит писем", self.limit)
        form.addRow(
            label(
                "Проверьте адрес сервера перед отправкой пароля. IMAP через TLS. Копии писем сохранятся на этом компьютере. Пароль на диск не записывается.",
                "muted",
                True,
            )
        )
        self.submit = button("Получить письма", self.accept, True)
        form.addRow(button("Отмена", self.reject), self.submit)
        for edit in (self.address, self.host, self.secret):
            edit.textChanged.connect(self.validate)
        self.validate()

    def validate(self):
        valid = re.fullmatch(r"[a-zA-Z0-9.-]+", self.host.text().strip())
        self.submit.setEnabled(bool(valid and self.address.text().strip() and self.secret.text()))


class Task(QThread):
    changed = Signal(str)
    last_report = 0.0

    def report(self, message):
        if self.isInterruptionRequested():
            raise CancelledError
        if monotonic() - self.last_report > 0.15:
            self.changed.emit(message)
            self.last_report = monotonic()

    def __init__(self, fn):
        super().__init__()
        self.fn = fn
        self.error = ""
        self.result = None

    def run(self):
        try:
            self.result = self.fn()
        except CancelledError:
            self.error = "Операция отменена. Скачанные письма остались на диске."
        except imaplib.IMAP4.error:
            self.error = "Проверьте IMAP, адрес и пароль приложения."
        except OSError:
            self.error = "Проверьте доступ к папке или соединение с сервером."
        except Exception:  # noqa: BLE001 - never display credentials or raw server responses
            self.error = "Операция не выполнена. Проверьте источник, модели и запрос."
        finally:
            self.fn = None


class Window(QWidget):
    def __init__(self, workspace):
        super().__init__()
        self.ws = workspace
        self.job = None
        self.hits = []
        self.last_query = ""
        self.setWindowTitle("Контекст · Почта и документы")
        self.setWindowIcon(QIcon(symbol(LENS)))
        self.resize(1110, 750)
        self.setMinimumSize(920, 620)
        self.setObjectName("main")
        self.setStyleSheet(STYLE)
        layout = QHBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        rail = QFrame()
        rail.setObjectName("rail")
        rail.setFixedWidth(252)
        layout.addWidget(rail)
        sidebar = QVBoxLayout(rail)
        sidebar.setContentsMargins(20, 32, 20, 26)
        sidebar.setSpacing(12)
        logo = QHBoxLayout()
        icon = label("")
        icon.setPixmap(symbol(LENS))
        logo.addWidget(icon)
        logo.addWidget(label("Контекст", "brand"), 1)
        sidebar.addLayout(logo)
        sidebar.addSpacing(28)
        sidebar.addWidget(label("ИСТОЧНИКИ", "section"))
        for title, fn, shape in (
            ("  Выбрать папку", self.folder, FOLDER),
            ("  Подключить почту", self.mail, MAIL),
        ):
            action = button(title, fn)
            action.setIcon(QIcon(symbol(shape, size=22)))
            sidebar.addWidget(action)
        self.sources = label("", wrap=True)
        sidebar.addWidget(self.sources)
        self.refresh = button(
            "Обновить индекс", lambda: self.start(lambda: self.ws.update(self.ws.sources))
        )
        sidebar.addWidget(self.refresh)
        self.reset = button(
            "Отключить источники", lambda: self.start(lambda: self.ws.update({}), cancellable=False)
        )
        sidebar.addWidget(self.reset)
        self.problems = button("Пропуски", self.warnings)
        sidebar.addWidget(self.problems)
        sidebar.addStretch()
        self.demo = button("Попробовать на примере", self.example)
        sidebar.addWidget(self.demo)
        sidebar.addWidget(label("Поиск на этом компьютере", wrap=True))
        self.engine = label("")
        sidebar.addWidget(self.engine)
        main = QVBoxLayout()
        main.setContentsMargins(32, 32, 32, 18)
        main.setSpacing(16)
        layout.addLayout(main, 1)
        main.addWidget(label("Поиск по содержимому", "heading"))
        row = QHBoxLayout()
        self.query = QLineEdit()
        self.query.setClearButtonEnabled(True)
        self.query.setObjectName("query")
        self.query.setPlaceholderText("Введите слово или фразу")
        self.query.returnPressed.connect(self.search)
        row.addWidget(self.query, 1)
        self.go = button("Найти", self.search, True)
        self.go.setFixedSize(112, 48)
        row.addWidget(self.go)
        main.addLayout(row)
        controls = QHBoxLayout()
        self.tabs = QButtonGroup(self)
        for n, title in enumerate(["Все", "Письма", "Файлы", "Вложения"]):
            tab = button(title, self.render)
            tab.setCheckable(True)
            self.tabs.addButton(tab, n)
            controls.addWidget(tab)
        self.tabs.button(0).setChecked(True)
        controls.addStretch()
        self.direct = QCheckBox("Только по слову")
        self.direct.toggled.connect(self.search)
        controls.addWidget(self.direct)
        main.addLayout(controls)
        self.status = label("", "muted", True)
        info = QHBoxLayout()
        info.addWidget(self.status, 1)
        self.cancel = button("Отменить", self.cancel_job)
        self.cancel.hide()
        info.addWidget(self.cancel)
        main.addLayout(info)
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        main.addWidget(self.scroll, 1)
        self.sync_controls()
        self.render()
        if self.ws.snapshot.exists():
            self.reset.setVisible(True)
            self.start(self.ws.resume, "Проверяем сохранённый индекс…")

    def sync_controls(self):
        items = self.ws.sources
        self.sources.setText(
            "\n".join(f"{k}  ·  {v.name[:20]}" if k == "Папка" else k for k, v in items.items())
            or "Нет подключённых источников"
        )
        self.sources.setToolTip("\n".join(str(v) for v in items.values()))
        self.engine.setText(
            "BGE-M3 + BM25"
            if self.ws.index and self.ws.index.encoder
            else "BM25 · локальный словарь"
        )
        self.refresh.setVisible(bool(items))
        self.reset.setVisible(bool(items) or self.ws.snapshot.exists())
        self.demo.setVisible(not items or "Пример" in items)
        self.problems.setVisible(bool(self.ws.warnings))
        self.problems.setText(f"Пропуски · {len(self.ws.warnings)}")
        self.go.setEnabled(bool(items))

    def warnings(self):
        box = QMessageBox(self)
        box.setTextFormat(Qt.PlainText)
        box.setText("\n".join(self.ws.warnings[:15]))
        box.exec()

    def folder(self):
        path = QFileDialog.getExistingDirectory(self, "Выберите папку с документами")
        if path:
            self.start(lambda: self.ws.folder(path))

    def mail(self):
        form = MailDialog(self)
        if form.exec():
            host, user = form.host.text().strip(), form.address.text().strip()
            password, limit, port = form.secret.text(), form.limit.value(), form.port.value()
            form.secret.clear()
            self.start(lambda: self.ws.mail(host, user, password, limit, port), "Получаем письма…")
        form.deleteLater()

    def example(self):
        self.query.setText("Орион")
        self.start(self.ws.example)

    def cancel_job(self):
        if self.job:
            self.job.requestInterruption()
            self.cancel.setEnabled(False)
            self.status.setText("Завершаем текущую операцию…")

    def start(self, fn, message="Индексируем документы…", *, cancellable=True):
        if self.job:
            return
        self.status.setText(message)
        self.blocked = [
            self.query,
            self.direct,
            *(b for b in self.findChildren(QPushButton) if b.window() == self and b.isEnabled()),
        ]
        for item in self.blocked:
            item.setEnabled(False)
        self.job = Task(fn)
        if cancellable:
            self.cancel.setEnabled(True)
            self.cancel.show()
            self.job.changed.connect(self.status.setText)
            self.ws.progress = self.job.report
        self.job.finished.connect(self.done)
        self.job.start()

    def done(self):
        job, self.job = self.job, None
        job.deleteLater()
        self.ws.progress = None
        self.cancel.hide()
        for item in self.blocked:
            item.setEnabled(True)
        self.blocked = []
        self.sync_controls()
        if job.error:
            self.status.setText(job.error)
            return
        if isinstance(job.result, str):
            self.hits = []
            self.last_query = ""
            self.tabs.button(0).setChecked(True)
            self.render()
            self.status.setText(job.result if self.ws.sources else "Источники отключены")
            if self.ws.sources and self.query.text().strip():
                self.search()
        else:
            self.hits = job.result
            self.last_query = self.query.text().strip()
            self.render()
        self.query.setFocus()

    def search(self):
        text = self.query.text().strip()
        if not text or not self.ws.sources:
            self.status.setText(
                "Введите запрос" if self.ws.sources else "Сначала добавьте источник"
            )
            return
        exact = self.direct.isChecked()
        self.start(lambda: self.ws.search(text, exact), "Ищем совпадения…", cancellable=False)

    def render(self):
        content = QWidget()
        content.setObjectName("results")
        self.cards = QVBoxLayout(content)
        self.cards.setContentsMargins(0, 0, 8, 0)
        self.cards.setSpacing(12)
        self.cards.setAlignment(Qt.AlignTop)
        self.scroll.setWidget(content)
        if not self.last_query:
            self.status.clear()
            if self.ws.sources:
                self.cards.addWidget(label("Введите слово и нажмите Enter.", "title"))
            else:
                start = QFrame()
                start.setObjectName("card")
                intro = QVBoxLayout(start)
                intro.setContentsMargins(32, 32, 32, 32)
                intro.setSpacing(15)
                glass = label("")
                glass.setPixmap(symbol(LENS, "#265ce4", 54))
                intro.addWidget(glass)
                intro.addWidget(label("С чего начать?", "title"))
                intro.addWidget(
                    label(
                        "Выберите папку или подключите почту слева. Одним запросом можно искать в обоих источниках, включая вложения.",
                        "muted",
                        True,
                    )
                )
                intro.addWidget(
                    button("Посмотреть пример поиска «Орион»", self.example, True), 0, Qt.AlignLeft
                )
                self.cards.addWidget(start)
            return
        selected = self.tabs.checkedId()
        self.visible = [h for h in self.hits if not selected or kind(h.source) == selected]
        self.status.setText(
            f"«{self.last_query[:55]}»   ·   Найдено {len(self.visible)} из {len(self.hits)}"
        )
        if not self.visible:
            self.cards.addWidget(
                label("Совпадений нет. Измените запрос или фильтр.", "muted", True)
            )
        self.more(0)

    def more(self, offset):
        for hit in self.visible[offset : offset + 25]:
            card = QFrame()
            card.setObjectName("card")
            stack = QVBoxLayout(card)
            stack.setContentsMargins(19, 16, 19, 16)
            stack.setSpacing(10)
            top = QHBoxLayout()
            icon = label("")
            icon.setPixmap(symbol(MAIL if kind(hit.source) == 1 else FILE, "#265ce4", 21))
            top.addWidget(icon)
            title = label(Path(hit.source).name, "title", True)
            title.setToolTip(hit.source)
            top.addWidget(title, 1)
            top.addWidget(
                label(
                    {"direct": "По слову", "context": "По смыслу", "related": "Связь"}[hit.group],
                    "tag",
                )
            )
            stack.addLayout(top)
            snippet = label("", wrap=True)
            snippet.setTextFormat(Qt.RichText)
            snippet.setTextInteractionFlags(Qt.TextSelectableByMouse)
            parts = re.split(
                "(" + re.escape(self.last_query) + ")", hit.snippet, flags=re.IGNORECASE
            )
            snippet.setText(
                "".join(
                    f'<b style="color:#225ad6">{escape(t)}</b>' if i % 2 else escape(t)
                    for i, t in enumerate(parts)
                )
            )
            stack.addWidget(snippet)
            bottom = QHBoxLayout()
            bottom.addWidget(label(hit.reason, "muted", True), 1)
            bottom.addWidget(
                button("Показать в папке", lambda checked=False, s=hit.source: self.reveal(s))
            )
            stack.addLayout(bottom)
            self.cards.addWidget(card)
        if offset + 25 < len(self.visible):

            def next_page():
                more.deleteLater()
                self.more(offset + 25)

            more = button("Ещё результаты", next_page)
            self.cards.addWidget(more)

    def reveal(self, source):
        name, relative = source.split("/", 1)
        root = self.ws.sources[name]
        path = (root / relative.split(" → ", 1)[0]).resolve()
        if not path.is_relative_to(root) or not path.is_file():
            self.status.setText("Источник недоступен. Обновите индекс.")
        elif sys.platform == "darwin":
            subprocess.Popen(["/usr/bin/open", "-R", str(path)])
        else:
            QDesktopServices.openUrl(QUrl.fromLocalFile(str(path.parent)))

    def closeEvent(self, event):
        if self.job:
            self.status.setText("Дождитесь завершения операции перед выходом.")
            event.ignore()
        else:
            self.ws.close()
            event.accept()


def kind(source):
    if " → " in source:
        return 3
    return 1 if source.lower().endswith(".eml") else 2


def main():
    app = QApplication(sys.argv)
    app.setStyle("Fusion")
    window = Window(Workspace())
    window.show()
    return app.exec()


if __name__ == "__main__":
    sys.exit(main())
