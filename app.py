"""Главное окно ROSA CAD (PySide6)."""
import json, os, math, sys, subprocess, shutil
from pathlib import Path
from PySide6.QtCore import Qt, QTimer, QUrl
from PySide6.QtGui import QIcon, QPixmap, QFont, QKeySequence, QAction
from PySide6.QtWidgets import (QMainWindow,QWidget,QVBoxLayout,QHBoxLayout,QLabel,
    QPushButton,QFrame,QSplitter,QListWidget,QListWidgetItem,QTabWidget,QLineEdit,
    QCheckBox,QScrollArea,QMessageBox,QFileDialog,QStatusBar,QMenu,QToolBar,
    QSizePolicy,QGroupBox,QFormLayout,QAbstractItemView,QProgressDialog)
from config import *
from graphics import ModelScene, ModelView
from solver import RosaSolver
from postprocessor import PostprocessorWidget

class RosaCAD(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(APP_NAME)
        icon_path = ASSETS / "rosa_icon.png"
        if icon_path.exists():
            self.setWindowIcon(QIcon(str(icon_path)))
        self.resize(1440,900)
        self.setMinimumSize(1050,680)
        self.project=None; self.project_path=None; self.last_results=None; self.last_solver=None
        self._saved_snapshot = None
        self.sel_rods=set(); self.sel_nodes=set()
        self.selected_type=None; self.selected_index=None
        self.entries={}; self.name_entry=None
        self.sound_on=True; self.show_dims=True; self.q_on_rod=True
        self.rod_bounds=[]; self.node_points=[]
        # 100% — минимальный масштаб (геометрия исходного размера).
        # При увеличении растягиваются длины стержней, максимум 8000%.
        self.zoom_factor = 1.0
        self._intro_done=False
        self._sounds={}
        self._last_selected_rods=set()
        self._init_sounds()
        self.setStatusBar(QStatusBar())
        self.show_home()

    def make_button(self,text,callback,primary=False):
        b=QPushButton(text)
        if primary: b.setObjectName("primary")
        b.clicked.connect(lambda: (self.play("click"),callback()))
        b.setMinimumHeight(38)
        return b

    def _init_sounds(self):
        """Загружает WAV один раз; постоянные QSoundEffect устраняют гонки winsound."""
        try:
            from PySide6.QtMultimedia import QSoundEffect
            for path in (ASSETS / "sounds").glob("*.wav"):
                effect = QSoundEffect(self)
                effect.setSource(QUrl.fromLocalFile(str(path.resolve())))
                effect.setVolume(0.35)
                self._sounds[path.stem] = effect
        except Exception:
            # Если в системе нет аудиобэкенда Qt, play() использует системный fallback.
            self._sounds = {}

    def play(self,name):
        if not self.sound_on:
            return
        effect = self._sounds.get(name)
        if effect is not None:
            try:
                if effect.isPlaying():
                    effect.stop()
                effect.play()
                return
            except Exception:
                pass
        path=ASSETS/"sounds"/f"{name}.wav"
        if not path.exists():
            return
        try:
            if sys.platform.startswith("win"):
                import winsound
                winsound.PlaySound(str(path),winsound.SND_FILENAME|winsound.SND_ASYNC)
            elif sys.platform=="darwin":
                subprocess.Popen(["afplay",str(path)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
            else:
                player=shutil.which("paplay") or shutil.which("aplay")
                if player:
                    subprocess.Popen([player,str(path)],stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
        except Exception:
            pass

    def status(self,text,color=GREEN):
        self.statusBar().showMessage(text,8000)
        self.statusBar().setStyleSheet(f"color:{color};")

    def _project_snapshot(self):
        if self.project is None:
            return None
        try:
            # Сравниваем именно содержимое модели, а не флаг, который легко
            # забыть обновить в одном из обработчиков редактирования.
            return json.dumps(self.project, ensure_ascii=False, sort_keys=True)
        except (TypeError, ValueError):
            return None

    def _mark_project_saved(self):
        self._saved_snapshot = self._project_snapshot()

    def ask_save_current(self):
        if self.project is None:
            return True
        # Зафиксировать значения полей, если пользователь нажал «На главную»
        # или закрыл окно, не переводя фокус вручную из редактора.
        if self.selected_type in ("rod", "node") and hasattr(self, "entries"):
            try:
                self.apply_fields()
            except Exception:
                pass
        if self._project_snapshot() == self._saved_snapshot:
            return True
        # Собственные подписи кнопок, чтобы диалог не показывал системные
        # английские Yes / No на компьютерах с соответствующей локалью.
        dialog = QMessageBox(self)
        dialog.setIcon(QMessageBox.Icon.Question)
        dialog.setWindowTitle("Несохранённые изменения")
        dialog.setText("В проекте есть несохранённые изменения. Сохранить их?")
        save_button = dialog.addButton("Да", QMessageBox.ButtonRole.YesRole)
        discard_button = dialog.addButton("Нет", QMessageBox.ButtonRole.NoRole)
        cancel_button = dialog.addButton("Отмена", QMessageBox.ButtonRole.RejectRole)
        dialog.setDefaultButton(save_button)
        dialog.exec()
        clicked = dialog.clickedButton()
        if clicked is cancel_button:
            return False
        if clicked is save_button:
            return self.save_project()
        if clicked is discard_button:
            return True
        return False

    def show_home(self):
        self._clear()
        root=QWidget(); root.setObjectName("home")
        layout=QVBoxLayout(root); layout.setContentsMargins(30,30,30,30)
        layout.addStretch()
        card=QFrame(); card.setObjectName("card"); card.setMaximumWidth(540)
        card.setStyleSheet("QFrame#card {background:rgba(255,255,255,235); border:2px solid #952961; border-radius:22px;}")
        card_layout=QVBoxLayout(card); card_layout.setContentsMargins(45,35,45,35); card_layout.setSpacing(14)
        title=QLabel("ROSA CAD"); title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(f"font-family:'{FONTS['title']}';font-size:38pt;color:{DARK};")
        subtitle=QLabel("Система автоматизации прочностных расчётов")
        subtitle.setAlignment(Qt.AlignmentFlag.AlignCenter)
        card_layout.addWidget(title); card_layout.addWidget(subtitle); card_layout.addSpacing(16)
        card_layout.addWidget(self.make_button("Создать новый проект",self.new_project,True))
        card_layout.addWidget(self.make_button("Открыть последний проект",self.open_last_project))
        card_layout.addWidget(self.make_button("Открыть проект",self.open_project))
        if self.project is not None:
            card_layout.addWidget(self.make_button("Вернуться к редактору",self.show_editor))
        card_layout.addWidget(self.make_button("Выход",self.close))
        holder=QHBoxLayout(); holder.addStretch(); holder.addWidget(card); holder.addStretch()
        layout.addLayout(holder); layout.addStretch()
        bg=ASSETS/"bg.png"
        if bg.exists():
            pix=QPixmap(str(bg))
            root.setStyleSheet(f"QWidget#home {{border-image:url('{bg.as_posix()}') 0 0 0 0 stretch stretch;}}")
        self.setCentralWidget(root)
        self.statusBar().showMessage("ROSA CAD — препроцессор стержневых систем")
        if not self._intro_done:
            self._intro_done=True; QTimer.singleShot(350,lambda:self.play("meow"))

    def showEvent(self, event):
        super().showEvent(event)
        # Windows 11/10 native title bar tint, matching ROSA CAD pink theme.
        try:
            import ctypes
            from ctypes import wintypes
            hwnd = int(self.winId())
            caption_color = 35  # DWMWA_CAPTION_COLOR
            pink = 0x00F5E8F2  # BGR COLORREF for a very pale pink
            ctypes.windll.dwmapi.DwmSetWindowAttribute(
                wintypes.HWND(hwnd), caption_color, ctypes.byref(wintypes.DWORD(pink)), ctypes.sizeof(wintypes.DWORD)
            )
        except Exception:
            pass  # Non-Windows platforms or unsupported OS versions keep native styling.

    def _clear(self):
        self.setCentralWidget(QWidget())

    def _show_loading_screen(self, message="Создаём новый проект…"):
        from PySide6.QtWidgets import QApplication, QProgressBar
        self.statusBar().showMessage(message)
        overlay = QWidget()
        overlay.setObjectName("home")
        bg = ASSETS / "bg.png"
        if bg.exists():
            overlay.setStyleSheet(f"QWidget#home {{border-image:url('{bg.as_posix()}') 0 0 0 0 stretch stretch;}}")
        lay = QVBoxLayout(overlay)
        lay.setContentsMargins(30, 30, 30, 30)
        lay.addStretch()
        card = QFrame()
        card.setObjectName("card")
        card.setMaximumWidth(480)
        card.setStyleSheet(f"QFrame#card {{background:rgba(255,255,255,242); border:2px solid {DARK}; border-radius:20px;}}")
        c_lay = QVBoxLayout(card)
        c_lay.setContentsMargins(36, 28, 36, 28)
        c_lay.setSpacing(12)
        title = QLabel("ROSA CAD")
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        title.setStyleSheet(f"font-family:'{FONTS['title']}';font-size:30pt;color:{DARK};")
        lbl = QLabel(message)
        lbl.setAlignment(Qt.AlignmentFlag.AlignCenter)
        lbl.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:14pt;color:{TEXT};")
        bar = QProgressBar()
        bar.setRange(0, 0)
        bar.setTextVisible(False)
        bar.setFixedHeight(12)
        bar.setStyleSheet(f"""
            QProgressBar {{
                background:{LIGHT}; border:1px solid {DARK}; border-radius:6px;
            }}
            QProgressBar::chunk {{
                background:{PINK}; border-radius:5px;
            }}
        """)
        c_lay.addWidget(title)
        c_lay.addWidget(lbl)
        c_lay.addWidget(bar)
        holder = QHBoxLayout()
        holder.addStretch()
        holder.addWidget(card)
        holder.addStretch()
        lay.addLayout(holder)
        lay.addStretch()
        self.setCentralWidget(overlay)
        self.repaint()
        QApplication.processEvents()

    def show_editor(self, loading_message="Подготавливаем рабочее поле…"):
        self._show_loading_screen(loading_message)
        QTimer.singleShot(30, self._build_editor_ui)

    def _build_editor_ui(self):
        if self.project is None:
            self.project=empty_project()
            self._mark_project_saved()
        # Построение редактора выполняется без модального окна загрузки:
        # создание виджетов синхронное и обычно занимает доли секунды.
        # Модальный QProgressDialog здесь блокировал события клавиатуры и мыши,
        # а его закрытие зависело от paintEvent и таймера.
        self._clear()
        central=QWidget(); outer=QVBoxLayout(central); outer.setContentsMargins(10,10,10,8); outer.setSpacing(8)
        bar=QHBoxLayout()
        logo=QLabel("ROSA CAD"); logo.setStyleSheet(f"font-family:'{FONTS['title']}';font-size:23pt;color:{DARK};")
        bar.addWidget(logo)
        self.title_label=QLabel(self.project.get("name","Новый проект"))
        self.title_label.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:15pt;color:{DARK};")
        bar.addWidget(self.title_label); bar.addStretch()
        for text,fn in [("На главную",self.back_home),("Новый",self.new_project),("Открыть",self.open_project),("Сохранить",self.save_project),("Сохранить как",self.save_project_as),("Диагностика",self.run_diagnostics)]:
            bar.addWidget(self.make_button(text,fn,False))
        self.calc_btn = self.make_button("▶ Рассчитать", self.run_calculation, True)
        bar.addWidget(self.calc_btn)
        outer.addLayout(bar)
        self.mode_tabs = QTabWidget()
        preprocessor_tab = QWidget()
        prep_layout = QVBoxLayout(preprocessor_tab)
        prep_layout.setContentsMargins(8, 8, 8, 8)
        prep_layout.setSpacing(8)

        tools=QHBoxLayout()
        for text,fn in [("＋ Добавить стержень",self.add_rod),("− Удалить выбранные",self.delete_selected),("Дублировать",self.duplicate_selected),("Сброс масштаба",self.zoom_reset)]:
            tools.addWidget(self.make_button(text,fn))
        self.dims_check=QCheckBox("Размеры"); self.dims_check.setChecked(self.show_dims); self.dims_check.toggled.connect(self.toggle_dims)
        self.sound_check=QCheckBox("Звуки"); self.sound_check.setChecked(self.sound_on); self.sound_check.toggled.connect(lambda v:setattr(self,"sound_on",v))
        self.q_position_check=QCheckBox("q сверху стержня"); self.q_position_check.setChecked(False)
        self.q_position_check.toggled.connect(self.toggle_q_position)
        tools.addWidget(self.dims_check); tools.addWidget(self.sound_check); tools.addWidget(self.q_position_check); tools.addStretch()
        self.zoom_label=QLabel("Масштаб: 100%"); tools.addWidget(self.zoom_label)
        prep_layout.addLayout(tools)

        splitter=QSplitter(Qt.Orientation.Horizontal); self.splitter=splitter
        left=QWidget(); ll=QVBoxLayout(left); ll.setContentsMargins(0,0,0,0)
        self.scene=ModelScene(self); self.view=ModelView(self.scene,self)
        ll.addWidget(self.view,1)
        lists=QTabWidget()
        self.rod_list=QListWidget(); self.node_list=QListWidget()
        self.rod_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.node_list.setSelectionMode(QAbstractItemView.SelectionMode.ExtendedSelection)
        self.rod_list.itemSelectionChanged.connect(lambda:self.list_multi_select("rod"))
        self.node_list.itemSelectionChanged.connect(lambda:self.list_multi_select("node"))
        lists.addTab(self.rod_list,"Стержни"); lists.addTab(self.node_list,"Узлы")
        lists.setMaximumHeight(170); ll.addWidget(lists)
        splitter.addWidget(left)
        right=QFrame(); right.setObjectName("card"); right.setMinimumWidth(300); right.setMaximumWidth(390)
        rl=QVBoxLayout(right); self.panel_title=QLabel("Свойства модели")
        self.panel_title.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:16pt;color:{DARK};")
        rl.addWidget(self.panel_title)
        self.panel_scroll=QScrollArea(); self.panel_scroll.setWidgetResizable(True)
        self.panel_body=QWidget(); self.panel_layout=QVBoxLayout(self.panel_body); self.panel_layout.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.panel_scroll.setWidget(self.panel_body); rl.addWidget(self.panel_scroll)
        splitter.addWidget(right); splitter.setSizes([1050,340]); prep_layout.addWidget(splitter,1)

        self.postprocessor = PostprocessorWidget(self)
        self.mode_tabs.addTab(preprocessor_tab, "Препроцессор (конструкция и нагрузки)")
        self.mode_tabs.addTab(self.postprocessor, "Постпроцессор (эпюры, графики, отчёт)")
        self.mode_tabs.currentChanged.connect(self._on_mode_tab_changed)
        outer.addWidget(self.mode_tabs, 1)
        self.setCentralWidget(central)
        self.refresh_lists(); self.refresh_panel()
        self.scene.selectionChanged.connect(self.scene_selection_changed)
        self._install_shortcuts()
        self.status("Редактор готов. Колесо — масштаб, средняя кнопка — перемещение.",TEXT)
        # Не строим сцену до того, как splitter и все панели получили реальные
        # размеры. Иначе первый кадр рассчитывался по промежуточному viewport,
        # а после движения правой панели внезапно пересчитывался правильно.
        QTimer.singleShot(120, self._finish_editor_layout)

    def _finish_editor_layout(self):
        if not hasattr(self, "view") or not hasattr(self, "scene"):
            return
        from PySide6.QtWidgets import QApplication
        # Даём Qt завершить layout и вычислить фактическую ширину viewport
        # после установки размеров splitter и правой панели.
        QApplication.processEvents()
        # Принудительно завершаем все отложенные layout-проходы главного окна,
        # центрального виджета и splitter. Только после этого читаем viewport:
        # до этого Qt может вернуть промежуточный размер (например, ширину 520 px).
        central = self.centralWidget()
        if central is not None and central.layout() is not None:
            central.layout().activate()
        if hasattr(self, "splitter") and self.splitter.layout() is not None:
            self.splitter.layout().activate()
        QApplication.processEvents()
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setAlignment(Qt.AlignmentFlag.AlignLeft | Qt.AlignmentFlag.AlignTop)
        self.zoom_factor = 1.0
        self.view.resetTransform()
        self.scene.rebuild()
        self.zoom_label.setText("Масштаб: 100%")
        self.view.viewport().update()

    def refresh_lists(self):
        # Preserve list selection after parameter edits. Clearing the lists used
        # to silently remove their selection, making the property panel appear
        # to stop editing the selected object after the first committed field.
        self.rod_list.blockSignals(True); self.node_list.blockSignals(True)
        self.rod_list.clear(); self.node_list.clear()
        for i,r in enumerate(self.project["rods"]):
            self.rod_list.addItem(f"{i+1}. L={r['L']:g} м | A={r['A']:g} м² | q={r['q']:g}")
            if i in self.sel_rods:
                self.rod_list.item(i).setSelected(True)
        for i,n in enumerate(self.project["nodes"]):
            self.node_list.addItem(f"{i+1}. F={n['F']:g} Н | {'Опора' if n['support'] else 'Свободный'}")
            if i in self.sel_nodes:
                self.node_list.item(i).setSelected(True)
        self.rod_list.blockSignals(False); self.node_list.blockSignals(False)

    def refresh_scene(self):
        self.scene.rebuild()
        self.refresh_lists()
        self.title_label.setText(self.project.get("name","Новый проект"))

    def scene_selection_changed(self):
        rods=set(); nodes=set()
        for item in self.scene.selectedItems():
            data=item.data(0)
            if data:
                (rods if data[0]=="rod" else nodes).add(data[1])
        newly_selected = rods - self._last_selected_rods
        newly_selected_nodes = nodes - getattr(self, "_last_selected_nodes", set())
        if newly_selected or newly_selected_nodes:
            self.play("select")
        self._last_selected_nodes = set(nodes)
        self._last_selected_rods = set(rods)
        self.sel_rods,self.sel_nodes=rods,nodes
        self._derive_selection()
        self.refresh_panel()
        # Не пересоздаём сотни графических объектов при каждом клике:
        # обновляем только оформление уже существующих элементов.
        self.scene.update_selection_appearance(self.sel_rods, self.sel_nodes)

    def _derive_selection(self):
        if len(self.sel_rods)==1 and not self.sel_nodes:
            self.selected_type="rod"; self.selected_index=next(iter(self.sel_rods))
        elif len(self.sel_nodes)==1 and not self.sel_rods:
            self.selected_type="node"; self.selected_index=next(iter(self.sel_nodes))
        elif not self.sel_rods and not self.sel_nodes:
            self.selected_type=None; self.selected_index=None
        else:
            self.selected_type="multi"; self.selected_index=None

    def list_multi_select(self,kind):
        widget = self.rod_list if kind == "rod" else self.node_list
        indexes = {self.rod_list.row(item) if kind == "rod" else self.node_list.row(item)
                   for item in widget.selectedItems()}
        if kind == "rod":
            self.sel_rods, self.sel_nodes = indexes, set()
        else:
            self.sel_nodes, self.sel_rods = indexes, set()
        self._derive_selection()
        previous = self._last_selected_rods if kind == "rod" else getattr(self, "_last_selected_nodes", set())
        if indexes - previous:
            self.play("select")
        if kind == "node": self._last_selected_nodes = set(indexes)
        self._last_selected_rods = set(self.sel_rods)
        self.refresh_panel()
        self.scene.apply_selection(self.sel_rods, self.sel_nodes)

    def list_select(self,kind,index):
        # Совместимость со старыми вызовами.
        if index >= 0:
            widget = self.rod_list if kind == "rod" else self.node_list
            widget.clearSelection(); widget.item(index).setSelected(True)

    def _install_shortcuts(self):
        """Install a single, stable set of shortcuts on the main window.

        Remove actions from the previous editor instance before rebuilding. This
        prevents duplicate/stale callbacks after New/Open/return-to-editor.
        """
        from PySide6.QtWidgets import QApplication, QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox
        for action in getattr(self, "_shortcut_actions", []):
            self.removeAction(action)
            action.deleteLater()
        self._shortcut_actions=[]

        mapping = [
            ("Delete", self.delete_selected, True),
            ("Ctrl+D", self.duplicate_selected, False),
            ("Ctrl+S", self.save_project, False),
            ("Ctrl+Shift+S", self.save_project_as, False),
            ("Ctrl+N", self.new_project, False),
            ("Ctrl+O", self.open_project, False),
            ("Ctrl+0", self.zoom_reset, False),
            ("F", self.zoom_fit, True),
            ("Escape", self.clear_selection, False),
            ("F5", self.run_calculation, False),
        ]
        editable_types = (QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox)
        def make_guarded(sequence, callback, edit_guard):
            def run():
                focus = QApplication.focusWidget()
                if edit_guard and isinstance(focus, editable_types):
                    return
                if edit_guard and isinstance(focus, QComboBox) and focus.isEditable():
                    return
                callback()
            return run
        for sequence, callback, edit_guard in mapping:
            action=QAction(self)
            action.setShortcut(QKeySequence(sequence))
            action.setShortcutContext(Qt.ShortcutContext.WindowShortcut)
            action.triggered.connect(make_guarded(sequence, callback, edit_guard))
            self.addAction(action)
            self._shortcut_actions.append(action)

    def keyPressEvent(self, event):
        """Fallback routing for keys if Qt shortcut dispatch is interrupted."""
        from PySide6.QtWidgets import QApplication, QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox, QComboBox
        key=event.key(); mods=event.modifiers()
        ctrl=bool(mods & Qt.KeyboardModifier.ControlModifier)
        shift=bool(mods & Qt.KeyboardModifier.ShiftModifier)
        focus=QApplication.focusWidget()
        editable=isinstance(focus,(QLineEdit,QTextEdit,QPlainTextEdit,QSpinBox,QDoubleSpinBox)) or (isinstance(focus,QComboBox) and focus.isEditable())
        if ctrl and shift and key==Qt.Key.Key_S: self.save_project_as(); event.accept(); return
        if ctrl and key==Qt.Key.Key_S: self.save_project(); event.accept(); return
        if ctrl and key==Qt.Key.Key_N: self.new_project(); event.accept(); return
        if ctrl and key==Qt.Key.Key_O: self.open_project(); event.accept(); return
        if ctrl and key==Qt.Key.Key_D: self.duplicate_selected(); event.accept(); return
        if ctrl and key==Qt.Key.Key_0: self.zoom_reset(); event.accept(); return
        if key==Qt.Key.Key_F5: self.run_calculation(); event.accept(); return
        if key==Qt.Key.Key_Escape: self.clear_selection(); event.accept(); return
        if not editable and key==Qt.Key.Key_F: self.zoom_fit(); event.accept(); return
        if not editable and key==Qt.Key.Key_Delete: self.delete_selected(); event.accept(); return
        super().keyPressEvent(event)

    def clear_selection(self):
        self.sel_rods=set(); self.sel_nodes=set(); self._derive_selection()
        self.scene.clearSelection()
        self.refresh_panel()

    def clear_panel(self):
        while self.panel_layout.count():
            item=self.panel_layout.takeAt(0); w=item.widget()
            if w:w.deleteLater()
        self.entries={}; self.name_entry=None

    def section(self,text):
        label=QLabel(text); label.setStyleSheet(f"font-family:'{FONTS['bold']}';font-size:14pt;color:{DARK};margin-top:7px;")
        self.panel_layout.addWidget(label)

    def add_field(self,key,title,value):
        label=QLabel(title); self.panel_layout.addWidget(label)
        edit=QLineEdit("" if value is None else fmt(value))
        edit.setPlaceholderText("Не изменять" if value is None else "")
        edit.editingFinished.connect(lambda e=edit,k=key:self.field_changed(e,k))
        edit.returnPressed.connect(self._enter_apply_fields)
        self.panel_layout.addWidget(edit); self.entries[key]=edit

    def refresh_panel(self):
        if not hasattr(self,"panel_layout"):return
        self.clear_panel()
        if self.selected_type=="rod":
            if not self.project["rods"]:
                self.selected_type=None; self.selected_index=0; return
            if not isinstance(self.selected_index, int) or self.selected_index < 0 or self.selected_index >= len(self.project["rods"]):
                self.selected_index = 0
            i=self.selected_index; rod=self.project["rods"][i]
            self.panel_title.setText(f"Стержень {i+1}")
            self.section("Геометрия и материал")
            for k in ("L","A","E","sigma"):self.add_field(k,ROD_TITLES[k],rod[k])
            self.section("Распределённая нагрузка"); self.add_field("q",ROD_TITLES["q"],rod["q"])
            self.panel_layout.addWidget(self.make_button("Применить изменения",self.apply_fields,True))
        elif self.selected_type=="node":
            if not self.project["nodes"]:
                self.selected_type=None; self.selected_index=0; return
            if not isinstance(self.selected_index, int) or self.selected_index < 0 or self.selected_index >= len(self.project["nodes"]):
                self.selected_index = 0
            i=self.selected_index; node=self.project["nodes"][i]
            self.panel_title.setText(f"Узел {i+1}")
            self.add_field("F","Продольная сила F, Н (+ вправо)",node["F"])
            check=QCheckBox("Жёсткая опора (u = 0)"); check.setChecked(bool(node["support"]))
            check.toggled.connect(lambda v,idx=i:self.set_support(idx,v)); self.panel_layout.addWidget(check)
            self.panel_layout.addWidget(self.make_button("Применить изменения",self.apply_fields,True))
        elif self.selected_type=="multi":
            self.panel_title.setText("Групповое выделение")
            self.section(f"Выбрано стержней: {len(self.sel_rods)}, узлов: {len(self.sel_nodes)}")
            if self.sel_rods:
                self.section("Параметры стержней (пустые поля не изменяются)")
                for k in ROD_KEYS:self.add_field(k,ROD_TITLES[k],None)
            if self.sel_nodes:
                self.section("Параметры узлов")
                self.add_field("F","Продольная сила F, Н (+ вправо)",None)
                check = QCheckBox("Жёсткая опора для всех выбранных узлов")
                all_supported = all(bool(self.project["nodes"][i]["support"]) for i in self.sel_nodes)
                check.setChecked(all_supported)
                check.toggled.connect(self.batch_support)
                self.panel_layout.addWidget(check)
            self.panel_layout.addWidget(self.make_button("Применить ко всем выбранным",self.apply_batch,True))
            if self.sel_rods:
                self.panel_layout.addWidget(self.make_button("Удалить выбранные стержни",self.delete_selected))
            if self.sel_nodes and not self.sel_rods:
                hint = QLabel("Узлы нельзя удалять или дублировать отдельно. Измените параметры узлов или удалите соединённый стержень.")
                hint.setWordWrap(True); hint.setStyleSheet(f"color:{MUTED};")
                self.panel_layout.addWidget(hint)
        else:
            self.panel_title.setText("Свойства модели"); self.section("Модель")
            self.panel_layout.addWidget(QLabel(f"Стержней: {len(self.project['rods'])}    Узлов: {len(self.project['nodes'])}"))
            self.panel_layout.addWidget(QLabel("Название проекта"))
            project_name = QLabel(self.project.get("name", "Новый проект"))
            project_name.setWordWrap(True)
            project_name.setStyleSheet(f"font-family:'{FONTS['bold']}';color:{DARK};")
            self.panel_layout.addWidget(project_name)
            hint=QLabel("Выберите стержень или узел на схеме либо в списке, чтобы изменить его параметры.")
            hint.setWordWrap(True); hint.setStyleSheet(f"color:{MUTED};")
            self.panel_layout.addWidget(hint)
            help_text = QLabel("Горячие клавиши\nDelete — удалить выбранные стержни\nCtrl+D — дублировать\nCtrl+S — сохранить\nCtrl+O — открыть\nCtrl+0 — сброс масштаба\nКолесо — масштаб; средняя кнопка — перемещение")
            help_text.setWordWrap(True); help_text.setStyleSheet(f"background:{LIGHT}; padding:8px; border-radius:8px; color:{TEXT};")
            self.panel_layout.addWidget(help_text)
        self.panel_layout.addStretch()

    def _enter_apply_fields(self):
        # Enter should commit the current edit: apply a single selection or the
        # filled values for a multi-selection without requiring a button click.
        if self.selected_type == "multi":
            self.apply_batch()
        else:
            self.apply_fields()

    def field_changed(self,edit,key):
        if self.selected_type=="multi" and not edit.text().strip():return
        try:
            value=parse_number(edit.text(),key)
            edit.setStyleSheet(f"border:1px solid {GREEN};")
            if self.selected_type!="multi": self.apply_fields()
        except ValueError as e:
            edit.setStyleSheet(f"border:1px solid {RED};"); self.status(str(e),RED)

    def apply_fields(self):
        try:
            if self.selected_type=="rod":
                values={k:parse_number(e.text(),k) for k,e in self.entries.items()}
                self.project["rods"][self.selected_index].update(values)
            elif self.selected_type=="node":
                values={k:parse_number(e.text(),k) for k,e in self.entries.items()}
                self.project["nodes"][self.selected_index].update(values)
            self.refresh_scene(); self.status("Изменения применены."); self.play("success")
            return True
        except ValueError as e:
            QMessageBox.warning(self,"Ошибка ввода",str(e)); self.status(str(e),RED); return False

    def apply_batch(self):
        try:
            values={k:parse_number(e.text(),k) for k,e in self.entries.items() if e.text().strip()}
            if not values: raise ValueError("Заполните хотя бы одно поле.")
            for i in self.sel_rods:self.project["rods"][i].update({k:v for k,v in values.items() if k in ROD_KEYS})
            if "F" in values:
                for i in self.sel_nodes:self.project["nodes"][i]["F"]=values["F"]
            self.refresh_scene(); self.refresh_panel(); self.status("Параметры применены к выбранным объектам.")
            self.play("success")
        except ValueError as e:QMessageBox.warning(self,"Ошибка ввода",str(e))

    def batch_support(self, value):
        value = bool(value)
        selected_nodes = set(self.sel_nodes)
        for i in selected_nodes:
            if 0 <= i < len(self.project["nodes"]):
                self.project["nodes"][i]["support"] = value
        self.refresh_scene()
        self.refresh_panel()

    def collect_name(self):
        # Имя проекта задаётся именем файла при «Сохранить как».
        return self.project.get("name", "Новый проект")

    def add_rod(self):
        self.project["rods"].append(default_rod())
        self.project["nodes"].append({"F":0.0,"support":False})
        self.sel_rods={len(self.project["rods"])-1}; self.sel_nodes=set(); self._derive_selection()
        self.refresh_scene(); self.refresh_panel(); self.play("add")
        QTimer.singleShot(0, self.zoom_fit)

    def duplicate_rod(self, index=None):
        if index is None:
            index = next(iter(self.sel_rods), None)
        if index is None:
            return

        rod_copy = dict(self.project["rods"][index])
        node_copy = dict(self.project["nodes"][index + 1])

        self.project["rods"].insert(index + 1, rod_copy)
        self.project["nodes"].insert(index + 1, node_copy)

        self.sel_rods = {index + 1}
        self.sel_nodes = set()
        self._derive_selection()

        self.refresh_scene()
        self.refresh_panel()
        self.play("add")
        QTimer.singleShot(0, self.zoom_fit)

    def duplicate_selected(self):
        indexes = sorted(self.sel_rods)

        if not indexes:
            if self.sel_nodes:
                self.status(
                    "Узлы отдельно не дублируются: дублируйте соединённые стержни.",
                    RED
                )
                self.play("warn")
            return

        source_rods = [
            dict(self.project["rods"][i]) for i in indexes
        ]

        source_nodes = [
            dict(self.project["nodes"][i + 1]) for i in indexes
        ]

        insert_at = indexes[-1] + 1

        for offset, (rod, node) in enumerate(
                zip(source_rods, source_nodes)
        ):
            self.project["rods"].insert(insert_at + offset, rod)
            self.project["nodes"].insert(insert_at + offset, node)

        self.sel_rods = set(
            range(insert_at, insert_at + len(source_rods))
        )
        self.sel_nodes = set()
        self._derive_selection()

        self.refresh_scene()
        self.refresh_panel()
        self.play("add")
        QTimer.singleShot(0, self.zoom_fit)

    def delete_selected(self):
        if not self.sel_rods and self.sel_nodes:
            self.status("Узлы отдельно не удаляются. Чтобы изменить состав модели, удалите соединённый стержень.", RED)
            self.play("warn")
            return
        self.delete_rods(set(self.sel_rods))

    def delete_rods(self,indexes):
        if not indexes:return
        if len(indexes)>=len(self.project["rods"]):
            QMessageBox.information(self,"Удаление","Нельзя удалить все стержни — в модели должен остаться хотя бы один.");return
        names=", ".join(str(i+1) for i in sorted(indexes))
        msg = QMessageBox(self)
        msg.setIcon(QMessageBox.Icon.Question)
        msg.setWindowTitle("Удаление")
        msg.setText(f"Удалить стержни: {names}?")
        btn_yes = msg.addButton("Да", QMessageBox.ButtonRole.YesRole)
        msg.addButton("Нет", QMessageBox.ButtonRole.NoRole)
        msg.setDefaultButton(btn_yes)
        msg.exec()
        if msg.clickedButton() is not btn_yes:
            return
        for i in sorted(indexes,reverse=True):
            left,right=self.project["nodes"][i],self.project["nodes"][i+1]
            left["F"]=float(left["F"])+float(right["F"])
            left["support"]=bool(left["support"] or right["support"])
            self.project["rods"].pop(i); self.project["nodes"].pop(i+1)
        self.sel_rods=set();self.sel_nodes=set();self._derive_selection()
        self.refresh_scene();self.refresh_panel();self.play("delete")
        QTimer.singleShot(0, self.zoom_fit)

    def toggle_support(self,index):
        node=self.project["nodes"][index];node["support"]=not bool(node["support"])
        self.refresh_scene();self.refresh_panel()

    def set_support(self,index,value):
        self.project["nodes"][index]["support"]=bool(value)
        self.refresh_scene()

    def toggle_dims(self,value):
        self.show_dims=bool(value)
        if hasattr(self,"scene"):self.scene.rebuild()

    def toggle_q_position(self, value):
        self.q_on_rod = not bool(value)
        if hasattr(self, "scene"):
            self.scene.rebuild()

    def zoom_fit(self):
        # 100% — базовая геометрия. Нельзя отдалить конструкцию ниже этого
        # значения: для больших моделей используется горизонтальная прокрутка.
        self.zoom_factor = 1.0
        self.view.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.view.resetTransform()
        self.scene.rebuild()
        self.view.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.zoom_label.setText("Масштаб: 100%")
        # После скрытия полосы прокрутки viewport меняет размер; центрируем
        # уже по окончательно рассчитанной рабочей области.
        QTimer.singleShot(0, self.view._center_model)

    def zoom_reset(self):
        self.zoom_fit()

    def validate_model(self):
        validate_project(self.project)

    def run_diagnostics(self):
        try:self.validate_model()
        except ValueError as e:QMessageBox.critical(self,"Диагностика данных",str(e));self.status(str(e),RED);return
        warnings=[]
        loaded=any(float(n["F"])!=0 for n in self.project["nodes"]) or any(float(r["q"])!=0 for r in self.project["rods"])
        if not loaded:warnings.append("Нагрузки не заданы — перемещения будут нулевыми.")
        for i,node in enumerate(self.project["nodes"]):
            if node["support"] and float(node["F"])!=0:warnings.append(f"Узел {i+1}: сила приложена в закреплённый узел (она уйдёт в реакцию опоры).")
        if warnings:QMessageBox.warning(self,"Диагностика данных","\n".join(warnings))
        else:QMessageBox.information(self,"Диагностика данных","Ошибок не найдено. Модель корректна.")
        self.status("Диагностика завершена.")

    def new_project(self):
        if not self.ask_save_current():return
        self.project=empty_project();self.project_path=None;self.last_results=None;self.last_solver=None
        self.sel_rods=set();self.sel_nodes=set();self._mark_project_saved()
        self.show_editor("Создаём новый проект…")

    def open_project(self):
        default_dir = str(Path.home() / "Documents" / "ROSA CAD Projects")
        Path(default_dir).mkdir(parents=True, exist_ok=True)
        path,_=QFileDialog.getOpenFileName(self,"Открыть проект",default_dir, "Проекты ROSA CAD (*.json);;Все файлы (*.*)")
        if path and self.ask_save_current():self.load_project(path)

    def open_last_project(self):
        try:
            data=json.loads(LAST_FILE.read_text(encoding="utf-8"));path=data["path"]
            if not os.path.exists(path):raise FileNotFoundError
            if self.ask_save_current(): self.load_project(path)
        except Exception:QMessageBox.information(self,"ROSA CAD","Последний сохранённый проект не найден.")

    def load_project(self,path):
        # Чтение и проверка JSON не требуют отдельного модального окна.
        # Не вызываем processEvents() посреди смены состояния проекта:
        # это исключает повторный вход в обработчики и зависшие блокировки.
        try:
            data=json.loads(Path(path).read_text(encoding="utf-8"))
            validate_project(data)
            for rod in data["rods"]:
                for key in ROD_KEYS:
                    rod[key]=float(rod[key])
            for node in data["nodes"]:
                node["F"]=float(node["F"])
                node["support"]=bool(node["support"])
            data.setdefault("name",Path(path).stem)
        except Exception as e:
            QMessageBox.critical(self,"Ошибка открытия проекта",str(e))
            return

        self.project=data
        self.project_path=path
        self.last_results=None
        self.last_solver=None
        self.sel_rods=set()
        self.sel_nodes=set()
        self._mark_project_saved()
        self.remember_last_project()
        self.show_editor("Открываем проект…")

    def remember_last_project(self):
        if not self.project_path:return
        try:
            CONFIG_DIR.mkdir(parents=True,exist_ok=True)
            LAST_FILE.write_text(json.dumps({"path":self.project_path},ensure_ascii=False,indent=2),encoding="utf-8")
        except OSError:pass

    def save_project(self,save_as=False):
        try:
            if self.selected_type=="rod":self.apply_fields()
            elif self.selected_type=="node":self.apply_fields()
            self.validate_model()
            if save_as or not self.project_path:
                default_dir = Path.home() / "Documents" / "ROSA CAD Projects"
                default_dir.mkdir(parents=True, exist_ok=True)
                suggested = default_dir / (self.project.get("name", "project") + ".json")
                path,_=QFileDialog.getSaveFileName(self,"Сохранить проект",str(suggested),"Проекты ROSA CAD (*.json)")
                if not path:return False
                if not path.lower().endswith(".json"):path+=".json"
                self.project_path=path
                # При сохранении под новым именем синхронизируем имя проекта с именем файла.
                self.project["name"] = Path(path).stem
                if hasattr(self, "title_label"):
                    self.title_label.setText(self.project["name"])
                if hasattr(self, "panel_layout") and self.selected_type is None:
                    self.refresh_panel()
            Path(self.project_path).write_text(json.dumps(self.project,ensure_ascii=False,indent=4),encoding="utf-8")
            self.remember_last_project();self._mark_project_saved();self.status(f"Проект сохранён: {self.project_path}");self.play("success");return True
        except Exception as e:QMessageBox.critical(self,"Ошибка сохранения",str(e));return False

    def save_project_as(self):return self.save_project(True)

    def back_home(self):
        if not self.ask_save_current():
            return
        # После выхода на главную текущая сессия проекта завершается.
        # Если пользователь выбрал «Нет», не оставляем отвергнутые изменения
        # в self.project: иначе следующий запуск нового/последнего проекта
        # повторно спрашивает о сохранении и может пытаться сохранить
        # проект без корректного пути.
        self.project = None
        self.project_path = None
        self.last_results = None
        self.last_solver = None
        self._saved_snapshot = None
        self.sel_rods = set()
        self.sel_nodes = set()
        self.selected_type = None
        self.selected_index = None
        self.show_home()

    def closeEvent(self, event):
        if self.ask_save_current():
            event.accept()
        else:
            event.ignore()

    def _on_mode_tab_changed(self, idx):
        if idx == 0 and hasattr(self, "view"):
            QTimer.singleShot(30, self.view._rebuild_after_resize)

    def run_calculation(self):
        # Фиксируем несохранённый ввод в активном поле свойств, если пользователь редактировал его
        if self.selected_type in ("rod", "node") and hasattr(self, "entries") and self.entries:
            if not self.apply_fields():
                return
        try:
            self.validate_model()
            solver = RosaSolver(self.project)
            results = solver.solve()
            self.last_solver = solver
            self.last_results = results
            if hasattr(self, "postprocessor"):
                self.postprocessor.load_results(solver, results)
                self.mode_tabs.setCurrentIndex(1)
            self.status("Расчёт успешно выполнен. Результаты открыты в постпроцессоре.", GREEN)
            self.play("success")
        except Exception as e:
            QMessageBox.critical(self, "Ошибка расчёта", str(e))
            self.status(str(e), RED)
