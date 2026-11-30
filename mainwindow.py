# Application for configure and maintain ALT operating system
# (c) 2024-2025 Andrey Cherepanov <cas@altlinux.org>
# (c) 2024-2025 Sergey Shevchenko <Sergey.Shevchenko04@gmail.com>

# This program is free software; you can redistribute it and/or modify it under
# the terms of the GNU General Public License as published by the Free Software
# Foundation; either version 3 of the License, or (at your option) any later
# version.

# This program is distributed in the hope that it will be useful, but WITHOUT
# ANY WARRANTY; without even the implied warranty of MERCHANTABILITY or FITNESS
# FOR A PARTICULAR PURPOSE. See the GNU General Public License for more
# details.

# You should have received a copy of the GNU General Public License along with
# this program; if not, write to the Free Software Foundation, Inc., 59 Temple
# Place - Suite 330, Boston, MA  02111-1307, USA.

APPLICATION_NAME = 'altcenter'
APPLICATION_VERSION = '1.0'

from PyQt6.QtWidgets import QApplication, QWidget, QMessageBox, QToolButton
from PyQt6.QtCore import QTranslator, QSettings, QObject, QEvent, Qt, QTimer
from PyQt6.QtCore import QCommandLineParser, QCommandLineOption
from PyQt6.QtCore import QLibraryInfo, QLocale
from PyQt6.QtCore import QProcess, QEventLoop, QSignalBlocker
# from PyQt5 import uic
from PyQt6.QtGui import QStandardItemModel, QIcon

from PyQt6.QtCore import QT_VERSION_STR, PYQT_VERSION_STR
print("Qt:", QT_VERSION_STR)
print("PyQt:", PYQT_VERSION_STR)

import os
import sys
import locale
import pathlib

from ui_mainwindow import Ui_MainWindow
from plugins import Base

import alterator

current_dir = os.path.dirname(os.path.abspath(__file__))
plugin_path = os.path.join(current_dir, "plugins")

if os.environ.get("XDG_SESSION_TYPE") == "wayland":
    os.environ["QT_QPA_PLATFORM"] = "xcb"


class QtContextMenuRuFilter(QObject):

    def __init__(self, parent=None):
        super().__init__(parent)
        self._map = {
            'Undo': 'Отменить',
            'Redo': 'Повторить',
            'Cut': 'Вырезать',
            'Copy': 'Копировать',
            'Paste': 'Вставить',
            'Delete': 'Удалить',
            'Clear': 'Очистить',
            'Select All': 'Выделить всё',
            'Paste and Match Style': 'Вставить без форматирования',

            'Back': 'Назад',
            'Forward': 'Вперёд',
            'Reload': 'Обновить',
            'Save page': 'Сохранить страницу',
            'View page source': 'Просмотреть исходный код страницы',
            'Copy Link Location': 'Копировать адрес ссылки'
        }
        self._expert_button_min_width = 0

    def eventFilter(self, obj, event):
        t = event.type()

        if QLocale.system().language() != QLocale.Language.Russian:
            return False

        if t != QEvent.Type.ContextMenu:
            return False

        w = obj
        for _ in range(12):
            if w is None:
                break
            if hasattr(w, 'contextMenuPolicy') and w.contextMenuPolicy() != Qt.ContextMenuPolicy.DefaultContextMenu:
                return False
            if hasattr(w, 'createStandardContextMenu'):
                try:
                    menu = w.createStandardContextMenu()
                except Exception:
                    return False
                if menu is None:
                    return False
                self._translate_menu(menu)
                menu.exec(event.globalPos())
                menu.deleteLater()
                return True
            w = w.parent()

        return False

    def _translate_menu(self, menu):
        for act in menu.actions():
            sub = act.menu()
            if sub is not None:
                self._translate_menu(sub)
                continue

            txt = act.text()
            if not txt:
                continue

            clean = txt.replace('&', '')
            left = clean.split('\t', 1)[0]

            suffix = ''
            if left.endswith('...'):
                suffix = '...'
                left = left[:-3]
            elif left.endswith('…'):
                suffix = '…'
                left = left[:-1]

            ru = self._map.get(left)
            if not ru:
                continue

            if '\t' in txt:
                act.setText(ru + suffix + '\t' + txt.split('\t', 1)[1])
            else:
                act.setText(ru + suffix)


