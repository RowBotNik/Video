"""Interface locale simplifiée pour le moteur REAL Video Enhancer."""
from collections import deque
from multiprocessing.shared_memory import SharedMemory
import json
import os
import re
import subprocess
import sys
import tempfile
from time import monotonic
from pathlib import Path

import psutil
from shiboken6 import isValid
from PySide6.QtCore import Qt, Signal, QTimer, QProcess, QProcessEnvironment
from PySide6.QtGui import QPixmap, QIcon, QPainter, QColor, QValidator
from PySide6.QtWidgets import (
    QApplication, QWidget, QSpinBox, QListWidget, QListWidgetItem, QLabel, QPushButton, QComboBox, QProgressBar,
    QVBoxLayout, QHBoxLayout, QFileDialog, QMessageBox, QFrame, QCheckBox, QScrollArea, QDialog, QGridLayout, QSizePolicy,
)
from src.ui.FHDPreset import FHD_FILTER
from studio_media import FF, PROBE, AUTO, AUTO_TEXT, MODELS, probe, metadata, recommend, low_gain, signature, PROTEUS
from studio_trash import recycle

ROOT = Path(__file__).resolve().parent
PY = ROOT / "venv/Scripts/python.exe"
WORKER = str(ROOT/"studio_media.py")
ANALYSIS = Qt.UserRole+3
RECYCLED = Qt.UserRole+4
EXPRESS, BALANCED, MAXIMUM = range(3)
SIZES = [(1920,1080), (3840,2160), None, (1280,720), (2560,1440)]
STYLE = """
QWidget {background:#0e131d;color:#eef3fb;font:10pt 'Segoe UI'}
QLabel {background:transparent}
QFrame#card {background:#171f2d;border:1px solid #293447;border-radius:14px}
QLabel#title {font:600 19pt 'Segoe UI'}
QLabel#hint {color:#a7b6cc}
QLabel#tag {font:600 9pt 'Segoe UI';color:#6be0c9}
QLabel#image {background:#090d15;border:1px dashed #455671;border-radius:10px;color:#a7b6cc}
QPushButton,QComboBox {background:#243148;border:1px solid #34435b;border-radius:7px;padding:9px 13px}
QPushButton:hover,QComboBox:hover {background:#32425e}
QPushButton#go {background:#62e1c2;color:#092922;font-weight:700;border:none;padding:12px 22px}
QPushButton#go:hover {background:#91f5dd}
QPushButton:disabled,QPushButton#go:disabled,QComboBox:disabled {background:#202b3c;color:#7888a1}
QProgressBar {background:#253044;border:none;border-radius:4px;max-height:8px}
QProgressBar::chunk {background:#62e1c2;border-radius:4px}
QSpinBox {background:#0e1520;border:1px solid #3d5069;border-radius:5px;padding:4px;font:10pt Consolas}
QListWidget {background:#101724;border:1px solid #293447;border-radius:7px;outline:none}
QListWidget::item {padding:5px 8px}
QListWidget::item:selected {background:#243c50;color:#89f1d8}
QCheckBox {background:transparent;spacing:9px}
QCheckBox:disabled {color:#738196}
QLabel#note {background:#132834;border:1px solid #244954;border-radius:8px;color:#c5e8eb;padding:10px}
QLabel#warning {color:#f4c38b}
QFrame#card QWidget#settings,QScrollArea {background:transparent;border:none}
QComboBox {padding:7px 10px}
QComboBox QAbstractItemView {background:#1c293c;selection-background-color:#304e61}
QPushButton#link {background:transparent;color:#82e8d2;padding:4px 8px;border:1px solid #38585d}
QPushButton#link:hover {background:#25464c}
QScrollBar:vertical {width:8px;background:#172030}
QScrollBar::handle:vertical {background:#425875;border-radius:4px;min-height:20px}
QScrollBar::add-line:vertical,QScrollBar::sub-line:vertical {height:0}
QScrollBar::add-page:vertical,QScrollBar::sub-page:vertical {background:transparent}
"""


def inspect_video(path):
    return metadata(probe(path))


def label(layout, value, style=""):
    widget = QLabel(value)
    widget.setTextFormat(Qt.PlainText)
    widget.setObjectName(style)
    layout.addWidget(widget)
    return widget


def button(layout, value, func):
    widget = QPushButton(value)
    widget.clicked.connect(func)
    layout.addWidget(widget)
    return widget


def panel(layout, weight):
    frame = QFrame(objectName="card")
    box = QVBoxLayout(frame)
    box.setContentsMargins(16,14,16,14)
    box.setSpacing(9)
    layout.addWidget(frame, weight)
    return box


