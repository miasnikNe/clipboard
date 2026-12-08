"""
Clipboard — Полки. Современный менеджер буфера обмена.
Тёмная тема, полки, поиск, фото, превью, горячие клавиши.
"""
import os
import sys
import re
import json
import hashlib
import sqlite3
from pathlib import Path
from datetime import datetime

from PyQt6.QtWidgets import (
    QApplication, QWidget, QVBoxLayout, QHBoxLayout, QLineEdit,
    QListWidget, QListWidgetItem, QPushButton, QTabBar, QMenu,
    QSystemTrayIcon, QInputDialog, QMessageBox, QLabel, QDialog,
    QTextEdit, QDialogButtonBox
)
from PyQt6.QtGui import QIcon, QAction, QPixmap, QImage, QFont
from PyQt6.QtCore import Qt, QTimer, pyqtSignal, QObject, QEvent, QSize

from pynput import keyboard


# ==================== ОПРЕДЕЛЕНИЕ ОС ====================
IS_WINDOWS = sys.platform.startswith("win")
IS_MAC = sys.platform == "darwin"
IS_LINUX = sys.platform.startswith("linux")

if IS_WINDOWS:
    DATA_DIR = Path(os.getenv("APPDATA", Path.home())) / "ClipboardPolki"
elif IS_MAC:
    DATA_DIR = Path.home() / "Library" / "Application Support" / "ClipboardPolki"
else:
    DATA_DIR = Path(os.getenv("XDG_DATA_HOME", Path.home() / ".local" / "share")) / "clipboard-polki"

DATA_DIR.mkdir(parents=True, exist_ok=True)
DB_PATH = str(DATA_DIR / "clipboard.db")
IMAGES_DIR = DATA_DIR / "images"
IMAGES_DIR.mkdir(exist_ok=True)
ICON_PATH = str(Path(__file__).parent / "icon.png")

if IS_MAC:
    HOTKEY_STR = "<cmd>+<shift>+v"
    PASTE_MODIFIER = "cmd"
else:
    HOTKEY_STR = "<ctrl>+<shift>+v"
    PASTE_MODIFIER = "ctrl"


