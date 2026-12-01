from __future__ import annotations

APP_QSS = """
QWidget {
    font-family: "Microsoft YaHei UI", "Segoe UI", sans-serif;
    color: #0F172A;
    font-size: 13px;
}

QMainWindow, QWidget#MainBg {
    background-color: #F5F7FA;
}

/* Sidebar */
QFrame#Sidebar {
    background-color: #FFFFFF;
    border-right: 1px solid #E2E8F0;
}

QLabel#BrandTitle {
    font-size: 16px;
    font-weight: 700;
    color: #0F172A;
}

QLabel#BrandSub {
    font-size: 11px;
    color: #64748B;
}

QPushButton#NavBtn {
    text-align: left;
    padding: 11px 14px;
    border: none;
    border-radius: 10px;
    font-size: 14px;
    font-weight: 600;
    color: #475569;
    background-color: transparent;
}

QPushButton#NavBtn:hover {
    background-color: #F1F5F9;
    color: #0F172A;
}

QPushButton#NavBtn[active="true"] {
    background-color: #EFF6FF;
    color: #2563EB;
}

/* Generic White Card */
QFrame#Card {
    background-color: #FFFFFF;
    border: 1px solid #E5E9F0;
    border-radius: 14px;
}

QFrame#SubtleCard {
    background-color: #F8FAFC;
    border: 1px solid #E2E8F0;
    border-radius: 10px;
}

/* Buttons */
QPushButton#PrimaryBtn {
    background-color: #2563EB;
    color: #FFFFFF;
    border: none;
    border-radius: 10px;
    padding: 10px 20px;
    font-size: 14px;
    font-weight: 700;
}

QPushButton#PrimaryBtn:hover {
    background-color: #1D4ED8;
}

QPushButton#PrimaryBtn:disabled {
    background-color: #CBD5E1;
    color: #F8FAFC;
}

QPushButton#SoftBlueBtn {
    background-color: #E8EFFF;
    color: #2563EB;
    border: none;
    border-radius: 10px;
    padding: 10px 18px;
    font-size: 14px;
    font-weight: 700;
}

QPushButton#SoftBlueBtn:hover {
    background-color: #DBE6FF;
}

QPushButton#OutlineBtn {
    background-color: #FFFFFF;
    color: #334155;
    border: 1px solid #CBD5E1;
    border-radius: 10px;
    padding: 8px 16px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#OutlineBtn:hover {
    background-color: #F8FAFC;
    border-color: #94A3B8;
}

QPushButton#GhostBtn {
    background-color: transparent;
    color: #475569;
    border: none;
    border-radius: 8px;
    padding: 6px 14px;
    font-size: 14px;
    font-weight: 600;
}

QPushButton#GhostBtn:hover {
    background-color: #E2E8F0;
    color: #0F172A;
}

/* Option Cards in Study 4-Choice */
QPushButton#OptionCard {
    background-color: #FFFFFF;
    border: 1px solid #E8ECF2;
    border-radius: 14px;
    padding: 14px 18px;
    text-align: left;
    font-size: 15px;
    color: #1E293B;
}

QPushButton#OptionCard:hover {
    border-color: #CBD5E1;
    background-color: #FAFCFF;
}

QPushButton#OptionCard[state="wrong"] {
    background-color: #F5DFDF;
    border-color: #EECECE;
    color: #64748B;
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
    color: #64748B;
    font-size: 14px;
    padding: 3px 8px;
    border-radius: 6px;
}

QPushButton#PhoneticPill:hover {
    background-color: #E2E8F0;
}

/* Tab Pills in Word Detail */
QPushButton#TabPill {
    background-color: #F1F3F7;
    color: #4B5563;
    border: none;
    border-radius: 14px;
    padding: 6px 14px;
    font-size: 13px;
    font-weight: 600;
}

QPushButton#TabPill[active="true"] {
    background-color: #5B6475;
    color: #FFFFFF;
}

/* Soft QWERTY Key */
QPushButton#KeyBtn {
    background-color: #FFFFFF;
    border: 1px solid #DDE2EB;
    border-radius: 7px;
    font-size: 17px;
    font-weight: 600;
    color: #111827;
    min-height: 40px;
}

QPushButton#KeyBtn:hover {
    background-color: #F8FAFC;
}

QPushButton#KeyBtn:pressed {
    background-color: #E2E8F0;
}

QPushButton#KeyBackBtn {
    background-color: #D7DCE4;
    border: none;
    border-radius: 7px;
    font-size: 16px;
    font-weight: 600;
    color: #1E293B;
    min-height: 40px;
}

/* Inputs */
QLineEdit, QTextEdit, QComboBox, QSpinBox {
    background-color: #FFFFFF;
    border: 1px solid #CBD5E1;
    border-radius: 8px;
    padding: 6px 10px;
    font-size: 13px;
}

QLineEdit:focus, QTextEdit:focus, QComboBox:focus, QSpinBox:focus {
    border-color: #2563EB;
}

QProgressBar {
    background-color: #E2E8F0;
    border: none;
    border-radius: 4px;
    height: 8px;
}

QProgressBar::chunk {
    background-color: #2563EB;
    border-radius: 4px;
}

QScrollBar:vertical {
    background: transparent;
    width: 8px;
    margin: 2px;
}

QScrollBar::handle:vertical {
    background: #CBD5E1;
    border-radius: 4px;
    min-height: 30px;
}

QScrollBar::handle:vertical:hover {
    background: #94A3B8;
}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
    height: 0px;
}
"""
