"""Cadence desktop palette and style rules."""

from pathlib import Path

from PyQt6 import QtGui, QtWidgets


LIGHT = {
    "bg_app": "#F6F4EE",
    "bg_panel": "#FCFAF5",
    "bg_input": "#F0EDE6",
    "bg_hover": "#EAE6DE",
    "bg_active": "#E0DAD0",
    "text_primary": "#282621",
    "text_secondary": "#625B51",
    "text_disabled": "#817A70",
    "text_on_accent": "#FFFFFF",
    "accent": "#AA482C",
    "accent_hover": "#8F3E2A",
    "accent_light": "#F6E4D9",
    "border": "#E1DCD2",
    "viewer_bg": "#111110",
    "viewer_overlay": "#242321",
}
DARK = {
    "bg_app": "#201F1D",
    "bg_panel": "#282724",
    "bg_input": "#32312D",
    "bg_hover": "#383631",
    "bg_active": "#45413A",
    "text_primary": "#F2EEE7",
    "text_secondary": "#C2B9AD",
    "text_disabled": "#A39789",
    "text_on_accent": "#201714",
    "accent": "#F3A181",
    "accent_hover": "#E8A68D",
    "accent_light": "#4C382F",
    "border": "#3D3A34",
    "viewer_bg": "#0E0E0E",
    "viewer_overlay": "#242321",
}
GEOMETRY = {
    "grid": 4,
    "radius_sm": 6,
    "radius_md": 8,
    "radius_lg": 12,
    "radius_xl": 16,
    "font_xs": 12,
    "font_sm": 13,
    "font_base": 15,
    "font_md": 16,
    "font_lg": 18,
    "font_xl": 24,
    "hit_target": 44,
    "toolbar_height": 56,
    "sidebar_collapsed": 48,
    "sidebar_min": 180,
    "sidebar_max": 360,
    "transition_fast": 120,
    "transition_base": 160,
    "transition_slow": 220,
}
STATUS = {"success": "#4CAF82", "warning": "#AD6B38", "error": "#E18A7D", "info": "#91877A"}


def theme_tokens(dark=False):
    return DARK if dark else LIGHT


def register_inter_font():
    app = QtWidgets.QApplication.instance()
    if app is not None and app.property("cadenceFont"):
        return app.property("cadenceFont")
    font_path = Path(__file__).resolve().parent / "fonts" / "InterVariable.ttf"
    font_id = QtGui.QFontDatabase.addApplicationFont(str(font_path))
    families = QtGui.QFontDatabase.applicationFontFamilies(font_id)
    for family in [*families, "Segoe UI", "Arial", "DejaVu Sans"]:
        metrics = QtGui.QFontMetrics(QtGui.QFont(family))
        if all(metrics.inFontUcs4(ord(c)) for c in "АяЁёжЙ1234"):
            if app is not None:
                app.setProperty("cadenceFont", family)
            return family
    return QtGui.QFontDatabase.systemFont(QtGui.QFontDatabase.SystemFont.GeneralFont).family()


def install_viewer_font():
    """Set up the bundled Cyrillic font also for embedded and offscreen viewers."""
    app = QtWidgets.QApplication.instance()
    family = register_inter_font()
    if app.font().family() == family and app.font().pixelSize() > 0:
        return
    font = QtGui.QFont(family)
    font.setPixelSize(GEOMETRY["font_base"])
    font.setHintingPreference(QtGui.QFont.HintingPreference.PreferDefaultHinting)
    font.setStyleStrategy(QtGui.QFont.StyleStrategy.PreferAntialias)
    app.setFont(font)