# ==================== СОВРЕМЕННАЯ ТЕМА (QSS) ====================
MODERN_QSS = """
/* ===== Базовое окно ===== */
QWidget {
    background-color: #1e1f24;
    color: #e6e6e6;
    font-family: "Segoe UI", "SF Pro Display", "Inter", Arial, sans-serif;
    font-size: 14px;
}

/* ===== Строка поиска ===== */
QLineEdit {
    background-color: #2a2c33;
    border: 1px solid #3a3d46;
    border-radius: 12px;
    padding: 10px 14px;
    color: #e6e6e6;
    selection-background-color: #4a7dff;
}
QLineEdit:focus {
    border: 1px solid #4a7dff;
    background-color: #2f323a;
}

/* ===== Вкладки-полки ===== */
QTabBar {
    background: transparent;
}
QTabBar::tab {
    background-color: #2a2c33;
    color: #b8bcc6;
    border-radius: 10px;
    padding: 6px 14px;
    margin-right: 6px;
    margin-top: 4px;
    margin-bottom: 4px;
}
QTabBar::tab:hover {
    background-color: #33363f;
    color: #ffffff;
}
QTabBar::tab:selected {
    background-color: #4a7dff;
    color: #ffffff;
    font-weight: 600;
}

/* ===== Список ===== */
QListWidget {
    background-color: #24262c;
    border: 1px solid #2f323a;
    border-radius: 14px;
    padding: 6px;
    outline: none;
}
QListWidget::item {
    background-color: #2a2c33;
    border-radius: 10px;
    padding: 10px 12px;
    margin: 4px 2px;
    color: #e6e6e6;
}
QListWidget::item:hover {
    background-color: #33363f;
}
QListWidget::item:selected {
    background-color: #3a5fbf;
    color: #ffffff;
    border: 1px solid #4a7dff;
}

/* ===== Кнопки ===== */
QPushButton {
    background-color: #2a2c33;
    border: 1px solid #3a3d46;
    border-radius: 10px;
    padding: 8px 16px;
    color: #e6e6e6;
}
QPushButton:hover {
    background-color: #33363f;
    border: 1px solid #4a7dff;
}
QPushButton:pressed {
    background-color: #1f2127;
}
QPushButton#accent {
    background-color: #4a7dff;
    border: none;
    color: #ffffff;
    font-weight: 600;
}
QPushButton#accent:hover {
    background-color: #5b8aff;
}
QPushButton#danger {
    background-color: #2a2c33;
    border: 1px solid #4a2f2f;
    color: #ff8080;
}
QPushButton#danger:hover {
    background-color: #3a2a2a;
    border: 1px solid #ff6060;
}

/* ===== Подсказка внизу ===== */
QLabel#hint {
    color: #8a8f99;
    font-size: 11px;
    padding: 4px 2px;
}

/* ===== Заголовок окна ===== */
QLabel#title {
    font-size: 16px;
    font-weight: 600;
    color: #ffffff;
    padding: 4px 2px;
}

/* ===== Меню ===== */
QMenu {
    background-color: #2a2c33;
    border: 1px solid #3a3d46;
    border-radius: 10px;
    padding: 6px;
}
QMenu::item {
    padding: 8px 16px;
    border-radius: 8px;
}
QMenu::item:selected {
    background-color: #4a7dff;
    color: #ffffff;
}

/* ===== Диалоги ===== */
QDialog {
    background-color: #1e1f24;
}
QTextEdit {
    background-color: #2a2c33;
    border: 1px solid #3a3d46;
    border-radius: 10px;
    padding: 8px;
    color: #e6e6e6;
}

/* ===== Скроллбар ===== */
QScrollBar:vertical {
    background: transparent;
    width: 10px;
    margin: 4px;
}
QScrollBar::handle:vertical {
    background: #3a3d46;
    border-radius: 5px;
    min-height: 30px;
}
QScrollBar::handle:vertical:hover {
    background: #4a7dff;
}
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""


# ==================== МОСТ ДЛЯ ПОТОКА PYNPUT ====================
class HotkeyBridge(QObject):
    triggered = pyqtSignal()


# ==================== ПРАВИЛА АВТОРАСПРЕДЕЛЕНИЯ ====================
DEFAULT_RULES = {
    "Ссылки": [["regex", r"^https?://"], ["contains", "www."]],
    "Код": [
        ["regex", r"\b(SELECT|INSERT|UPDATE|DELETE|CREATE)\b"],
        ["regex", r"\b(def |class |import |from |function |const |let |var )"],
        ["regex", r"[{};]\s*$"],
    ],
    "Почта": [["regex", r"[\w\.-]+@[\w\.-]+\.\w+"]],
    "Телефоны": [["regex", r"(\+7|8)[\s\-]?\(?\d{3}\)?[\s\-]?\d{3}[\s\-]?\d{2}[\s\-]?\d{2}"]],
    "Пароли": [["contains", "password"], ["contains", "пароль"]],
}

RULES_FILE = Path(__file__).parent / "rules.json"
if RULES_FILE.exists():
    try:
        with open(RULES_FILE, "r", encoding="utf-8") as f:
            AUTO_RULES = json.load(f)
    except Exception:
        AUTO_RULES = DEFAULT_RULES
else:
    AUTO_RULES = DEFAULT_RULES


# ==================== БАЗА ====================
def init_db():
    conn = sqlite3.connect(DB_PATH)
    c = conn.cursor()
    c.executescript("""
        CREATE TABLE IF NOT EXISTS shelves (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            name TEXT UNIQUE NOT NULL
        );
        CREATE TABLE IF NOT EXISTS clips (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            content TEXT NOT NULL,
            created_at TEXT NOT NULL,
            shelf_id INTEGER,
            pinned INTEGER DEFAULT 0,
            image_path TEXT,
            image_hash TEXT,
            FOREIGN KEY (shelf_id) REFERENCES shelves(id)
        );
        CREATE VIRTUAL TABLE IF NOT EXISTS clips_fts
        USING fts5(content, content='clips', content_rowid='id');

        CREATE TRIGGER IF NOT EXISTS clips_ai AFTER INSERT ON clips BEGIN
            INSERT INTO clips_fts(rowid, content) VALUES (new.id, new.content);
        END;
        CREATE TRIGGER IF NOT EXISTS clips_ad AFTER DELETE ON clips BEGIN
            INSERT INTO clips_fts(clips_fts, rowid, content)
            VALUES('delete', old.id, old.content);
        END;
        CREATE TRIGGER IF NOT EXISTS clips_au AFTER UPDATE ON clips BEGIN
            INSERT INTO clips_fts(clips_fts, rowid, content)
            VALUES('delete', old.id, old.content);
            INSERT INTO clips_fts(rowid, content) VALUES (new.id, new.content);
        END;
    """)
    c.execute("INSERT OR IGNORE INTO shelves (id, name) VALUES (1, 'Все')")
    conn.commit()
    return conn


DB = init_db()

for col_sql in [
    "ALTER TABLE clips ADD COLUMN image_path TEXT",
    "ALTER TABLE clips ADD COLUMN image_hash TEXT",
]:
    try:
        DB.execute(col_sql)
        DB.commit()
    except sqlite3.OperationalError:
        pass


def ensure_shelf(name: str) -> int:
    row = DB.execute("SELECT id FROM shelves WHERE name = ?", (name,)).fetchone()
    if row:
        return row[0]
    DB.execute("INSERT INTO shelves (name) VALUES (?)", (name,))
    DB.commit()
    return DB.execute("SELECT id FROM shelves WHERE name = ?", (name,)).fetchone()[0]


def detect_shelf(text: str):
    text_lower = text.lower()
    for shelf_name, rules in AUTO_RULES.items():
        for rule in rules:
            rule_type, pattern = rule[0], rule[1]
            if rule_type == "regex":
                if re.search(pattern, text, re.IGNORECASE):
                    return ensure_shelf(shelf_name)
            elif rule_type == "contains":
                if pattern.lower() in text_lower:
                    return ensure_shelf(shelf_name)
    return None


def add_clip(text: str):
    if not text or not text.strip():
        return
    c = DB.cursor()
    last = c.execute("SELECT content, image_path FROM clips ORDER BY id DESC LIMIT 1").fetchone()
    if last and last[0] == text and not last[1]:
        return

    shelf_id = detect_shelf(text)
    c.execute(
        "INSERT INTO clips (content, created_at, shelf_id) VALUES (?, ?, ?)",
        (text, datetime.now().isoformat(timespec="seconds"), shelf_id)
    )
    DB.commit()


def image_hash(image: QImage) -> str:
    converted = image.convertToFormat(QImage.Format.Format_RGB32)
    ptr = converted.bits()
    ptr.setsize(converted.sizeInBytes())
    return hashlib.md5(bytes(ptr)).hexdigest()


def add_image(image: QImage):
    if image is None or image.isNull():
        return

    h = image_hash(image)
    last = DB.execute("SELECT image_hash FROM clips ORDER BY id DESC LIMIT 1").fetchone()
    if last and last[0] == h:
        print(">>> Дубль картинки, пропускаем")
        return

    filename = f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}.png"
    path = IMAGES_DIR / filename
    if not image.save(str(path), "PNG"):
        return

    c = DB.cursor()
    c.execute(
        "INSERT INTO clips (content, created_at, image_path, image_hash) VALUES (?, ?, ?, ?)",
        ("[Фото]", datetime.now().isoformat(timespec="seconds"), str(path), h)
    )
    DB.commit()
    print(f">>> Сохранено фото: {filename}")


def fts_query(user_text: str) -> str:
    cleaned = user_text.replace('"', '').strip()
    return f'"{cleaned}"*' if cleaned else ""


def search_clips(query: str, shelf_id: int = None):
    c = DB.cursor()
    q = fts_query(query)
    if q:
        try:
            return c.execute("""
                SELECT clips.id, clips.content, clips.pinned, clips.image_path
                FROM clips JOIN clips_fts ON clips.id = clips_fts.rowid
                WHERE clips_fts MATCH ?
                ORDER BY clips.pinned DESC, clips.id DESC LIMIT 100
            """, (q,)).fetchall()
        except sqlite3.OperationalError:
            return []
    if shelf_id and shelf_id != 1:
        return c.execute("""
            SELECT id, content, pinned, image_path FROM clips
            WHERE shelf_id = ?
            ORDER BY pinned DESC, id DESC LIMIT 100
        """, (shelf_id,)).fetchall()
    return c.execute("""
        SELECT id, content, pinned, image_path FROM clips
        ORDER BY pinned DESC, id DESC LIMIT 100
    """).fetchall()


# ==================== ОКНО ПРОСМОТРА ФОТО ====================
class ImagePreviewDialog(QDialog):
    def __init__(self, image_path, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Просмотр фото")
        self.resize(800, 600)
        self.setStyleSheet(MODERN_QSS)
        layout = QVBoxLayout()
        label = QLabel()
        label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        pixmap = QPixmap(image_path)
        if not pixmap.isNull():
            scaled = pixmap.scaled(
                780, 560,
                Qt.AspectRatioMode.KeepAspectRatio,
                Qt.TransformationMode.SmoothTransformation
            )
            label.setPixmap(scaled)
        else:
            label.setText("Не удалось загрузить изображение")
        layout.addWidget(label)
        self.setLayout(layout)


# ==================== ГЛАВНОЕ ОКНО ====================
class ClipboardWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.current_shelf = 1
        self.setWindowTitle("Clipboard — Полки")
        self.resize(680, 600)
        self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        self.setStyleSheet(MODERN_QSS)

        # Заголовок
        title = QLabel("Clipboard — Полки")
        title.setObjectName("title")

        # Поиск
        self.search_input = QLineEdit()
        self.search_input.setPlaceholderText("🔍  Поиск по буферу...")
        self.search_input.textChanged.connect(self.refresh_list)

        # Вкладки
        self.tabs = QTabBar()
        self.tabs.setExpanding(False)
        self.tabs.currentChanged.connect(self.on_tab_changed)

        # Список
        self.list_widget = QListWidget()
        self.list_widget.setIconSize(QSize(56, 56))
        self.list_widget.setSpacing(2)
        self.list_widget.itemDoubleClicked.connect(self.insert_selected)
        self.list_widget.setContextMenuPolicy(Qt.ContextMenuPolicy.CustomContextMenu)
        self.list_widget.customContextMenuRequested.connect(self.show_context_menu)
        self.list_widget.installEventFilter(self)
        self.list_widget.setFocusPolicy(Qt.FocusPolicy.StrongFocus)

        # Кнопки
        add_shelf_btn = QPushButton("+ Полка")
        add_shelf_btn.setObjectName("accent")
        add_shelf_btn.clicked.connect(self.add_shelf)

        clear_btn = QPushButton("Очистить историю")
        clear_btn.setObjectName("danger")
        clear_btn.clicked.connect(self.clear_history)

        bottom = QHBoxLayout()
        bottom.addWidget(add_shelf_btn)
        bottom.addStretch()
        bottom.addWidget(clear_btn)

        hint = QLabel(
            "Enter — вставить • Ctrl+C — копировать • Ctrl+E — редактировать • "
            "Ctrl+D — удалить • Ctrl+P — закрепить • Ctrl+F — поиск"
        )
        hint.setObjectName("hint")
        hint.setWordWrap(True)

        layout = QVBoxLayout()
        layout.setContentsMargins(16, 16, 16, 16)
        layout.setSpacing(10)
        layout.addWidget(title)
        layout.addWidget(self.search_input)
        layout.addWidget(self.tabs)
        layout.addWidget(self.list_widget)
        layout.addWidget(hint)
        layout.addLayout(bottom)
        self.setLayout(layout)

        self.load_shelves()
        self.refresh_list()

    def eventFilter(self, obj, event):
        if obj is self.list_widget and event.type() == QEvent.Type.KeyPress:
            if event.key() in (Qt.Key.Key_Return, Qt.Key.Key_Enter):
                self.insert_selected()
                return True
        return super().eventFilter(obj, event)

    def load_shelves(self):
        self.tabs.blockSignals(True)
        while self.tabs.count():
            self.tabs.removeTab(0)
        for _sid, name in DB.execute("SELECT id, name FROM shelves ORDER BY id"):
            self.tabs.addTab(name)
        self.tabs.setCurrentIndex(0)
        self.tabs.blockSignals(False)

    def on_tab_changed(self, index):
        rows = DB.execute("SELECT id FROM shelves ORDER BY id").fetchall()
        if 0 <= index < len(rows):
            self.current_shelf = rows[index][0]
        self.refresh_list()

    def add_shelf(self):
        name, ok = QInputDialog.getText(self, "Новая полка", "Название:")
        if ok and name.strip():
            ensure_shelf(name.strip())
            self.load_shelves()

    def refresh_list(self):
        self.list_widget.clear()
        rows = search_clips(self.search_input.text(), self.current_shelf)
        for cid, content, pinned, image_path in rows:
            if image_path:
                preview = "🖼  Фото"
                data = (cid, None, image_path)
                pixmap = QPixmap(image_path)
                if not pixmap.isNull():
                    icon = QIcon(pixmap.scaled(
                        56, 56,
                        Qt.AspectRatioMode.KeepAspectRatio,
                        Qt.TransformationMode.SmoothTransformation
                    ))
                else:
                    icon = QIcon()
            else:
                preview = content.replace("\n", " ").strip()[:100]
                data = (cid, content, None)
                icon = QIcon()

            mark = "📌  " if pinned else ""
            item = QListWidgetItem(icon, f"{mark}{preview}")
            item.setData(Qt.ItemDataRole.UserRole, data)
            self.list_widget.addItem(item)

    def insert_selected(self):
        item = self.list_widget.currentItem()
        if not item:
            return
        cid, content, image_path = item.data(Qt.ItemDataRole.UserRole)
        clipboard = QApplication.clipboard()

        if image_path:
            pixmap = QPixmap(image_path)
            if pixmap.isNull():
                QMessageBox.warning(self, "Ошибка", "Файл картинки не найден")
                return
            clipboard.setPixmap(pixmap)
        else:
            clipboard.setText(content)

        self.hide()
        QTimer.singleShot(350, self._paste)

    def _paste(self):
        from pynput.keyboard import Controller, Key
        kb = Controller()
        modifier = Key.cmd if PASTE_MODIFIER == "cmd" else Key.ctrl
        with kb.pressed(modifier):
            kb.press('v')
            kb.release('v')

    def copy_to_clipboard(self, cid, content, image_path):
        clipboard = QApplication.clipboard()
        if image_path:
            pixmap = QPixmap(image_path)
            if pixmap.isNull():
                QMessageBox.warning(self, "Ошибка", "Файл картинки не найден")
                return
            clipboard.setPixmap(pixmap)
        else:
            clipboard.setText(content)
        self.status_message("Скопировано в буфер")

    def edit_clip(self, cid, content, image_path):
        if image_path:
            QMessageBox.information(self, "Редактирование", "Картинки не редактируются")
            return
        dlg = QDialog(self)
        dlg.setWindowTitle("Редактировать")
        dlg.resize(600, 400)
        dlg.setStyleSheet(MODERN_QSS)
        layout = QVBoxLayout()
        editor = QTextEdit()
        editor.setPlainText(content or "")
        layout.addWidget(editor)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dlg.accept)
        buttons.rejected.connect(dlg.reject)
        layout.addWidget(buttons)
        dlg.setLayout(layout)

        if dlg.exec() == QDialog.DialogCode.Accepted:
            new_text = editor.toPlainText()
            DB.execute("UPDATE clips SET content = ? WHERE id = ?", (new_text, cid))
            DB.commit()
            self.refresh_list()
            self.status_message("Сохранено")

    def status_message(self, text):
        original = self.windowTitle()
        self.setWindowTitle(f"{original} — {text}")
        QTimer.singleShot(2000, lambda: self.setWindowTitle(original))

    def show_context_menu(self, pos):
        item = self.list_widget.itemAt(pos)
        if not item:
            return
        cid, content, image_path = item.data(Qt.ItemDataRole.UserRole)
        menu = QMenu(self)
        menu.setStyleSheet(MODERN_QSS)

        if image_path:
            view_action = QAction("👁  Просмотр", self)
            view_action.triggered.connect(lambda: self.view_image(image_path))
            menu.addAction(view_action)
            menu.addSeparator()

        copy_action = QAction("📋  Скопировать в буфер", self)
        copy_action.triggered.connect(lambda: self.copy_to_clipboard(cid, content, image_path))
        menu.addAction(copy_action)

        if not image_path:
            edit_action = QAction("✏️  Редактировать", self)
            edit_action.triggered.connect(lambda: self.edit_clip(cid, content, image_path))
            menu.addAction(edit_action)

        pin_action = QAction("📌  Закрепить / открепить", self)
        pin_action.triggered.connect(lambda: self.toggle_pin(cid))
        menu.addAction(pin_action)

        shelf_menu = menu.addMenu("📁  На полку")
        shelves = DB.execute("SELECT id, name FROM shelves WHERE id != 1").fetchall()
        if not shelves:
            shelf_menu.addAction("(нет полок)")
        for sid, name in shelves:
            act = QAction(name, self)
            act.triggered.connect(lambda _, s=sid, c=cid: self.move_to_shelf(c, s))
            shelf_menu.addAction(act)

        del_action = QAction("🗑  Удалить", self)
        del_action.triggered.connect(lambda: self.delete_clip(cid))
        menu.addAction(del_action)

        menu.exec(self.list_widget.mapToGlobal(pos))

    def view_image(self, image_path):
        dlg = ImagePreviewDialog(image_path, self)
        dlg.exec()

    def toggle_pin(self, cid):
        DB.execute("UPDATE clips SET pinned = 1 - pinned WHERE id = ?", (cid,))
        DB.commit()
        self.refresh_list()

    def move_to_shelf(self, cid, sid):
        DB.execute("UPDATE clips SET shelf_id = ? WHERE id = ?", (sid, cid))
        DB.commit()
        self.refresh_list()

    def delete_clip(self, cid):
        row = DB.execute("SELECT image_path FROM clips WHERE id = ?", (cid,)).fetchone()
        if row and row[0]:
            try:
                os.remove(row[0])
            except OSError:
                pass
        DB.execute("DELETE FROM clips WHERE id = ?", (cid,))
        DB.commit()
        self.refresh_list()

    def clear_history(self):
        if QMessageBox.question(
            self, "Очистить",
            "Удалить всю историю (кроме закреплённых)?"
        ) == QMessageBox.StandardButton.Yes:
            rows = DB.execute(
                "SELECT image_path FROM clips WHERE pinned = 0 AND image_path IS NOT NULL"
            ).fetchall()
            for (path,) in rows:
                try:
                    os.remove(path)
                except OSError:
                    pass
            DB.execute("DELETE FROM clips WHERE pinned = 0")
            DB.commit()
            self.refresh_list()

    def keyPressEvent(self, e):
        key = e.key()
        mods = e.modifiers()

        if key == Qt.Key.Key_Escape:
            self.hide()
            return

        if key == Qt.Key.Key_F and mods & Qt.KeyboardModifier.ControlModifier:
            self.search_input.setFocus()
            self.search_input.selectAll()
            return

        item = self.list_widget.currentItem()
        if not item:
            super().keyPressEvent(e)
            return

        cid, content, image_path = item.data(Qt.ItemDataRole.UserRole)

        if key == Qt.Key.Key_C and mods & Qt.KeyboardModifier.ControlModifier:
            self.copy_to_clipboard(cid, content, image_path)
            return

        if key == Qt.Key.Key_E and mods & Qt.KeyboardModifier.ControlModifier:
            self.edit_clip(cid, content, image_path)
            return

        if key == Qt.Key.Key_D and mods & Qt.KeyboardModifier.ControlModifier:
            self.delete_clip(cid)
            return

        if key == Qt.Key.Key_P and mods & Qt.KeyboardModifier.ControlModifier:
            self.toggle_pin(cid)
            return

        if key == Qt.Key.Key_Delete:
            self.delete_clip(cid)
            return

        super().keyPressEvent(e)


# ==================== ТРЕЙ + ХОТКЕЙ ====================
class ClipboardApp:
    def __init__(self, app):
        self.app = app
        self.window = ClipboardWindow()
        self.window.hide()

        icon = QIcon(ICON_PATH) if os.path.exists(ICON_PATH) else QIcon.fromTheme("edit-paste")
        self.tray = QSystemTrayIcon(icon, app)
        menu = QMenu()
        menu.setStyleSheet(MODERN_QSS)
        show_action = QAction("Открыть / закрыть", menu)
        show_action.triggered.connect(self.toggle_window)
        quit_action = QAction("Выход", menu)
        quit_action.triggered.connect(self.quit)
        menu.addAction(show_action)
        menu.addSeparator()
        menu.addAction(quit_action)
        self.tray.setContextMenu(menu)
        self.tray.setToolTip("Clipboard — Полки")
        self.tray.show()

        QApplication.clipboard().dataChanged.connect(self.on_clipboard_change)

        self.bridge = HotkeyBridge()
        self.bridge.triggered.connect(self.toggle_window)

        def on_hotkey():
            print(">>> Хоткей сработал!")
            self.bridge.triggered.emit()

        self.listener = keyboard.GlobalHotKeys({HOTKEY_STR: on_hotkey})
        self.listener.start()
        print(f">>> Слушатель запущен, хоткей: {HOTKEY_STR}")

    def on_clipboard_change(self):
        clipboard = QApplication.clipboard()
        mime = clipboard.mimeData()
        if mime.hasImage():
            image = clipboard.image()
            add_image(image)
        else:
            text = clipboard.text()
            add_clip(text)
        if self.window.isVisible():
            self.window.refresh_list()

    def toggle_window(self):
        print(">>> toggle_window, видимость:", self.window.isVisible())
        if self.window.isVisible():
            self.window.hide()
        else:
            self.window.refresh_list()
            self.window.search_input.clear()
            self.window.search_input.setFocus()
            self.window.show()
            self.window.raise_()
            self.window.activateWindow()

    def quit(self):
        self.listener.stop()
        self.app.quit()


# ==================== ЗАПУСК ====================
if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    clipboard_app = ClipboardApp(app)
    print(f">>> Данные: {DATA_DIR}")
    print(f">>> Картинки: {IMAGES_DIR}")
    print(f">>> Хоткей: {HOTKEY_STR}")
    sys.exit(app.exec())