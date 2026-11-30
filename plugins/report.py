#!/usr/bin/python3

import plugins
from PyQt6.QtWidgets import QWidget, QVBoxLayout, QPushButton, QStackedWidget, QFileDialog, QMessageBox, QCheckBox
from PyQt6.QtGui import QStandardItem, QStandardItemModel
from PyQt6.QtCore import QLocale

import json
import os
import subprocess


class ReportWidget(QWidget):
    def __init__(self, main_window = None):
        super().__init__()
        self.main_window = main_window

        layout = QVBoxLayout()

        self.fstec_checkbox = QCheckBox(
            self.tr("Include FSTEC recommendations in report")
        )
        self.fstec_checkbox.setChecked(False)
        layout.addWidget(self.fstec_checkbox)

        self.report_btn = QPushButton(self.tr("Create report"))
        self.report_btn.clicked.connect(self.createReport)
        layout.addWidget(self.report_btn)

        layout.addStretch()
        self.setLayout(layout)

    def createReport(self):
        path, _ = QFileDialog.getSaveFileName(
            self,
            self.tr("Save report"),
            "altcenter-report.json",
            "JSON (*.json)"
        )

        if not path:
            return

        if not path.lower().endswith(".json"):
            path += ".json"

        try:
            report = {
                "ssh": self.getSshReport(),
                "policies": self.getPoliciesReport(),
                "journald": self.getPluginReport("journals_settings"),
                "auditd": self.getPluginReport("auditd_settings"),
            }

            log_files = getattr(self.main_window, "_audit_log_files", None)
            report["auditd"]["log_files"] = None if log_files is None else [
                {"path": path, "owner": owner, "group": group, "permissions": permissions.zfill(3)}
                for path, owner, group, permissions in (line.rsplit("\t", 3) for line in log_files)
            ]

            if self.fstec_checkbox.isChecked():
                report["fstec"] = self.getFstecReport()
        except Exception as e:
            QMessageBox.warning(self, self.tr("Report"), str(e))
            return

        try:
            with open(path, "w", encoding="utf-8") as f:
                json.dump(report, f, ensure_ascii=False, indent=4)
        except Exception as e:
            QMessageBox.warning(self, self.tr("Report"), str(e))
            return

        QMessageBox.information(self, self.tr("Report"), self.tr("Report saved"))

    def getSshReport(self):
        result = {}
        for key, command in (("status", "is-active"), ("autostart", "is-enabled")):
            try:
                process = subprocess.run(
                    ["systemctl", command, "sshd.service"],
                    capture_output=True,
                    text=True,
                    timeout=5
                )
                result[key] = process.stdout.strip() or "unknown"
            except (OSError, subprocess.TimeoutExpired):
                result[key] = "unknown"
        return result

    def getPluginReport(self, plugin_name):
        for i, plugin in enumerate(self.main_window._plugs):
            if plugin.name != plugin_name:
                continue

            if plugin.started == False:
                try:
                    self.main_window.stack.removeWidget(
                        self.main_window.stack.widget(i)
                    )
                except:
                    pass

                plugin.run(i)

            widget = self.main_window.stack.widget(i)

            if hasattr(widget, "getReportData"):
                return widget.getReportData()

            return {}

        return {}

    def getPoliciesReport(self):
        for i, plugin in enumerate(self.main_window._plugs):
            if plugin.name != "policies":
                continue

            if plugin.started == False:
                try:
                    self.main_window.stack.removeWidget(
                        self.main_window.stack.widget(i)
                    )
                except:
                    pass

                plugin.run(i)

            widget = self.main_window.stack.widget(i)

            if hasattr(widget, "getReportData"):
                return widget.getReportData()

        return []

    def getFstecReport(self):
        fstec_report = {
            "boot": [],
            "sysctl": [],
            "kernel": [],
        }

        try:
            with open("/tmp/altcenter_fstec_check.json", "r", encoding="utf-8", errors="replace") as f:
                data = json.load(f)
        except:
            return fstec_report

        for group in ["boot", "sysctl", "kernel"]:
            for row in data.get(group, []):
                if not isinstance(row, (list, tuple)):
                    continue

                values = []

                for i in range(5):
                    value = row[i] if len(row) > i else ""
                    values.append("" if value is None else str(value))

                fstec_report[group].append({
                    "option": values[0],
                    "current_value": values[1],
                    "recommended_value": values[2],
                    "check_result": values[3],
                    "alternative": values[4]
                })

        return fstec_report


class PluginReport(plugins.Base):
    requires_admin = True
    menu_group = "security"

    def __init__(self, plist: QStandardItemModel=None, pane: QStackedWidget = None):
        super().__init__("report", 170, plist, pane)

        if self.plist != None and self.pane != None:
            self.node = QStandardItem(self.tr("Report"))
            self.node.setData(self.name)
            self.add_to_menu(self.node)
            self.pane.addWidget(QWidget())

    def _do_start(self, idx: int):
        main_window = self.pane.window()
        main_widget = ReportWidget(main_window)
        self.pane.insertWidget(idx, main_widget)