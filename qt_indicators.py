"""Розовые индикаторы Qt, рисуемые непосредственно через QPainter."""
from PySide6.QtCore import Qt
from PySide6.QtGui import QColor, QPainter, QPen
from PySide6.QtWidgets import QProxyStyle, QStyle

class PinkIndicatorStyle(QProxyStyle):
    """Рисует чекбоксы и радиокнопки напрямую через QPainter.

    Не использует картинки из ресурсов и поэтому не зависит от путей к PNG
    или особенностей загрузки изображений таблицей стилей Qt.
    """
    def drawPrimitive(self, element, option, painter, widget=None):
        if element not in (QStyle.PrimitiveElement.PE_IndicatorCheckBox,
                           QStyle.PrimitiveElement.PE_IndicatorRadioButton):
            return super().drawPrimitive(element, option, painter, widget)

        rect = option.rect.adjusted(1, 1, -1, -1)
        checked = bool(option.state & QStyle.StateFlag.State_On)
        enabled = bool(option.state & QStyle.StateFlag.State_Enabled)
        hovered = bool(option.state & QStyle.StateFlag.State_MouseOver)
        border = QColor("#c96b9e" if enabled else "#e4c4d5")
        fill = QColor("#f7c5dd" if checked else ("#fce5f0" if hovered else "#fff7fb"))
        if not enabled:
            fill = QColor("#f4eaf0")
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setPen(QPen(border, 1.8))
        painter.setBrush(fill)
        if element == QStyle.PrimitiveElement.PE_IndicatorCheckBox:
            painter.drawRoundedRect(rect, 3.0, 3.0)
            if checked:
                mark_pen = QPen(QColor("#7e2454"), 2.2,
                                Qt.PenStyle.SolidLine, Qt.PenCapStyle.RoundCap,
                                Qt.PenJoinStyle.RoundJoin)
                painter.setPen(mark_pen)
                painter.setBrush(Qt.BrushStyle.NoBrush)
                painter.drawLine(rect.left() + rect.width() * 0.22,
                                 rect.top() + rect.height() * 0.53,
                                 rect.left() + rect.width() * 0.43,
                                 rect.top() + rect.height() * 0.73)
                painter.drawLine(rect.left() + rect.width() * 0.43,
                                 rect.top() + rect.height() * 0.73,
                                 rect.left() + rect.width() * 0.80,
                                 rect.top() + rect.height() * 0.28)
        else:
            painter.drawEllipse(rect)
            if checked:
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QColor("#a83f79"))
                dot = rect.adjusted(rect.width() * 0.28, rect.height() * 0.28,
                                    -rect.width() * 0.28, -rect.height() * 0.28)
                painter.drawEllipse(dot)
        painter.restore()