class MainWindow(QWidget, Ui_MainWindow):
    """Main window"""
    def onExpertModeToggled(self, checked: bool):
        if checked:
            if not self._request_admin_access():
                self.expertModeButton.blockSignals(True)
                self.expertModeButton.setChecked(False)
                self.expertModeButton.blockSignals(False)
                return
            self._expert_mode = True
            self.expertModeTimer.start()
        else:
            self._expert_mode = False
            self.expertModeTimer.stop()

        self._rebuild_plugins(keep_current=True)

        try:
            idx = self.stack.currentIndex()
            if 0 <= idx < len(plugs):
                w = self.stack.widget(idx)
                if hasattr(w, 'set_expert_mode'):
                    w.set_expert_mode(self._expert_mode)
        except Exception:
            pass

    settings = None

    def __init__(self):
        #super(MainWindow, self).__init__() # Call the inherited classes __init__ method
        super().__init__()
        self.setupUi(self)

        # Load UI from file
        # uic.loadUi("ui_mainwindow.ui", self) # Load the .ui file

        self.splitter.setStretchFactor(0,0)
        self.splitter.setStretchFactor(1,1)

        self.block_close = False

        self._expert_mode = False
        self._hardware_serials = {}
        self._plugs = []

        self.expertModeTimer = QTimer(self)
        self.expertModeTimer.setSingleShot(True)
        self.expertModeTimer.setInterval(1200000)
        self.expertModeTimer.timeout.connect(self.onExpertModeTimeout)

        self._build_expert_ui()
        self._start_components_probe()

    def _build_expert_ui(self):
        self.expertModeButton = QToolButton(self)
        self.expertModeButton.setCheckable(True)
        self.expertModeButton.setChecked(False)
        self.expertModeButton.setText(self.tr("Expert mode"))
        self.expertModeButton.setToolButtonStyle(Qt.ToolButtonStyle.ToolButtonTextOnly)
        self.expertModeButton.setCursor(Qt.CursorShape.PointingHandCursor)
        self._expert_button_min_width = self.expertModeButton.sizeHint().width()
        self.expertModeButton.setMinimumWidth(self._expert_button_min_width)

        try:
            self.gridLayout.addWidget(self.expertModeButton, 1, 1, 1, 1, Qt.AlignmentFlag.AlignRight)
        except Exception:
            pass

        self.expertModeButton.toggled.connect(self.onExpertModeToggled)

        self.expertModeButton.setObjectName("expertModeButton")

        try:
            self.setStyleSheet(self.styleSheet() + """
                QToolButton#expertModeButton {
                    padding: 6px 10px;
                    border-radius: 8px;
                    border: 1px solid rgba(0, 0, 0, 45);
                    background: rgba(255, 255, 255, 140);
                }
                QToolButton#expertModeButton:checked {
                    border: 1px solid rgba(0, 0, 0, 80);
                    background: rgba(0, 0, 0, 25);
                    font-weight: 600;
                }
            """)
        except Exception:
            pass

    def _start_components_probe(self):
        self._components_probe_timer = QTimer(self)
        self._components_probe_timer.setInterval(250)
        self._components_probe_timer.timeout.connect(self._check_components_probe)

        for p in Base.plugins:
            starter = getattr(p, 'start_background_probe', None)
            if callable(starter):
                try:
                    starter()
                    self._components_probe_timer.start()
                except Exception:
                    pass
                break

    def _check_components_probe(self):
        for p in Base.plugins:
            finished = getattr(p, 'probe_finished', None)
            available = getattr(p, 'probe_available', None)

            if not callable(finished) or not callable(available):
                continue

            try:
                if not finished():
                    return
            except Exception:
                self._components_probe_timer.stop()
                return

            self._components_probe_timer.stop()

            try:
                if available():
                    self._rebuild_plugins(keep_current=True)
            except Exception:
                pass
            return

        self._components_probe_timer.stop()

    def _request_admin_access(self) -> bool:
        import os
        import shlex

        self._audit_log_files = None

        proc = QProcess(self)
        loop = QEventLoop(self)
        ok = {'v': False}

        def _done(exit_code, exit_status):
            ok['v'] = (exit_status == QProcess.ExitStatus.NormalExit and exit_code == 0)
            loop.quit()

        base_dir = os.path.dirname(os.path.abspath(__file__))
        fstec_script = os.path.join(base_dir, "res", "fstec_check.py")

        cmd = (
            "cat /etc/audit/auditd.conf > /tmp/altcenter_auditd.conf && "
            "chmod 644 /tmp/altcenter_auditd.conf && "

            "cat /etc/audit/rules.d/*.rules > /tmp/altcenter_audit.rules 2>/dev/null || : && "
            "chmod 644 /tmp/altcenter_audit.rules 2>/dev/null || : && "

            "cat /etc/login.defs > /tmp/altcenter_login.defs 2>/dev/null || : && "
            "chmod 644 /tmp/altcenter_login.defs 2>/dev/null || : && "

            "cat /etc/openssh/sshd_config > /tmp/altcenter_sshd_config 2>/dev/null || : && "
            "chmod 644 /tmp/altcenter_sshd_config 2>/dev/null || : && "

            "(sysctl -a 2>/dev/null | grep '^kernel\\.altha\\.' > /tmp/altcenter_altha_sysctl || :) && "
            "chmod 644 /tmp/altcenter_altha_sysctl && "

            "install -d -m 755 /run/altcenter && "
            "snapshot=$(mktemp /run/altcenter/.pam_passwd.XXXXXXXX) && "
            "install -m 644 /etc/pam.d/passwd \"$snapshot\" && mv -fT \"$snapshot\" /run/altcenter/pam_passwd && "

            "cat /etc/pam.d/system-auth > /tmp/altcenter_pam_system_auth 2>/dev/null || : && "
            "chmod 644 /tmp/altcenter_pam_system_auth 2>/dev/null || : && "

            "if [ -f /etc/passwdqc.conf ]; then "
            "snapshot=$(mktemp /run/altcenter/.passwdqc.XXXXXXXX) && "
            "install -m 644 /etc/passwdqc.conf \"$snapshot\" && mv -fT \"$snapshot\" /run/altcenter/passwdqc.conf; "
            "else rm -f /run/altcenter/passwdqc.conf; fi && "

            "printf 'ALTCENTER_SYSTEM_SERIAL=%s\\n' \"$(dmidecode -s system-serial-number 2>/dev/null | head -n 1)\" && "
            "printf 'ALTCENTER_BOARD_SERIAL=%s\\n' \"$(dmidecode -s baseboard-serial-number 2>/dev/null | head -n 1)\" && "

            "( (log_file=$(awk 'tolower($0) ~ /^[[:space:]]*log_file[[:space:]]*=/ {sub(/^[^=]*=[[:space:]]*/, \"\"); "
            "sub(/[[:space:]]*(#.*)?$/, \"\"); path=$0} END {print path}' /etc/audit/auditd.conf) && "
            "log_file=${log_file:-/var/log/audit/audit.log} && test \"${log_file#/}\" != \"$log_file\" && "
            "for file in \"$log_file\" \"$log_file\".* /var/log/messages* /var/log/secure* /var/log/cron* /var/log/maillog* /var/log/syslog* /var/log/auth.log* /var/log/daemon.log* /var/log/kern.log* /var/log/user.log* /var/log/debug* /var/log/boot.log*; do [ -f \"$file\" ] && [ ! -L \"$file\" ] || continue; "
            "stat -c 'ALTCENTER_AUDIT_LOG=%n\t%U\t%G\t%a' -- \"$file\" || exit 1; done && "
            "for dir in /var/log/journal /run/log/journal; do [ -d \"$dir\" ] || continue; "
            "find \"$dir\" -type f \\( -name '*.journal' -o -name '*.journal~' \\) "
            "-exec stat -c 'ALTCENTER_AUDIT_LOG=%n\t%U\t%G\t%a' -- {} + || exit 1; done && "
            "for dir in /var/log/syslog /var/log/rsyslog; do [ -d \"$dir\" ] || continue; "
            "find \"$dir\" -type f -exec stat -c 'ALTCENTER_AUDIT_LOG=%n\t%U\t%G\t%a' -- {} + || exit 1; done && "
            "printf 'ALTCENTER_AUDIT_LOG_FILES=OK\\n') || :) && "
            "/usr/bin/python3 " + shlex.quote(fstec_script)
        )

        proc.finished.connect(_done)
        proc.start('pkexec', ['/bin/sh', '-c', cmd])
        loop.exec()
        self._hardware_serials = {}
        if ok['v']:
            output = proc.readAllStandardOutput().data().decode('utf-8', errors='replace').splitlines()
            self._audit_log_files = [] if 'ALTCENTER_AUDIT_LOG_FILES=OK' in output else None

            for line in output:
                if line.startswith('ALTCENTER_SYSTEM_SERIAL='):
                    self._hardware_serials['system'] = line.partition('=')[2].strip()
                elif line.startswith('ALTCENTER_BOARD_SERIAL='):
                    self._hardware_serials['board'] = line.partition('=')[2].strip()
                elif line.startswith('ALTCENTER_AUDIT_LOG=') and self._audit_log_files is not None:
                    self._audit_log_files.append(line.partition('=')[2])
        proc.deleteLater()
        return ok['v']

    def _plugin_requires_admin(self, plugin_obj) -> bool:
        if plugin_obj is None:
            return False
        v = getattr(plugin_obj, 'requires_admin_access', None)
        if v is None:
            v = getattr(plugin_obj, 'requires_admin', None)
        if v is None:
            v = getattr(plugin_obj.__class__, 'requires_admin_access', None)
        if v is None:
            v = getattr(plugin_obj.__class__, 'requires_admin', None)
        return bool(v)

    def _rebuild_plugins(self, keep_current: bool = True):
        global plugs

        cur_name = None
        if keep_current:
            try:
                cur_idx = self.stack.currentIndex()
            except Exception:
                cur_idx = -1
            if 0 <= cur_idx < len(plugs):
                try:
                    cur_name = plugs[cur_idx].name
                except Exception:
                    cur_name = None

        sm = None
        try:
            sm = self.moduleList.selectionModel()
        except Exception:
            sm = None

        blocker_sm = QSignalBlocker(sm) if sm is not None else None
        blocker_list = QSignalBlocker(self.moduleList)

        try:
            while self.stack.count() > 1:
                w = self.stack.widget(1)
                self.stack.removeWidget(w)
                w.deleteLater()
        except Exception:
            pass

        try:
            self.list_module_model.clear()
        except Exception:
            pass

        self.list_module_model.menu_groups = {}

        self._plugs = []
        plugs = self._plugs

        k = 0
        selected_index = 0

        for p in Base.plugins:
            try:
                inst_probe = p()
            except Exception:
                inst_probe = None

            if self._plugin_requires_admin(inst_probe) and not self._expert_mode:
                continue

            try:
                if inst_probe != None and inst_probe.name == "components":
                    has_any = getattr(alterator.Components(), "has_any", None)
                    if callable(has_any) and not has_any():
                        continue
            except Exception:
                pass

            inst = p(self.list_module_model, self.stack)
            self._plugs.append(inst)

            if getattr(inst, "node", None) is not None:
                inst.node.setData(k, Qt.ItemDataRole.UserRole)

            if cur_name is not None:
                try:
                    if inst.name == cur_name:
                        selected_index = k
                except Exception:
                    pass

            k += 1

        plugs = self._plugs

        if self._plugs:
            if selected_index < 0:
                selected_index = 0
            if selected_index >= len(self._plugs):
                selected_index = 0

            node = getattr(self._plugs[selected_index], "node", None)
            if node != None:
                self.moduleList.setCurrentIndex(node.index())

        del blocker_list
        del blocker_sm

        if self._plugs:
            try:
                self.onSelectionChange(self.moduleList.currentIndex())
            except Exception:
                pass

    def onExpertModeTimeout(self):
        if not self._expert_mode:
            return

        self.expertModeButton.blockSignals(True)
        self.expertModeButton.setChecked(False)
        self.expertModeButton.blockSignals(False)

        self._expert_mode = False
        self._hardware_serials = {}
        self.expertModeTimer.stop()
        self._rebuild_plugins(keep_current=True)

    def onExpertModeToggled(self, checked: bool):
        if checked:
            self.expertModeButton.blockSignals(True)
            self.expertModeButton.setChecked(False)
            self.expertModeButton.blockSignals(False)

            if not self._request_admin_access():
                return

            self._expert_mode = True
            self.expertModeTimer.start()
            self.expertModeButton.setMinimumWidth(self._expert_button_min_width + 30)

            self.expertModeButton.blockSignals(True)
            self.expertModeButton.setChecked(True)
            self.expertModeButton.blockSignals(False)
        else:
            self._expert_mode = False
            self._hardware_serials = {}
            self.expertModeTimer.stop()
            self.expertModeButton.setMinimumWidth(self._expert_button_min_width)

        self._rebuild_plugins(keep_current=True)

        try:
            idx = self.stack.currentIndex()
            if 0 <= idx < len(plugs):
                w = self.stack.widget(idx)
                if hasattr(w, 'set_expert_mode'):
                    w.set_expert_mode(self._expert_mode)
        except Exception:
            pass

    def onSelectionChange(self, index):
        """Slot for change selection"""
        global plugs

        if not index.isValid():
            return

        item = self.list_module_model.itemFromIndex(index)

        if item is None:
            return

        plugin_index = item.data(Qt.ItemDataRole.UserRole)

        if plugin_index is None:
            return

        idx = int(plugin_index)

        if idx < 0 or idx >= len(plugs):
            return

        plugin = plugs[idx]

        if plugin.started == False:
            try:
                self.stack.removeWidget(self.stack.widget(idx))
            except Exception:
                pass

            plugin.run(idx)

        try:
            self.stack.setCurrentIndex(idx)
        except Exception:
            pass

    def onSessionStartChange(self, state):
        """Slot to change autostart checkbox change"""
        self.settings.setValue('Settings/runOnSessionStart', (state == 2))
        self.settings.sync()

    def closeEvent(self, event):
        if self.block_close:
            QMessageBox.warning(self, "Операция выполняется", "Нельзя закрыть окно во время установки или обновления.")
            event.ignore()
        else:
            event.accept()

