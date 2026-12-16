"""Точка входа ROSA CAD на PySide6."""
import sys
from pathlib import Path
from PySide6.QtGui import QIcon
from PySide6.QtWidgets import QApplication
from config import load_fonts, stylesheet
from qt_indicators import PinkIndicatorStyle
from app import RosaCAD

def main():
    app = QApplication(sys.argv)
    try:
        from PySide6.QtCore import QTranslator, QLibraryInfo
        translator = QTranslator(app)
        tr_path = QLibraryInfo.path(QLibraryInfo.LibraryPath.TranslationsPath)
        if translator.load("qtbase_ru", tr_path):
            app.installTranslator(translator)
    except Exception:
        pass
    app.setApplicationName("ROSA CAD")
    icon_path = Path(__file__).resolve().parent / "assets" / "rosa_icon.png"
    if icon_path.exists():
        app.setWindowIcon(QIcon(str(icon_path)))
    load_fonts(app)
    app.setStyle(PinkIndicatorStyle(app.style()))
    app.setStyleSheet(stylesheet())
    window = RosaCAD()
    window.show()
    return app.exec()

if __name__ == "__main__":
    raise SystemExit(main())
