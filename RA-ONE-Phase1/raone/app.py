
import sys
from pathlib import Path
from PySide6.QtCore import Qt, QThread, Signal, QProcess
from PySide6.QtGui import QFont
from PySide6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QLabel, QTextEdit, QLineEdit, QPushButton, QMessageBox, QFrame,
    QDialog, QPlainTextEdit
)

from .brain import get_brain
from .config import DISCORD_BOT_TOKEN


class ReplyWorker(QThread):
    finished_text = Signal(str)
    failed = Signal(str)

    def __init__(self, prompt):
        super().__init__()
        self.prompt = prompt

    def run(self):
        try:
            answer = get_brain().reply("windows:owner", self.prompt, "Owner")
            self.finished_text.emit(answer)
        except Exception as exc:
            self.failed.emit(str(exc))


class AssistWorker(QThread):
    done = Signal(str)
    failed = Signal(str)

    def __init__(self, channel, context, intent):
        super().__init__()
        self.channel = channel
        self.context = context
        self.intent = intent

    def run(self):
        try:
            self.done.emit(
                get_brain().discord_reply(self.channel, self.context, self.intent)
            )
        except Exception as exc:
            self.failed.emit(str(exc))


class DiscordAssistDialog(QDialog):
    """Manual Discord workflow: paste messages -> get reply -> copy -> post by hand."""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("RA-ONE // Discord Assist")
        self.resize(780, 800)
        self.worker = None

        layout = QVBoxLayout(self)
        layout.setContentsMargins(22, 20, 22, 20)
        layout.setSpacing(8)

        title = QLabel("DISCORD ASSIST")
        title.setObjectName("dtitle")
        layout.addWidget(title)
        hint = QLabel(
            "Copy messages from Discord, paste them below, press GENERATE REPLY, "
            "then copy the reply and post it from your RA-ONE account."
        )
        hint.setWordWrap(True)
        hint.setObjectName("hint")
        layout.addWidget(hint)

        layout.addWidget(self._label("1. Channel name (RA-ONE remembers each channel separately)"))
        self.channel = QLineEdit("general")
        layout.addWidget(self.channel)

        layout.addWidget(self._label("2. Paste the Discord messages here"))
        self.context = QPlainTextEdit()
        self.context.setPlaceholderText(
            "Example:\nRahul: bro what do you think about gold today?\n"
            "Amit: RA-ONE is quiet today lol"
        )
        layout.addWidget(self.context, 3)

        layout.addWidget(self._label("3. Optional: what do you want RA-ONE to say or do? (leave empty to let it decide)"))
        self.intent = QLineEdit()
        self.intent.setPlaceholderText("e.g. reply with a joke, disagree politely, keep it short")
        self.intent.returnPressed.connect(self.generate)
        layout.addWidget(self.intent)

        row = QHBoxLayout()
        self.generate_button = QPushButton("GENERATE REPLY")
        self.generate_button.clicked.connect(self.generate)
        self.clear_button = QPushButton("CLEAR MESSAGES")
        self.clear_button.setObjectName("secondary")
        self.clear_button.clicked.connect(self.clear_messages)
        row.addWidget(self.generate_button)
        row.addWidget(self.clear_button)
        row.addStretch()
        layout.addLayout(row)

        layout.addWidget(self._label("4. RA-ONE's reply (you can edit it before copying)"))
        self.output = QPlainTextEdit()
        self.output.setPlaceholderText("The reply will appear here.")
        layout.addWidget(self.output, 2)

        bottom = QHBoxLayout()
        self.copy_button = QPushButton("COPY REPLY")
        self.copy_button.clicked.connect(self.copy_reply)
        self.status = QLabel("Ready.")
        self.status.setObjectName("hint")
        bottom.addWidget(self.copy_button)
        bottom.addWidget(self.status, 1)
        layout.addLayout(bottom)

        self.setStyleSheet("""
            QDialog { background:#09090d; color:#e8e8ed; }
            QLabel#dtitle { color:#f4f4f7; font-size:22px; font-weight:900; letter-spacing:4px; }
            QLabel#hint { color:#a4a4ae; font-size:11px; }
            QLabel#sec { color:#d6d6df; font-size:11px; font-weight:bold; margin-top:6px; }
            QPlainTextEdit, QLineEdit {
                background:#15151d; border:1px solid #383842; border-radius:8px;
                padding:10px; color:white; font-size:13px;
            }
            QPlainTextEdit:focus, QLineEdit:focus { border:1px solid #d82d48; }
            QPushButton {
                background:#a91630; color:white; border:0; border-radius:8px;
                padding:11px 16px; font-weight:bold; letter-spacing:1px;
            }
            QPushButton:hover { background:#d32343; }
            QPushButton:disabled { background:#393941; color:#888; }
            QPushButton#secondary { background:#2a2a34; }
            QPushButton#secondary:hover { background:#3a3a46; }
        """)

    @staticmethod
    def _label(text):
        lab = QLabel(text)
        lab.setObjectName("sec")
        return lab

    def generate(self):
        if self.worker and self.worker.isRunning():
            return
        context = self.context.toPlainText().strip()
        intent = self.intent.text().strip()
        if not context and not intent:
            self.status.setText("Paste some Discord messages or type an instruction first.")
            return
        self.generate_button.setEnabled(False)
        self.status.setText("RA-ONE is thinking...")
        self.worker = AssistWorker(self.channel.text(), context, intent)
        self.worker.done.connect(self._on_done)
        self.worker.failed.connect(self._on_failed)
        self.worker.start()

    def _on_done(self, answer):
        self.output.setPlainText(answer)
        self.generate_button.setEnabled(True)
        self.status.setText("Reply ready. Press COPY REPLY, or GENERATE REPLY again for a new one.")

    def _on_failed(self, error):
        self.generate_button.setEnabled(True)
        self.status.setText("Error: " + error[:200])

    def copy_reply(self):
        text = self.output.toPlainText().strip()
        if not text:
            self.status.setText("Nothing to copy yet.")
            return
        QApplication.clipboard().setText(text)
        self.status.setText("Copied. Paste it into Discord on your RA-ONE account.")

    def clear_messages(self):
        self.context.clear()
        self.intent.clear()
        self.output.clear()
        self.status.setText("Cleared. (RA-ONE's memory of this channel is kept.)")


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("RA-ONE // Command Interface")
        self.resize(1050, 720)
        self.setMinimumSize(760, 540)
        self.reply_worker = None
        self.discord_process = None
        self.assist_dialog = None

        central = QWidget()
        central.setObjectName("central")
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(16)

        header = QHBoxLayout()
        title_col = QVBoxLayout()
        title = QLabel("RA-ONE")
        title.setObjectName("title")
        subtitle = QLabel("AUTONOMOUS INTELLIGENCE // PHASE 1")
        subtitle.setObjectName("subtitle")
        title_col.addWidget(title)
        title_col.addWidget(subtitle)
        header.addLayout(title_col)
        header.addStretch()
        self.status_label = QLabel("CORE: STANDBY")
        self.status_label.setObjectName("status")
        header.addWidget(self.status_label, alignment=Qt.AlignVCenter)
        layout.addLayout(header)

        line = QFrame()
        line.setFrameShape(QFrame.HLine)
        line.setObjectName("line")
        layout.addWidget(line)

        self.chat = QTextEdit()
        self.chat.setReadOnly(True)
        self.chat.setPlaceholderText("Awaiting your command...")
        self.chat.setObjectName("chat")
        self.chat.append(
            '<span style="color:#ff334f"><b>RA-ONE //</b></span> '
            'Systems initialized. I am listening.'
        )
        layout.addWidget(self.chat, 1)

        input_row = QHBoxLayout()
        self.entry = QLineEdit()
        self.entry.setPlaceholderText("Enter command...")
        self.entry.returnPressed.connect(self.send_message)
        self.send_button = QPushButton("TRANSMIT")
        self.send_button.clicked.connect(self.send_message)
        input_row.addWidget(self.entry, 1)
        input_row.addWidget(self.send_button)
        layout.addLayout(input_row)

        bottom = QHBoxLayout()
        self.assist_button = QPushButton("DISCORD ASSIST")
        self.assist_button.clicked.connect(self.open_assist)
        self.discord_button = QPushButton("INITIALIZE DISCORD")
        self.discord_button.clicked.connect(self.start_discord)
        self.discord_status = QLabel("DISCORD: OFFLINE")
        self.discord_status.setObjectName("muted")
        bottom.addWidget(self.assist_button)
        bottom.addWidget(self.discord_button)
        bottom.addWidget(self.discord_status)
        bottom.addStretch()
        footer = QLabel("LOCAL MEMORY ENABLED  •  GEMINI AI CORE")
        footer.setObjectName("muted")
        bottom.addWidget(footer)
        layout.addLayout(bottom)

        self.setStyleSheet("""
            QWidget#central { background:#09090d; color:#e8e8ed; }
            QLabel#title { color:#f4f4f7; font-size:38px; font-weight:900; letter-spacing:5px; }
            QLabel#subtitle { color:#a4a4ae; font-size:10px; letter-spacing:3px; }
            QLabel#status { color:#ff4058; font-size:11px; font-weight:bold; letter-spacing:2px; }
            QLabel#muted { color:#777782; font-size:10px; letter-spacing:1px; }
            QTextEdit#chat {
                background:#111117; border:1px solid #292932; border-radius:10px;
                padding:16px; color:#e6e6eb; font-size:14px;
            }
            QLineEdit {
                background:#15151d; border:1px solid #383842; border-radius:8px;
                padding:14px; color:white; font-size:14px;
            }
            QLineEdit:focus { border:1px solid #d82d48; }
            QPushButton {
                background:#a91630; color:white; border:0; border-radius:8px;
                padding:13px 18px; font-weight:bold; letter-spacing:1px;
            }
            QPushButton:hover { background:#d32343; }
            QPushButton:disabled { background:#393941; color:#888; }
            QFrame#line { color:#292932; }
        """)
        self.entry.setFocus()

    def open_assist(self):
        # Separate window; the main chat stays usable while it is open.
        if self.assist_dialog is None:
            self.assist_dialog = DiscordAssistDialog()
        self.assist_dialog.show()
        self.assist_dialog.raise_()
        self.assist_dialog.activateWindow()

    def send_message(self):
        prompt = self.entry.text().strip()
        if not prompt:
            return
        self.entry.clear()
        self.chat.append(f'<p><b style="color:#d6d6df">YOU //</b> {self._safe(prompt)}</p>')
        self.entry.setEnabled(False)
        self.send_button.setEnabled(False)
        self.status_label.setText("CORE: PROCESSING")
        self.reply_worker = ReplyWorker(prompt)
        self.reply_worker.finished_text.connect(self.on_reply)
        self.reply_worker.failed.connect(self.on_error)
        self.reply_worker.start()

    def on_reply(self, answer):
        self.chat.append(
            f'<p><b style="color:#ff4058">RA-ONE //</b> {self._safe(answer).replace(chr(10), "<br>")}</p>'
        )
        self._restore_input()

    def on_error(self, error):
        self.chat.append(
            f'<p><b style="color:#ff4058">SYSTEM ERROR //</b> {self._safe(error)}</p>'
        )
        self._restore_input()

    def _restore_input(self):
        self.entry.setEnabled(True)
        self.send_button.setEnabled(True)
        self.status_label.setText("CORE: ONLINE")
        self.entry.setFocus()

    @staticmethod
    def _safe(value):
        return (str(value).replace("&", "&amp;").replace("<", "&lt;")
                .replace(">", "&gt;"))

    def start_discord(self):
        if self.discord_process and self.discord_process.state() != QProcess.NotRunning:
            return
        if not DISCORD_BOT_TOKEN:
            QMessageBox.information(
                self, "Discord setup",
                "This button starts an official Discord bot, which you are not using.\n\n"
                "Use DISCORD ASSIST instead to work with your second account."
            )
            return
        self.discord_process = QProcess(self)
        self.discord_process.setWorkingDirectory(str(Path(__file__).resolve().parent.parent))
        self.discord_process.setProgram(sys.executable)
        self.discord_process.setArguments(["-m", "raone.discord_bot"])
        self.discord_process.readyReadStandardOutput.connect(self._discord_output)
        self.discord_process.readyReadStandardError.connect(self._discord_error)
        self.discord_process.started.connect(
            lambda: self.discord_status.setText("DISCORD: STARTING")
        )
        self.discord_process.finished.connect(
            lambda *_: self.discord_status.setText("DISCORD: OFFLINE")
        )
        self.discord_process.start()
        self.discord_button.setText("DISCORD STARTED")
        self.discord_status.setText("DISCORD: STARTING")

    def _discord_output(self):
        data = bytes(self.discord_process.readAllStandardOutput()).decode(errors="replace").strip()
        if data:
            self.discord_status.setText("DISCORD: " + data.splitlines()[-1][:70])

    def _discord_error(self):
        data = bytes(self.discord_process.readAllStandardError()).decode(errors="replace").strip()
        if data:
            self.discord_status.setText("DISCORD: CHECK CONSOLE")

    def closeEvent(self, event):
        if self.assist_dialog is not None:
            self.assist_dialog.close()
        if self.discord_process and self.discord_process.state() != QProcess.NotRunning:
            self.discord_process.terminate()
            if not self.discord_process.waitForFinished(2500):
                self.discord_process.kill()
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setFont(QFont("Segoe UI", 10))
    window = MainWindow()
    window.show()
    sys.exit(app.exec())


if __name__ == "__main__":
    main()
