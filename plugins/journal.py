#!/usr/bin/python3

import plugins
import os
import json
import re
from datetime import datetime
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QHBoxLayout, QStackedWidget, QListWidget, QListWidgetItem, QTextEdit, QSplitter, QLabel, QPushButton, QLineEdit, QComboBox, QToolButton, QCheckBox, QFileDialog
from PyQt6.QtGui import QStandardItem, QStandardItemModel, QFont, QTextCursor, QTextCharFormat, QColor, QPalette, QPainter
from PyQt6.QtCore import Qt, QProcess, QProcessEnvironment, QLocale, QPoint, QTimer


AUDIT_TIMESTAMP = re.compile(r"\bmsg=audit\(([0-9]+)(?:\.[0-9]+)?:[0-9]+\)")


def timestamp_prefix(timestamp, units_per_second=1):
    try:
        seconds = int(timestamp) // units_per_second
        return datetime.fromtimestamp(seconds).isoformat(" ", timespec="seconds") + " "
    except (TypeError, ValueError, OverflowError, OSError):
        return ""


class LoadingSpinner(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.angle = 0
        self.timer = QTimer(self)
        self.timer.setInterval(80)
        self.timer.timeout.connect(self.rotate)
        self.setFixedSize(22, 22)
        self.hide()

    def start(self):
        self.show()
        if not self.timer.isActive():
            self.timer.start()

    def stop(self):
        self.timer.stop()
        self.hide()

    def rotate(self):
        self.angle = (self.angle + 45) % 360
        self.update()

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = self.palette().color(QPalette.ColorRole.Text)
        painter.setPen(Qt.PenStyle.NoPen)
        for i in range(8):
            color.setAlpha(35 + i * 28)
            painter.setBrush(color)
            painter.save()
            painter.translate(self.width() / 2, self.height() / 2)
            painter.rotate(self.angle + i * 45)
            painter.drawRoundedRect(-2, -9, 4, 7, 2, 2)
            painter.restore()

class JournalsWidget(QWidget):
    def __init__(self, main_window = None):
        super().__init__()
        self.main_window = main_window
        self.limit = 100
        self.limit_values = [10, 20, 50, 100, 200, 500, 1000]
        self.page = 0

        self.proc = None
        self.stdout_buf = []
        self.stderr_buf = []
        self.loading = False
        self.has_more_older = False
        self.current_fetch_lines = 0
        self.rescan_target = 0

        self.text = None
        self.btn_prev = None
        self.btn_next = None
        self.combo_limit = None

        self.btn_filters = None
        self.filters_popup = None
        self.filter_checks = []
        self.filter_items = []

        self.btn_journal = None
        self.journal_popup = None
        self.journal_checks = []
        self.cb_audit = None
        self.cb_journal = None

        self.edit_query = None
        self.search_spinner = None

        self.combo_export = None
        self.btn_export = None

        self.proc_export = None
        self.proc_formats = None
        self.output_formats = []

        self.current_source = "journalctl"

        self.proc_audit = None
        self.audit_cache_path = "/tmp/altcenter_audit.log"
        self.audit_copy_mode = 0
        self.audit_cache_ready = False

        self.is_expert_mode = False
        self.pending_load = False
        self.pending_fetch_lines = None
        self.search_timer = QTimer(self)
        self.search_timer.setSingleShot(True)
        self.search_timer.setInterval(300)
        self.search_timer.timeout.connect(self.on_query_apply)

        self.initUI()
        self.initProcess()
        self.loadOutputFormats()
        self.loadJournal()

    def set_expert_mode(self, enabled: bool):
        self.is_expert_mode = bool(enabled)

        if self.cb_audit != None:
            self.cb_audit.setVisible(self.is_expert_mode)

            if not self.is_expert_mode and self.cb_audit.isChecked():
                self.cb_audit.blockSignals(True)
                self.cb_audit.setChecked(False)
                self.cb_audit.blockSignals(False)

                if self.cb_journal != None:
                    self.cb_journal.blockSignals(True)
                    self.cb_journal.setChecked(True)
                    self.cb_journal.blockSignals(False)

                self.current_source = "journalctl"
                self.btn_journal.setText("journalctl")
                self.page = 0
                self.loadJournal()

        if self.journal_popup != None:
            self.journal_popup.adjustSize()

    def initUI(self):
        self.filter_items = [
            ("kernel", self.tr("Kernel")),
            ("sshd.service", "sshd.service"),
            ("NetworkManager.service", "NetworkManager.service"),
            ("systemd-logind.service", "systemd-logind.service"),
            ("polkit.service", "polkit.service"),
            ("lightdm.service", "lightdm.service"),
            ("gdm.service", "gdm.service"),
            ("gnome-shell", self.tr("GNOME Shell")),
            ("wpa_supplicant.service", "wpa_supplicant.service"),
            ("udisks2.service", "udisks2.service"),
            ("packagekit.service", "packagekit.service"),
            ("xrdp.service", "xrdp.service"),
            ("dbus.service", "dbus.service"),
        ]

        layout = QVBoxLayout()
        layout.setContentsMargins(10, 10, 10, 10)

        top = QHBoxLayout()

        top.addWidget(QLabel(self.tr("Journal:")))

        self.btn_journal = QToolButton()
        self.btn_journal.setText("journald")
        self.btn_journal.clicked.connect(self.toggle_journal_popup)
        top.addWidget(self.btn_journal, 0, Qt.AlignmentFlag.AlignLeft)

        top.addSpacing(10)

        top.addWidget(QLabel(self.tr("Filters:")))

        self.btn_filters = QToolButton()
        self.btn_filters.setText(self.tr("Select filters"))
        self.btn_filters.clicked.connect(self.toggle_filters_popup)
        top.addWidget(self.btn_filters, 0, Qt.AlignmentFlag.AlignLeft)

        top.addSpacing(10)
        top.addWidget(QLabel(self.tr("Text:")))

        self.edit_query = QLineEdit()
        self.edit_query.setPlaceholderText(self.tr("Type to filter..."))
        self.edit_query.setClearButtonEnabled(True)
        self.edit_query.returnPressed.connect(self.on_query_apply)
        self.edit_query.textChanged.connect(self.on_query_text_changed)
        top.addWidget(self.edit_query, 1)

        self.search_spinner = LoadingSpinner(self)
        self.search_spinner.setToolTip(self.tr("Searching..."))
        top.addWidget(self.search_spinner)

        top.addStretch(1)
        layout.addLayout(top)

        self.initJournalPopup()
        self.initFiltersPopup()

        self.text = QTextEdit()
        self.text.setReadOnly(True)
        self.text.setLineWrapMode(QTextEdit.LineWrapMode.NoWrap)

        f = QFont()
        f.setStyleHint(QFont.StyleHint.Monospace)
        self.text.setFont(f)

        layout.addWidget(self.text, 1)

        bottom = QHBoxLayout()

        self.combo_export = QComboBox()
        self.combo_export.addItem(self.tr("Whole journal"), "all")
        self.combo_export.addItem(self.tr("This page"), "page")
        bottom.addWidget(self.combo_export)

        self.btn_export = QPushButton(self.tr("Save"))
        self.btn_export.clicked.connect(self.on_export_clicked)
        bottom.addWidget(self.btn_export)

        bottom.addStretch(1)

        self.btn_prev = QPushButton(self.tr("Back"))
        self.btn_prev.clicked.connect(self.on_prev_clicked)

        self.btn_next = QPushButton(self.tr("Forward"))
        self.btn_next.clicked.connect(self.on_next_clicked)

        bottom.addWidget(self.btn_prev)
        bottom.addWidget(self.btn_next)

        bottom.addSpacing(10)
        bottom.addWidget(QLabel(self.tr("Lines:")))

        self.combo_limit = QComboBox()
        for v in self.limit_values:
            self.combo_limit.addItem(str(v), v)

        idx = self.combo_limit.findData(self.limit)
        if idx >= 0:
            self.combo_limit.setCurrentIndex(idx)

        self.combo_limit.currentIndexChanged.connect(self.on_limit_changed)
        bottom.addWidget(self.combo_limit)

        layout.addLayout(bottom)
        self.setLayout(layout)

        self.update_nav_buttons()

    def initJournalPopup(self):
        self.journal_popup = QWidget(self, Qt.WindowType.Popup)
        layout = QVBoxLayout()
        layout.setContentsMargins(8, 8, 8, 8)
        layout.setSpacing(4)

        self.journal_checks = []

        self.cb_journal = QCheckBox("journald")
        self.cb_journal.setChecked(True)
        self.cb_journal.stateChanged.connect(self.on_journal_changed)

        self.cb_audit = QCheckBox("auditd")
        self.cb_audit.stateChanged.connect(self.on_journal_changed)

        self.journal_checks.append(self.cb_journal)
        self.journal_checks.append(self.cb_audit)

        layout.addWidget(self.cb_journal)
        layout.addWidget(self.cb_audit)

        self.journal_popup.setLayout(layout)
        self.journal_popup.adjustSize()

        self.set_expert_mode(self.is_expert_mode)

    def toggle_journal_popup(self):
        if self.journal_popup.isVisible():
            self.journal_popup.hide()
            return

        self.journal_popup.adjustSize()
        pos = self.btn_journal.mapToGlobal(QPoint(0, self.btn_journal.height()))
        self.journal_popup.move(pos)
        self.journal_popup.show()

    def on_journal_changed(self, state):
        cb = self.sender()
        if state != Qt.CheckState.Checked.value:
            return

        if cb == self.cb_audit and not self.is_expert_mode:
            self.cb_audit.blockSignals(True)
            self.cb_audit.setChecked(False)
            self.cb_audit.blockSignals(False)

            if self.cb_journal != None:
                self.cb_journal.blockSignals(True)
                self.cb_journal.setChecked(True)
                self.cb_journal.blockSignals(False)

            self.current_source = "journald"
            self.btn_journal.setText("journald")
            self.journal_popup.hide()
            self.page = 0
            self.loadJournal()
            return

        for other in self.journal_checks:
            if other != cb:
                other.blockSignals(True)
                other.setChecked(False)
                other.blockSignals(False)

        self.btn_journal.setText(cb.text())
        self.journal_popup.hide()

        if cb.text() == "auditd":
            self.current_source = "auditd"
            self.page = 0
            self.audit_cache_ready = False
            self.loadJournal()
            return

        self.current_source = "journald"
        self.page = 0
        self.loadJournal()

    def audit_help_text(self):
        a1 = self.tr("Audit logs are not available or inaccessible.")
        a2 = self.tr("1) Install audit package:")
        a3 = self.tr("2) Enable and start auditd service:")
        a4 = self.tr("3) Logs location: /var/log/audit/audit.log")

        return (
            a1 + "\n\n" +
            a2 + "\n" +
            "sudo apt-get install audit\n" +
            a3 + "\n" +
            "sudo systemctl enable --now auditd\n" +
            a4 + "\n"
        )

    def read_audit_cache_lines(self, max_lines: int):
        path = self.audit_cache_path
        if not os.path.exists(path):
            return None

        try:
            with open(path, "r", encoding="utf-8", errors="replace") as f:
                lines = f.readlines()
        except:
            return None

        fixed = []
        for ln in lines:
            if ln.endswith("\n"):
                fixed.append(ln)
            else:
                fixed.append(ln + "\n")

        if max_lines <= 0:
            return fixed
        if len(fixed) <= max_lines:
            return fixed
        return fixed[-max_lines:]

    def loadAudit(self, forced_fetch_lines=None):
        self.search_spinner.start()
        self.loading = True
        self.update_nav_buttons()

        self.text.clear()

        q = ""
        if self.edit_query != None:
            q = self.edit_query.text().strip()

        base_fetch = self.limit * (self.page + 1)
        fetch_lines = base_fetch

        if q and forced_fetch_lines == None:
            min_fetch = self.limit * 10
            if fetch_lines < min_fetch:
                fetch_lines = min_fetch

        if forced_fetch_lines != None:
            fetch_lines = int(forced_fetch_lines)

        self.rescan_target = base_fetch
        self.current_fetch_lines = fetch_lines

        req_lines = fetch_lines + 1

        if self.audit_cache_ready:
            lines_all = self.read_audit_cache_lines(req_lines)
            if lines_all == None:
                self.text.setPlainText(self.audit_help_text())
                self.loading = False
                self.has_more_older = False
                self.update_nav_buttons()
                if not self.search_timer.isActive():
                    self.search_spinner.stop()
                return

            if len(lines_all) > self.current_fetch_lines:
                self.has_more_older = True
                lines_all = lines_all[1:]
            else:
                self.has_more_older = False

            lines = lines_all
            if q:
                ql = q.lower()
                filtered = []
                for ln in lines:
                    if ql in ln.lower():
                        if ln.endswith("\n"):
                            filtered.append(ln)
                        else:
                            filtered.append(ln + "\n")
                lines = filtered

                if self.has_more_older and len(lines) < self.rescan_target:
                    self.loadAudit(self.current_fetch_lines * 2)
                    return
            else:
                fixed = []
                for ln in lines:
                    if ln.endswith("\n"):
                        fixed.append(ln)
                    else:
                        fixed.append(ln + "\n")
                lines = fixed

            total = len(lines)
            if total <= 0:
                self.page = 0
                view = ""
            else:
                max_page = (total - 1) // self.limit
                if self.page > max_page:
                    self.page = max_page

                start = total - self.limit * (self.page + 1)
                end = total - self.limit * self.page
                if start < 0:
                    start = 0
                if end < 0:
                    end = 0
                if end > total:
                    end = total

                entries = []
                for line in lines[start:end]:
                    match = AUDIT_TIMESTAMP.search(line)
                    prefix = timestamp_prefix(match.group(1)) if match else ""
                    entries.append(prefix + line)
                view = "".join(entries)

            self.text.setPlainText(view)

            self.loading = False
            self.update_nav_buttons()
            if not self.search_timer.isActive():
                self.search_spinner.stop()
            return

        if self.proc_audit != None and self.proc_audit.state() != QProcess.ProcessState.NotRunning:
            return

        self.audit_copy_mode = 1
        cmd = f"cat /var/log/audit/audit.log > {self.audit_cache_path} && chmod 644 {self.audit_cache_path}"
        self.proc_audit.start("pkexec", ["sh", "-c", cmd])

    def on_audit_finished(self, exit_code, exit_status):
        if self.audit_copy_mode == 1:
            self.audit_copy_mode = 0

            if exit_code == 0 and os.path.exists(self.audit_cache_path):
                self.audit_cache_ready = True
                self.loadAudit()
                return

            self.text.setPlainText(self.audit_help_text())
            self.loading = False
            self.has_more_older = False
            self.update_nav_buttons()
            if not self.search_timer.isActive():
                self.search_spinner.stop()
            return

    def format_from_filter(self, selected_filter: str):
        t = (selected_filter or "").strip()

        if not t:
            fmt = "short"
        else:
            i = t.find(" (")
            if i > 0:
                fmt = t[:i].strip()
            else:
                fmt = t.strip()

        tl = (fmt or "").strip().lower()
        if tl.startswith("json"):
            ext = "json"
        elif tl == "export":
            ext = "log"
        else:
            ext = "txt"

        return fmt, ext

    def build_save_filters(self):
        if self.current_source == "auditd":
            return "auditd (*.log);;Text (*.txt)"
        parts = []
        for fmt in self.output_formats:
            _, ext = self.format_from_filter(fmt)
            parts.append(f"{fmt} (*.{ext})")
        return ";;".join(parts)

    def loadOutputFormats(self):
        if self.proc_formats != None and self.proc_formats.state() != QProcess.ProcessState.NotRunning:
            return

        self.proc_formats = QProcess(self)
        self.proc_formats.finished.connect(self.on_formats_finished)

        env = QProcessEnvironment.systemEnvironment()
        self.proc_formats.setProcessEnvironment(env)

        self.proc_formats.start("journalctl", ["-o", "help"])

    def on_formats_finished(self, exit_code, exit_status):
        out = self.proc_formats.readAllStandardOutput().data().decode(errors="replace")
        if exit_code != 0 or not out:
            return

        s = out.replace("\n", " ").replace(",", " ").replace(":", " ")
        tokens = s.split()

        fmts = []
        for t in tokens:
            if t.isalnum() or "-" in t or "_" in t:
                fmts.append(t)

        if fmts:
            self.output_formats = fmts

    def on_export_clicked(self):
        if self.proc_export != None and self.proc_export.state() != QProcess.ProcessState.NotRunning:
            return

        options = QFileDialog.Option.DontUseNativeDialog

        filters = self.build_save_filters()

        default_name = "journal.txt"
        if self.current_source == "auditd":
            default_name = "audit.log"

        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            self.tr("Save log"),
            default_name,
            filters,
            options=options
        )

        if not path:
            return

        mode = self.combo_export.currentData()

        if mode == "page":
            try:
                with open(path, "w", encoding="utf-8", errors="replace") as f:
                    f.write(self.text.toPlainText())
            except:
                pass
            return

        if mode == "all":
            if self.current_source == "auditd":
                try:
                    if os.path.exists(self.audit_cache_path):
                        with open(self.audit_cache_path, "r", encoding="utf-8", errors="replace") as src:
                            data = src.read()
                    else:
                        data = self.audit_help_text()

                    with open(path, "w", encoding="utf-8", errors="replace") as dst:
                        dst.write(data)
                except:
                    pass
                return

            fmt, _ = self.format_from_filter(selected_filter)

            self.btn_export.setEnabled(False)

            self.proc_export = QProcess(self)
            self.proc_export.finished.connect(self.on_export_finished)

            env = QProcessEnvironment.systemEnvironment()
            self.proc_export.setProcessEnvironment(env)

            self.proc_export.setStandardOutputFile(path)

            args = ["--no-pager", "-o", fmt]

            keys = self.get_selected_filter_keys()
            matches = self.build_filter_matches(keys)

            if matches:
                for i, m in enumerate(matches):
                    if i > 0:
                        args.append("+")
                    args.append(m)

            self.proc_export.start("journalctl", args)

    def on_export_finished(self, exit_code, exit_status):
        self.btn_export.setEnabled(True)

    def initFiltersPopup(self):
        self.filters_popup = QWidget(self, Qt.WindowType.Popup)
        popup_layout = QVBoxLayout()
        popup_layout.setContentsMargins(8, 8, 8, 8)
        popup_layout.setSpacing(4)

        self.filter_checks = []
        for key, title in self.filter_items:
            cb = QCheckBox(title)
            cb.setProperty("filter_key", key)
            cb.stateChanged.connect(self.on_filters_changed)
            popup_layout.addWidget(cb)
            self.filter_checks.append(cb)

        self.filters_popup.setLayout(popup_layout)
        self.filters_popup.adjustSize()

    def toggle_filters_popup(self):
        if self.filters_popup.isVisible():
            self.filters_popup.hide()
            return

        self.filters_popup.adjustSize()
        pos = self.btn_filters.mapToGlobal(QPoint(0, self.btn_filters.height()))
        self.filters_popup.move(pos)
        self.filters_popup.show()

    def get_selected_filter_keys(self):
        selected = []
        for cb in self.filter_checks:
            if cb.isChecked():
                k = cb.property("filter_key")
                if k != None:
                    selected.append(str(k))
        return selected

    def build_filter_matches(self, keys):
        match_list = []

        if "kernel" in keys:
            match_list.append("_TRANSPORT=kernel")

        for k in keys:
            if k.endswith(".service"):
                match_list.append(f"_SYSTEMD_UNIT={k}")
            elif k == "gnome-shell":
                match_list.append("_COMM=gnome-shell")
        uniq = []
        s = set()
        for m in match_list:
            if m not in s:
                s.add(m)
                uniq.append(m)

        return uniq

    def apply_filters_text(self):
        selected_titles = []
        for cb in self.filter_checks:
            if cb.isChecked():
                selected_titles.append(cb.text())

        if selected_titles:
            self.btn_filters.setText(", ".join(selected_titles))
        else:
            self.btn_filters.setText(self.tr("Select filters"))

    def on_filters_changed(self, state):
        self.apply_filters_text()
        self.page = 0
        self.loadJournal()

    def on_query_apply(self):
        self.search_timer.stop()
        self.page = 0
        self.loadJournal()

    def on_query_text_changed(self, text):
        if text.strip() == "":
            self.search_timer.stop()
            self.page = 0
            self.loadJournal()
        else:
            self.search_timer.start()

    def initProcess(self):
        self.proc = QProcess(self)
        self.proc.readyReadStandardOutput.connect(self.on_journal_output)
        self.proc.readyReadStandardError.connect(self.on_journal_error)
        self.proc.finished.connect(self.on_journal_finished)

        env = QProcessEnvironment.systemEnvironment()
        self.proc.setProcessEnvironment(env)

        self.proc_audit = QProcess(self)
        self.proc_audit.finished.connect(self.on_audit_finished)

        env = QProcessEnvironment.systemEnvironment()
        self.proc_audit.setProcessEnvironment(env)

    def update_nav_buttons(self):
        self.btn_next.setEnabled((self.page > 0) and (not self.loading))
        self.btn_prev.setEnabled(self.has_more_older and (not self.loading))

    def on_limit_changed(self, idx: int):
        v = self.combo_limit.currentData()
        if v != None:
            self.limit = int(v)
            self.page = 0
            self.loadJournal()

    def on_prev_clicked(self):
        if self.loading:
            return
        self.page += 1
        self.loadJournal()

    def on_next_clicked(self):
        if self.loading:
            return
        if self.page > 0:
            self.page -= 1
            self.loadJournal()

    def priority_color(self, priority):
        palette = self.text.palette()

        try:
            priority = int(priority)
        except:
            priority = 6

        if priority <= 2:
            return QColor("#d32f2f")
        if priority == 3:
            return QColor("#ef4444")
        if priority == 4:
            return QColor("#d97706")
        if priority == 5:
            return palette.color(QPalette.ColorRole.Link)
        if priority == 7:
            return palette.color(QPalette.ColorGroup.Disabled, QPalette.ColorRole.Text)

        return palette.color(QPalette.ColorRole.Text)

    def set_colored_journal_text(self, records, err=""):
        self.text.clear()

        cursor = self.text.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.Start)

        for record in records:
            fmt = QTextCharFormat()
            fmt.setForeground(self.priority_color(record.get("priority", 6)))
            prefix = timestamp_prefix(record.get("realtime_timestamp"), units_per_second=1_000_000)
            cursor.insertText(prefix + record.get("text", ""), fmt)
            cursor.insertText("\n", fmt)

        if err:
            fmt = QTextCharFormat()
            fmt.setForeground(QColor("#ef4444"))
            cursor.insertText(err, fmt)
            if not err.endswith("\n"):
                cursor.insertText("\n", fmt)

        self.text.setTextCursor(cursor)

    def loadJournal(self, forced_fetch_lines=None):
        self.search_spinner.start()
        if self.current_source == "auditd":
            self.loadAudit(forced_fetch_lines)
            return

        if self.proc != None and self.proc.state() != QProcess.ProcessState.NotRunning:
            self.pending_load = True
            self.pending_fetch_lines = forced_fetch_lines
            self.proc.kill()
            return

        self.loading = True
        self.update_nav_buttons()

        self.text.clear()
        self.stdout_buf = []
        self.stderr_buf = []

        q = ""
        if self.edit_query != None:
            q = self.edit_query.text().strip()

        base_fetch = self.limit * (self.page + 1)
        fetch_lines = base_fetch

        if q and forced_fetch_lines == None:
            min_fetch = self.limit * 10
            if fetch_lines < min_fetch:
                fetch_lines = min_fetch

        if forced_fetch_lines != None:
            fetch_lines = int(forced_fetch_lines)

        self.rescan_target = base_fetch
        self.current_fetch_lines = fetch_lines

        req_lines = fetch_lines + 1

        args = ["--no-pager", "-o", "json", "-n", str(req_lines)]

        keys = self.get_selected_filter_keys()
        matches = self.build_filter_matches(keys)

        if matches:
            for i, m in enumerate(matches):
                if i > 0:
                    args.append("+")
                args.append(m)

        self.proc.start("journalctl", args)

    def on_journal_output(self):
        output = self.proc.readAllStandardOutput().data().decode(errors="replace")
        if output:
            self.stdout_buf.append(output)

    def on_journal_error(self):
        error = self.proc.readAllStandardError().data().decode(errors="replace")
        if error:
            self.stderr_buf.append(error)

    def on_journal_finished(self, exit_code, exit_status):
        if self.pending_load:
            forced_fetch_lines = self.pending_fetch_lines
            self.pending_load = False
            self.pending_fetch_lines = None
            self.loadJournal(forced_fetch_lines)
            return

        out = "".join(self.stdout_buf)
        err = "".join(self.stderr_buf)

        records_all = []

        for raw in out.splitlines():
            line = raw.strip()
            if not line:
                continue

            try:
                record = json.loads(line)
            except:
                continue

            message = str(record.get("MESSAGE", "")).replace("\r", "").rstrip("\n")
            source = record.get("_SYSTEMD_UNIT") or record.get("SYSLOG_IDENTIFIER") or record.get("_COMM") or record.get("_TRANSPORT") or ""
            pid = record.get("_PID")

            prefix = ""
            if source:
                prefix = str(source)
                if pid:
                    prefix += "[" + str(pid) + "]"
                prefix += ": "

            records_all.append({
                "text": prefix + message,
                "priority": record.get("PRIORITY", 6),
                "realtime_timestamp": record.get("__REALTIME_TIMESTAMP"),
            })

        if len(records_all) > self.current_fetch_lines:
            self.has_more_older = True
            records_all = records_all[1:]
        else:
            self.has_more_older = False

        q = ""
        if self.edit_query != None:
            q = self.edit_query.text().strip()

        records = records_all
        if q:
            ql = q.lower()
            filtered = []
            for record in records:
                if ql in record.get("text", "").lower():
                    filtered.append(record)
            records = filtered

            if self.has_more_older and len(records) < self.rescan_target:
                self.loadJournal(self.current_fetch_lines * 2)
                return

        total = len(records)
        if total <= 0:
            self.page = 0
            view_records = []
        else:
            max_page = (total - 1) // self.limit
            if self.page > max_page:
                self.page = max_page

            start = total - self.limit * (self.page + 1)
            end = total - self.limit * self.page
            if start < 0:
                start = 0
            if end < 0:
                end = 0
            if end > total:
                end = total

            view_records = records[start:end]

        self.set_colored_journal_text(view_records, err)

        self.loading = False
        self.update_nav_buttons()
        if not self.search_timer.isActive():
            self.search_spinner.stop()


class PluginJournals(plugins.Base):
    menu_group = "journals"

    def __init__(self, plist: QStandardItemModel=None, pane: QStackedWidget = None):
        super().__init__("journals", 100, plist, pane)

        if self.plist != None and self.pane != None:
            self.node = QStandardItem(self.tr("System logs"))
            self.node.setData(self.name)
            self.add_to_menu(self.node)
            self.pane.addWidget(QWidget())

    def _do_start(self, idx: int):
        main_window = self.pane.window()
        main_widget = JournalsWidget(main_window)

        try:
            if hasattr(main_window, '_expert_mode'):
                main_widget.set_expert_mode(bool(main_window._expert_mode))
        except:
            pass

        self.pane.insertWidget(idx, main_widget)