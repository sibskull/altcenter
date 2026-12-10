#!/usr/bin/python3

import plugins
from PyQt6.QtWidgets import (
    QWidget, QVBoxLayout, QPushButton, QHBoxLayout, QStackedWidget,
    QListWidget, QListWidgetItem, QTextEdit, QSplitter
)
from PyQt6.QtGui import QStandardItem, QStandardItemModel, QFont, QColor, QPalette, QTextCursor
from PyQt6.QtCore import Qt, QProcess, QTimer
import alterator
import base64

list_path = "/etc/altcenter/list-components"

class ComponentsWindow(QWidget):
    def __init__(self, main_window = None):
        super().__init__()

        self.main_window = main_window

        if self.main_window != None:
            palette = main_window.palette()
            self.setPalette(palette)

        self.list_widget = None
        self.console = None
        self.info_panel = None
        self.btn_install = None
        self.proc_install = None
        self.pending_commands = []
        self.checkbox_state = {}
        self.updating_checkboxes = False

        self.components_info = [] # List of components
        self.component_map = {}
        self.package_installed_map = {}

        self.proc_package_check = QProcess(self)
        self.proc_package_check.finished.connect(self.on_package_check_finished)
        self.proc_package_check.errorOccurred.connect(self.on_package_check_error)
        self.package_check_timeout = QTimer(self)
        self.package_check_timeout.setSingleShot(True)
        self.package_check_timeout.setInterval(3000)
        self.package_check_timeout.timeout.connect(self.proc_package_check.kill)
        self.update_timer = QTimer(self)
        self.update_timer.setInterval(60000)  # 60 сек
        self.update_timer.timeout.connect(self.update_checkboxes)

        layout = QVBoxLayout()
        layout.setContentsMargins(0, 0, 0, 0)

        splitter = QSplitter(Qt.Orientation.Horizontal)

        self.list_widget = QListWidget()
        self.list_widget.itemClicked.connect(self.show_item_info)
        self.list_widget.currentItemChanged.connect(self.onCurrentItemChanged)
        self.list_widget.itemChanged.connect(self.save_checkboxes)
        splitter.addWidget(self.list_widget)

        self.info_panel = QTextEdit()
        self.info_panel.setReadOnly(True)
        self.info_panel.setMinimumWidth(200)
        self.info_panel.setVisible(False)
        splitter.addWidget(self.info_panel)

        splitter.setStretchFactor(0, 3)
        splitter.setStretchFactor(1, 2)

        layout.addWidget(splitter, 1)

        self.console = QTextEdit()
        self.console.setReadOnly(True)
        self.console.setVisible(False)
        self.console.setFont(QFont("Monospace", 10))
        self.console.setPlainText(self.tr("The complete process of installing or removing components will be shown here.") + "\n")
        layout.addWidget(self.console)

        btn_row = QHBoxLayout()

        self.btn_install = QPushButton(self.tr("Apply"))
        self.btn_install.clicked.connect(self.start_installation)
        self.btn_install.setMinimumHeight(30)
        self.btn_install.setEnabled(False)

        self.btn_toggle_console = QPushButton(self.tr("Show console"))
        self.btn_toggle_console.setCheckable(True)
        self.btn_toggle_console.toggled.connect(self.toggle_console)
        self.btn_toggle_console.setMinimumHeight(30)

        btn_row.addWidget(self.btn_install, 3)
        btn_row.addWidget(self.btn_toggle_console, 1)

        layout.addLayout(btn_row)

        self.load_components_from_dbus()
        self.populate_list()

        self.proc_install = QProcess(self)
        self.proc_install.readyReadStandardOutput.connect(self.on_install_output)
        self.proc_install.readyReadStandardError.connect(self.on_install_error)
        self.proc_install.finished.connect(self.on_install_finished)

        # self.index = pane.addWidget(main_widget)

        self.update_timer.start()

        self.setLayout(layout)

    def onCurrentItemChanged(self, current, previous):
        if current is None:
            return
        self.show_item_info(current)

    def toggle_console(self, checked):
        self.console.setVisible(checked)
        self.btn_toggle_console.setText(self.tr("Hide console") if checked else self.tr("Show console"))


    def load_components_from_dbus(self):
        self.components_info.clear()

        # Read ordered list of allowed components
        components_order = []
        try:
            with open(list_path, "r") as f:
                components_order = list(filter(lambda x: x and not x.startswith("#"), [line.strip() for line in f]))
        except:
            components_order = []

        # Read all components by D-Bus
        clist = []
        try:
            if components_order:
                clist = alterator.Components().fetch_by_names(components_order)
            else:
                clist = alterator.Components().fetch()
        except:
            clist = []

        self.component_map = {c.name:c for c in clist}
        if components_order:
            for name in components_order:
                i = self.component_map.get(name, None)
                if i:
                    self.components_info.append(i)
        else:
            self.components_info.extend(clist)

    def populate_list(self):
        self.updating_checkboxes = True
        self.package_installed_map.clear()
        self.list_widget.clear()
        for comp in self.components_info:
            item = QListWidgetItem(comp.display_name)
            item.setFlags(item.flags() | Qt.ItemFlag.ItemIsUserCheckable | Qt.ItemFlag.ItemIsEnabled)
            item.setData(Qt.ItemDataRole.UserRole, comp.name)
            item.setCheckState(Qt.CheckState.Unchecked)
            self.list_widget.addItem(item)
        self.updating_checkboxes = False
        self.save_checkboxes(save=True)
        self.update_checkboxes()

    def save_checkboxes(self, item=None, save=False):
        if self.updating_checkboxes and not save:
            return

        current_state = {}

        for i in range(self.list_widget.count()):
            list_item = self.list_widget.item(i)
            comp_name = list_item.data(Qt.ItemDataRole.UserRole)
            current_state[comp_name] = list_item.checkState()

        if save:
            self.checkbox_state = current_state
            self.btn_install.setEnabled(False)
            return

        self.btn_install.setEnabled(current_state != self.checkbox_state)

    def get_components_to_install(self):
        selected = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable and item.checkState() == Qt.CheckState.Checked:
                comp = self.component_map.get(item.data(Qt.ItemDataRole.UserRole), None)
                if comp and not comp._installed:
                    selected.append(comp)
        return selected


    def get_components_to_remove(self):
        components_to_remove = []
        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)
            if item.flags() & Qt.ItemFlag.ItemIsUserCheckable and item.checkState() == Qt.CheckState.Unchecked:
                comp = self.component_map.get(item.data(Qt.ItemDataRole.UserRole), None)
                if comp and comp._installed:
                    components_to_remove.append(comp)

        return components_to_remove


    def start_installation(self):
        if self.updating_checkboxes:
            return

        #if hasattr(self.main_window, "block_close"):
        #    self.main_window.block_close = True

        install_components = self.get_components_to_install()
        remove_components = self.get_components_to_remove()

        if not install_components and not remove_components:
            # self.append_to_console(self.tr("You did not select any components for installation or removal."))
            return

        if self.proc_install != None and self.proc_install.state() != QProcess.ProcessState.NotRunning:
            return

        widget = self.list_widget.window()
        widget.setCursor(Qt.CursorShape.WaitCursor)

        # TODO need smart deploy components. Now only package installation is supported.
        install_packages = []
        for comp in install_components:
            install_packages.extend(comp.packages)
        remove_packages = []
        for comp in remove_components:
            remove_packages.extend(comp.packages)

        if not self.btn_toggle_console.isChecked():
            self.btn_toggle_console.setChecked(True)

        #print("install_components: ", install_components)
        #print("remove_components: ", remove_components)
        #print("install_packages: ", install_packages)
        #print("remove_packages: ", remove_packages)

        if remove_packages:
            test_cmd = ["rpm", "-e", "--test"] + remove_packages
            process = QProcess()
            process.start("rpm", ["-e", "--test"] + remove_packages)
            process.waitForFinished()

            stderr_output = process.readAllStandardError().data().decode()
            failed = set()
            for line in stderr_output.splitlines():
                for pkg in remove_packages:
                    if pkg in line:
                        failed.add(pkg)

            remove_packages = [pkg for pkg in remove_packages if pkg not in failed]

        self.pending_commands = []

        if remove_packages:
            self.pending_commands.append({
                "program": "pkexec",
                "args": ["rpm", "-e"] + remove_packages
            })

        # TODO: need use D-Bus Alterator call
        if install_packages:
            package_text = base64.b64encode(
                self.tr("Package").encode("utf-8")
            ).decode("ascii")

            not_installed_text = base64.b64encode(
                self.tr("was not installed").encode("utf-8")
            ).decode("ascii")

            cmd = (
                "package_text=\"$(printf '%s' \"$1\" | base64 -d)\"; "
                "not_installed_text=\"$(printf '%s' \"$2\" | base64 -d)\"; "
                "shift 2; "
                "apt-get update || exit 1; "
                "packages=''; "
                "for pkg in \"$@\"; do "
                "if rpm -q --whatprovides \"$pkg\" >/dev/null 2>&1; then "
                ":; "
                "elif apt-get -s install \"$pkg\" >/dev/null 2>&1; then "
                "packages=\"$packages $pkg\"; "
                "fi; "
                "done; "
                "if [ -n \"$packages\" ]; then "
                "apt-get install -y $packages || true; "
                "fi; "
                "failed=0; "
                "for pkg in \"$@\"; do "
                "rpm -q --whatprovides \"$pkg\" >/dev/null 2>&1 || { "
                "printf '\\n%s %s %s\\n' \"$package_text\" \"$pkg\" \"$not_installed_text\" >&2; "
                "failed=1; "
                "}; "
                "done; "
                "exit \"$failed\""
            )

            self.pending_commands.append({
                "program": "pkexec",
                "args": [
                    "/bin/sh",
                    "-c",
                    cmd,
                    "sh",
                    package_text,
                    not_installed_text
                ] + install_packages
            })

        if not self.pending_commands:
            widget.unsetCursor()
            return

        self.btn_install.setEnabled(False)
        self.run_next_command()

    def run_next_command(self):
        if not self.pending_commands:
            return

        cmd = self.pending_commands.pop(0)
        self.proc_install.start(cmd["program"], cmd["args"])


    def append_to_console(self, text, is_error=False):
        cursor = self.console.textCursor()
        cursor.movePosition(QTextCursor.MoveOperation.End)
        fmt = cursor.charFormat()
        palette = self.console.palette()
        fmt.setForeground(QColor("red") if is_error else palette.color(QPalette.ColorRole.Text))
        cursor.setCharFormat(fmt)
        cursor.insertText(text)
        self.console.setTextCursor(cursor)
        self.console.ensureCursorVisible()


    def filter_console_output(self, text):
        filtered_lines = []

        for line in text.splitlines(True):
            if line.strip() == "egrep: warning: egrep is obsolescent; using grep -E":
                continue

            filtered_lines.append(line)

        return "".join(filtered_lines)


    def refresh_installed_status(self):
        current_item = self.list_widget.currentItem()
        current_component = None

        if current_item != None:
            current_component = current_item.data(Qt.ItemDataRole.UserRole)

        self.load_components_from_dbus()
        self.populate_list()

        if current_component == None:
            return

        for i in range(self.list_widget.count()):
            item = self.list_widget.item(i)

            if item.data(Qt.ItemDataRole.UserRole) == current_component:
                self.list_widget.setCurrentItem(item)
                self.show_item_info(item)
                break


    def on_install_finished(self, exit_code, exit_status):

        if exit_code == 0:
            if self.pending_commands:
                self.run_next_command()
                return
            self.append_to_console(self.tr("Operation completed successfully.") + "\n")
        else:
            self.append_to_console(self.tr("The operation failed with an error."), is_error=True)
            self.pending_commands = []

        widget = self.list_widget.window()
        widget.unsetCursor()

        self.refresh_installed_status()
        #if hasattr(self.main_window, "block_close"):
        #    self.main_window.block_close = False


    def on_install_output(self):
        output = self.proc_install.readAllStandardOutput().data().decode(errors="replace")
        output = self.filter_console_output(output)
        self.append_to_console(output)


    def on_install_error(self):
        error = self.proc_install.readAllStandardError().data().decode(errors="replace")
        error = self.filter_console_output(error)
        self.append_to_console(error, is_error=True)


    def update_checkboxes(self):
        if self.updating_checkboxes or self.btn_install.isEnabled():
            return
        if self.proc_install is not None and self.proc_install.state() != QProcess.ProcessState.NotRunning:
            return

        self.updating_checkboxes = True
        self.package_check_rows = iter(range(self.list_widget.count()))
        self.check_next_component()

    def check_next_component(self):
        for row in self.package_check_rows:
            item = self.list_widget.item(row)
            comp = self.component_map.get(item.data(Qt.ItemDataRole.UserRole))
            if not comp or not comp.packages:
                continue

            self.package_check_item = item
            self.package_check_timeout.start()
            self.proc_package_check.start("rpm", ["-q", "--whatprovides"] + comp.packages)
            return

        self.finish_package_checks()

    def on_package_check_finished(self, exit_code, exit_status):
        self.package_check_timeout.stop()
        missing = self.proc_package_check.readAllStandardError().data().decode(errors="replace")
        if exit_status == QProcess.ExitStatus.NormalExit:
            item = self.package_check_item
            comp_name = item.data(Qt.ItemDataRole.UserRole)
            comp = self.component_map[comp_name]
            all_installed = (exit_code == 0)

            for pkg in comp.packages:
                self.package_installed_map[pkg] = (pkg not in missing)

            new_state = Qt.CheckState.Checked if all_installed else Qt.CheckState.Unchecked
            comp._installed = all_installed
            if item.checkState() == self.checkbox_state[comp_name]:
                item.setCheckState(new_state)
            self.checkbox_state[comp_name] = new_state

            if item == self.list_widget.currentItem():
                self.show_item_info(item)

        self.check_next_component()

    def on_package_check_error(self, error):
        if error == QProcess.ProcessError.FailedToStart:
            self.package_check_timeout.stop()
            self.append_to_console(self.proc_package_check.errorString() + "\n", is_error=True)
            self.finish_package_checks()

    def finish_package_checks(self):
        self.updating_checkboxes = False
        self.save_checkboxes()


    def show_item_info(self, item):
        if not item:
            return

        comp_name = item.data(Qt.ItemDataRole.UserRole)  # 🔄 Раньше: item.text()
        comp = self.component_map.get(comp_name)

        if comp:
            lines = []
            comment = getattr(comp, "comment", "") or ""
            lines.append(comment)
            lines.append("")

            if comp.packages:
                lines.append(self.tr("This component consists of:"))
                for pkg in comp.packages:
                    mark = " ✓" if self.package_installed_map.get(pkg, False) else ""
                    lines.append(f"  - {pkg}{mark}")
            else:
                lines.append(self.tr("This component: ") + comp["key"])

            self.info_panel.setText("\n".join(lines))
            self.info_panel.setVisible(True)
            return


class Components(plugins.Base):
    requires_admin = True
    def __init__(self, plist: QStandardItemModel=None, pane: QStackedWidget = None):
        super().__init__("components", 140, plist, pane)

        if self.plist != None and self.pane != None:
            self.node = QStandardItem(self.tr("Components"))
            self.node.setData(self.name)
            self.plist.appendRow([self.node])
            self.pane.addWidget(QWidget())


    def _do_start(self, idx: int):
        main_window = self.pane.window()
        main_widget = ComponentsWindow(main_window)
        self.pane.insertWidget(idx, main_widget)