def build_stylesheet(dark=False, font_size=15):
    t = theme_tokens(dark)
    caption = max(12, font_size - 2)
    return f"""
    QWidget {{
        font-family: 'Inter Variable', 'Inter', 'Segoe UI'; font-size: {font_size}px;
        color: {t['text_primary']};
        selection-background-color: {t['accent_light']};
        selection-color: {t['text_primary']};
    }}
    QMainWindow, QWidget#centralRoot {{ background: {t['bg_app']}; }}
    QLabel[role='secondary'], QLabel[role='caption'] {{ color: {t['text_secondary']}; }}
    QLabel[role='caption'] {{ font-size: {caption}px; }}
    QLabel[role='sectionTitle'] {{ font-size: {font_size + 2}px; font-weight: 600; }}
    QLabel#dialogTitle {{ font-family: 'Cambria'; font-size: {font_size + 13}px; }}
    QLabel#wordmark {{ font-family: 'Cambria'; font-size: 28px; font-weight: 600; }}
    QLabel#viewerStatus, QLabel#viewerHint {{ font-size: {caption}px; color: {t['text_secondary']}; }}
    QLabel#viewerKey {{
        font-size: {caption}px; color: {t['text_secondary']}; background: {t['bg_panel']};
        border: 1px solid {t['border']}; border-radius: 4px; padding: 2px 6px;
    }}

    QPushButton, QToolButton {{
        min-height: 36px; border: 1px solid {t['border']}; border-radius: 8px;
        background: transparent; padding: 0 12px;
    }}
    QPushButton:hover, QToolButton:hover {{ background: {t['bg_hover']}; }}
    QPushButton:pressed, QToolButton:pressed {{ background: {t['bg_active']}; }}
    QPushButton:disabled, QToolButton:disabled {{ color: {t['text_disabled']}; }}
    QPushButton[buttonStyle='primary'], QToolButton[buttonStyle='primary'] {{
        background: {t['accent']}; border-color: {t['accent']};
        color: {t['text_on_accent']}; font-weight: 600;
    }}
    QPushButton[buttonStyle='primary']:hover, QToolButton[buttonStyle='primary']:hover {{
        background: {t['accent_hover']}; border-color: {t['accent_hover']};
    }}
    QPushButton[buttonStyle='ghost'], QToolButton[buttonStyle='ghost'] {{ border-color: transparent; }}
    QPushButton:checked, QToolButton:checked {{
        background: {t['accent_light']}; border-color: {t['border']};
    }}
    QPushButton:focus, QToolButton:focus {{ border-color: {t['accent']}; }}
    QPushButton[iconOnly='true'], QToolButton[iconOnly='true'] {{
        min-width: 36px; max-width: 36px; padding: 0;
    }}
    QToolBar#mainToolbar {{
        background: {t['bg_panel']}; border: 0; border-bottom: 1px solid {t['border']};
        min-height: 56px; max-height: 56px; padding: 0;
    }}
    QToolBar#mainToolbar QToolButton {{ min-height: 40px; }}
    QToolBar#mainToolbar QToolButton[iconOnly='true'] {{ min-width: 40px; max-width: 40px; }}
    QWidget#toolbarSurface {{ background: {t['bg_panel']}; }}
    QFrame#toolbarSeparator {{ background: {t['border']}; min-width: 1px; max-width: 1px; min-height: 24px; max-height: 24px; }}
    QWidget#sidebarRoot {{ background: {t['bg_panel']}; }}
    QFrame#welcome {{ background: {t['bg_panel']}; }}
    QLabel#homeBrand {{ font-family: 'Cambria'; font-size: 32px; font-weight: 600; }}
    QLabel#homeHelp {{ font-size: {max(font_size,19)}px; color: {t['text_secondary']}; }}
    #welcome QPushButton {{ min-height: 52px; border-radius: 12px; font-size: {max(17,font_size)}px; font-weight: 600; }}
    #welcome QPushButton[buttonStyle='ghost'] {{ min-height: 40px; padding: 0 6px; color: {t['text_secondary']}; font-size: {font_size}px; font-weight: 500; }}
    QPushButton[buttonStyle='primary']:focus, QToolButton[buttonStyle='primary']:focus {{ border: 2px solid {t['text_primary']}; }}
    QToolBar#mainToolbar QToolButton {{ padding: 0 7px; font-weight: 500; border-radius: 9px; }}
    QToolBar#mainToolbar QToolButton[iconOnly='true'] {{ padding: 0; }}
    QToolBar#mainToolbar QToolButton:checked {{ background: {t['accent_light']}; border-color: {t['accent_light']}; color: {t['accent']}; }}
    QFrame#layouts {{ background: {t['bg_input']}; border: 1px solid {t['border']}; border-radius: 11px; }}
    QFrame#layouts QToolButton {{ min-height: 34px; padding: 0 4px; font-weight: 600; }}
    QFrame#layouts QToolButton:checked {{ background: {t['bg_panel']}; border-color: {t['border']}; color: {t['accent']}; }}
    QToolButton#toolbar_copy_all {{ border-color: {t['border']}; }}
    QToolButton#toolbar_copy {{ background: {t['accent']}; color: {t['text_on_accent']}; font-weight: 600; }}
    QToolButton#toolbar_copy:hover {{ background: {t['accent_hover']}; }}
    QToolButton#toolbar_copy:disabled {{ background: {t['bg_input']}; color: {t['text_disabled']}; }}
    QWidget#viewerFooter QPushButton {{ min-height: 32px; border-radius: 7px; padding: 0 9px; font-size: {max(14, caption)}px; }}
    QWidget#viewerFooter QPushButton[iconOnly='true'] {{ padding: 0; }}
    QLabel#viewerStatus {{ font-size: {max(14, caption)}px; }}
    QLabel#viewerStatus[feedback='true'] {{ color: {t['accent']}; font-weight: 600; }}
    QWidget#sidebarBottom {{ border-top: 1px solid {t['border']}; }}
    QWidget#sidebarBottom QPushButton {{ padding: 0 4px; font-size: {max(14, caption)}px; }}
    QWidget#sidebarBrand {{ border-bottom: 1px solid {t['border']}; }}
    QWidget#sidebarBrand QLabel {{ border: 0; }}
    QSplitter::handle {{ background: {t['border']}; }}
    QLineEdit, QComboBox, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {{
        min-height: 36px; background: {t['bg_input']}; border: 1px solid {t['border']};
        border-radius: 8px; padding: 0 10px;
    }}
    QLineEdit:focus, QComboBox:focus, QPlainTextEdit:focus, QTextEdit:focus {{ border-color: {t['accent']}; }}
    QLineEdit::placeholder {{ color: {t['text_disabled']}; }}
    QLineEdit QToolButton {{ min-width: 16px; max-width: 16px; min-height: 16px; padding: 0; border: 0; }}
    QListView#studyList {{ background: transparent; border: 0; }}
    QListView#studyList::item {{ border: 0; background: transparent; }}
    QScrollArea {{ background: transparent; border: 0; }}
    QScrollBar:vertical {{ background: transparent; width: 10px; margin: 4px 2px; }}
    QScrollBar::handle:vertical {{ background: {t['text_disabled']}; border-radius: 3px; min-height: 32px; }}
    QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{ height: 0; }}
    QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{ background: transparent; }}

    QWidget#viewportStateOverlay {{ background: {t['viewer_bg']}; }}
    QWidget#viewportStateOverlay QLabel {{ color: #F2EEE7; background: transparent; }}
    QWidget#viewportStateOverlay QLabel[role='secondary'] {{ color: #BBB3A8; }}
    QWidget#viewportStateOverlay QPushButton[buttonStyle='secondary'] {{ color: #F2EEE7; border-color: #514D46; }}
    QWidget#viewportStateOverlay QPushButton[buttonStyle='secondary']:hover {{ background: #302D28; }}
    QFrame#frameControls, QFrame#focusControls {{
        background: {t['viewer_overlay']}; border: 1px solid #49433C; border-radius: 8px;
    }}
    QFrame#focusControls QLabel, QFrame#focusControls QPushButton,
    QFrame#frameControls QLabel, QFrame#frameControls QPushButton {{ color: #F2EEE7; }}
    QFrame#focusControls QPushButton:hover, QFrame#frameControls QPushButton:hover {{ background: #38342E; }}
    QLabel#focusHint {{ background: {t['viewer_overlay']}; color: #F2EEE7; border-radius: 8px; padding: 8px 12px; }}
    QLabel#viewportTag[active='true'] {{ background: #A44025; color: white; border-color: #F19571; }}
    QLabel#viewportTag {{
        color: #F1EAE0; background: rgba(26,24,21,225); border: 1px solid #4A453C;
        border-radius: 5px; font-size: {max(14, caption)}px; padding: 4px 9px;
    }}

    QDialog, QFrame#dialogSurface {{ background: {t['bg_panel']}; }}
    QFrame#sectionCard {{ background: {t['bg_input']}; border: 1px solid {t['border']}; border-radius: 8px; }}
    QFrame#sectionCard[flatSection='true'] {{ background: transparent; border: 0; }}
    QWidget#dialogFooter {{ border-top: 1px solid {t['border']}; }}
    QPlainTextEdit#reportCopyArea {{ background: {t['bg_panel']}; padding: 8px; }}
    QTabWidget::pane {{ border: none; border-top: 1px solid {t['border']}; }}
    QTabBar::tab {{ padding: 8px 16px; border-bottom: 2px solid transparent; color: {t['text_secondary']}; }}
    QTabBar::tab:selected {{ border-color: {t['accent']}; color: {t['text_primary']}; }}
    QTabBar::tab:focus {{ background: {t['bg_hover']}; }}
    QCheckBox {{ spacing: 8px; min-height: 28px; }}
    QMenu {{
        background: {t['bg_panel']}; border: 1px solid {t['border']}; border-radius: 8px; padding: 4px;
    }}
    QMenu::item {{ padding: 10px 28px 7px 32px; border-radius: 5px; }}
    QMenu::item:selected {{ background: {t['accent_light']}; }}
    QMenu::separator {{ background: {t['border']}; height: 1px; margin: 4px 8px; }}
    QSlider:horizontal {{ min-height: 28px; }}
    QCheckBox::indicator {{ width: 18px; height: 18px; border: 1px solid {t['text_secondary']}; border-radius: 5px; background: {t['bg_panel']}; }}
    QCheckBox::indicator:checked {{ background: {t['accent']}; border: 3px double {t['bg_panel']}; }}
    QComboBox::drop-down {{ border: 0; width: 24px; }}
    QLabel#sidebarGuide {{ color: {t["text_secondary"]}; padding: 6px 16px 16px; font-size: {max(caption,14)}px; }}
    QSlider::groove:horizontal {{ height: 4px; background: {t['border']}; border-radius: 2px; }}
    QSlider::sub-page:horizontal {{ background: {t['accent']}; border-radius: 2px; }}
    QSlider::handle:horizontal {{ width: 16px; height: 16px; margin: -6px 0; background: {t['bg_panel']}; border: 2px solid {t['accent']}; border-radius: 8px; }}
    QToolTip {{ background: {t['bg_panel']}; color: {t['text_primary']}; border: 1px solid {t['border']}; padding: 6px 8px; }}
    """
