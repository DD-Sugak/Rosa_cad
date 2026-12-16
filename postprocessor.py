"""Постпроцессор ROSA CAD: графики, эпюры на конструкции, таблицы, проверка сечения и отчёт."""
import math
from datetime import datetime
from pathlib import Path
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QPen, QBrush, QColor, QPainter, QFont, QPolygonF, QPainterPath
from PySide6.QtWidgets import (
    QWidget, QVBoxLayout, QHBoxLayout, QLabel, QPushButton, QFrame,
    QTabWidget, QTableWidget, QTableWidgetItem, QHeaderView, QComboBox,
    QLineEdit, QGroupBox, QFormLayout, QScrollArea, QMessageBox,
    QFileDialog, QSplitter, QTextEdit, QSizePolicy, QRadioButton, QButtonGroup, QDoubleSpinBox, QCheckBox
)
from config import *
from solver import RosaSolver


def fmt_sci(val, digits=3):
    """Аккуратный формат чисел без лишних нулей (например, 8 вместо 8.000), запятая как разделитель."""
    val = float(val)
    if not math.isfinite(val):
        return "—"
    if abs(val) < 1e-14:
        return "0"
    d = max(1, int(digits))
    if abs(val) >= 1e7 or abs(val) < 1e-5:
        s = f"{val:.{d}e}"
        mantissa, exp = s.split("e")
        mantissa = mantissa.rstrip("0").rstrip(".").replace(".", ",")
        return f"{mantissa}e{exp}"
    s = f"{val:.{d}f}".rstrip("0").rstrip(".").replace(".", ",")
    return "0" if s in ("-0", "-0," + "0" * d) else s

def _nice_ticks(vmin, vmax, max_ticks=6):
    """Формирует аккуратные 'круглые' деления оси и расширяет границы диапазона под них."""
    vmin = float(vmin)
    vmax = float(vmax)
    if not (math.isfinite(vmin) and math.isfinite(vmax)):
        return -1.0, 1.0, [-1.0, -0.5, 0.0, 0.5, 1.0]
    if abs(vmax - vmin) < 1e-18:
        base = max(abs(vmin), 1.0)
        span = 2.0 * base
        step = math.pow(10.0, math.floor(math.log10(span / max(max_ticks - 1, 1))))
        if span / step > max_ticks * 1.4:
            step *= 2.0
        elif span / step < max(2, max_ticks - 2):
            step *= 0.5
        low = math.floor((vmin - base * 0.2) / step) * step
        high = math.ceil((vmax + base * 0.2) / step) * step
    else:
        span = vmax - vmin
        rough_step = span / max(max_ticks - 1, 1)
        mag = math.pow(10.0, math.floor(math.log10(max(rough_step, 1e-18))))
        norm = rough_step / mag
        if norm <= 1.0:
            mult = 1.0
        elif norm <= 2.0:
            mult = 2.0
        elif norm <= 2.5:
            mult = 2.5
        elif norm <= 5.0:
            mult = 5.0
        else:
            mult = 10.0
        step = mult * mag
        low = math.floor(vmin / step) * step
        high = math.ceil(vmax / step) * step
        if vmin <= 0.0 <= vmax:
            low = min(low, 0.0)
            high = max(high, 0.0)
    ticks = []
    n_steps = int(round((high - low) / step))
    n_steps = max(1, min(n_steps, 40))
    for i in range(n_steps + 1):
        val = low + i * step
        if abs(val) < step * 1e-9:
            val = 0.0
        ticks.append(val)
    return low, high, ticks



