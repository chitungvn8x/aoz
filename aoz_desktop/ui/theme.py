"""
Authoritative Modern Dark Fluent Theme Stylesheet for AOZ Desktop Application (PyQt6).
Matches 100% of the visual baseline of AOZ_DESKTOP_REDESIGN_V4_6_PROTOTYPE.html.

Tokens:
  --bg-app: #0c1017
  --bg-sidebar: #121824
  --bg-surface-1: #161f2e
  --bg-surface-2: #1c273a
  --bg-surface-3: #243249
  --bg-hover: #2b3b55
  --border-subtle: #253347
  --border-focus: #3b82f6
  --accent-primary: #2563eb
  --accent-hover: #3b82f6
  --accent-active: #1d4ed8
  --accent-subtle: rgba(37, 99, 235, 0.12)
  --text-main: #f1f5f9
  --text-secondary: #94a3b8
  --text-muted: #64748b
  --color-success: #10b981
  --color-warning: #f59e0b
  --color-danger: #ef4444
  --color-info: #06b6d4
"""

DARK_THEME_QSS = """
/* Global Window & Typography */
QWidget {
    background-color: #0c1017;
    color: #f1f5f9;
    font-family: "Inter", "Segoe UI", -apple-system, Roboto, sans-serif;
    font-size: 13px;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}

/* Scroll Area & Container resets */
QScrollArea {
    background: transparent;
    border: none;
}

QScrollArea > QWidget > QWidget {
    background: transparent;
}

/* Sidebar & Navigation */
#sidebar {
    background-color: #121824;
    border-right: 1px solid #253347;
}

#brand_header {
    background-color: #121824;
    border-bottom: 1px solid #253347;
}

#brand_title {
    font-size: 14px;
    font-weight: 700;
    color: #f1f5f9;
    letter-spacing: 0.3px;
}

#brand_sub {
    font-size: 10.5px;
    color: #64748b;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
}

#nav_group_label {
    font-size: 10px;
    font-weight: 700;
    color: #64748b;
    text-transform: uppercase;
    letter-spacing: 0.8px;
    padding-left: 12px;
    margin-top: 10px;
    margin-bottom: 4px;
}

QPushButton.nav-item {
    text-align: left;
    padding: 8px 12px;
    min-height: 36px;
    border: 1px solid transparent;
    border-radius: 6px;
    background-color: transparent;
    color: #94a3b8;
    font-size: 13px;
    font-weight: 500;
}

QPushButton.nav-item:hover {
    background-color: #161f2e;
    color: #f1f5f9;
    border-color: transparent;
}

QPushButton.nav-item:checked {
    background-color: rgba(37, 99, 235, 0.12);
    color: #60a5fa;
    font-weight: 600;
    border: 1px solid rgba(59, 130, 246, 0.3);
    border-left: 3px solid #3b82f6;
}

#sidebar_footer {
    background-color: rgba(15, 23, 42, 0.5);
    border-top: 1px solid #253347;
    padding: 10px 14px;
}

/* Topbar */
#topbar {
    background-color: #161f2e;
    border-bottom: 1px solid #253347;
    min-height: 56px;
    max-height: 56px;
}

#page_title {
    font-size: 15.5px;
    font-weight: 600;
    color: #f1f5f9;
}

#page_sub {
    font-size: 11.5px;
    color: #64748b;
}

/* Cards & Surfaces */
QFrame.card {
    background-color: #161f2e;
    border: 1px solid #253347;
    border-radius: 10px;
}

QFrame.card-elevated {
    background-color: #1c273a;
    border: 1px solid #253347;
    border-radius: 6px;
}

QFrame.card-surface-3 {
    background-color: #243249;
    border: 1px solid #253347;
    border-radius: 6px;
}

/* Buttons */
QPushButton {
    background-color: #1c273a;
    color: #f1f5f9;
    border: 1px solid #253347;
    border-radius: 6px;
    padding: 0 14px;
    min-height: 32px;
    font-weight: 500;
    font-size: 13px;
}

QPushButton:hover {
    background-color: #243249;
    border-color: #3b4961;
}

QPushButton:pressed {
    background-color: #121824;
}

QPushButton:disabled {
    background-color: #121824;
    color: #475569;
    border-color: #1e293b;
}

QPushButton.btn-primary {
    background-color: #2563eb;
    border: 1px solid #2563eb;
    color: #ffffff;
    font-weight: 600;
}

QPushButton.btn-primary:hover {
    background-color: #3b82f6;
    border-color: #3b82f6;
}

QPushButton.btn-primary:pressed {
    background-color: #1d4ed8;
    border-color: #1d4ed8;
}

QPushButton.btn-secondary {
    background-color: #1c273a;
    border: 1px solid #253347;
    color: #f1f5f9;
}

QPushButton.btn-secondary:hover {
    background-color: #243249;
    border-color: #3b4961;
}

QPushButton.btn-secondary:checked {
    background-color: rgba(37, 99, 235, 0.12);
    color: #60a5fa;
    border-color: #3b82f6;
}

QPushButton.btn-danger {
    background-color: rgba(239, 68, 68, 0.14);
    border: 1px solid rgba(239, 68, 68, 0.28);
    color: #f87171;
}

QPushButton.btn-danger:hover {
    background-color: #ef4444;
    border-color: #ef4444;
    color: #ffffff;
}

QPushButton.btn-danger-outline {
    background-color: rgba(239, 68, 68, 0.06);
    border: 1px solid rgba(239, 68, 68, 0.35);
    color: #f87171;
}

QPushButton.btn-danger-outline:hover {
    background-color: #ef4444;
    color: #ffffff;
}

QPushButton.btn-sm {
    min-height: 28px;
    max-height: 28px;
    padding: 0 10px;
    font-size: 12px;
    border-radius: 4px;
}

QPushButton.btn-chip {
    background-color: #1c273a;
    border: 1px solid #253347;
    border-radius: 14px;
    padding: 4px 12px;
    font-size: 12px;
    color: #cbd5e1;
}

QPushButton.btn-chip:hover {
    border-color: #3b82f6;
    color: #60a5fa;
    background-color: rgba(37, 99, 235, 0.1);
}

/* Inputs & Form Controls */
QLineEdit, QComboBox, QSpinBox, QDoubleSpinBox, QTimeEdit {
    background-color: #1c273a;
    color: #f1f5f9;
    border: 1px solid #253347;
    border-radius: 6px;
    padding: 4px 10px;
    min-height: 32px;
    font-size: 13px;
}

QLineEdit:focus, QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus, QTimeEdit:focus {
    border: 1px solid #3b82f6;
    background-color: #1c273a;
}

QComboBox::drop-down {
    border: none;
    width: 22px;
}

QComboBox QAbstractItemView {
    background-color: #161f2e;
    border: 1px solid #253347;
    color: #f1f5f9;
    selection-background-color: #2563eb;
    selection-color: #ffffff;
}

/* Checkboxes & Radio Buttons */
QCheckBox {
    color: #f1f5f9;
    spacing: 8px;
    font-size: 12px;
}

QCheckBox::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #253347;
    border-radius: 4px;
    background-color: #121824;
}

QCheckBox::indicator:checked {
    background-color: #2563eb;
    border-color: #2563eb;
}

QRadioButton {
    color: #f1f5f9;
    spacing: 8px;
    font-size: 13px;
}

QRadioButton::indicator {
    width: 16px;
    height: 16px;
    border: 1px solid #253347;
    border-radius: 8px;
    background-color: #121824;
}

QRadioButton::indicator:checked {
    background-color: #2563eb;
    border-color: #2563eb;
}

/* List Widgets */
QListWidget {
    background-color: transparent;
    border: none;
    outline: none;
}

QListWidget::item {
    border-radius: 6px;
    padding: 6px 8px;
}

QListWidget::item:hover {
    background-color: #1c273a;
}

QListWidget::item:selected {
    background-color: #1c273a;
    border-left: 3px solid #2563eb;
    color: #ffffff;
}

/* Tables */
QTableWidget {
    background-color: #161f2e;
    border: 1px solid #253347;
    border-radius: 10px;
    gridline-color: #1c273a;
    selection-background-color: rgba(37, 99, 235, 0.15);
    selection-color: #ffffff;
}

QHeaderView::section {
    background-color: #1c273a;
    color: #94a3b8;
    font-size: 11.5px;
    font-weight: 600;
    text-transform: uppercase;
    letter-spacing: 0.5px;
    padding: 8px 12px;
    border: none;
    border-bottom: 1px solid #253347;
}

/* Scrollbars */
QScrollBar:vertical {
    border: none;
    background: #0c1017;
    width: 8px;
    border-radius: 4px;
    margin: 0px;
}

QScrollBar::handle:vertical {
    background: #253347;
    border-radius: 4px;
    min-height: 24px;
}

QScrollBar::handle:vertical:hover {
    background: #3b4961;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QScrollBar:horizontal {
    border: none;
    background: #0c1017;
    height: 8px;
    border-radius: 4px;
}

QScrollBar::handle:horizontal {
    background: #253347;
    border-radius: 4px;
    min-width: 24px;
}

QScrollBar::handle:horizontal:hover {
    background: #3b4961;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}

/* Dialogs */
QDialog {
    background-color: #161f2e;
    color: #f1f5f9;
}

/* Text Edit / Logs */
QPlainTextEdit {
    background-color: #0c1017;
    border: 1px solid #253347;
    border-radius: 6px;
    color: #94a3b8;
    font-family: "JetBrains Mono", Consolas, "Courier New", monospace;
    font-size: 12px;
    padding: 8px;
}
"""