# Run application
app = QApplication(sys.argv) # Create an instance of QtWidgets.QApplication
app.setApplicationName(APPLICATION_NAME)
app.setApplicationVersion(APPLICATION_VERSION)
app.setDesktopFileName("altcenter")

# Load settings
current_config = os.path.join(pathlib.Path.home(), ".config", "altcenter.ini")
settings = QSettings(current_config, QSettings.Format.IniFormat)

# Translation context menu
_qt_translators = []

qt_domains = ("qtbase",)
system_locale = QLocale.system()
translations_dir = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)

for dom in qt_domains:
    tr = QTranslator()
    if tr.load(system_locale, dom, "_", translations_dir):
        app.installTranslator(tr)
        _qt_translators.append(tr)

if system_locale.language() == QLocale.Language.Russian:
    app._qt_menu_filter = QtContextMenuRuFilter(app)
    app.installEventFilter(app._qt_menu_filter)

# Load current locale translation
translator = QTranslator(app)
tr_file = os.path.join(current_dir, "altcenter_" + locale.getlocale()[0].split( '_' )[0])
# print( "Load translation from %s.qm" % ( tr_file ) )
if translator.load( tr_file ):
    app.installTranslator(translator)

# Set command line argument parser
parser = QCommandLineParser()
parser.addHelpOption()
parser.addVersionOption()
at_startup = QCommandLineOption('at-startup', app.translate('app', "Run at session startup"))
list_modules = QCommandLineOption(['m', 'modules'], app.translate('app', "List available modules and exit"))
parser.addOption(at_startup)
parser.addOption(list_modules)