class DiagramCanvas(QWidget):
    """Виджет для отрисовки эпюр N_x, sigma_x, u_x на конструкции или графиков по стержням."""

    def __init__(self, mode="epure", parent=None, owner=None):
        super().__init__(parent)
        self.owner = owner
        self.mode = mode  # "epure" (на конструкции) или "chart" (график с осями координат)
        self.results = None
        self.component = "N"  # "N", "sigma", "u"
        self.selected_rod_idx = -1  # -1 = вся конструкция, >=0 = конкретный стержень
        self.section_marker = None  # (rod_idx, x_local)
        self.structure_mode = "full"  # "full", "uniform", "hidden"
        self.setMinimumHeight(330)
        self.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)

    def set_data(self, results, component="N", selected_rod_idx=-1, section_marker=None, structure_mode="full"):
        self.results = results
        self.component = component
        self.selected_rod_idx = selected_rod_idx
        self.section_marker = section_marker
        self.structure_mode = structure_mode
        self.update()

    def _component_meta(self):
        if self.component == "N":
            return "Продольная сила Nₓ", "Н", RED, "Ns"
        elif self.component == "sigma":
            return "Нормальные напряжения σx", "Па", RED, "sigmas"
        else:
            return "Продольные перемещения uₓ", "м", GREEN, "us"

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
        painter.setRenderHint(QPainter.RenderHint.TextAntialiasing, True)

        rect = self.rect()
        painter.fillRect(rect, QColor("#fff9fc"))
        painter.setPen(QPen(QColor("#e6b5ce"), 1))
        painter.drawRoundedRect(rect.adjusted(1, 1, -2, -2), 10, 10)

        if not self.results:
            painter.setPen(QColor(MUTED))
            painter.drawText(rect, Qt.AlignmentFlag.AlignCenter, "Выполните расчёт, чтобы увидеть результаты.")
            return

        if self.mode == "epure":
            self._draw_epure_on_structure(painter, rect)
        else:
            self._draw_coordinate_chart(painter, rect)

    def _draw_epure_on_structure(self, painter, rect):
        rods = self.results["rods"]
        n = len(rods)
        title, unit, color_hex, key = self._component_meta()
        main_color = QColor(color_hex)

        # Заголовок и легенда знаков
        painter.setFont(QFont(FONTS["bold"], 13, QFont.Weight.Bold))
        painter.setPen(QColor(DARK))
        painter.drawText(
            QRectF(16, 10, rect.width() - 32, 26),
            Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
            f"Эпюра на конструкции: {title} [{unit}]"
        )
        if self.component in ("N", "sigma"):
            painter.setFont(QFont(FONTS["main"], 10))
            painter.setPen(QColor(RED))
            painter.drawText(
                QRectF(16, 12, rect.width() - 32, 24),
                Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter,
                "▲ (+) растяжение (красный)    ▼ (−) сжатие (синий)"
            )

        # Геометрия размещения стержней (логарифмические веса длин, как в препроцессоре)
        left_pad = 72.0
        right_pad = 72.0
        avail_w = max(100.0, rect.width() - left_pad - right_pad)
        lengths = [r["L"] for r in rods]
        log_lengths = [math.log10(max(L, 1e-12)) for L in lengths]
        min_log = min(log_lengths)
        weights = [1.0 + (v - min_log) for v in log_lengths]
        min_w = min(55.0, avail_w / max(2 * n, 1))
        rem_w = max(0.0, avail_w - min_w * n)
        w_sum = sum(weights)
        widths = [min_w + rem_w * w / w_sum for w in weights]

        # Оставляем место снизу под размерную линию длин стержней и номера узлов
        bottom_footer_h = 54.0
        usable_h = max(180.0, rect.height() - 44.0 - bottom_footer_h)
        cy = 44.0 + usable_h * 0.50
        max_epure_h = max(55.0, usable_h * 0.34)

        # Максимум по модулю для масштабирования ординат эпюры
        abs_noise = {"N": 1e-12, "sigma": 1e-10, "u": 1e-14}.get(self.component, 1e-14)
        all_vals = [0.0 if abs(v) < abs_noise else v for r in rods for v in r[key]]
        max_abs = max((abs(v) for v in all_vals), default=0.0)
        if max_abs < 1e-18:
            max_abs = 1.0

        areas = [max(r["A"], 1e-300) for r in rods]
        logs_a = [math.log10(a) for a in areas]
        log_min, log_max = min(logs_a), max(logs_a)
        log_span = max(log_max - log_min, 1e-12)

        x_cur = left_pad
        rod_x_spans = []

        # 1. Рисуем стержни конструкции (полная геометрия, одинаковая высота или скрыто)
        struct_mode = getattr(self, "structure_mode", "full")
        uniform_thick = 16.0
        for i, rod in enumerate(rods):
            w = widths[i]
            x1, x2 = x_cur, x_cur + w
            rod_x_spans.append((x1, x2))
            if struct_mode != "hidden":
                if struct_mode == "uniform":
                    thick = uniform_thick
                else:
                    area_ratio = (logs_a[i] - log_min) / log_span
                    thick = 10.0 + 26.0 * (area_ratio ** 0.82)
                painter.setPen(QPen(QColor(DARK), 1.3))
                painter.setBrush(QBrush(QColor(234, 134, 187, 65)))
                painter.drawRect(QRectF(x1, cy - thick / 2.0, w, thick))
            x_cur = x2

        # Вертикальные линии-границы узлов от верха до нижней размерной шкалы
        dim_y = rect.height() - 28.0
        proj_obj = getattr(self.owner, "project", None) or {}
        nodes_proj = proj_obj.get("nodes", []) if isinstance(proj_obj, dict) else []
        for node_i in range(n + 1):
            nx = rod_x_spans[node_i][0] if node_i < n else rod_x_spans[-1][1]
            painter.setPen(QPen(QColor("#d49bb8"), 1.0, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(nx, 44.0), QPointF(nx, dim_y + 4))

            # Обозначение заделки на опорах для наглядности (если конструкция отображается)
            if struct_mode != "hidden" and node_i < len(nodes_proj) and nodes_proj[node_i].get("support"):
                painter.setPen(QPen(QColor(DARK), 2.2))
                painter.drawLine(QPointF(nx, cy - 22), QPointF(nx, cy + 22))
                side = -1 if node_i == 0 else (1 if node_i == n else -1)
                for k in range(-18, 19, 9):
                    if side < 0:
                        painter.drawLine(QPointF(nx - 9, cy + k + 6), QPointF(nx, cy + k))
                    else:
                        painter.drawLine(QPointF(nx, cy + k + 6), QPointF(nx + 9, cy + k))

            # Номер узла в рамке над размерной линией
            painter.setPen(QPen(QColor(DARK), 1.2))
            painter.setBrush(QBrush(QColor(WHITE)))
            node_box = QRectF(nx - 11, dim_y - 24, 22, 18)
            painter.drawRoundedRect(node_box, 4, 4)
            painter.setFont(QFont(FONTS["bold"], 9, QFont.Weight.Bold))
            painter.drawText(node_box, Qt.AlignmentFlag.AlignCenter, str(node_i + 1))

        # Нижняя размерная линия с подписями длин стержней L и номеров стержней
        painter.setPen(QPen(QColor(DARK), 1.3))
        painter.drawLine(QPointF(left_pad, dim_y), QPointF(x_cur, dim_y))
        for i, rod in enumerate(rods):
            x1, x2 = rod_x_spans[i]
            w = x2 - x1
            painter.setPen(QPen(QColor(DARK), 1.3))
            painter.drawLine(QPointF(x1, dim_y), QPointF(x1 + 6, dim_y - 3))
            painter.drawLine(QPointF(x1, dim_y), QPointF(x1 + 6, dim_y + 3))
            painter.drawLine(QPointF(x2, dim_y), QPointF(x2 - 6, dim_y - 3))
            painter.drawLine(QPointF(x2, dim_y), QPointF(x2 - 6, dim_y + 3))

            painter.setFont(QFont(FONTS["bold"], 9))
            painter.setPen(QColor(TEXT))
            painter.drawText(
                QRectF(x1, dim_y + 3, w, 18),
                Qt.AlignmentFlag.AlignCenter,
                f"Ст. №{i + 1}: L = {fmt_sci(rod['L'])} м"
            )

        # Осевая нулевая линия эпюры
        painter.setPen(QPen(QColor(DARK), 1.5, Qt.PenStyle.DashLine))
        painter.drawLine(QPointF(left_pad - 14, cy), QPointF(x_cur + 14, cy))

        # 2. Рисуем полигоны эпюр по каждому стержню с корректным разбиением при смене знака
        pos_color = main_color
        pos_fill = QColor(pos_color)
        pos_fill.setAlpha(55)
        neg_color = QColor(BLUE) if self.component in ("N", "sigma") else QColor(main_color)
        neg_fill = QColor(neg_color)
        neg_fill.setAlpha(50)

        font_val = QFont(FONTS["bold"], 11, QFont.Weight.Bold)
        painter.setFont(font_val)

        self._epure_label_cache = []
        for i, rod in enumerate(rods):
            x1, x2 = rod_x_spans[i]
            w = x2 - x1
            xs = rod["xs"]
            vals = [0.0 if abs(v) < abs_noise else v for v in rod[key]]
            L = rod["L"]

            # Добавляем точные точки пересечения нуля, чтобы "+" и "−" заливались раздельно
            aug = []
            for k in range(len(xs)):
                px = x1 + (xs[k] / L) * w
                val = vals[k]
                py = cy - (val / max_abs) * max_epure_h
                aug.append((px, py, val, xs[k]))
                if k + 1 < len(xs):
                    v1, v2 = vals[k], vals[k + 1]
                    if (v1 > 0 and v2 < 0) or (v1 < 0 and v2 > 0):
                        t = abs(v1) / (abs(v1) + abs(v2))
                        xz = xs[k] + t * (xs[k + 1] - xs[k])
                        pxz = x1 + (xz / L) * w
                        aug.append((pxz, cy, 0.0, xz))

            sub_spans = []
            cur_span = [aug[0]]
            cur_sign = 1 if aug[0][2] > 0 else (-1 if aug[0][2] < 0 else 0)
            for pt_info in aug[1:]:
                v = pt_info[2]
                s = 1 if v > 0 else (-1 if v < 0 else 0)
                if cur_sign == 0 and s != 0:
                    cur_sign = s
                cur_span.append(pt_info)
                if s == 0 and len(cur_span) > 1:
                    sub_spans.append((cur_sign, cur_span))
                    cur_span = [pt_info]
                    cur_sign = 0
            if len(cur_span) > 1:
                sub_spans.append((cur_sign, cur_span))

            for s_sign, span_pts in sub_spans:
                if s_sign == 0:
                    continue
                is_neg = (self.component in ("N", "sigma") and s_sign < 0)
                s_fill = neg_fill if is_neg else pos_fill
                poly = QPolygonF()
                poly.append(QPointF(span_pts[0][0], cy))
                for px, py, _, _ in span_pts:
                    poly.append(QPointF(px, py))
                poly.append(QPointF(span_pts[-1][0], cy))
                painter.setPen(Qt.PenStyle.NoPen)
                painter.setBrush(QBrush(s_fill))
                painter.drawPolygon(poly)

            # Вертикальная штриховка; цвет по знаку усилия/напряжения
            step = max(1, len(xs) // 8)
            for idx_pt in range(0, len(xs), step):
                px = x1 + (xs[idx_pt] / L) * w
                hatch_val = vals[idx_pt]
                if abs(hatch_val) <= max_abs * 1e-12:
                    continue
                py = cy - (hatch_val / max_abs) * max_epure_h
                hatch_color = neg_color if (self.component in ("N", "sigma") and hatch_val < 0) else pos_color
                painter.setPen(QPen(hatch_color, 1.0))
                painter.drawLine(QPointF(px, cy), QPointF(px, py))

            # Контур эпюры по однополярным сегментам
            for k in range(len(aug) - 1):
                pxa, pya, va, _ = aug[k]
                pxb, pyb, vb, _ = aug[k + 1]
                seg_val = 0.5 * (va + vb)
                seg_color = neg_color if (self.component in ("N", "sigma") and seg_val < 0) else pos_color
                painter.setPen(QPen(seg_color, 2.3))
                painter.drawLine(QPointF(pxa, pya), QPointF(pxb, pyb))

            first_py = cy - (vals[0] / max_abs) * max_epure_h
            last_py = cy - (vals[-1] / max_abs) * max_epure_h
            first_color = neg_color if (self.component in ("N", "sigma") and vals[0] < 0) else pos_color
            last_color = neg_color if (self.component in ("N", "sigma") and vals[-1] < 0) else pos_color
            painter.setPen(QPen(first_color, 2.3))
            painter.drawLine(QPointF(x1, cy), QPointF(x1, first_py))
            painter.setPen(QPen(last_color, 2.3))
            painter.drawLine(QPointF(x2, cy), QPointF(x2, last_py))

            # Подписи значений на концах стержня: выносим наружу от области эпюры
            v0, vL = vals[0], vals[-1]
            slope_right = (vals[-1] - vals[0]) / max(w, 1.0)
            endpoint_candidates = [
                (x1, first_py, v0, Qt.AlignmentFlag.AlignLeft, 0.0),
                (x2, last_py, vL, Qt.AlignmentFlag.AlignRight, slope_right),
            ]
            for ex, ey, ev, align, slope in endpoint_candidates:
                if abs(ev) <= max_abs * 1e-12:
                    continue
                duplicate = any(abs(px - ex) < 2.0 and abs(pv - ev) <= max_abs * 1e-10 for px, pv in self._epure_label_cache)
                if duplicate:
                    continue
                self._epure_label_cache.append((ex, ev))
                collisions = sum(1 for px, pv in self._epure_label_cache[:-1] if abs(px - ex) < 28 and abs(pv - ev) > max_abs * 1e-10)
                if align == Qt.AlignmentFlag.AlignRight:
                    if ev >= 0:
                        offset = -20 if slope <= 0 else -18
                    else:
                        offset = 6 if slope >= 0 else 8
                    offset += (-16 * collisions if ev >= 0 else 16 * collisions)
                    box_x = min(rect.width() - 106.0, ex - 88.0)
                else:
                    offset = (-18 if ev >= 0 else 5) + (-16 * collisions if ev >= 0 else 16 * collisions)
                    box_x = max(8.0, ex + 4.0)
                sign = "+" if ev > 0 else ""
                lbl_color = neg_color if (self.component in ("N", "sigma") and ev < 0) else QColor(DARK)
                painter.setPen(lbl_color)
                ly = max(44.0, min(dim_y - 44.0, ey + offset))
                box = QRectF(box_x, ly, 96, 16)
                painter.drawText(box, align, f"{sign}{fmt_sci(ev)}")

            # Если для этого стержня превышено [sigma] — подсветим предупреждение вверху над схемой
            if self.component == "sigma" and not rod["is_safe"]:
                painter.setFont(QFont(FONTS["bold"], 9, QFont.Weight.Bold))
                painter.setPen(QColor(RED))
                painter.drawText(
                    QRectF(x1 + 2, 34, max(40.0, w - 4), 17),
                    Qt.AlignmentFlag.AlignCenter,
                    "⚠ > [σ]"
                )

        # Маркер выбранного сечения, если задан
        if self.section_marker is not None:
            r_idx, x_loc = self.section_marker
            if 0 <= r_idx < len(rods):
                x1, x2 = rod_x_spans[r_idx]
                L = rods[r_idx]["L"]
                sx = x1 + (x_loc / L) * (x2 - x1)
                line_top = 53.0 if self.component == "sigma" else 42.0
                painter.setPen(QPen(QColor("#8e24aa"), 2, Qt.PenStyle.DashDotLine))
                painter.drawLine(QPointF(sx, line_top), QPointF(sx, dim_y - 26))

                # Размещаем плашку координаты сечения ниже оси/стержня над узлами, чтобы не перекрывать палку и "⚠ > [σ]"
                tag_txt = f"x={fmt_sci(x_loc)} м"
                painter.setFont(QFont(FONTS["bold"], 9, QFont.Weight.Bold))
                fm = painter.fontMetrics()
                pill_w = max(58.0, fm.horizontalAdvance(tag_txt) + 14.0)
                pill_h = 18.0
                # Если маркер рядом с осью cy (где проходит стержень), сдвигаем плашку ниже оси cy + 28
                if abs((dim_y - 46.0) - cy) < 28.0:
                    pill_y = min(dim_y - 46.0, cy + 28.0)
                else:
                    pill_y = dim_y - 46.0
                pill_x = max(left_pad - 20.0, min(rect.width() - right_pad - pill_w + 20.0, sx - pill_w / 2.0))
                pill_rect = QRectF(pill_x, pill_y, pill_w, pill_h)
                painter.setPen(QPen(QColor("#8e24aa"), 1.2))
                painter.setBrush(QBrush(QColor("#f9ebff")))
                painter.drawRoundedRect(pill_rect, 5, 5)
                painter.setPen(QColor("#6a1b9a"))
                painter.drawText(pill_rect, Qt.AlignmentFlag.AlignCenter, tag_txt)

    def _draw_coordinate_chart(self, painter, rect):
        """Draw independent local-coordinate charts, one panel per rod."""
        rods = self.results["rods"]
        selected = self.selected_rod_idx
        targets = [rods[selected]] if 0 <= selected < len(rods) else rods
        panel_h = rect.height() / max(1, len(targets))
        for panel_index, rod in enumerate(targets):
            panel = QRectF(0, panel_index * panel_h, rect.width(), panel_h)
            painter.save(); painter.translate(panel.topLeft())
            self._draw_single_rod_chart(painter, QRectF(0, 0, panel.width(), panel.height()), rod)
            painter.restore()

    def _draw_single_rod_chart(self, painter, rect, rod):
        title, unit, color_hex, key = self._component_meta()
        main_color = QColor(color_hex)
        margin_l, margin_r, margin_t, margin_b = 104.0, 56.0, 38.0, 50.0
        plot_w = max(80.0, rect.width() - margin_l - margin_r)
        plot_h = max(90.0, rect.height() - margin_t - margin_b)
        x_min, x_max = 0.0, float(rod["L"])
        vals = list(rod[key]); scale = max((abs(v) for v in vals), default=0.0)
        abs_noise = {"N": 1e-12, "sigma": 1e-10, "u": 1e-14}.get(self.component, 1e-14)
        vals = [0.0 if abs(v) < max(abs_noise, scale * 1e-12) else v for v in vals]
        raw_ymin, raw_ymax = min(min(vals), 0.0), max(max(vals), 0.0)
        if abs(raw_ymax - raw_ymin) < 1e-18:
            raw_ymin, raw_ymax = -1.0, 1.0
        else:
            pad = (raw_ymax - raw_ymin) * 0.12
            raw_ymin -= pad
            raw_ymax += pad
        y_min, y_max, y_ticks = _nice_ticks(raw_ymin, raw_ymax, max_ticks=6)
        def to_px(x): return margin_l + (x / max(x_max, 1e-18)) * plot_w
        def to_py(y): return margin_t + plot_h - ((y - y_min) / max(y_max - y_min, 1e-18)) * plot_h
        painter.setFont(QFont(FONTS["bold"], 12, QFont.Weight.Bold)); painter.setPen(QColor(DARK))
        painter.drawText(QRectF(12, 4, rect.width() - 24, 25), Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignVCenter,
                        f"Стержень №{rod['index'] + 1} · {title} [{unit}] · L={fmt_sci(rod['L'])} м")
        painter.setFont(QFont(FONTS["main"], 9))
        for yv in y_ticks:
            py = to_py(yv)
            painter.setPen(QPen(QColor("#f0d4e3"), 1, Qt.PenStyle.DotLine))
            painter.drawLine(QPointF(margin_l, py), QPointF(margin_l + plot_w, py))
            painter.setPen(QColor(TEXT))
            painter.drawText(QRectF(28, py - 9, margin_l - 38, 18), Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter, fmt_sci(yv))
        for k in range(6):
            xv = x_min + k * (x_max - x_min) / 5; px = to_px(xv)
            painter.setPen(QPen(QColor("#f0d4e3"), 1, Qt.PenStyle.DotLine)); painter.drawLine(QPointF(px, margin_t), QPointF(px, margin_t + plot_h))
            painter.setPen(QColor(TEXT)); painter.drawText(QRectF(px - 34, margin_t + plot_h + 5, 68, 18), Qt.AlignmentFlag.AlignCenter, fmt_sci(xv))
        y0 = to_py(0.0); painter.setPen(QPen(QColor(DARK), 1.6))
        painter.drawLine(QPointF(margin_l, margin_t), QPointF(margin_l, margin_t + plot_h)); painter.drawLine(QPointF(margin_l, y0), QPointF(margin_l + plot_w, y0))
        painter.save(); painter.translate(17, margin_t + plot_h / 2); painter.rotate(-90)
        painter.setFont(QFont(FONTS["bold"], 9)); painter.setPen(QColor(DARK)); painter.drawText(QRectF(-plot_h / 2, -9, plot_h, 18), Qt.AlignmentFlag.AlignCenter, f"{title}, {unit}"); painter.restore()
        painter.setFont(QFont(FONTS["bold"], 10)); painter.setPen(QColor(DARK)); painter.drawText(QRectF(margin_l, rect.height() - 22, plot_w, 18), Qt.AlignmentFlag.AlignCenter, "Локальная координата x, м")
        pts = [QPointF(to_px(x), to_py(y)) for x, y in zip(rod["xs"], vals)]
        for i, (a, b) in enumerate(zip(pts, pts[1:])):
            avg = 0.5 * (vals[i] + vals[i+1])
            segment_color = QColor(BLUE) if self.component in ("N", "sigma") and avg < 0 else main_color
            painter.setPen(QPen(segment_color, 2.5)); painter.drawLine(a, b)
        painter.setBrush(QBrush(QColor(WHITE)))
        for pt in (pts[0], pts[-1]): painter.drawEllipse(pt, 3.5, 3.5)
        if self.section_marker is not None and self.section_marker[0] == rod["index"]:
            sx = to_px(self.section_marker[1])
            painter.setPen(QPen(QColor("#8e24aa"), 2, Qt.PenStyle.DashDotLine))
            painter.drawLine(QPointF(sx, margin_t), QPointF(sx, margin_t + plot_h))
            painter.setPen(QColor("#8e24aa"))
            painter.drawText(QRectF(sx - 45, margin_t - 16, 90, 14), Qt.AlignmentFlag.AlignCenter, f"x={fmt_sci(self.section_marker[1])} м")
        if self.component == "sigma":
            for sig, label in ((rod["sigma_allow"], "+[σ]"), (-rod["sigma_allow"], "−[σ]")):
                if y_min <= sig <= y_max:
                    py = to_py(sig); painter.setPen(QPen(QColor(RED), 1.2, Qt.PenStyle.DashLine)); painter.drawLine(QPointF(margin_l, py), QPointF(margin_l + plot_w, py))
                    painter.setPen(QColor(RED)); painter.drawText(QRectF(margin_l + plot_w - 48, py - 15, 46, 14), Qt.AlignmentFlag.AlignRight, label)


class PostprocessorWidget(QWidget):
    """Полноценный модуль постпроцессора ROSA CAD."""

    def __init__(self, owner):
        super().__init__(owner)
        self.owner = owner
        self.results = None
        self.solver = None
        self._section_rod_idx = None
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(6)

        # Результаты организованы отдельными вкладками
        self.tabs = QTabWidget()

        epure_tab = QWidget()
        epure_lay = QVBoxLayout(epure_tab)
        epure_lay.setSpacing(8)

        epure_controls = QFrame()
        epure_controls.setObjectName("card")
        ep_ctrl_lay = QHBoxLayout(epure_controls)
        ep_ctrl_lay.setContentsMargins(12, 8, 12, 8)
        ep_ctrl_lay.setSpacing(14)

        lbl_comp = QLabel("Компонента эпюры:")
        lbl_comp.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:12pt;color:{DARK};")
        ep_ctrl_lay.addWidget(lbl_comp)

        self.comp_group = QButtonGroup(self)
        self.rb_N = QRadioButton("Продольная сила Nx")
        self.rb_sigma = QRadioButton("Напряжения σx")
        self.rb_u = QRadioButton("Перемещения uₓ")
        self.rb_N.setChecked(True)
        for rb in (self.rb_N, self.rb_sigma, self.rb_u):
            self.comp_group.addButton(rb)
            rb.toggled.connect(self._on_visual_params_changed)
            rb.toggled.connect(lambda checked, self=self: self.owner.play("select") if checked else None)
            ep_ctrl_lay.addWidget(rb)
        ep_ctrl_lay.addSpacing(10)
        self.hide_struct_cb = QCheckBox("Скрыть конструкцию")
        self.hide_struct_cb.setChecked(False)
        self.hide_struct_cb.toggled.connect(self._on_visual_params_changed)
        self.hide_struct_cb.toggled.connect(lambda _ch: self.owner.play("select"))
        ep_ctrl_lay.addWidget(self.hide_struct_cb)
        ep_ctrl_lay.addStretch(1)

        epure_lay.addWidget(epure_controls)
        self.epure_canvas = DiagramCanvas(mode="epure", owner=self.owner)
        epure_lay.addWidget(self.epure_canvas)
        self.tabs.addTab(epure_tab, "Эпюры")

        chart_tab = QWidget()
        chart_lay = QVBoxLayout(chart_tab)
        chart_controls = QFrame(); chart_controls.setObjectName("card")
        chart_controls_lay = QHBoxLayout(chart_controls)
        chart_controls_lay.addWidget(QLabel("Стержень:"))
        self.chart_rod_combo = QComboBox(); self.chart_rod_combo.setMinimumWidth(180)
        self.chart_rod_combo.currentIndexChanged.connect(self._on_chart_params_changed)
        self.chart_rod_combo.currentIndexChanged.connect(lambda _idx: self.owner.play("select"))
        chart_controls_lay.addWidget(self.chart_rod_combo)
        chart_controls_lay.addSpacing(12)
        chart_controls_lay.addWidget(QLabel("Компонента графика:"))
        self.chart_comp_group = QButtonGroup(self)
        self.chart_rb_N = QRadioButton("Nₓ")
        self.chart_rb_sigma = QRadioButton("σₓ")
        self.chart_rb_u = QRadioButton("uₓ")
        self.chart_rb_N.setChecked(True)
        for rb in (self.chart_rb_N, self.chart_rb_sigma, self.chart_rb_u):
            self.chart_comp_group.addButton(rb)
            rb.toggled.connect(self._on_chart_params_changed)
            chart_controls_lay.addWidget(rb)
        chart_controls_lay.addStretch(1)
        chart_lay.addWidget(chart_controls)
        self.chart_controls_card = chart_controls
        self.chart_canvas = DiagramCanvas(mode="chart", owner=self.owner)
        self.chart_scroll = QScrollArea(); self.chart_scroll.setWidgetResizable(True)
        self.chart_scroll.setWidget(self.chart_canvas)
        chart_lay.addWidget(self.chart_scroll)
        self.tabs.addTab(chart_tab, "Графики")

        tables_scroll = QScrollArea()
        tables_scroll.setWidgetResizable(True)
        tables_scroll.setFrameShape(QFrame.Shape.NoFrame)
        tables_tab = QWidget()
        tables_lay = QVBoxLayout(tables_tab)
        tables_lay.setSpacing(10)

        lbl_node_tbl = QLabel("Узловые перемещения Δ и опорные реакции R:")
        lbl_node_tbl.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:13pt;color:{DARK};")
        tables_lay.addWidget(lbl_node_tbl)
        self.node_table = QTableWidget()
        self.node_table.setColumnCount(4)
        self.node_table.setHorizontalHeaderLabels(["Узел", "Закрепление", "Перемещение Δ, м", "Реакция опоры R, Н"])
        self.node_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.node_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.node_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tables_lay.addWidget(self.node_table)

        lbl_rod_tbl = QLabel("Компоненты НДС по стержням (начало x=0 и конец x=L):")
        lbl_rod_tbl.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:13pt;color:{DARK};")
        tables_lay.addWidget(lbl_rod_tbl)
        self.rod_table = QTableWidget()
        self.rod_table.setColumnCount(10)
        self.rod_table.setHorizontalHeaderLabels(["Стержень", "N(0), Н", "N(L), Н", "σ(0), Па", "σ(L), Па", "[σ], Па", "u(0), м", "u(L), м", "Запас n", "Прочность"])
        self.rod_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.rod_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.rod_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tables_lay.addWidget(self.rod_table)

        sample_controls = QHBoxLayout()
        lbl_samp_tbl = QLabel("Таблица по сечению стержня:")
        lbl_samp_tbl.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:13pt;color:{DARK};")
        sample_controls.addWidget(lbl_samp_tbl)
        self.sample_rod_combo = QComboBox()
        self.sample_rod_combo.currentIndexChanged.connect(self._populate_sample_table)
        sample_controls.addWidget(self.sample_rod_combo)
        sample_controls.addWidget(QLabel("Шаг x, м:"))
        self.sample_step = QDoubleSpinBox()
        self.sample_step.setDecimals(6); self.sample_step.setMinimum(1e-6); self.sample_step.setMaximum(1e9)
        self.sample_step.setValue(0.1); self.sample_step.setSingleStep(0.1)
        self.sample_step.valueChanged.connect(self._populate_sample_table)
        sample_controls.addWidget(self.sample_step)
        sample_controls.addStretch(1)
        tables_lay.addLayout(sample_controls)
        self.sample_table = QTableWidget()
        self.sample_table.setColumnCount(4)
        self.sample_table.setHorizontalHeaderLabels(["x, м", "Nₓ, Н", "σₓ, Па", "uₓ, м"])
        self.sample_table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.sample_table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.sample_table.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        tables_lay.addWidget(self.sample_table)
        tables_lay.addStretch(1)

        tables_scroll.setWidget(tables_tab)
        self.tabs.addTab(tables_scroll, "Таблицы")

        report_tab = QWidget()
        report_lay = QVBoxLayout(report_tab)
        report_lay.setSpacing(8)
        report_bar = QFrame()
        report_bar.setObjectName("card")
        report_bar_lay = QHBoxLayout(report_bar)
        report_bar_lay.setContentsMargins(12, 8, 12, 8)
        lbl_rep = QLabel("Предпросмотр и экспорт итогового отчёта:")
        lbl_rep.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:12pt;color:{DARK};")
        report_bar_lay.addWidget(lbl_rep)
        report_bar_lay.addStretch(1)
        btn_report = self.owner.make_button("Сохранить отчёт (TXT / HTML)", self.export_report, True)
        report_bar_lay.addWidget(btn_report)
        report_lay.addWidget(report_bar)
        self.report_preview = QTextEdit()
        self.report_preview.setReadOnly(True)
        self.report_preview.setStyleSheet(f"background:{WHITE};font-family:Consolas,monospace;font-size:10pt;")
        report_lay.addWidget(self.report_preview)
        self.tabs.addTab(report_tab, "Отчёт")
        self.tabs.currentChanged.connect(self._on_result_tab_changed)

        # Удобная боковая панель сечения — возвращаем привычное расположение.
        results_splitter = QSplitter(Qt.Orientation.Horizontal)
        results_splitter.addWidget(self.tabs)
        section_card = QFrame(); section_card.setObjectName("card")
        section_card.setMinimumWidth(280); section_card.setMaximumWidth(360)
        sec_lay = QVBoxLayout(section_card); sec_lay.setContentsMargins(14,14,14,14); sec_lay.setSpacing(10)
        sec_title = QLabel("Сечение конструкции")
        sec_title.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:16pt;color:{DARK};")
        sec_lay.addWidget(sec_title)
        sec_form = QFormLayout()
        self.sec_rod_combo = QComboBox()
        self.sec_rod_combo.currentIndexChanged.connect(self._on_sec_rod_changed)
        sec_form.addRow("Стержень:", self.sec_rod_combo)
        self.sec_x_edit = QLineEdit("0")
        self.sec_x_edit.returnPressed.connect(self.calculate_section)
        sec_form.addRow("Координата x, м:", self.sec_x_edit)
        sec_lay.addLayout(sec_form)
        self.sec_hint_label = QLabel("Допустимый диапазон: [0; L]")
        self.sec_hint_label.setStyleSheet(f"color:{MUTED};font-size:10pt;")
        sec_lay.addWidget(self.sec_hint_label)
        self.sec_calc_button = self.owner.make_button("Вычислить в сечении", self.calculate_section, True)
        sec_lay.addWidget(self.sec_calc_button)
        self.sec_result_box = QLabel("Выберите стержень и координату x.")
        self.sec_result_box.setWordWrap(True)
        self.sec_result_box.setStyleSheet(f"background:{LIGHT};border:1px solid #e6b5ce;border-radius:8px;padding:12px;color:{TEXT};")
        sec_lay.addWidget(self.sec_result_box)
        sec_lay.addStretch(1)
        results_splitter.addWidget(section_card)
        self.section_card = section_card
        results_splitter.setSizes([1000, 320])
        root.addWidget(results_splitter, 1)

    def _on_result_tab_changed(self, tab_index):
        self.section_card.setVisible(tab_index in (0, 1))
        if tab_index == 0 and self.results:
            self._on_visual_params_changed()
            self.epure_canvas.repaint()
        elif tab_index == 1 and self.results:
            self._on_chart_params_changed()
            self.chart_canvas.repaint()
        self.owner.play("select")

    @staticmethod
    def _fit_table_height(table):
        table.resizeRowsToContents()
        header_h = table.horizontalHeader().height() if table.horizontalHeader().isVisible() else 30
        rows_h = sum(table.rowHeight(r) for r in range(table.rowCount()))
        if table.rowCount() == 0:
            rows_h = 36
        h_scroll = table.horizontalScrollBar().sizeHint().height() if table.horizontalScrollBar().isVisible() else 0
        table.setFixedHeight(header_h + rows_h + h_scroll + 8)

    def load_results(self, solver, results):
        self.solver = solver
        self.results = results
        self._section_rod_idx = None  # force coordinate reset for a newly solved model

        previous_filter = self.chart_rod_combo.currentData()
        self.chart_rod_combo.blockSignals(True)
        self.chart_rod_combo.clear()
        self.chart_rod_combo.addItem("Все стержни", -1)
        for r in results["rods"]:
            self.chart_rod_combo.addItem(f"Стержень {r['index'] + 1} (L={r['L']:g} м)", r["index"])
        target_filter_index = self.chart_rod_combo.findData(previous_filter)
        self.chart_rod_combo.setCurrentIndex(target_filter_index if target_filter_index >= 0 else 0)
        self.chart_rod_combo.blockSignals(False)

        self.sec_rod_combo.blockSignals(True)
        self.sec_rod_combo.clear()
        for r in results["rods"]:
            self.sec_rod_combo.addItem(f"Стержень {r['index'] + 1} (L={r['L']:g} м)", r["index"])
        self.sec_rod_combo.setCurrentIndex(0 if results["rods"] else -1)
        self.sec_rod_combo.blockSignals(False)
        self.sample_rod_combo.blockSignals(True)
        self.sample_rod_combo.clear()
        for r in results["rods"]:
            self.sample_rod_combo.addItem(f"Стержень {r['index'] + 1} (L={r['L']:g} м)", r["index"])
        self.sample_rod_combo.setCurrentIndex(0 if results["rods"] else -1)
        self.sample_rod_combo.blockSignals(False)
        self._on_sec_rod_changed()

        self._populate_tables()
        self._populate_sample_table()
        self.report_preview.setPlainText(self.build_text_report())
        self.tabs.setCurrentIndex(0)
        self.chart_canvas.setMinimumHeight(max(340, 300 * len(results["rods"])))
        self._on_visual_params_changed()
        self._on_chart_params_changed()

    def _current_component(self):
        if self.rb_sigma.isChecked():
            return "sigma"
        if self.rb_u.isChecked():
            return "u"
        return "N"

    def _on_visual_params_changed(self):
        if not self.results:
            return
        comp = self._current_component()
        marker = getattr(self, "_last_section_marker", None)
        hidden = bool(getattr(self, "hide_struct_cb", None) and self.hide_struct_cb.isChecked())
        struct_mode = "hidden" if hidden else "full"
        self.epure_canvas.set_data(self.results, comp, -1, marker, struct_mode)
        if not getattr(self, "_syncing_section", False):
            self._sync_section_to_global_selection()

    def _current_chart_component(self):
        if self.chart_rb_sigma.isChecked():
            return "sigma"
        if self.chart_rb_u.isChecked():
            return "u"
        return "N"

    def _on_chart_params_changed(self, *_):
        if not self.results:
            return
        rod_idx = self.chart_rod_combo.currentData()
        if rod_idx is None:
            rod_idx = -1
        marker = getattr(self, "_last_section_marker", None)
        panel_count = 1 if isinstance(rod_idx, int) and rod_idx >= 0 else len(self.results["rods"])
        self.chart_canvas.setMinimumHeight(max(340, 300 * panel_count))
        self.chart_canvas.set_data(self.results, self._current_chart_component(), rod_idx, marker)
        self.chart_canvas.update()

    def _sync_section_to_global_selection(self):
        # Сечение имеет собственный выбор стержня в привычной боковой панели.
        return

    def _on_sec_rod_changed(self, *_):
        if not self.results:
            return
        idx = self.sec_rod_combo.currentData()
        if idx is None:
            return
        rod = self.results["rods"][idx]
        L = rod["L"]
        changed = getattr(self, "_section_rod_idx", None) != idx
        self._section_rod_idx = idx
        self.sec_hint_label.setText(f"Допустимый диапазон: x ∈ [0; {L:g}] м")
        if changed:
            self.sec_x_edit.setText(fmt(0.5 * L))
            self.calculate_section(silent=True)

    def calculate_section(self, silent=False):
        if not self.results or not self.solver:
            return
        idx = self.sec_rod_combo.currentData()
        if idx is None:
            if not silent:
                QMessageBox.information(self, "Выбор стержня", "Выберите стержень в боковой панели сечения.")
            return
        try:
            if not isinstance(idx, int) or idx < 0 or idx >= len(self.results["rods"]):
                raise ValueError("Выбран недопустимый номер стержня. Выберите стержень из списка.")
            x_val = parse_number(self.sec_x_edit.text(), "x")
            sec = self.solver.eval_section(idx, x_val, self.results["deltas"])
            status_str = "ВЫПОЛНЯЕТСЯ (σ ≤ [σ])" if sec["is_safe"] else "НЕ ВЫПОЛНЯЕТСЯ (σ > [σ])"
            status_color = GREEN if sec["is_safe"] else RED
            self.sec_result_box.setText(
                f"<b>Стержень {idx + 1}, сечение x = {sec['x']:g} м:</b><br>"
                f"• Продольная сила Nx = <b>{fmt_sci(sec['N'], 5)} Н</b><br>"
                f"• Напряжение σx = <b>{fmt_sci(sec['sigma'], 5)} Па</b><br>"
                f"• Перемещение ux = <b>{fmt_sci(sec['u'], 5)} м</b><br>"
                f"<span style='color:{status_color};'><b>{status_str}</b></span>"
            )
            self._last_section_marker = (idx, sec["x"])
            self._on_visual_params_changed()
            self._on_chart_params_changed()
            if not silent:
                self.owner.play("success")
        except ValueError as e:
            if not silent:
                QMessageBox.warning(self, "Ошибка сечения", str(e))

    def _populate_tables(self):
        nodes = self.owner.project["nodes"]
        deltas = self.results["deltas"]
        reactions = self.results["reactions"]

        self.node_table.setRowCount(len(nodes))
        for i, node in enumerate(nodes):
            sup_str = "Жёсткая опора" if node["support"] else "Свободный"
            r_str = fmt_sci(reactions[i], 6) if node["support"] else "—"
            vals = [str(i + 1), sup_str, fmt_sci(deltas[i], 6), r_str]
            for col, text in enumerate(vals):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                self.node_table.setItem(i, col, item)

        rods = self.results["rods"]
        self.rod_table.setRowCount(len(rods))
        for i, r in enumerate(rods):
            sf_str = "∞" if math.isinf(r["safety_factor"]) else f"{r['safety_factor']:.3f}"
            ok_str = "Норма" if r["is_safe"] else "Перегруз!"
            row_vals = [
                f"Стержень {i + 1}",
                fmt_sci(r["N0"], 6),
                fmt_sci(r["NL"], 6),
                fmt_sci(r["sigma0"], 6),
                fmt_sci(r["sigmaL"], 6),
                fmt_sci(r["sigma_allow"], 6),
                fmt_sci(r["u0"], 6),
                fmt_sci(r["uL"], 6),
                sf_str,
                ok_str
            ]
            for col, text in enumerate(row_vals):
                item = QTableWidgetItem(text)
                item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if col == 9:
                    item.setForeground(QBrush(QColor(GREEN if r["is_safe"] else RED)))
                if (col == 3 and abs(r["sigma0"]) > r["sigma_allow"]) or (col == 4 and abs(r["sigmaL"]) > r["sigma_allow"]):
                    item.setForeground(QBrush(QColor(RED)))
                    item.setBackground(QBrush(QColor("#ffe2e7")))
                self.rod_table.setItem(i, col, item)
        self._fit_table_height(self.node_table)
        self._fit_table_height(self.rod_table)

    def _populate_sample_table(self, *_):
        if not self.results or not self.solver:
            self.sample_table.setRowCount(0); return
        idx = self.sample_rod_combo.currentData()
        if idx is None or idx < 0 or idx >= len(self.results["rods"]):
            self.sample_table.setRowCount(0); return
        rod = self.results["rods"][idx]; L=float(rod["L"]); step=float(self.sample_step.value())
        if step <= 0: self.sample_table.setRowCount(0); return
        xs=[0.0]; x=step
        while x < L-1e-12 and len(xs)<10000: xs.append(x); x+=step
        if abs(xs[-1]-L)>1e-12: xs.append(L)
        samples=[self.solver.eval_section(idx, xv, self.results["deltas"]) for xv in xs]
        self.sample_table.setRowCount(len(samples))
        for ri,sec in enumerate(samples):
            values=[fmt_sci(sec["x"]),fmt_sci(sec["N"]),fmt_sci(sec["sigma"]),fmt_sci(sec["u"])]
            for col,val in enumerate(values):
                item=QTableWidgetItem(val); item.setTextAlignment(Qt.AlignmentFlag.AlignCenter)
                if col==2 and not sec["is_safe"]: item.setForeground(QBrush(QColor(RED))); item.setBackground(QBrush(QColor("#ffe2e7")))
                self.sample_table.setItem(ri,col,item)
        self._fit_table_height(self.sample_table)

    def _populate_analysis(self):
        res = self.results
        rods = res["rods"]
        lines = []

        if res["all_safe"]:
            lines.append(f"<p style='color:{GREEN};'><b>✔ Условие прочности выполнено для всех стержней.</b></p>")
        else:
            overloaded = [str(r["index"] + 1) for r in rods if not r["is_safe"]]
            lines.append(
                f"<p style='color:{RED};'><b>⚠ Внимание! Превышено допускаемое напряжение [σ] в стержнях: {', '.join(overloaded)}.</b></p>"
            )

        # Наиболее нагруженный стержень по напряжениям
        most_stressed = max(rods, key=lambda r: r["utilization"])
        lines.append(
            f"<p><b>Наиболее напряжённый элемент:</b><br>"
            f"Стержень №{most_stressed['index'] + 1}: |σ|max = {fmt_sci(most_stressed['sigma_max_abs'], 4)} Па "
            f"({most_stressed['utilization'] * 100:.1f}% от [σ] = {fmt_sci(most_stressed['sigma_allow'], 4)} Па).</p>"
        )

        # Максимальная продольная сила
        max_n_rod = max(rods, key=lambda r: r["N_max_abs"])
        lines.append(
            f"<p><b>Максимальная продольная сила:</b><br>"
            f"|N|max = {fmt_sci(res['max_abs_N'], 4)} Н (стержень №{max_n_rod['index'] + 1}).</p>"
        )

        # Максимальное перемещение
        deltas = res["deltas"]
        max_node_idx = max(range(len(deltas)), key=lambda i: abs(deltas[i]))
        lines.append(
            f"<p><b>Максимальное узловое перемещение:</b><br>"
            f"Узел №{max_node_idx + 1}: Δ = {fmt_sci(deltas[max_node_idx], 5)} м "
            f"(|u|max по конструкции = {fmt_sci(res['max_abs_u'], 5)} м).</p>"
        )

        # Проверка равновесия (сумма всех внешних сил + сумма опорных реакций == 0)
        ext_forces = sum(float(n["F"]) for n in self.owner.project["nodes"]) + sum(
            float(r["q"]) * float(r["L"]) for r in self.owner.project["rods"]
        )
        sum_reactions = sum(res["reactions"])
        residual = ext_forces + sum_reactions
        lines.append(
            f"<p><b>Контроль статического равновесия:</b><br>"
            f"ΣF_внешн = {fmt_sci(ext_forces, 4)} Н<br>"
            f"ΣR_опор = {fmt_sci(sum_reactions, 4)} Н<br>"
            f"Невязка ΣX = {fmt_sci(residual, 2)} Н</p>"
        )

        self.analysis_label.setText("".join(lines))

    def build_text_report(self):
        if not self.results:
            return ""
        proj = self.owner.project
        res = self.results
        now = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
        out = [
            "=========================================================================",
            f"ОТЧЁТ О ПРОЧНОСТНОМ РАСЧЁТЕ СТЕРЖНЕВОЙ СИСТЕМЫ — ROSA CAD",
            f"Проект: {proj.get('name', 'Без названия')}",
            f"Дата расчёта: {now}",
            "=========================================================================",
            "",
            "1. ИСХОДНЫЕ ДАННЫЕ КОНСТРУКЦИИ",
            f"Количество стержней: {len(proj['rods'])}, количество узлов: {len(proj['nodes'])}",
            f"Общая длина системы: {res['total_length']:g} м",
            "",
            "Параметры стержней:",
            f"{'№':<4} {'L, м':<12} {'A, м²':<14} {'E, Па':<14} {'[σ], Па':<14} {'q, Н/м':<12}",
        ]
        for i, r in enumerate(proj["rods"]):
            out.append(
                f"{i+1:<4} {r['L']:<12g} {r['A']:<14g} {r['E']:<14g} {r['sigma']:<14g} {r['q']:<12g}"
            )

        out += [
            "",
            "Параметры узлов:",
            f"{'Узел':<6} {'Сила F, Н':<16} {'Граничные условия':<24}",
        ]
        for i, n in enumerate(proj["nodes"]):
            bc = "Жёсткая опора (Δ = 0)" if n["support"] else "Свободный узел"
            out.append(f"{i+1:<6} {n['F']:<16g} {bc:<24}")

        out += [
            "",
            "2. РЕЗУЛЬТАТЫ ПРОЦЕССОРА (ВЕКТОР ПЕРЕМЕЩЕНИЙ И РЕАКЦИИ ОПОР)",
            f"{'Узел':<6} {'Перемещение Δ, м':<22} {'Реакция опоры R, Н':<22}",
        ]
        for i, n in enumerate(proj["nodes"]):
            r_val = fmt_sci(res["reactions"][i], 6) if n["support"] else "—"
            out.append(f"{i+1:<6} {fmt_sci(res['deltas'][i], 3):<22} {r_val:<22}")

        out += [
            "",
            "3. РЕЗУЛЬТАТЫ ПОСТПРОЦЕССОРА (КОМПОНЕНТЫ НДС ПО СТЕРЖНЯМ)",
            f"{'Ст.':<4} {'N(0), Н':>12} {'N(L), Н':>12} {'σ(0), Па':>12} {'σ(L), Па':>12}   {'Запас n':>8}  {'Статус':<10}",
        ]
        for r in res["rods"]:
            sf = "∞" if math.isinf(r["safety_factor"]) else f"{r['safety_factor']:.3f}"
            st = "НОРМА" if r["is_safe"] else "ПЕРЕГРУЗ"
            out.append(
                f"{r['index']+1:<4} {fmt_sci(r['N0'], 3):>12} {fmt_sci(r['NL'], 3):>12} "
                f"{fmt_sci(r['sigma0'], 3):>12} {fmt_sci(r['sigmaL'], 3):>12}   {sf:>8}  {st:<10}"
            )

        out += [
            "",
            "4. АНАЛИЗ ПРОЧНОСТИ И РАВНОВЕСИЯ",
            f"ЗАКЛЮЧЕНИЕ: {'Условие прочности выполнено во всех стержнях. Конструкция удовлетворяет заданным допускаемым напряжениям.' if res['all_safe'] else 'Условие прочности НЕ выполнено. Есть стержни с превышением допускаемых напряжений; требуется пересмотр сечения/материала/нагрузки.'}",
            f"Максимальная продольная сила |N|max: {fmt_sci(res['max_abs_N'], 5)} Н",
            f"Максимальное нормальное напряжение |σ|max: {fmt_sci(res['max_abs_sigma'], 5)} Па",
            f"Максимальное перемещение |u|max: {fmt_sci(res['max_abs_u'], 5)} м",
            "=========================================================================",
        ]
        return "\n".join(out)

    def _report_schematic_svg(self):
        rods = self.owner.project["rods"]
        nodes = self.owner.project["nodes"]
        n_rods = len(rods)
        width, height = 1040, 320
        left_pad, right_pad = 110, 110
        cy = 148.0
        # Фиксированные горизонтальные уровни без наложений:
        # y = 54  -> подписи q над стержнем
        # y = 88  -> подписи F над узлами
        # y = 148 -> стержни, опоры и синие стрелки q прямо на стержне
        # y = 206 -> номера узлов в кружочках строго ниже опоры
        # y = 242 -> номера стержней в кружочках
        # y = 276 -> размеры L и A
        # y = 306 -> сводная строка
        y_q_label = 0.0  # вычисляется отдельно для каждого стержня
        y_rod_badge = 242.0
        y_dim_text = 276.0
        y_summary = 306.0

        usable = max(260.0, width - left_pad - right_pad)
        lengths = [max(float(r["L"]), 1e-12) for r in rods]
        log_l = [math.log10(L) for L in lengths]
        min_log_l = min(log_l)
        weights = [1.0 + (v - min_log_l) for v in log_l]
        min_w = min(92.0, usable / max(2 * n_rods, 1))
        rem_w = max(0.0, usable - min_w * n_rods)
        w_sum = sum(weights) or 1.0
        widths = [min_w + rem_w * w / w_sum for w in weights]

        xs = [float(left_pad)]
        for w in widths:
            xs.append(xs[-1] + w)

        areas = [max(float(r["A"]), 1e-300) for r in rods]
        log_a = [math.log10(a) for a in areas]
        min_a, max_a = min(log_a), max(log_a)
        span_a = max(max_a - min_a, 1e-12)

        svg = [
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}" style="background:#fff9fc;border:1px solid #e6b5ce;border-radius:10px;">',
            f'<rect width="100%" height="100%" fill="#fff9fc"/>',
        ]

        # 1. Стержни, нагрузка q прямо на стержне, бейдж номера стержня и размеры L / A
        for i, rod in enumerate(rods):
            x1, x2 = xs[i], xs[i + 1]
            w = x2 - x1
            mid_x = 0.5 * (x1 + x2)
            ratio = (log_a[i] - min_a) / span_a
            thick = 14.0 + 28.0 * (ratio ** 0.82)
            half_t = 0.5 * thick

            svg.append(
                f'<rect x="{x1:.1f}" y="{cy - half_t:.1f}" width="{w:.1f}" height="{thick:.1f}" '
                f'fill="#ea86bb" stroke="#952961" stroke-width="1.6"/>'
            )

            q_val = float(rod.get("q", 0.0))
            if abs(q_val) > 1e-15:
                q_dir = 1.0 if q_val > 0 else -1.0
                n_arrows = max(1, min(10, int(w / 34.0)))
                for k in range(n_arrows):
                    ax = x1 + w * (k + 0.5) / n_arrows
                    sx_a = ax - q_dir * 8.0
                    tx = ax + q_dir * 8.0
                    svg.append(f'<line x1="{sx_a:.1f}" y1="{cy:.1f}" x2="{tx:.1f}" y2="{cy:.1f}" stroke="#2f6db5" stroke-width="1.6"/>')
                    svg.append(f'<polygon points="{tx:.1f},{cy - 3.5:.1f} {tx:.1f},{cy + 3.5:.1f} {tx + q_dir * 5.5:.1f},{cy:.1f}" fill="#2f6db5"/>')
                q_lbl_y = cy - half_t - 9.0
                svg.append(
                    f'<text x="{mid_x:.1f}" y="{q_lbl_y:.1f}" text-anchor="middle" '
                    f'font-size="11" font-weight="bold" fill="#2f6db5">q={fmt_sci(abs(q_val))}</text>'
                )

            svg.append(f'<circle cx="{mid_x:.1f}" cy="{y_rod_badge:.1f}" r="11" fill="#ffffff" stroke="#952961" stroke-width="1.5"/>')
            svg.append(
                f'<text x="{mid_x:.1f}" y="{y_rod_badge + 4:.1f}" text-anchor="middle" '
                f'font-size="11" font-weight="bold" fill="#952961">{i + 1}</text>'
            )
            svg.append(
                f'<text x="{mid_x:.1f}" y="{y_dim_text:.1f}" text-anchor="middle" '
                f'font-size="10.5" fill="#5a1a3d">L={fmt_sci(rod["L"])} м  A={fmt_sci(rod["A"])}</text>'
            )

        # 2. Опоры, сосредоточенные силы F и номера узлов на фиксированном ярусе ниже опоры
        for i, node in enumerate(nodes):
            nx = xs[i]
            if node.get("support"):
                side = -1.0 if i == 0 else (1.0 if i == n_rods else -1.0)
                svg.append(f'<line x1="{nx:.1f}" y1="{cy - 26:.1f}" x2="{nx:.1f}" y2="{cy + 26:.1f}" stroke="#952961" stroke-width="3"/>')
                for sy in range(-22, 23, 9):
                    svg.append(
                        f'<line x1="{nx:.1f}" y1="{cy + sy:.1f}" x2="{nx + side * 12:.1f}" y2="{cy + sy + 8:.1f}" '
                        f'stroke="#952961" stroke-width="1.4"/>'
                    )

            F = float(node.get("F", 0.0))
            if abs(F) > 1e-15:
                f_dir = 1.0 if F > 0 else -1.0
                end_x = nx + f_dir * 48.0
                tip_x = end_x + f_dir * 7.0
                svg.append(f'<line x1="{nx:.1f}" y1="{cy:.1f}" x2="{end_x:.1f}" y2="{cy:.1f}" stroke="#d94b65" stroke-width="2.2"/>')
                svg.append(f'<polygon points="{end_x:.1f},{cy - 4.5:.1f} {end_x:.1f},{cy + 4.5:.1f} {tip_x:.1f},{cy:.1f}" fill="#d94b65"/>')
                svg.append(
                    f'<text x="{nx + f_dir * 27:.1f}" y="{cy - 13.0:.1f}" text-anchor="middle" '
                    f'font-size="11" font-weight="bold" fill="#d94b65">F={fmt_sci(abs(F))}</text>'
                )

            svg.append(f'<circle cx="{nx:.1f}" cy="{cy:.1f}" r="6" fill="#ffffff" stroke="#952961" stroke-width="2"/>')
            # Номер узла в отчёте — простой текст под узлом, без кружка.
            svg.append(
                f'<text x="{nx:.1f}" y="{cy + 43.0:.1f}" text-anchor="middle" '
                f'font-size="11" font-weight="bold" fill="#5a1a3d">{i + 1}</text>'
            )

        total_len = sum(lengths)
        svg.append(
            f'<text x="{width / 2:.1f}" y="{y_summary:.1f}" text-anchor="middle" '
            f'font-size="11.5" font-weight="bold" fill="#5a1a3d">Стержней: {n_rods}     Узлов: {len(nodes)}     Общая длина: {fmt_sci(total_len)} м</text>'
        )
        svg.append("</svg>")
        return "".join(svg)

    def _report_graph_svg(self, rod, component, color):
        key = {"N": "Ns", "sigma": "sigmas", "u": "us"}[component]
        label = {"N": "Nₓ, Н", "sigma": "σₓ, Па", "u": "uₓ, м"}[component]
        w, h = 640, 255
        ml, mr, mt, mb = 84, 28, 34, 44
        raw_vals = list(rod[key])
        noise = {"N": 1e-12, "sigma": 1e-10, "u": 1e-14}.get(component, 1e-14)
        vals = [0.0 if abs(v) < noise else float(v) for v in raw_vals]
        vmax = max((abs(v) for v in vals), default=0.0)
        if vmax < 1e-18:
            vals = [0.0 for _ in vals]
            vmax = 1.0
        ymin, ymax = min(min(vals), 0.0), max(max(vals), 0.0)
        if abs(ymax - ymin) < 1e-18:
            ymin, ymax = -vmax, vmax
        pad = 0.14 * (ymax - ymin)
        ymin -= pad
        ymax += pad

        pw = w - ml - mr
        ph = h - mt - mb
        L_rod = max(float(rod["L"]), 1e-18)

        def px(x_val):
            return ml + (float(x_val) / L_rod) * pw

        def py(y_val):
            return mt + ph - ((float(y_val) - ymin) / (ymax - ymin)) * ph

        grid_and_ticks = []
        n_ticks = 5
        for k in range(n_ticks + 1):
            frac = k / n_ticks
            y_val = ymin + frac * (ymax - ymin)
            Y = py(y_val)
            grid_and_ticks.append(
                f'<line x1="{ml}" y1="{Y:.1f}" x2="{w - mr}" y2="{Y:.1f}" stroke="#f3dce8" stroke-width="1"/>'
            )
            grid_and_ticks.append(
                f'<text x="{ml - 8}" y="{Y + 4:.1f}" text-anchor="end" font-size="10" fill="#5a1a3d">{fmt_sci(y_val)}</text>'
            )
            x_val = L_rod * frac
            X = px(x_val)
            grid_and_ticks.append(
                f'<line x1="{X:.1f}" y1="{mt}" x2="{X:.1f}" y2="{mt + ph}" stroke="#f3dce8" stroke-width="1"/>'
            )
            grid_and_ticks.append(
                f'<text x="{X:.1f}" y="{h - 20}" text-anchor="middle" font-size="10" fill="#5a1a3d">{fmt_sci(x_val)}</text>'
            )

        y_zero = max(float(mt), min(float(mt + ph), py(0.0)))
        area_polys = []
        segs = []
        xs_rod = list(rod["xs"])
        for i in range(len(xs_rod) - 1):
            x1, y1 = xs_rod[i], vals[i]
            x2, y2 = xs_rod[i + 1], vals[i + 1]
            px1, py1 = px(x1), py(y1)
            px2, py2 = px(x2), py(y2)
            avg_v = 0.5 * (y1 + y2)
            if component in ("N", "sigma"):
                seg_color = "#2f6db5" if avg_v < -1e-15 else color
            else:
                seg_color = color
            fill_col = "#2f6db5" if seg_color == "#2f6db5" else color
            if abs(avg_v) > 1e-15:
                area_polys.append(
                    f'<polygon points="{px1:.1f},{y_zero:.1f} {px1:.1f},{py1:.1f} {px2:.1f},{py2:.1f} {px2:.1f},{y_zero:.1f}" '
                    f'fill="{fill_col}" fill-opacity="0.14" stroke="none"/>'
                )
            segs.append(
                f'<line x1="{px1:.1f}" y1="{py1:.1f}" x2="{px2:.1f}" y2="{py2:.1f}" '
                f'stroke="{seg_color}" stroke-width="2.4"/>'
            )

        limits = []
        if component == "sigma":
            sig_allow = abs(float(rod["sigma_allow"]))
            for sig, tag in ((sig_allow, "+[σ]"), (-sig_allow, "−[σ]")):
                if ymin <= sig <= ymax:
                    Y = py(sig)
                    limits.append(
                        f'<line x1="{ml}" y1="{Y:.1f}" x2="{w - mr}" y2="{Y:.1f}" '
                        f'stroke="#d94b65" stroke-width="1.4" stroke-dasharray="5,4"/>'
                    )
                    limits.append(
                        f'<text x="{w - mr - 4}" y="{Y - 4:.1f}" text-anchor="end" '
                        f'font-size="10" font-weight="bold" fill="#d94b65">{tag}</text>'
                    )

        return (
            f'<svg xmlns="http://www.w3.org/2000/svg" width="{w}" height="{h}" viewBox="0 0 {w} {h}" '
            f'style="background:#ffffff;border:1px solid #e6b5ce;border-radius:8px;">'
            f'<text x="{w / 2:.1f}" y="20" text-anchor="middle" font-size="13" font-weight="bold" fill="#952961">'
            f'Стержень {rod["index"] + 1}: {label}</text>'
            f'{"".join(grid_and_ticks)}'
            f'{"".join(area_polys)}'
            f'<line x1="{ml}" y1="{mt}" x2="{ml}" y2="{mt + ph}" stroke="#5a1a3d" stroke-width="1.3"/>'
            f'<line x1="{ml}" y1="{y_zero:.1f}" x2="{w - mr}" y2="{y_zero:.1f}" stroke="#5a1a3d" stroke-width="1.3"/>'
            f'{"".join(segs)}'
            f'{"".join(limits)}'
            f'<text x="{ml + pw / 2:.1f}" y="{h - 5}" text-anchor="middle" font-size="11" fill="#5a1a3d">x, м</text>'
            f'</svg>'
        )

    def build_html_report(self):
        proj = self.owner.project
        res = self.results
        now = datetime.now().strftime("%d.%m.%Y %H:%M:%S")
        rod_rows = ""
        for r in res["rods"]:
            sf = "∞" if math.isinf(r["safety_factor"]) else f"{r['safety_factor']:.3f}"
            badge = "<span style='color:#478b70;font-weight:bold;'>Норма</span>" if r["is_safe"] else "<span style='color:#d94b65;font-weight:bold;'>Перегруз!</span>"
            sig0_style = ' style="color:#d94b65;background:#ffe2e7;font-weight:bold"' if abs(r["sigma0"]) > r["sigma_allow"] else ""
            sigL_style = ' style="color:#d94b65;background:#ffe2e7;font-weight:bold"' if abs(r["sigmaL"]) > r["sigma_allow"] else ""
            rod_rows += (
                f"<tr><td>{r['index']+1}</td><td>{r['L']:g}</td><td>{r['A']:g}</td><td>{r['E']:g}</td>"
                f"<td>{fmt_sci(r['N0'], 3)}</td><td>{fmt_sci(r['NL'], 3)}</td>"
                f"<td{sig0_style}>{fmt_sci(r['sigma0'], 3)}</td><td{sigL_style}>{fmt_sci(r['sigmaL'], 3)}</td>"
                f"<td>{fmt_sci(r['sigma_allow'], 3)}</td><td>{sf}</td><td>{badge}</td></tr>"
            )
        node_rows = ""
        for i, n in enumerate(proj["nodes"]):
            bc = "Жёсткая опора" if n["support"] else "Свободный"
            rv = fmt_sci(res["reactions"][i], 6) if n["support"] else "—"
            node_rows += f"<tr><td>{i+1}</td><td>{bc}</td><td>{n['F']:g}</td><td>{fmt_sci(res['deltas'][i], 3)}</td><td>{rv}</td></tr>"

        return f"""<!DOCTYPE html>
<html lang="ru">
<head>
<meta charset="utf-8">
<title>Отчёт ROSA CAD — {proj.get('name', 'Проект')}</title>
<style>
  body {{ font-family: 'Segoe UI', Arial, sans-serif; background: #fdeef5; color: #5a1a3d; margin: 24px; }}
  .card {{ background: #ffffff; border: 2px solid #952961; border-radius: 14px; padding: 24px; max-width: 1100px; margin: auto; }}
  h1, h2 {{ color: #952961; }}
  table {{ width: 100%; border-collapse: collapse; margin-bottom: 20px; }}
  th, td {{ border: 1px solid #e6b5ce; padding: 8px 10px; text-align: center; }}
  th {{ background: #fbe1ee; color: #5a1a3d; }}
</style>
</head>
<body>
<div class="card">
  <h1>ROSA CAD — Отчёт по прочностному расчёту</h1>
  <p><b>Проект:</b> {proj.get('name', 'Без названия')} &nbsp;|&nbsp; <b>Дата:</b> {now}</p>
  <h2>1. Расчётная схема</h2>{self._report_schematic_svg()}
  <h2>2. Узловые перемещения и реакции опор</h2>
  <table>
    <tr><th>Узел</th><th>Закрепление</th><th>Сила F, Н</th><th>Перемещение Δ, м</th><th>Реакция R, Н</th></tr>
    {node_rows}
  </table>
  <h2>3. Компоненты напряжённо-деформированного состояния стержней</h2>
  <table>
    <tr><th>№</th><th>L, м</th><th>A, м²</th><th>E, Па</th><th>N(0), Н</th><th>N(L), Н</th><th>σ(0), Па</th><th>σ(L), Па</th><th>[σ], Па</th><th>Запас n</th><th>Статус</th></tr>
    {rod_rows}
  </table>
  <h2>4. Итоговый анализ</h2>
  <p><b>Статус прочности:</b> {'Условие прочности выполнено' if res['all_safe'] else 'Превышено допускаемое напряжение [σ]'}</p>
  <p><b>|N|max:</b> {fmt_sci(res['max_abs_N'], 3)} Н &nbsp;|&nbsp; <b>|σ|max:</b> {fmt_sci(res['max_abs_sigma'], 3)} Па &nbsp;|&nbsp; <b>|u|max:</b> {fmt_sci(res['max_abs_u'], 3)} м</p>
  <h2>5. Графики НДС</h2>
  {''.join(f'<h3>Стержень {r["index"]+1}</h3><div style="display:flex;flex-wrap:wrap;gap:12px">{self._report_graph_svg(r,"N", "#2f6db5")}{self._report_graph_svg(r,"sigma", "#d94b65")}{self._report_graph_svg(r,"u", "#478b70")}</div>' for r in res['rods'])}
  <h2>6. Заключение</h2>
  <p style="font-size:18px;font-weight:bold;color:{'#478b70' if res['all_safe'] else '#d94b65'}">{'Прочность обеспечена: для всех элементов выполняется |σ|max ≤ [σ].' if res['all_safe'] else 'Прочность не обеспечена: превышено допускаемое напряжение в одном или нескольких элементах. Требуется корректировка конструкции.'}</p>
</div>
</body>
</html>"""

    def export_report(self):
        if not self.results:
            QMessageBox.information(self, "Отчёт", "Сначала выполните расчёт конструкции.")
            return
        default_dir = Path.home() / "Documents" / "ROSA CAD Projects"
        default_dir.mkdir(parents=True, exist_ok=True)
        base_name = f"{self.owner.project.get('name', 'project')}_отчёт"
        path, selected_filter = QFileDialog.getSaveFileName(
            self,
            "Сохранить отчёт расчёта",
            str(default_dir / f"{base_name}.html"),
            "HTML отчёт с таблицами (*.html);;Текстовый отчёт (*.txt)"
        )
        if not path:
            return
        try:
            if path.lower().endswith(".txt") or "Текстовый" in selected_filter and not path.lower().endswith(".html"):
                if not path.lower().endswith(".txt"):
                    path += ".txt"
                Path(path).write_text(self.build_text_report(), encoding="utf-8")
            else:
                if not path.lower().endswith(".html"):
                    path += ".html"
                Path(path).write_text(self.build_html_report(), encoding="utf-8")
            self.owner.status(f"Отчёт сохранён: {path}")
            self.owner.play("success")
        except Exception as e:
            QMessageBox.critical(self, "Ошибка сохранения отчёта", str(e))
