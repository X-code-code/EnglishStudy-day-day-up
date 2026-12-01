from __future__ import annotations

APP_QSS = """
QWidget {
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    color: #1C1917;
    font-size: 13px;
}

QMainWindow, QWidget#MainBg {
    background-color: #F4F2EC;
}

QScrollArea#MainBgScroll {
    background-color: #F4F2EC;
    border: none;
}

QScrollArea#TransparentScroll {
    background-color: transparent;
    border: none;
}

/* Minimal Editorial Top Header */
QFrame#TopNav {
    background-color: #F4F2EC;
    border-bottom: 1px solid #E5E0D5;
}

QLabel#BrandTitle {
    font-size: 15px;
    font-weight: 700;
    color: #1C1917;
    letter-spacing: 0.5px;
}

QLabel#BrandSub {
    font-size: 11px;
    color: #78716C;
}

QPushButton#TopNavBtn {
    background-color: transparent;
    border: none;
    border-bottom: 2px solid transparent;
    padding: 12px 10px 10px 10px;
    font-size: 14px;
    font-weight: 500;
    color: #78716C;
}

QPushButton#TopNavBtn:hover {
    color: #1C1917;
}

QPushButton#TopNavBtn[active="true"] {
    color: #1C1917;
    font-weight: 700;
    border-bottom: 2px solid #1D4ED8;
}

/* Tactile Paper Cards */
QFrame#Card {
    background-color: #FFFFFF;
    border: 1px solid #E8E4DA;
    border-radius: 16px;
}

QFrame#HeroCard {
    background-color: #FFFFFF;
    border: 1px solid #E5E1D6;
    border-radius: 20px;
}

QFrame#SubtleCard {
    background-color: #F9F8F4;
    border: 1px solid #E8E4DA;
    border-radius: 12px;
}

/* Buttons */
QPushButton#PrimaryBtn {
    background-color: #1D4ED8;
    color: #FFFFFF;
    border: none;
    border-radius: 11px;
    padding: 10px 20px;
    font-size: 14px;
    font-weight: 700;
}

QPushButton#PrimaryBtn:hover {
    background-color: #1E40AF;
}

QPushButton#PrimaryBtn:disabled {
    background-color: #D6D3CB;
    color: #FAF9F6;
}

QPushButton#SoftBlueBtn {
    background-color: #EAEFF9;
    color: #1D4ED8;
    border: none;
    border-radius: 11px;
    padding: 10px 18px;
    font-size: 14px;
    font-weight: 700;
}

QPushButton#SoftBlueBtn:hover {
    background-color: #DCE5F6;
}

QPushButton#OutlineBtn {
    background-color: #FFFFFF;
    color: #44403C;
    border: 1px solid #D6D1C7;
    border-radius: 10px;
    padding: 8px 16px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#OutlineBtn:hover {
    background-color: #FAF8F3;
    border-color: #A8A29E;
}

QPushButton#CompactPrimaryBtn {
    background-color: #1D4ED8;
    color: #FFFFFF;
    border: none;
    border-radius: 10px;
    padding: 7px 14px;
    font-size: 12px;
    font-weight: 700;
}

QPushButton#CompactPrimaryBtn:hover {
    background-color: #1E40AF;
}

QPushButton#CompactPrimaryBtn:disabled {
    background-color: #D6D3CB;
    color: #FAF9F6;
}

QPushButton#CompactOutlineBtn {
    background-color: #FFFFFF;
    color: #44403C;
    border: 1px solid #D6D1C7;
    border-radius: 10px;
    padding: 6px 12px;
    font-size: 12px;
    font-weight: 600;
}

QPushButton#CompactOutlineBtn:hover {
    background-color: #FAF8F3;
    border-color: #A8A29E;
}

QPushButton#GhostBtn {
    background-color: transparent;
    color: #57534E;
    border: none;
    border-radius: 8px;
    padding: 6px 12px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#GhostBtn:hover {
    background-color: #E7E4DC;
    color: #1C1917;
}

/* Option Cards in Study 4-Choice */
QPushButton#OptionCard {
    background-color: #FFFFFF;
    border: 1px solid #E8E4DA;
    border-radius: 14px;
    padding: 14px 18px;
    text-align: left;
    font-size: 15px;
    color: #1C1917;
}

QPushButton#OptionCard:hover {
    border-color: #C7C1B5;
    background-color: #FCFBF8;
}

QPushButton#OptionCard[state="wrong"] {
    background-color: #F7E2E0;
    border-color: #E8C5C2;
    color: #78716C;
}

QPushButton#OptionCard[state="correct"] {
    background-color: #DCFCE7;
    border-color: #86EFAC;
    color: #166534;
}

/* Phonetic Pill */
QPushButton#PhoneticPill {
    background-color: transparent;
    border: none;
    color: #78716C;
    font-size: 14px;
    padding: 3px 8px;
    border-radius: 6px;
}

QPushButton#PhoneticPill:hover {
    background-color: #E7E4DC;
}

/* Tab Pills */
QPushButton#TabPill {
    background-color: #ECE9E0;
    color: #57534E;
    border: none;
    border-radius: 14px;
    padding: 6px 14px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#TabPill[active="true"] {
    background-color: #1C1917;
    color: #FFFFFF;
}

/* Soft QWERTY Key */
QPushButton#KeyBtn {
    background-color: #FFFFFF;
    border: 1px solid #DFDBD0;
    border-radius: 8px;
    font-size: 17px;
    font-weight: 600;
    color: #1C1917;
    min-height: 40px;
}

QPushButton#KeyBtn:hover {
    background-color: #FAF8F3;
}

QPushButton#KeyBtn:pressed {
    background-color: #E7E4DC;
}

QPushButton#KeyBackBtn {
    background-color: #DCD8CE;
    border: none;
    border-radius: 8px;
    font-size: 16px;
    font-weight: 600;
    color: #1C1917;
    min-height: 40px;
}

/* Inputs */
QLineEdit, QTextEdit, QComboBox, QSpinBox {
    background-color: #FFFFFF;
    border: 1px solid #D6D1C7;
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 13px;
    color: #1C1917;
}

QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #1D4ED8;
}

QSpinBox {
    padding-right: 22px;
}

QSpinBox::up-button, QSpinBox::down-button {
    width: 18px;
    border: none;
    background: transparent;
}

QSpinBox::up-button:hover, QSpinBox::down-button:hover {
    background: #F4F2EC;
    border-radius: 4px;
}

QProgressBar {
    background-color: #ECE9E0;
    border: none;
    border-radius: 3px;
    height: 6px;
}

QProgressBar::chunk {
    background-color: #1D4ED8;
    border-radius: 3px;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}

QScrollBar::handle:vertical {
    background: #D6D1C7;
    border-radius: 4px;
    min-height: 30px;
}

QScrollBar::handle:vertical:hover {
    background: #A8A29E;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}

QScrollBar:horizontal {
    background: transparent;
    height: 6px;
    margin: 2px;
}

QScrollBar::handle:horizontal {
    background: #D6D1C7;
    border-radius: 3px;
    min-width: 28px;
}

QScrollBar::handle:horizontal:hover {
    background: #A8A29E;
}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {
    width: 0px;
}
"""