# Process the actual command line arguments given by the user
parser.process(app)

# Additional arguments (like module_name)
#print(parser.positionalArguments())
if len(parser.positionalArguments()) > 0:
    module_name = parser.positionalArguments()[0]
else:
    module_name = 'about'  # First module name

# Quit if "Do not run on next sesion start" is checked and application ran with --at-startup
value_runOnSessionStart = settings.value('Settings/runOnSessionStart', False, type=bool)
if parser.isSet(at_startup) and value_runOnSessionStart:
    sys.exit(0)

# Initialize UI
window = MainWindow() # Create an instance of our class

# Use settings file
window.settings = settings

# Set autostart checkbox state
window.runOnSessionStart.setChecked(value_runOnSessionStart)
window.runOnSessionStart.stateChanged.connect(window.onSessionStartChange)

# Set module list model
window.list_module_model = QStandardItemModel()
window.moduleList.setModel(window.list_module_model)
window.moduleList.setHeaderHidden(True)
window.moduleList.selectionModel().currentChanged.connect(window.onSelectionChange)


# List available modules and exit
if parser.isSet(list_modules):
    for p in Base.plugins:
        inst = p()
        print(inst.name)

    sys.exit(0)


# Load plugins
plugs = []
window._rebuild_plugins(keep_current=False)

selected_index = 0
for i, inst in enumerate(plugs):
    try:
        if inst.name == module_name:
            selected_index = i
            break
    except Exception:
        pass

if plugs:
    node = getattr(plugs[selected_index], "node", None)
    if node != None:
        index = node.index()
        window.moduleList.setCurrentIndex(index)
        window.onSelectionChange(index)


window.splitter.setStretchFactor(0,0)
window.splitter.setStretchFactor(1,1)

# Reset logo by absolute path
window.altLogo.setPixmap(QIcon.fromTheme("basealt").pixmap(64))

# Show window
window.show()

# Start the application
exit_code = app.exec()
settings.sync()
sys.stdout.flush()
sys.stderr.flush()
os._exit(exit_code)