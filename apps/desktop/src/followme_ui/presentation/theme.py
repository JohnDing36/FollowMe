"""Purple glass design system derived from the user's visual reference."""
STYLESHEET = """
QWidget { font-family: 'Microsoft YaHei UI', 'Microsoft YaHei', sans-serif; font-size: 13px; color: #26233F; }
QMainWindow, QWidget#AppRoot { background: #F7F7FC; }
QLabel { background: transparent; }
QLabel[role="title"] { font-size: 24px; font-weight: 700; color: #20154F; }
QLabel[role="heading"] { font-size: 15px; font-weight: 600; color: #241A4A; }
QLabel[role="small"] { font-size: 11px; color: #89849D; }
QLabel[role="muted"] { color: #817A96; font-size: 12px; }
QLabel[role="value"] { color: #43307B; font-size: 18px; font-weight: 600; }
QFrame#Card { background: #FFFFFF; border: 1px solid #E8E5F2; border-radius: 15px; }
QFrame#AlertCard { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FFFBF4,stop:0.35 #FFFFFF,stop:1 #F5F4FF); border: 1px solid #E4DEF4; border-radius: 15px; }
QFrame#Nav { background: #FCFBFF; border-right: 1px solid #ECE8F5; }
QWidget#TaskList { background: #FCFBFF; }
QFrame#TopBar { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 #FCFAFF,stop:1 #F2F6FF); border-bottom: 1px solid #E7E3F4; }
QFrame#DemoBar { background: #F1EEFC; border: none; border-radius: 8px; }
QFrame#DeliveryBar { background: #FFF7E9; border: 1px solid #F2DFC2; border-radius: 10px; }
QFrame#CellTile { background: #F7F6FD; border: 1px solid #EFEDF8; border-radius: 9px; }
QFrame#StepTile { background: #FAF9FD; border: 1px solid #F0EDF6; border-radius: 10px; }
QFrame#StepTile[current="true"] { background: #F1EDFF; border: 1px solid #D9CDFF; }
QFrame#Separator { background: #EBE7F3; max-height: 1px; min-height: 1px; border: none; }
QLabel#Badge { border-radius: 5px; padding: 3px 7px; font-size: 10px; font-weight: 500; }
QLabel#Badge[tone="muted"] { background: #F1EFF7; color: #847A9E; }
QLabel#Badge[tone="positive"] { background: #EAF8EE; color: #33855C; }
QLabel#Badge[tone="warning"] { background: #FFF2D7; color: #A57736; }
QLabel#Badge[tone="demo"] { background: #EEE8FF; color: #8164C9; }
QLabel#Badge[tone="danger"] { background: #FBEBEF; color: #AC5A77; }
QPushButton, QToolButton { background: #FFFFFF; border: 1px solid #DDD8ED; border-radius: 9px; padding: 7px 12px; min-height: 20px; color: #51496C; }
QPushButton:hover, QToolButton:hover { background: #F3EFFF; border-color: #B7A5F6; }
QPushButton:pressed, QToolButton:pressed { background: #EAE3FF; }
QPushButton:focus, QToolButton:focus { border: 1px solid #8D73EB; }
QPushButton:disabled, QToolButton:disabled { color: #B0AABC; background: #F7F6FA; border-color: #EEEBF4; }
QPushButton#PrimaryButton { color: white; background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9878FF,stop:0.5 #7655FA,stop:1 #5434F0); border: 1px solid #7956F5; font-weight: 600; }
QPushButton#PrimaryButton:hover { background: #7351F1; }
QPushButton#PrimaryButton:disabled { color: #B7ADCC; background: #EDE9F7; border-color: #E6E0F2; }
QPushButton#TaskButton { text-align: left; padding: 13px 12px; min-height: 52px; border: 1px solid transparent; background: transparent; border-radius: 12px; }
QPushButton#TaskButton:checked { background: #EFE9FF; border: 1px solid #E2D8FF; color: #6941C5; }
QPushButton#TaskButton:hover { background: #F4F0FF; }
QLineEdit, QPlainTextEdit { background: #FFFFFF; border: 1px solid #DDD8ED; border-radius: 10px; padding: 10px 12px; selection-background-color: #E4D9FF; }
QLineEdit:focus, QPlainTextEdit:focus { border-color: #A48CEF; }
QLineEdit:disabled, QPlainTextEdit:disabled { background: #F7F6FA; color: #B0AABC; }
QComboBox { background: #FFFFFF; border: 1px solid #DDD8ED; border-radius: 9px; padding: 8px 10px; min-height: 22px; }
QComboBox::drop-down { border: none; width: 22px; }
QComboBox QAbstractItemView { background: white; selection-background-color: #EFE8FF; selection-color: #6941C5; }
QScrollArea { border: none; background: transparent; }
QScrollBar:vertical { width: 6px; background: transparent; margin: 3px 0; }
QScrollBar::handle:vertical { background: #D8D1E8; border-radius: 3px; min-height: 28px; }
QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical { height: 0; }
QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical { background: transparent; }
QToolTip { color: #3F355B; background: #FFFFFF; border: 1px solid #DCD4EE; padding: 7px; }
QToolButton#IconButton::menu-indicator { image: none; width: 0; height: 0; }
QMenu { background: #FDFCFF; border: 1px solid #DED6EF; border-radius: 8px; padding: 6px; }
QMenu::item { padding: 9px 24px; border-radius: 5px; }
QMenu::item:selected { background: #EEE7FF; }
QFrame#AssistShell { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 rgba(255,249,255,253),stop:0.48 rgba(246,245,255,252),stop:1 rgba(234,243,255,253)); border: 1px solid #FFFFFF; border-radius: 18px; }
QFrame#AssistHeader { background: qlineargradient(x1:0,y1:0,x2:1,y2:0,stop:0 rgba(241,230,255,190),stop:1 rgba(217,232,255,180)); border-top-left-radius: 18px; border-top-right-radius: 18px; }
QPushButton#TaskPicker { background: rgba(255,255,255,225); border: 1px solid #FFFFFF; border-radius: 10px; padding: 0; min-height: 32px; }
QPushButton#TaskPicker:hover { border-color: #C7B9FA; background: #FFFFFF; }
QPushButton#FloatHint, QPushButton#FloatGuide { font-size: 14px; min-height: 30px; padding: 4px 6px; border-radius: 10px; }
QPushButton#FloatHint { background: #E0D8FF; border: 1px solid #E2DBFF; color: #34226D; }
QPushButton#FloatHint:hover { background: #D6CAFF; }
QPushButton#FloatGuide { color: white; background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #9F83FF,stop:0.5 #7C5DFB,stop:1 #5B39F6); border: 1px solid #7C5DFB; }
QPushButton#FloatHint:disabled, QPushButton#FloatGuide:disabled { background: #EEEBF5; color: #B1A8C4; border-color: #E6E1EF; }
QFrame#FloatComposer { background: rgba(255,255,255,200); border: 1px solid #DAD8F2; border-radius: 14px; }
QFrame#FloatComposer QLineEdit { background: transparent; border: none; font-size: 14px; padding: 7px 10px; min-height: 22px; }
QPushButton#FloatSend, QToolButton#IconButton { background: transparent; border: none; border-radius: 7px; padding: 3px; min-height: 22px; }
QPushButton#FloatSend:hover, QToolButton#IconButton:hover { background: #EAE2FC; }
QPushButton#TextButton { background: transparent; border: none; padding: 3px 5px; color: #857AAB; font-size: 11px; min-height: 17px; }
QPushButton#TextButton:hover { color: #6340D7; background: #EEE7FF; }
QFrame#FloatingAlert { background: qlineargradient(x1:0,y1:0,x2:1,y2:1,stop:0 #FFFCF6,stop:0.22 #FFFFFF,stop:1 #F2F2FF); border: 1px solid white; border-radius: 17px; }
QLabel#AlertTitle { color: #201933; font-size: 15px; font-weight: 600; }
QLabel#LocationPill { background: #F0EFF6; border-radius: 12px; padding: 4px 9px; color: #726B83; font-size: 12px; }
QFrame#Response { background: #FBF9FF; border: 1px solid #E2D9F5; border-radius: 12px; }
"""