def timestamp(ms):
    minutes, seconds = divmod(ms // 1000, 60)
    return f"{minutes//60:02}:{minutes%60:02}:{seconds:02}.{ms%1000:03}"


class TimeField(QSpinBox):
    def __init__(self):
        super().__init__()
        self.setRange(0,2147483647)
        self.setSingleStep(100)
        self.setKeyboardTracking(False)
        self.setAlignment(Qt.AlignCenter)
        self.setToolTip("Heures:minutes:secondes.millisecondes • Pas de 0,1 seconde")
        self.setAccessibleName("Position dans la vidéo")

    def textFromValue(self, value):
        return timestamp(value)

    def valueFromText(self, text):
        h,m,s = text.replace(",",".").split(":")
        return (int(h)*60+int(m))*60000+round(float(s)*1000)

    def validate(self, text, pos):
        state = QValidator.Intermediate
        if re.fullmatch(r"\d{1,3}:[0-5]?\d:[0-5]?\d([.,]\d{1,3})?",text):
            if self.minimum()<=self.valueFromText(text)<=self.maximum():
                state = QValidator.Acceptable
        elif not re.fullmatch(r"[\d:.,]*",text):
            state = QValidator.Invalid
        return state,text,pos


class RangeBar(QWidget):
    moved = Signal(int,int)
    released = Signal(int)

    def __init__(self):
        super().__init__()
        self.setFixedHeight(28)
        self.setCursor(Qt.PointingHandCursor)
        self.total = 1
        self.bounds = (0,1)
        self.handle = None
        self.setToolTip("Déplace les poignées pour choisir le début et la fin.")

    def points(self):
        return [10+round(v*(self.width()-20)/self.total) for v in self.bounds]

    def paintEvent(self,event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor("#39465b"))
        p.drawRoundedRect(9,11,self.width()-18,6,3,3)
        a,b = self.points()
        p.setBrush(QColor("#62e1c2" if self.isEnabled() else "#65758c"))
        p.drawRoundedRect(a,11,max(1,b-a),6,3,3)
        for x in (a,b):
            p.drawRoundedRect(x-5,3,10,22,4,4)

    def mousePressEvent(self,event):
        if event.button()==Qt.LeftButton:
            a,b = self.points()
            self.handle = int(event.position().x()>(a+b)/2)
            self.mouseMoveEvent(event)

    def mouseMoveEvent(self,event):
        if self.handle is not None:
            value = round((event.position().x()-10)*self.total/(self.width()-20))
            self.moved.emit(self.handle,value)

    def mouseReleaseEvent(self,event):
        if self.handle is not None:
            self.mouseMoveEvent(event)
            index,self.handle = self.handle,None
            self.released.emit(index)


class Interval(QWidget):
    changed = Signal(int,int)
    seek = Signal(int)

    def __init__(self):
        super().__init__()
        box = QVBoxLayout(self)
        box.setContentsMargins(0,0,0,0)
        box.setSpacing(3)
        top = QHBoxLayout()
        box.addLayout(top)
        self.caption = label(top,"Intervalle","tag")
        top.addStretch()
        reset = button(top,"Tout",self.reset)
        reset.setStyleSheet("padding:2px 10px")
        reset.setToolTip("Revenir à la vidéo entière")
        self.bar = RangeBar()
        box.addWidget(self.bar)
        line = QHBoxLayout()
        box.addLayout(line)
        self.fields = [TimeField(),TimeField()]
        for i,field in enumerate(self.fields):
            label(line,["Début","Fin"][i],"hint")
            line.addWidget(field,1)
            field.valueChanged.connect(lambda value,k=i:self.edit(k,value))
            field.editingFinished.connect(lambda k=i:self.seek.emit(k))
        self.bar.moved.connect(self.edit)
        self.bar.released.connect(self.seek.emit)
        self.setEnabled(False)

    def configure(self,duration,fps,bounds):
        self.bar.total = max(1,round(duration*1000))
        self.step = min(self.bar.total,max(1,round(1000/fps)))
        a,b = bounds or (0,self.bar.total)
        a = min(a,self.bar.total-self.step)
        self.apply(a,min(max(a+self.step,b),self.bar.total))
        self.setEnabled(True)

    def apply(self,a,b):
        self.bar.bounds = (a,b)
        self.bar.update()
        for i,field in enumerate(self.fields):
            field.blockSignals(True)
            low,high = (0,b-self.step) if i==0 else (a+self.step,self.bar.total)
            field.setRange(low,high)
            field.setValue((a,b)[i])
            field.blockSignals(False)
        self.caption.setText("Durée   "+timestamp(b-a))

    def edit(self,index,value):
        a,b = self.bar.bounds
        if index:
            b = min(self.bar.total,max(value,a+self.step))
        else:
            a = max(0,min(value,b-self.step))
        self.apply(a,b)
        self.changed.emit(a,b)

    def reset(self):
        self.apply(0,self.bar.total)
        self.changed.emit(0,self.bar.total)
        self.seek.emit(0)



class Preview(QLabel):
    def setText(self, text):
        self.frame = None
        super().setText(text)

    def display(self, pix):
        self.frame = pix
        self.setPixmap(pix.scaled(max(1,self.width()-4),max(1,self.height()-4),
                                  Qt.KeepAspectRatio,Qt.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if getattr(self,"frame",None):
            self.display(self.frame)


class Studio(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("REAL Video Enhancer • Studio")
        self.setWindowIcon(QIcon(str(ROOT/"icons/logo-v2.ico")))
        self.setAcceptDrops(True)
        screen = self.screen().availableGeometry()
        self.resize(min(1120,screen.width()-40),min(790,screen.height()-55))
        self.running = False
        self.measuring = False
        self.pause_signal = None
        self.paused = False
        self.deferred_finish = None
        self.setStyleSheet(STYLE)
        self.source = self.folder = self.result = self.job = None
        self.cuda = None
        self.log = ""
        layout = QVBoxLayout(self)
        layout.setContentsMargins(20,16,20,16)
        layout.setSpacing(12)
        top = QHBoxLayout()
        layout.addLayout(top)
        label(top, "REAL Video Enhancer", "title")
        top.addStretch()
        self.gpu = label(top, "Détection CUDA…", "tag")
        button(top,"Mode avancé",self.advanced)
        body = QHBoxLayout()
        body.setSpacing(16)
        layout.addLayout(body,1)
        left = panel(body, 11)
        right_panel = panel(body, 10)
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        scroll.setMinimumWidth(405)
        settings = QWidget(objectName="settings")
        right = QVBoxLayout(settings)
        right.setContentsMargins(0,0,10,0)
        right.setSpacing(10)
        scroll.setWidget(settings)
        right_panel.addWidget(scroll)
        label(left,"01    VIDÉOS SOURCES","tag")
        self.image = Preview("Dépose tes vidéos ici\nou sélectionne des fichiers",objectName="image")
        left.addWidget(self.image)
        self.image.setAlignment(Qt.AlignCenter)
        self.image.setMinimumSize(360,118)
        self.image.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Ignored)
        left.setStretchFactor(self.image,1)
        self.name = label(left,"Aucun fichier sélectionné")
        self.details = label(left,"MP4, MKV, MOV, AVI, WebM…","hint")
        self.interval = Interval()
        self.interval.changed.connect(self.save_bounds)
        self.interval.seek.connect(self.preview_frame)
        self.frame_job = None
        left.addWidget(self.interval)
        self.queue = QListWidget()
        self.queue.setMinimumHeight(76)
        self.queue.setMaximumHeight(145)
        self.queue.setTextElideMode(Qt.ElideMiddle)
        self.queue.setAcceptDrops(False)
        self.queue.currentRowChanged.connect(self.preview)
        left.addWidget(self.queue)
        actions = QHBoxLayout()
        left.addLayout(actions)
        self.pick = button(actions,"Ajouter des vidéos…",self.choose)
        self.remove = button(actions,"Retirer",self.remove_current)
        self.clear = button(actions,"Vider",self.clear_all)
        heading = QHBoxLayout()
        right.addLayout(heading)
        label(heading,"02    TRAITEMENT","tag")
        heading.addStretch()
        button(heading,"Guide des modèles",self.guide).setObjectName("link")
        self.mode = QComboBox()
        self.mode.addItems(["Express   ·   Netteté légère sans IA",
                            "Équilibré   ·   IA optimisée", "Qualité maximale   ·   IA classique"])
        self.mode.setCurrentIndex(BALANCED)
        right.addWidget(self.mode)
        self.model = QComboBox()
        self.model.addItem("Auto   ·   Un choix par vidéo", AUTO)
        for key, (_, title, desc) in MODELS.items():
            self.model.addItem(key+"   "+title, key)
            self.model.setItemData(self.model.count()-1, desc, Qt.ToolTipRole)
        right.addWidget(self.model)
        self.advice = label(right, AUTO_TEXT, "note")
        self.advice.setWordWrap(True)
        self.advice.setMinimumHeight(78)
        self.advice.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)

        label(right,"03    SORTIE MKV","tag")
        grid = QGridLayout()
        right.addLayout(grid)
        grid.setHorizontalSpacing(12)
        grid.setVerticalSpacing(6)
        self.resolution = self.combo(grid,0,"Résolution",["Full HD  ·  1080p","Ultra HD  ·  4K","Taille d’origine","HD  ·  720p","QHD  ·  1440p"])
        self.codec = self.combo(grid,1,"Encodage",["HEVC  ·  H.265","AVC  ·  H.264"])
        self.quality = self.combo(grid,2,"Qualité",["Élevée  ·  18","Maximale  ·  15","Compacte  ·  23"])
        self.speed = self.combo(grid,3,"Vitesse d’encodage",["Équilibrée","Rapide","Soignée"])
        self.speed.setToolTip("Rapide réduit le temps d’encodage. Soignée privilégie la compression. Le calcul IA reste identique.")
        self.quality.setToolTip("Une valeur plus basse conserve plus de détails et augmente généralement la taille du fichier.")
        self.codec.setToolTip("HEVC privilégie la compression. AVC est plus largement compatible.")
        self.output_info = label(right,"","hint")
        self.output_info.setWordWrap(True)
        self.output_info.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        right.addSpacing(3)
        label(right,"04    OPTIONS DE LA FILE","tag")
        self.short = QCheckBox("Essai de 5 s au début de la sélection")
        right.addWidget(self.short)
        self.trash = QCheckBox("Supprimer l’original après amélioration")
        right.addWidget(self.trash)
        self.trash_hint = label(right,"","hint")
        self.trash_hint.setWordWrap(True)
        self.trash_hint.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        right.addStretch()
        self.status = label(layout,"Ajoute une vidéo ou dépose plusieurs fichiers dans la file.","hint")
        self.status.setWordWrap(True)
        self.status.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Preferred)
        self.progress = QProgressBar()
        self.progress.setTextVisible(False)
        self.progress.setValue(0)
        layout.addWidget(self.progress)
        footer = QHBoxLayout()
        layout.addLayout(footer)
        self.dest = button(footer,"Sortie : à côté de la source",self.destination)
        footer.addStretch()
        self.open = button(footer,"Voir le résultat",self.reveal)
        self.open.hide()
        self.pause = button(footer,"Pause",self.toggle_pause)
        self.pause.setToolTip("Suspend le rendu IA et la file. La préparation ou la vérification en cours peut se terminer.")
        self.pause.hide()
        self.stop = button(footer,"Annuler",self.cancel)
        self.stop.hide()
        self.estimate = button(footer,"Estimer la durée",lambda: self.start(measure=True))
        self.estimate.setToolTip("Chronométrer un extrait temporaire de la vidéo sélectionnée, sans publier de fichier.")
        self.go = button(footer,"Améliorer la vidéo",self.start)
        self.go.setObjectName("go")
        self.go.setEnabled(False)
        self.controls = [self.mode,self.estimate,self.queue,self.remove,self.clear,self.pick,self.dest,self.model,self.resolution,self.codec,self.quality,self.speed,self.short,self.trash]
        self.scan = None
        self.scan_timer = QTimer(self)
        self.scan_timer.setSingleShot(True)
        self.scan_timer.timeout.connect(self.scan_next)
        self.mode.currentIndexChanged.connect(self.settings_changed)
        self.model.currentIndexChanged.connect(self.settings_changed)
        for setting in (self.speed,self.quality,self.codec):
            setting.currentIndexChanged.connect(self.clear_estimate)
        self.short.toggled.connect(self.clear_estimate)
        self.resolution.currentIndexChanged.connect(self.settings_changed)
        self.short.toggled.connect(self.trash_state)
        self.trash.toggled.connect(self.trash_state)
        self.settings_changed()
        self.detect = QProcess(self)
        self.detect.finished.connect(self.detected)
        self.detect.start(str(PY),["-B","-c","import torch; print(torch.cuda.get_device_name(0) if torch.cuda.is_available() else '')"])

    def combo(self, grid, index, title, values):
        row, col = divmod(index,2)
        caption = QLabel(title, objectName="hint")
        grid.addWidget(caption,row*2,col)
        combo = QComboBox()
        combo.addItems(values)
        combo.setSizePolicy(QSizePolicy.Ignored,QSizePolicy.Fixed)
        grid.addWidget(combo,row*2+1,col)
        grid.setColumnStretch(col,1)
        return combo

    def guide(self):
        dialog = QDialog(self)
        dialog.setWindowTitle("Quel modèle choisir ?")
        box = QVBoxLayout(dialog)
        box.setContentsMargins(24,22,24,22)
        box.setSpacing(12)
        label(box,"Quel modèle choisir ?", "title")
        for key, heading, desc in [(AUTO,"Analyse par vidéo",AUTO_TEXT)] + [
                (key, title, desc) for key, (_, title, desc) in MODELS.items()]:
            label(box,key+"    ·    "+heading, "tag")
            text = label(box,desc)
            text.setWordWrap(True)
            text.setFixedWidth(525)
        tip = label(box,"×2 et ×4 indiquent le calcul interne. La résolution choisie fixe la taille finale. "
                    "Pour comparer deux modèles, sélectionne un passage détaillé et coche l’essai de 5 s.", "note")
        tip.setWordWrap(True)
        tip.setFixedWidth(525)
        button(box,"Fermer",dialog.accept)
        dialog.exec()

    def trash_state(self):
        count = sum(not it.data(RECYCLED) and not it.data(Qt.UserRole+2) for it in self.items())
        allowed = not self.short.isChecked() and count > 0
        if not allowed:
            self.trash.setChecked(False)
        self.trash.setEnabled(allowed and not self.running)
        if self.trash.isChecked():
            hint = f"Après vérification, le MKV reprend le nom de la source et l’original va à la Corbeille. Vidéos entières concernées : {count}."
        elif self.queue.count() and all(it.data(RECYCLED) for it in self.items()):
            hint = "Les originaux sont dans la Corbeille Windows."
        elif self.short.isChecked() or (self.queue.count() and not count):
            hint = "Les essais et les extraits conservent toujours l’original."
        else:
            hint = "Option désactivée par défaut. Seuls les originaux des vidéos entières vérifiées iront à la Corbeille Windows."
        self.trash_hint.setText(hint)
        self.trash_hint.setStyleSheet("color:#f4c38b" if self.trash.isChecked() else "")

    def items(self):
        return (self.queue.item(i) for i in range(self.queue.count()))

    def target_size(self, dims):
        return SIZES[self.resolution.currentIndex()] or tuple(v+v%2 for v in dims)

    def express(self):
        return self.mode.currentIndex() == EXPRESS

    def choice(self, item):
        if self.express():
            return "Express", "Accentuation légère avec FFmpeg, sans calcul IA."
        key = self.model.currentData()
        if key != AUTO:
            return key, MODELS[key][2]
        info = item.data(ANALYSIS)
        if info is None:
            return None, "Analyse locale en attente…"
        dims = info.get("width",0), info.get("height",0)
        if self.mode.currentIndex()==BALANCED and min(dims)>=720:
            return PROTEUS, "OpenProteus ×2 limite le coût du calcul sur les sources HD."
        return recommend(info,self.target_size(dims))

    def gain_warning(self, item):
        info = item.data(ANALYSIS)
        if not info or item.data(RECYCLED):
            return ""
        return low_gain(info, self.target_size((info["width"], info["height"])))

    def show_choice(self):
        item = self.queue.currentItem()
        if self.express():
            message = "Légère accentuation des contours et encodage " + (
                "NVIDIA NVENC." if self.cuda else "FFmpeg.") + " Aucun modèle IA."
        elif self.model.currentData() != AUTO:
            message = MODELS[self.model.currentData()][2]
        elif not item:
            message = AUTO_TEXT
        else:
            key, reason = self.choice(item)
            info = item.data(ANALYSIS) or {}
            n = info.get("count",0)
            prefix = ("1 image analysée" if n==1 else f"{n} images analysées") if n else "Métadonnées seules"
            message = f"{key}   ·   {prefix}\n{reason}" if key else reason
        warning = self.gain_warning(item) if item else ""
        if warning:
            message = f"Gain probablement faible   ·   {self.choice(item)[0]}\n{warning}"
        elif item and not item.data(RECYCLED) and not self.express():
            info = item.data(ANALYSIS) or {}
            if info.get("width"):
                dims = info["width"], info["height"]
                if any(t<=d for t,d in zip(self.target_size(dims),dims)):
                    message = (f"{self.choice(item)[0]}   ·   Aucun agrandissement nécessaire.\n"
                               "L’IA peut restaurer les détails, mais le calcul reste coûteux. "
                               "Essaie Express pour un traitement rapide.")
        self.advice.setStyleSheet("color:#f4c38b" if warning else "")
        self.advice.setText(message)
        size = SIZES[self.resolution.currentIndex()]
        text = f"{size[0]} × {size[1]}" if size else "Taille d’origine"
        self.output_info.setText(text+"   ·   Proportions et fréquence conservées")

    def clear_estimate(self):
        if self.status.text().startswith("Estimation"):
            self.status.setText("Réglages modifiés   •   Relance l’estimation pour cette sélection.")

    def settings_changed(self):
        self.clear_estimate()
        for item in self.items():
            self.waiting_label(item)
        self.refresh()
        self.scan_timer.start(0)

    def waiting_label(self, item):
        if item.data(Qt.UserRole+1) or item.data(RECYCLED):
            return
        model, reason = self.choice(item)
        bounds = item.data(Qt.UserRole+2)
        clip = "   ·   Extrait" if bounds else ""
        path = item.data(Qt.UserRole)
        warning = self.gain_warning(item)
        title = "Analyse…" if item.data(ANALYSIS) is None else model
        if warning:
            title = "Gain faible ?   ·   "+title
            reason = warning+"\n"+reason
        item.setText(title+clip+"    •    "+path.name)
        interval = f"\n{timestamp(bounds[0])} – {timestamp(bounds[1])}" if bounds else ""
        item.setToolTip(str(path)+interval+"\n"+reason)

    def scan_next(self):
        if self.scan or self.running:
            return
        item = next((it for it in self.items() if not it.data(RECYCLED) and it.data(ANALYSIS) is None),None)
        if item is None:
            self.refresh()
            return
        bounds = item.data(Qt.UserRole+2)
        job = self.scan = QProcess(self)
        def done(code, *_):
            if self.scan is not job:
                return
            self.scan = None
            if isValid(item) and item.listWidget() and item.data(Qt.UserRole+2)==bounds:
                try:
                    info = json.loads(bytes(job.readAllStandardOutput())) if code==0 else {}
                except ValueError:
                    info = {}
                item.setData(ANALYSIS,info)
                if not self.running:
                    self.waiting_label(item)
            job.deleteLater()
            if not self.running:
                self.refresh()
                self.scan_timer.start(0)
        job.finished.connect(done)
        job.errorOccurred.connect(lambda err: done(1) if err==QProcess.FailedToStart else None)
        job.start(str(PY),["-B",WORKER,"analyze",str(item.data(Qt.UserRole)),json.dumps(bounds)])
        QTimer.singleShot(55000,job,job.kill)

    def detected(self, code, *_):
        name = bytes(self.detect.readAllStandardOutput()).decode(errors="replace").strip()
        self.cuda = bool(name and code == 0)
        self.gpu.setText(("CUDA   /   "+name.replace("NVIDIA GeForce ","")) if self.cuda else "Processeur   /   CUDA indisponible")
        self.refresh()

    def advanced(self):
        env = dict(os.environ, RVE_PYTHON=str(PY), RVE_FFMPEG=FF, PYTHONIOENCODING="utf-8")
        subprocess.Popen([str(PY),str(ROOT/"REAL-Video-Enhancer.py")],cwd=ROOT,
                         env=env,creationflags=subprocess.CREATE_NO_WINDOW)

    def choose(self):
        paths,_ = QFileDialog.getOpenFileNames(self,"Ajouter des vidéos","","Vidéos (*.mp4 *.mkv *.avi *.mov *.webm *.m4v *.ts *.m2ts *.mpg *.mpeg *.wmv);;Tous les fichiers (*)")
        self.add_files(paths)

    def dragEnterEvent(self, event):
        if not self.running and any(url.isLocalFile() for url in event.mimeData().urls()):
            event.acceptProposedAction()

    def dropEvent(self, event):
        if not self.running:
            self.add_files(url.toLocalFile() for url in event.mimeData().urls() if url.isLocalFile())
            event.acceptProposedAction()

    def refresh(self):
        active = [it for it in self.items() if not it.data(RECYCLED)]
        count = len(active)
        waiting = sum(it.data(ANALYSIS) is None for it in active)
        self.go.setText(f"Analyse…  {count-waiting}/{count}" if waiting else
                        f"Améliorer les {count} vidéos" if count>1 else "Améliorer la vidéo")
        ready = count>0 and not waiting and self.cuda is not None and not self.running
        self.go.setEnabled(ready)
        self.model.setVisible(not self.express())
        current = self.queue.currentItem()
        self.estimate.setEnabled(bool(ready and current and not current.data(RECYCLED) and self.source))
        self.remove.setEnabled(self.queue.count()>0 and not self.running)
        self.clear.setEnabled(self.queue.count()>0 and not self.running)
        self.show_choice()
        self.trash_state()

    def add_files(self, paths):
        known = {self.queue.item(i).data(Qt.UserRole) for i in range(self.queue.count())}
        first = self.queue.count()
        for value in paths:
            path = Path(value).absolute()
            if path in known or not path.is_file():
                continue
            known.add(path)
            item = QListWidgetItem("En attente    •    "+path.name)
            item.setData(Qt.UserRole,path)
            item.setToolTip(str(path))
            self.queue.addItem(item)
            self.waiting_label(item)
        if self.queue.count()>first:
            self.queue.setCurrentRow(first)
            self.scan_timer.start(0)
        self.refresh()

    def clear_all(self):
        self.queue.clear()
        self.interval.setEnabled(False)
        self.stop_frame()
        self.source = None
        self.open.hide()
        self.image.setText("Dépose tes vidéos ici")
        self.name.setText("Aucun fichier sélectionné")
        self.name.setToolTip("")
        self.details.clear()
        self.status.setText("File vide")
        self.progress.setValue(0)
        self.refresh()

    def remove_current(self):
        self.queue.takeItem(self.queue.currentRow())
        if self.queue.count():
            self.preview(self.queue.currentRow())
            self.refresh()
        else:
            self.clear_all()

    def preview(self,row):
        if row<0 or self.running:
            return
        item = self.queue.item(row)
        self.result = item.data(Qt.UserRole+1)
        if item.data(RECYCLED):
            self.load(self.result)
            self.interval.setEnabled(False)
            self.name.setText("Résultat   ·   Original dans la Corbeille")
        else:
            self.load(item.data(Qt.UserRole))
        self.refresh()
        self.open.setVisible(bool(self.result))
        if self.result:
            self.status.setText("Résultat   •   "+self.result.name)

    def save_bounds(self,a,b):
        item = self.queue.currentItem()
        if not item or self.running:
            return
        entire = (a,b)==(0,self.interval.bar.total)
        item.setData(Qt.UserRole+2,None if entire else (a,b))
        item.setData(Qt.UserRole+1,None)
        item.setData(ANALYSIS,None)
        self.waiting_label(item)
        self.refresh()
        self.scan_timer.start(400)
        self.open.hide()
        self.status.setText("Vidéo entière" if entire else "Seul cet intervalle sera exporté pour la vidéo sélectionnée.")

    def stop_frame(self):
        if self.frame_job is not None:
            job,self.frame_job = self.frame_job,None
            job.kill()
            job.waitForFinished(1000)

    def preview_frame(self,index):
        if not self.source or self.running:
            return
        self.stop_frame()
        a,b = self.interval.bar.bounds
        offset = a/1000 if index==0 else max(a/1000,b/1000-1/self.fps)
        job = self.frame_job = QProcess(self)
        def done(*_):
            if not isValid(job) or not isValid(self.image):
                return
            if self.frame_job is job:
                self.frame_job = None
                pix = QPixmap()
                if pix.loadFromData(bytes(job.readAllStandardOutput())):
                    self.image.display(pix)
                else:
                    self.image.setText("Aperçu indisponible")
            job.deleteLater()
        job.finished.connect(done)
        job.start(FF,["-v","error","-nostdin","-ss",str(offset),"-i",str(self.source),
                      "-frames:v","1","-vf","scale=720:405:force_original_aspect_ratio=decrease",
                      "-f","image2pipe","-vcodec","png","-"])
        QTimer.singleShot(10000,job,job.kill)

    def load(self, path):
        self.stop_frame()
        self.interval.setEnabled(False)
        try:
            w,h,fps,duration,codec = inspect_video(path)
            if fps<=0 or duration<=0:
                raise ValueError()
        except Exception:
            self.source = None
            self.image.setText("Aperçu indisponible")
            self.name.setText(path.name[:42])
            self.details.clear()
            self.status.setText("Source illisible   •   Ce fichier sera ignoré.")
            return False
        self.source,self.duration,self.fps = path,duration,fps
        self.dims = (w,h)
        self.interval.configure(duration,fps,self.queue.currentItem().data(Qt.UserRole+2))
        self.interval.setEnabled(not self.running)
        self.name.setText(self.name.fontMetrics().elidedText(path.name,Qt.ElideMiddle,390))
        self.name.setToolTip(str(path))
        self.details.setText(f"{w} × {h}    •    {fps:.2f} i/s    •    {int(duration)//60}:{int(duration)%60:02}    •    {codec.upper()}")
        self.image.setText("Aperçu indisponible")
        if self.running:
            self.image.setText("Traitement en cours…")
        else:
            self.preview_frame(0)
        self.status.setText("Prêt   •   Proportions et fréquence d’origine conservées")
        self.progress.setValue(0)
        self.open.hide()
        return True

    def destination(self):
        folder = QFileDialog.getExistingDirectory(self,"Dossier de sortie")
        if folder:
            self.folder = Path(folder)
            self.dest.setText("Sortie : "+self.dest.fontMetrics().elidedText(folder,Qt.ElideMiddle,260))
            self.dest.setToolTip(folder)

    def reveal(self):
        subprocess.Popen(["explorer.exe","/select,",str(self.result)])

    def review_gain(self, rows):
        if self.short.isChecked():
            return rows
        flagged = {i: self.gain_warning(self.queue.item(i)) for i in rows}
        flagged = {i: reason for i, reason in flagged.items() if reason}
        if not flagged:
            return rows
        others = [i for i in rows if i not in flagged]
        prompt = QMessageBox(self)
        prompt.setTextFormat(Qt.PlainText)
        prompt.setWindowTitle("Vérifier la file")
        prompt.setText("Le gain de qualité semble faible pour " +
                       ("cette vidéo." if len(flagged)==1 else f"{len(flagged)} vidéos."))
        details = [f"{self.queue.item(i).data(Qt.UserRole)}\n{reason}" for i, reason in flagged.items()]
        prompt.setDetailedText("\n\n".join(details))
        names = [self.queue.item(i).data(Qt.UserRole).name for i in flagged]
        preview = "\n".join(names[:4])
        if len(names)>4:
            preview += f"\n… et {len(names)-4} autres"
        prompt.setInformativeText(preview+"\n\nLa sortie ne nécessite aucun agrandissement. "
            "Les images examinées semblent déjà nettes. Un réencodage peut perdre des détails. "
            "En cas de doute, essaie 5 secondes.")
        back = prompt.addButton("Retour", QMessageBox.RejectRole)
        skip = prompt.addButton(f"Traiter les autres ({len(others)})", QMessageBox.ActionRole) if others else None
        force = prompt.addButton("Tout convertir" if others else "Convertir quand même", QMessageBox.AcceptRole)
        prompt.setDefaultButton(back)
        prompt.setEscapeButton(back)
        prompt.exec()
        if prompt.clickedButton()==force:
            return rows
        if skip is not None and prompt.clickedButton()==skip:
            return others
        return []

    def start(self, checked=False, *, measure=False):
        rows = [i for i in range(self.queue.count()) if not self.queue.item(i).data(RECYCLED)]
        if measure:
            rows = [self.queue.currentRow()] if self.queue.currentRow() in rows else []
        if not rows or self.running or any(self.queue.item(i).data(ANALYSIS) is None for i in rows):
            return
        count = len(rows)
        if not measure:
            rows = self.review_gain(rows)
        if not rows:
            return
        self.skipped = count-len(rows)
        for row in rows:
            key, _ = self.choice(self.queue.item(row))
            if not key:
                return
            if self.express():
                continue
            model = ROOT/"models"/MODELS[key][0]
            if not model.is_file():
                QMessageBox.warning(self,"Modèle absent",str(model))
                return
        if not self.cuda and not self.express() and not self.short.isChecked() and not measure:
            if QMessageBox.question(self,"CUDA indisponible","Le rendu sur processeur peut être très long. Continuer ?") != QMessageBox.Yes:
                return
        self.to_recycle = {}
        if not measure and self.trash.isChecked() and not self.short.isChecked():
            for row in rows:
                it = self.queue.item(row)
                if not it.data(Qt.UserRole+2):
                    try:
                        self.to_recycle[row] = signature(it.data(Qt.UserRole))
                    except OSError:
                        pass
            if self.to_recycle:
                ask = QMessageBox(self)
                ask.setWindowTitle("Confirmer la mise à la Corbeille")
                ask.setIcon(QMessageBox.Warning)
                count = len(self.to_recycle)
                files = "l’original" if count==1 else f"les {count} originaux"
                ask.setText(f"Envoyer {files} à la Corbeille après vérification ?")
                ask.setInformativeText("Studio vérifiera la durée, le nombre d’images et les pistes audio et de sous-titres. "
                        "Le rendu reprendra le nom de la source au format MKV. Si un autre fichier porte déjà ce nom, Studio gardera l’original et le suffixe RVE. "
                        "Les extraits et les fichiers en échec seront conservés. "
                        "Arrêter la file ne restaure pas les originaux déjà déplacés.")
                ask.setDetailedText("\n".join(str(self.queue.item(i).data(Qt.UserRole)) for i in self.to_recycle))
                confirm = ask.addButton("Confirmer et lancer",QMessageBox.AcceptRole)
                back = ask.addButton("Retour",QMessageBox.RejectRole)
                ask.setDefaultButton(back)
                ask.exec()
                if ask.clickedButton()!=confirm:
                    return
        try:
            self.pause_signal = SharedMemory(create=True,size=1)
            self.pause_signal.buf[0] = 0
        except OSError as exc:
            QMessageBox.warning(self,"Pause indisponible",str(exc))
            return
        self.running = True
        self.measuring = measure
        if measure:
            item = self.queue.currentItem()
            self.previous_item = (item.text(),item.toolTip(),item.data(Qt.UserRole+1))
            self.estimate_text = ""
        self.go.hide()
        self.estimate.hide()
        self.pause.setText("Pause")
        self.pause.setEnabled(True)
        self.pause.setVisible(not measure)
        self.pending = deque(rows)
        self.recycled = 0
        self.name_conflicts = 0
        self.trash_requested = not measure and self.trash.isChecked()
        self.total = len(self.pending)
        self.success = self.failures = 0
        self.cancelled = False
        for row in self.pending:
            item = self.queue.item(row)
            path = item.data(Qt.UserRole)
            item.setData(Qt.UserRole+1,None)
            self.waiting_label(item)
        for widget in self.controls+[self.go]:
            widget.setEnabled(False)
        self.stop.setText("Arrêter la file" if self.total>1 else "Annuler")
        self.stop.show()
        self.open.hide()
        self.next_video()

    def next_video(self):
        if self.cancelled or not self.pending:
            self.running = False
            self.pause_signal.close()
            self.pause_signal = None
            self.pause.hide()
            self.go.show()
            self.estimate.show()
            for widget in self.controls:
                widget.setEnabled(True)
            if self.measuring:
                self.measuring = False
                text,tip,result = self.previous_item
                self.item.setText(text)
                self.item.setToolTip(tip)
                self.item.setData(Qt.UserRole+1,result)
                self.stop.hide()
                self.preview(self.queue.currentRow())
                self.progress.setRange(0,100)
                self.progress.setValue(0)
                self.status.setText("Estimation annulée" if self.cancelled else self.estimate_text)
                return
            self.trash.setChecked(False)
            self.refresh()
            if self.queue.currentItem().data(RECYCLED):
                self.load(self.result)
                self.interval.setEnabled(False)
                self.name.setText("Résultat   ·   Original dans la Corbeille")
            else:
                self.interval.setEnabled(self.source is not None)
                self.preview_frame(0)
            self.stop.hide()
            prefix = "Arrêté" if self.cancelled else "Terminé"
            summary = f"{prefix}   •   Rendus réussis : {self.success}/{self.total}   •   Échecs : {self.failures}"
            if self.skipped:
                summary += f"   •   Vidéos ignorées : {self.skipped}"
            if self.trash_requested:
                summary += f"   •   Corbeille : {self.recycled}   •   Originaux conservés : {self.total-self.recycled}"
                if self.name_conflicts:
                    summary += f"   •   Noms non repris : {self.name_conflicts}"
            self.status.setText(summary)
            self.progress.setRange(0,100)
            self.progress.setValue(round(100*(self.success+self.failures)/self.total))
            self.open.setVisible(bool(self.result))
            return
        row = self.pending.popleft()
        self.pause.setEnabled(True)
        self.queue.setCurrentRow(row)
        self.item = self.queue.item(row)
        self.queue.scrollToItem(self.item)
        self.index = f"{self.total-len(self.pending)}/{self.total}    •    "
        self.show_choice()
        self.model_key, _ = self.choice(self.item)
        self.source_id = self.to_recycle.get(row)
        self.verifying = False
        path = self.item.data(Qt.UserRole)
        self.result = None
        self.item.setText(self.index+"En cours    •    "+path.name)
        if not self.load(path):
            self.record_error("Source illisible ou introuvable")
            return
        self.item.setText(self.index+self.model_key+"    •    "+path.name)
        folder = self.folder or self.source.parent
        a,b = self.interval.bar.bounds
        if self.short.isChecked():
            b = min(b,a+5000)
        if self.measuring:
            self.full_seconds = (b-a)/1000
            sample = 10 if self.express() else (18 if self.cuda else 5)/self.fps
            b = min(b,a+max(1,round(sample*1000)))
            self.sample_start = monotonic()
            self.status.setText("Estimation en cours…")
        self.expected = (b-a)/1000
        self.extract = (a,b)!=(0,self.interval.bar.total)
        self.target = self.target_size(self.dims)
        w,h = self.target
        stem = self.source.stem + f" - RVE {h}p" + (" - essai" if self.short.isChecked() else "")
        if self.item.data(Qt.UserRole+2):
            stem += " - "+(timestamp(a)+"_"+timestamp(b)).replace(":","-")
        self.result = folder/(stem+".mkv")
        n=1
        while self.result.exists():
            n+=1
            self.result = folder/f"{stem} ({n}).mkv"
        try:
            self.temp = tempfile.TemporaryDirectory(dir=None if self.measuring else folder,prefix=".rve-")
        except OSError as exc:
            self.record_error(str(exc))
            return
        tmp = Path(self.temp.name)
        self.part = tmp/"render.mkv"
        filt = FHD_FILTER.replace("1920",str(w)).replace("1080",str(h))
        q = [18,15,23][self.quality.currentIndex()]
        avc = self.codec.currentIndex()==1
        speed = self.speed.currentIndex()
        if self.cuda:
            preset = ["p4","p2","p6"][speed]
            codec = ("h264" if avc else "hevc")+f"_nvenc -preset {preset} -rc vbr -cq {q} -b:v 0"
        else:
            preset = ["medium","veryfast","slow"][speed]
            codec = ("libx264" if avc else "libx265")+f" -preset {preset} -crf {q}"
        if self.express():
            # Direct encode. No intermediate 4K frames or AI model loading.
            args = ["-hide_banner","-nostdin","-v","error","-nostats","-progress","pipe:1"]
            if self.extract:
                args += ["-ss",str(a/1000)]
            args += ["-i",str(self.source)]
            if self.extract:
                args += ["-t",str(self.expected)]
            args += ["-map","0:V:0","-map","0:a?","-map","0:s?",
                     "-vf",filt+",unsharp=5:5:0.35:5:5:0","-c:v",*codec.split(),
                     "-pix_fmt","yuv420p","-c:a","flac" if self.extract else "copy","-c:s","copy"]
            if self.extract or self.fps < 10:
                args += ["-bf","0"]
            self.extract = False
            self.log = ""
            self.status.setText(self.index+"Express   •   Encodage…")
            self.progress.setRange(0,100)
            self.progress.setValue(0)
            self.prepare_job()
            self.job.start(FF,args+[str(self.part)])
            return
        model = ROOT/"models"/MODELS[self.model_key][0]
        encoder = f" -vf {filt} -c:v {codec} -pix_fmt yuv420p -c:a copy -c:s copy "
        # With make_zero, reordered frames can shift the MKV duration by
        # several tenths of a second on very low frame rate sources.
        if self.extract or self.fps < 10:
            encoder += " -bf 0 "
        args = ["-B","-u",str(ROOT/"backend/rve-backend.py"),"-i",str(self.source),"-o",str(self.part),
                "-b","pytorch","--device","cuda" if self.cuda else "cpu","--precision","float16" if self.cuda else "float32",
                "--upscale_model",str(model),"--tilesize","256","--ffmpeg_path",FF,
                "--pause_shared_memory_id",self.pause_signal.name,
                "--cwd",str(tmp),"--custom_encoder",encoder]
        self.render_args = args

        self.log = ""
        self.status.setText(self.index+"Chargement du modèle…")
        self.progress.setRange(0,0)
        self.prepare_job()
        self.job.setWorkingDirectory(str(tmp))
        if self.extract:
            self.status.setText(self.index+"Préparation de l’extrait…")
            clip = str(tmp/"clip.mkv")
            args[args.index("-i")+1] = clip
            self.job.start(FF,["-v","error","-nostdin","-ss",str(a/1000),"-i",str(self.source),"-t",str(self.expected),
                "-map","0:V:0","-map","0:a?","-map","0:s?","-c:v","libx264",
                "-preset","ultrafast","-crf","0","-c:a","flac","-c:s","copy",clip])
        else:
            self.job.start(str(PY),args)

    def prepare_job(self):
        self.job = QProcess(self)
        env = QProcessEnvironment.systemEnvironment()
        env.insert("PYTHONIOENCODING","utf-8")
        env.insert("RVE_STUDIO_COMPACT", "1" if self.mode.currentIndex()==BALANCED else "0")
        env.insert("RVE_STUDIO_SAMPLE", "1" if self.measuring else "0")
        self.job.setProcessEnvironment(env)
        self.job.setProcessChannelMode(QProcess.MergedChannels)
        self.job.readyReadStandardOutput.connect(self.read)
        self.job.finished.connect(self.finish)
        self.job.errorOccurred.connect(self.process_error)

    def process_error(self,error):
        if error == QProcess.FailedToStart:
            self.log = self.job.errorString()
            self.finish(1)

    def read(self):
        self.log = (self.log+bytes(self.job.readAllStandardOutput()).decode(errors="replace"))[-16000:]
        if self.express() and not self.verifying:
            updates = re.findall(r"out_time_us=(\d+)\s+.*?speed=\s*([\d.]+)x",self.log,re.S)
            if updates and not self.paused:
                seconds,ratio = updates[-1]
                seconds,ratio = int(seconds)/1e6,float(ratio)
                pct = min(99,int(100*seconds/self.expected))
                self.progress.setValue(pct)
                eta = timestamp(int(1000*max(0,self.expected-seconds)/max(.001,ratio)))[:8]
                title = "Estimation" if self.measuring else "Express"
                self.status.setText(self.index+f"{title}   {pct} %   •   {ratio*self.fps:.1f} i/s   •   Reste ≈ {eta}")
            return
        hits = re.findall(r"FPS: (\S+) Current Frame: (\d+) ETA: (\S+)",self.log)
        if hits and not self.paused:
            speed,frame,eta = hits[-1]
            pct = min(99,int(100*int(frame)/(self.fps*self.expected)))
            self.progress.setRange(0,100)
            self.progress.setValue(pct)
            title = "Estimation" if self.measuring else "Rendu"
            self.status.setText(self.index+f"{title}   {pct} %     •     {speed} i/s     •     Temps restant estimé   {eta}")

    def record_error(self, reason):
        self.pause.setEnabled(False)
        if self.measuring:
            self.estimate_text = "Estimation impossible   •   "+reason.splitlines()[0]
        self.failures += 1
        self.result = None
        path = self.item.data(Qt.UserRole)
        self.item.setText("Échec    •    "+path.name)
        self.item.setToolTip(str(path)+"\n"+reason[-900:])
        QTimer.singleShot(0,self.next_video)

    def toggle_pause(self):
        if not self.running or self.cancelled or not self.job:
            return
        if self.express() and not self.verifying and self.job.processId():
            try:
                process = psutil.Process(self.job.processId())
                if self.paused:
                    process.resume()
                else:
                    process.suspend()
            except psutil.Error:
                self.status.setText("Pause indisponible pour ce rendu.")
                return
        self.paused = not self.paused
        self.pause_signal.buf[0] = int(self.paused)
        self.pause.setText("Reprendre" if self.paused else "Pause")
        if self.paused:
            self.previous_status = self.status.text()
            if self.extract or self.verifying:
                message = "File en pause   •   Fin de l’étape en cours…"
            else:
                message = "En pause   •   Clique sur Reprendre pour continuer"
            self.status.setText(self.index+message)
        else:
            self.status.setText(self.previous_status)
            self.continue_finish()

    def continue_finish(self):
        if self.deferred_finish is not None:
            code, self.deferred_finish = self.deferred_finish, None
            self.finish(code)

    def cancel(self):
        self.cancelled=True
        self.paused=False
        self.pause.setEnabled(False)
        if self.deferred_finish is not None:
            self.continue_finish()
            return
        if not self.job or not self.job.processId():
            return
        try:
            proc=psutil.Process(self.job.processId())
            children=proc.children(recursive=True)
            self.job.kill()
            for child in children:
                try:
                    child.kill()
                except psutil.Error:
                    pass
        except psutil.Error:
            self.job.kill()

    def publish_verified(self):
        source = self.source
        name = source.name if source.suffix.lower()==".mkv" else source.stem+".mkv"
        target = self.result.with_name(name)
        same_path = target == source

        # Windows rename refuses to overwrite an existing destination, even
        # if it appeared during verification. Never use replace() here.
        def claim_name():
            if signature(self.result) != self.result_id:
                raise OSError("Le rendu a changé depuis la vérification.")
            self.result.rename(target)
            self.result = target

        if not same_path:
            try:
                claim_name()
            except OSError as exc:
                self.name_conflicts += 1
                self.log = str(exc)
                return "Nom déjà pris ou indisponible · Original conservé"
        # For an in-place MKV, keep the verified RVE file on disk until the
        # original has been successfully recycled under its original name.
        try:
            recycle(source,self.result,self.source_id,self.result_id)
        except Exception as exc:
            self.log = str(exc)
            if same_path:
                self.name_conflicts += 1
            return "Original conservé (Corbeille inaccessible ou fichier modifié)"
        self.item.setData(RECYCLED,True)
        self.recycled += 1
        if same_path:
            try:
                claim_name()
            except OSError as exc:
                self.name_conflicts += 1
                self.log = str(exc)
                return "Suffixe RVE conservé · Original à la Corbeille"
        return "Nom repris · Original à la Corbeille"

    def finish(self,code,exit_status=QProcess.NormalExit):
        self.read()
        if exit_status != QProcess.NormalExit:
            code = 1
        # A short render or a non-IA step can finish while the queue is paused.
        # Wait before publishing, recycling or starting another process.
        if self.paused:
            self.deferred_finish = code
            self.status.setText(self.index+"En pause   •   Étape terminée, en attente de reprise")
            return
        if self.extract and not code and not self.cancelled:
            self.extract = False
            self.status.setText(self.index+"Chargement du modèle…")
            self.job.start(str(PY),self.render_args)
            return
        if self.verifying:
            self.job.deleteLater()
            self.job = None
            note = "Original conservé"
            if self.cancelled:
                note += " (vérification arrêtée)"
            elif code or self.log.strip() != "verified":
                note += " (contrôle non concluant)"
            else:
                note = self.publish_verified()
            self.complete(note)
            return
        if self.job:
            self.job.deleteLater()
            self.job = None
        try:
            if self.cancelled:
                self.item.setText("Annulé    •    "+self.source.name)
                self.result = None
                QTimer.singleShot(0,self.next_video)
                return
            if code or not self.part.exists():
                raise RuntimeError("Le moteur de rendu a échoué.")
            w,h,_,duration,_ = inspect_video(self.part)
            if (w,h)!=self.target or duration<self.expected-max(.5,self.expected*.01):
                raise RuntimeError("Résolution ou durée inattendue.")
            if self.measuring:
                elapsed = monotonic()-self.sample_start
                speeds = re.findall(r"STUDIO_RATE=([\d.]+)",self.log)
                rate = float(speeds[-1]) if speeds else self.expected*self.fps/elapsed
                remaining = max(0,self.full_seconds-self.expected)
                estimate = elapsed + remaining*self.fps/max(rate,.001)
                clock = timestamp(max(1,round(estimate))*1000)[:8]
                self.estimate_text = (f"Estimation pour la sélection   ≈ {clock}   •   "
                                      f"{self.model_key}   •   {rate:.1f} i/s sur l’extrait")
                QTimer.singleShot(0,self.next_video)
                return
            self.part.rename(self.result)
            if (self.source_id and not self.short.isChecked() and not self.item.data(Qt.UserRole+2)
                    and (self.interval.bar.bounds == (0,self.interval.bar.total))):
                self.result_id = signature(self.result)
                self.status.setText(self.index+"Vérification des images et des pistes avant mise à la Corbeille…")
                self.progress.setRange(0,0)
                self.log = ""
                self.verifying = True
                self.prepare_job()
                self.job.start(str(PY),["-B",WORKER,"verify",str(self.source),str(self.result)])
            else:
                self.complete("Original conservé" if self.trash_requested else "Terminé")
        except Exception as exc:
            self.record_error(str(exc)+"\n"+self.log[-700:])
        finally:
            try:
                self.temp.cleanup()
            except OSError:
                self.status.setText(self.status.text()+"   •   Fichiers temporaires dans "+self.temp.name)

    def complete(self,note):
        self.pause.setEnabled(False)
        self.success += 1
        self.item.setText(note+"   ·   "+self.model_key+"    •    "+self.source.name)
        details = self.log[-600:] if self.verifying and not self.item.data(RECYCLED) else ""
        self.item.setToolTip(str(self.result)+"\n"+note+"\n"+details)
        self.item.setData(Qt.UserRole+1,self.result)
        QTimer.singleShot(0,self.next_video)

    def closeEvent(self,event):
        if self.running:
            event.ignore()
            self.status.setText("Annule le rendu avant de fermer la fenêtre.")
        else:
            self.stop_frame()
            self.scan_timer.stop()
            if self.scan:
                job,self.scan = self.scan,None
                job.kill()
                job.waitForFinished(1500)
        if self.detect.state()!=QProcess.NotRunning:
            self.detect.kill()
            self.detect.waitForFinished()


if __name__=="__main__":
    app=QApplication(sys.argv)
    if not FF or not PROBE:
        QMessageBox.critical(None,"FFmpeg manquant","Ajoute ffmpeg et ffprobe au PATH.")
        sys.exit(1)
    window=Studio()
    app.aboutToQuit.connect(window.stop_frame)
    window.show()
    sys.exit(app.exec())
