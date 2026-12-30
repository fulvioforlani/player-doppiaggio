# -*- coding: utf-8 -*-
"""Player Doppiaggio (28-12-26): apre un video straniero, lo doppia in italiano (trascrizione, traduzione, voce,
dizione), salva il file e lo fa partire. I motori del doppiaggio sono programmi a parte (config.json). Dal 29-12-26 guarda anche i video normali, con zoom, giro e qualità migliorata dalla scheda video.
Motore video: mpv (cartella mpv). Prima era VLC: copia in player.pyw.bak-29-12-26-vlc.
Uso: pythonw player.pyw [--guarda] [video]"""
import json, locale, math, os, re, shutil, subprocess, sys, threading, time
QUI = os.path.dirname(os.path.abspath(__file__)); os.environ["PATH"] = os.path.join(QUI, "mpv") + os.pathsep + os.environ["PATH"]
from PyQt6.QtCore import QEvent, QPoint, Qt, QTimer, pyqtSignal, QObject
from PyQt6.QtGui import QAction, QIcon, QKeySequence, QShortcut
from PyQt6.QtWidgets import (QApplication, QComboBox, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QMainWindow, QMenu, QMessageBox,
                             QProgressBar, QPushButton, QSlider, QStackedWidget, QVBoxLayout, QWidget)
import config, qualita, vivi
import mpv   # DOPO PyQt6: caricato prima, meta' degli avvii con la qualita' accesa dava immagini nere, bianche o scure (provato il 29-12-26)

HOME = os.path.expanduser("~"); MOTORI = {"film": config.leggi("motore_film"), "semplice": config.leggi("motore_semplice")}; GPU = config.leggi("gpu").replace("\\", "/")
USCITA = os.path.join(HOME, "Videos", "Doppiati"); INDICE = os.path.join(USCITA, ".indice.json"); USCITA_AUDIO = os.path.join(USCITA, ".uscita_audio.json"); QUALITA = os.path.join(USCITA, ".qualita.json"); BASH = r"C:\Program Files\Git\bin\bash.exe"
NOWIN = 0x08000000; ESTENSIONI = (".mp4", ".mkv", ".avi", ".mov", ".webm", ".m4v", ".wmv", ".flv", ".ts", ".mpg", ".mpeg")
PYTHON = os.path.join(os.path.dirname(sys.executable), "python.exe")


def orologio(s):
    s = max(0, int(s)); return "%d:%02d:%02d" % (s // 3600, s // 60 % 60, s % 60) if s >= 3600 else "%d:%02d" % (s // 60, s % 60)


def chiave(sorgente, voce, tipo="semplice"):
    if tipo == "film": voce += "|film"   # stesso video, tecnica diversa: due file diversi
    if sorgente.lower().startswith("https://"): return sorgente + "|" + voce
    st = os.stat(sorgente); return "%s|%d|%d|%s" % (os.path.abspath(sorgente).lower(), st.st_size, int(st.st_mtime), voce)


def leggi_indice():
    try: return json.load(open(INDICE, encoding="utf-8"))
    except (OSError, ValueError): return {}


def lega(p):
    """Mette il motore in un gruppo di Windows che muore con il player: niente lavori nascosti se il player si chiude di colpo."""
    import ctypes; k = ctypes.WinDLL("kernel32", use_last_error=True); k.CreateJobObjectW.restype = ctypes.c_void_p
    j = k.CreateJobObjectW(None, None); b = (ctypes.c_ubyte * 144)(); b[17] = 0x20   # LimitFlags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE (0x2000)
    if not k.SetInformationJobObject(ctypes.c_void_p(j), 9, b, 144) or not k.AssignProcessToJobObject(ctypes.c_void_p(j), ctypes.c_void_p(int(p._handle))): return None
    return j


class Lavoro(QObject):
    """Un doppiaggio in un canale separato: prenota la scheda video, lancia il motore, legge fase e tempo rimanente."""
    fase = pyqtSignal(int, str); resta = pyqtSignal(int); finito = pyqtSignal(str, str); fallito = pyqtSignal(str)

    def __init__(self, sorgente, voce, tipo="semplice"):
        super().__init__(); self.sorgente = sorgente; self.voce = voce; self.tipo = tipo; self.p = None; self.fermo = threading.Event(); self.prenotata = False; self.chiuso = threading.Event(); self.nome = "player-doppiaggio-%d" % (time.time() * 10 % 1e6)

    def avvia(self): threading.Thread(target=self._gira, daemon=True).start()

    def _gpu(self, *a):
        if not GPU: return 0
        return subprocess.run([BASH, GPU, *a], stdin=subprocess.DEVNULL, capture_output=True, env=dict(os.environ, GPU_OWNER_PID=str(os.getpid())), creationflags=NOWIN).returncode

    def _tieni(self):   # il blocco scade dopo 30 minuti: si rinnova
        f = os.path.join(HOME, ".gpu-lock", "holder")
        while not self.chiuso.wait(600):
            try:
                c = open(f, encoding="utf-8").read().rstrip("\n").split("\t")
                if c[0] == self.nome: c[2] = str(int(time.time())); open(f, "w", encoding="utf-8", newline="\n").write("\t".join(c) + "\n")
            except (OSError, IndexError): pass

    def _gira(self):
        try:
            self.fase.emit(0, "Aspetto che la scheda video sia libera")
            while not self.fermo.is_set():
                if self._gpu("acquire", self.nome, "--wait", "3") == 0: self.prenotata = True; break
            if self.fermo.is_set(): return
            threading.Thread(target=self._tieni, daemon=True).start()
            self.p = subprocess.Popen([PYTHON, "-X", "utf8", "-u", MOTORI[self.tipo], self.sorgente, "--voce", self.voce], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                      text=True, encoding="utf-8", errors="replace", env=dict(os.environ, DOPPIA_RESTA="1"), creationflags=NOWIN)
            self.gruppo = lega(self.p)
            if self.fermo.is_set(): self.ferma()
            file = info = ""; coda = []
            for r in self.p.stdout:
                r = r.rstrip()
                if m := re.match(r"##P (\d+)\|(.*)", r): self.fase.emit(int(m[1]), m[2])
                elif m := re.match(r"##R (\d+)", r): self.resta.emit(int(m[1]))
                elif r.startswith("-> ") and r.endswith(".mp4"): file = r[3:]
                elif r.startswith("LINGUA"): info = r
                elif r: coda.append(r)
            rc = self.p.wait()
            if self.fermo.is_set(): return
            if rc == 0 and file: self.finito.emit(file, info)
            else: self.fallito.emit(next((x[8:] for x in reversed(coda) if x.startswith("ERRORE: ")), " ".join(coda[-2:]) or "il motore si è fermato"))
        except Exception as e:
            if not self.fermo.is_set(): self.fallito.emit(str(e))
        finally:
            self.chiuso.set()
            if self.prenotata: self._gpu("release", self.nome)

    def ferma(self):
        self.fermo.set()
        if self.p and self.p.poll() is None: subprocess.run(["taskkill", "/PID", str(self.p.pid), "/T", "/F"], capture_output=True, creationflags=NOWIN)


class Cursore(QSlider):
    """Barra che salta dove clicchi, come in VLC."""
    scelto = pyqtSignal(int)
    def _val(self, e): return round(self.minimum() + (self.maximum() - self.minimum()) * min(1, max(0, e.position().x() / max(1, self.width()))))
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton: self.setSliderDown(True); self.setValue(self._val(e)); self.scelto.emit(self.value())
    def mouseMoveEvent(self, e):
        if self.isSliderDown(): self.setValue(self._val(e)); self.scelto.emit(self.value())
    def mouseReleaseEvent(self, e): self.setSliderDown(False)


STILE = """
QMainWindow,QWidget{background:#15171b;color:#e8e6e1;font-family:'Segoe UI';font-size:14px}
QMenuBar{background:#15171b;padding:3px}QMenuBar::item{padding:5px 10px;border-radius:4px}QMenuBar::item:selected,QMenu::item:selected{background:#2c3038}
QMenu{background:#1d2026;border:1px solid #343943;padding:4px}QMenu::item{padding:6px 26px 6px 14px}
QPushButton{background:#262a31;border:none;border-radius:6px;padding:8px 9px}QPushButton:hover{background:#343a44}QPushButton:pressed{background:#1f2228}
QPushButton:disabled{color:#666c76}QPushButton:focus{outline:none;border:1px solid #e0a24a}
QPushButton#primo{background:#e0a24a;color:#1a1408;font-weight:600;padding:11px 24px}QPushButton#primo:hover{background:#edb464}
QComboBox{background:#262a31;border:none;border-radius:6px;padding:7px 10px}QComboBox QAbstractItemView{background:#1d2026;selection-background-color:#343a44}
QSlider{min-height:22px}QSlider::groove:horizontal{height:6px;border-radius:3px;background:#343943}QSlider::sub-page:horizontal{background:#e0a24a;border-radius:3px}
QSlider::handle:horizontal{width:14px;height:14px;margin:-4px 0;border-radius:7px;background:#f4efe6}
QSlider::sub-page:horizontal:disabled{background:#343943}QSlider::handle:horizontal:disabled{background:#5a606b}
QProgressBar{background:#2a2e36;border:none;border-radius:7px;height:14px}QProgressBar::chunk{background:#e0a24a;border-radius:7px}
QLabel#grande{font-size:44px;font-weight:300}QLabel#titolo{font-size:22px;font-weight:600}QLabel#piano{color:#a4a9b3}
"""


class Player(QMainWindow):
    def __init__(self):
        super().__init__(); self.setWindowTitle("Player Doppiaggio"); self.resize(1320, 780); self.setMinimumSize(1320, 520); self.setAcceptDrops(True); self.setStyleSheet(STILE)
        self.zoom, self.px, self.py = 1.0, 0.0, 0.0; self.trasc = None; self.giro = 0; self.audio = []; self.subs = []; self.persi = []; self.lento = False; self.clic = QTimer(self); self.clic.setSingleShot(True); self.clic.timeout.connect(self.play)
        self.lavoro = None; self.sorgente = self.file = ""; self.fine_prevista = 0; self.inizio = 0; self.pct = 0.0; self.dur = 0
        self._pagine(); self._comandi(); self._menu(); self.motore()
        c = QWidget(); v = QVBoxLayout(c); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0); v.addWidget(self.pagine, 1); v.addWidget(self.barra); self.setCentralWidget(c)
        self.orologio = QTimer(self); self.orologio.timeout.connect(self.batti); self.orologio.start(200); self.testo = vivi.Testo(self, lambda: self.mp.time_pos if self.pagine.currentIndex() == 2 and self.stato() != "fermo" else None, self.vivi_scrivi, self.avviso, lambda si: self.b_vivi.setText("Traduci: " + ("sì" if si else "no"))); self.attiva(False)

    def motore(self):
        """29-12-26: mpv sulla scheda NVIDIA. La cache tiene gli effetti pronti: avvio in circa 1 s invece di 3. FSRCNNX = rete che ricostruisce i dettagli quando l'immagine si ingrandisce: sul film e' la piu' vicina
        all'originale in 4 scene su 4; la super risoluzione NVIDIA (d3d11vpp) peggiorava in 2 su 4. af format: senza, sulla UMC204HD (4 canali senza nome) un video mono usciva solo a sinistra."""
        locale.setlocale(locale.LC_NUMERIC, "C")   # senza questo mpv si rifiuta di partire dentro Qt
        self.mp = mpv.MPV(wid=str(int(self.schermo.winId())), vo="gpu", gpu_api="d3d11", d3d11_adapter="NVIDIA", hwdec="d3d11va", scale="ewa_lanczossharp", cscale="spline36", ao="wasapi", audio_channels="stereo", af="format=channels=stereo",
                          keep_open="yes", idle="yes", volume_max=130, sub_auto="no", sid="no", osc="no", osd_level=0, ytdl="no", input_default_bindings=False, input_vo_keyboard=False, input_cursor=False, load_scripts="no", gpu_shader_cache_dir=os.path.join(QUI, "mpv", "cache"))
        self.mp["audio-device"] = self.uscita_scelta() or "auto"; self.applica_qualita()

    # ---- qualità con la scheda video
    def qualita_scelta(self):
        try: v = json.load(open(QUALITA, encoding="utf-8"))
        except (OSError, ValueError): v = "pulita"
        return v if v in qualita.MODI else "pulita" if v else "no"   # fino al 29-12-26 il file aveva true o false

    def applica_qualita(self):
        self.modo = self.qualita_scelta(); self.persi = []; self.b_qual.setText("Qualità: " + ("ridotta" if self.lento else self.modo)); self.filtra()

    def filtra(self):   # filtri in base all'ingrandimento vero, zoom compreso
        f = []
        if not self.lento and self.misure(): d = self.schermo.devicePixelRatioF(); f = qualita.filtri(self.modo, min(self.schermo.width() * d / self.dw, self.schermo.height() * d / self.vh) * self.zoom, self.dw, self.vh, self.mp.container_fps)
        if f != getattr(self, "accesi", None): self.accesi = f; self.mp["glsl-shaders"] = f; self.persi = []

    def qualita(self):
        n = self.modo if self.lento else qualita.MODI[(qualita.MODI.index(self.modo) + 1) % 3]; self.lento = False
        try: os.makedirs(USCITA, exist_ok=True); json.dump(n, open(QUALITA, "w", encoding="utf-8"))
        except OSError: pass
        self.applica_qualita()

    def sorveglia(self):   # se la scheda e' occupata da un altro lavoro il video non deve andare a scatti: spegne il miglioramento
        if self.lento or not self.accesi or self.stato() != "va": self.persi = []; return
        self.persi = (self.persi + [self.mp.frame_drop_count or 0])[-16:]
        if len(self.persi) == 16 and self.persi[-1] - self.persi[0] > 15: self.lento = True; self.applica_qualita()

    def stato(self):
        if self.mp.idle_active: return "fermo"
        if self.mp.eof_reached: return "fine"
        return "pausa" if self.mp.pause else "va"

    # ---- zoom come nel plugin 3D: rotella = zoom verso il mouse, trascina = sposta, clic = pausa, doppio clic = vista intera
    def _vista(self, z, px, py):   # stessa geometria di "ingrandito" in Player3D/estensione/content.js
        VW, VH = max(1, self.schermo.width()), max(1, self.schermo.height()); k = min(VW / self.dw, VH / self.vh); gw, gh = self.dw * k * z, self.vh * k * z
        def lim(c, g, V): return min(max(c - g / 2, 0), V - g) if g <= V else min(max(c - g / 2, V - g), 0)
        L, T = lim(VW / 2 - px * gw, gw, VW), lim(VH / 2 - py * gh, gh, VH)
        return dict(L=L, T=T, gw=gw, gh=gh, ex=(VW / 2 - (L + gw / 2)) / gw, ey=(VH / 2 - (T + gh / 2)) / gh, x0=(max(L, 0) - L) / gw, y0=(max(T, 0) - T) / gh, x1=(min(L + gw, VW) - L) / gw, y1=(min(T + gh, VH) - T) / gh)

    def misure(self):
        w, h = self.mp.dwidth, self.mp.dheight
        if not w or not h: return False
        g = ((self.mp.video_params or {}).get("rotate") or 0) % 180   # dwidth e dheight non tengono conto del giro; rotate comprende gia' il tasto Gira
        self.dw, self.vh = (h, w) if g else (w, h); return True

    def zooma(self, z, mx=None, my=None):
        if self.pagine.currentIndex() != 2 or not self.misure(): return
        z = max(1.0, min(8.0, round(z, 2)))
        if z <= 1.001: self.zoom, self.px, self.py = 1.0, 0.0, 0.0; return self.inquadra()
        W, H = self.schermo.width(), self.schermo.height(); mx = W / 2 if mx is None else mx; my = H / 2 if my is None else my
        g = self._vista(self.zoom, self.px, self.py); fx, fy = (mx - g["L"]) / g["gw"], (my - g["T"]) / g["gh"]; r = z / self.zoom; gw, gh = g["gw"] * r, g["gh"] * r   # il punto sotto il mouse resta fermo
        n = self._vista(z, (W / 2 - (mx - fx * gw + gw / 2)) / gw, (H / 2 - (my - fy * gh + gh / 2)) / gh); self.zoom, self.px, self.py = z, n["ex"], n["ey"]; self.inquadra()

    def inquadra(self):
        self.b_zoom.setText("Zoom " + ("%.1f×" % self.zoom).replace(".", ","))
        if self.zoom > 1.001 and self.misure(): g = self._vista(self.zoom, self.px, self.py); self.px, self.py = g["ex"], g["ey"]
        self.mp["video-zoom"] = math.log2(self.zoom); self.mp["video-pan-x"] = -self.px; self.mp["video-pan-y"] = -self.py; self.filtra()

    def gira(self):
        if self.pagine.currentIndex() == 2: self.giro = (self.giro + 90) % 360; self.mp["video-rotate"] = self.giro; self.zoom, self.px, self.py = 1.0, 0.0, 0.0; self.inquadra()

    def eventFilter(self, o, e):
        if o is self.schermo and self.pagine.currentIndex() == 2:
            t = e.type()
            if t == QEvent.Type.Wheel:
                if e.angleDelta().y(): self.zooma(self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1), e.position().x(), e.position().y())
                return True
            if t == QEvent.Type.MouseButtonPress and e.button() == Qt.MouseButton.LeftButton: self.trasc = [e.position().x(), e.position().y(), self.px, self.py, False]; return True
            if t == QEvent.Type.MouseMove and self.trasc:
                dx, dy = e.position().x() - self.trasc[0], e.position().y() - self.trasc[1]; self.trasc[4] |= abs(dx) + abs(dy) > 4
                if self.trasc[4] and self.zoom > 1 and self.misure(): g = self._vista(self.zoom, self.px, self.py); self.px, self.py = self.trasc[2] - dx / g["gw"], self.trasc[3] - dy / g["gh"]; self.inquadra()
                return True
            if t == QEvent.Type.MouseButtonRelease and self.trasc:
                m = self.trasc[4]; self.trasc = None
                if not m: self.clic.start(260)
                return True
            if t == QEvent.Type.MouseButtonDblClick:
                self.clic.stop(); self.trasc = None; self.zooma(1) if self.zoom > 1 else self.intero(); return True
            if t == QEvent.Type.Resize: QTimer.singleShot(0, self.inquadra)
        return super().eventFilter(o, e)

    # ---- pagine
    def _pagine(self):
        self.pagine = QStackedWidget()
        a = QWidget(); v = QVBoxLayout(a); v.addStretch(); t = QLabel("Trascina qui un video"); t.setObjectName("titolo"); t.setAlignment(Qt.AlignmentFlag.AlignCenter); v.addWidget(t)
        s = QLabel("Guardalo subito com'è, oppure fallo doppiare in italiano."); s.setObjectName("piano"); s.setAlignment(Qt.AlignmentFlag.AlignCenter); v.addWidget(s); v.addSpacing(18)
        h = QHBoxLayout(); h.addStretch(); b = QPushButton("Guarda un video"); b.setObjectName("primo"); b.clicked.connect(lambda _=False: self.scegli(False)); h.addWidget(b); b = QPushButton("Doppia un video"); b.clicked.connect(lambda _=False: self.scegli()); h.addWidget(b); b = QPushButton("Doppia un link"); b.clicked.connect(self.scegli_link); h.addWidget(b); b = QPushButton("Multi cam"); b.setToolTip("Due video della stessa scena, affiancati e sincronizzati"); b.clicked.connect(lambda _=False: self.multicam()); h.addWidget(b)
        h.addStretch(); v.addLayout(h); v.addSpacing(14); h = QHBoxLayout(); h.addStretch(); h.addWidget(QLabel("Per il doppiaggio:  voce")); self.voce = QComboBox(); self.voce.addItems(["Seta", "Miele", "Calda"]); h.addWidget(self.voce); h.addSpacing(14); h.addWidget(QLabel("tipo")); self.tipo = QComboBox(); self.tipo.addItem("Film: più voci, musica piena (lento)", "film"); self.tipo.addItem("Video semplice (veloce)", "semplice"); h.addWidget(self.tipo); h.addStretch(); v.addLayout(h); v.addStretch(); self.pagine.addWidget(a)
        a = QWidget(); f = QHBoxLayout(a); f.addStretch(); x = QWidget(); x.setFixedWidth(620); f.addWidget(x); f.addStretch(); v = QVBoxLayout(x); v.addStretch()
        self.l_nome = QLabel(); self.l_nome.setObjectName("piano"); v.addWidget(self.l_nome); self.l_resta = QLabel("--:--"); self.l_resta.setObjectName("grande"); v.addWidget(self.l_resta)
        s = QLabel("tempo stimato prima di vedere il video"); s.setObjectName("piano"); v.addWidget(s); v.addSpacing(16); self.prog = QProgressBar(); self.prog.setRange(0, 1000); self.prog.setTextVisible(False); v.addWidget(self.prog); v.addSpacing(6)
        h = QHBoxLayout(); self.l_fase = QLabel(); h.addWidget(self.l_fase, 1); self.l_pct = QLabel(); h.addWidget(self.l_pct); v.addLayout(h); self.l_spesi = QLabel(); self.l_spesi.setObjectName("piano"); v.addWidget(self.l_spesi); v.addSpacing(18)
        h = QHBoxLayout(); b = QPushButton("Annulla il lavoro"); b.clicked.connect(self.annulla); h.addWidget(b); h.addStretch(); v.addLayout(h); v.addStretch(); self.pagine.addWidget(a)
        self.schermo = QFrame(); self.schermo.setStyleSheet("background:#000"); self.schermo.setAttribute(Qt.WidgetAttribute.WA_NativeWindow); self.schermo.installEventFilter(self); self.pagine.addWidget(self.schermo)

    def _comandi(self):
        self.barra = QWidget(); v = QVBoxLayout(self.barra); v.setContentsMargins(14, 8, 14, 12); v.setSpacing(6); h = QHBoxLayout()
        self.l_ora = QLabel("0:00"); self.l_ora.setMinimumWidth(56); h.addWidget(self.l_ora); self.tempo = Cursore(Qt.Orientation.Horizontal); self.tempo.setRange(0, 10000); self.tempo.scelto.connect(self.vai); h.addWidget(self.tempo, 1)
        self.l_fine = QLabel("0:00"); self.l_fine.setMinimumWidth(62); self.l_fine.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter); h.addWidget(self.l_fine); v.addLayout(h); h = QHBoxLayout(); h.setSpacing(8)
        def b(t, f, aiuto, w=0):
            x = QPushButton(t); x.clicked.connect(lambda _=False: f()); x.setToolTip(aiuto); x.setFocusPolicy(Qt.FocusPolicy.NoFocus); h.addWidget(x)
            if w: x.setMinimumWidth(w)
            return x
        self.b_play = b("Riproduci", self.play, "Spazio", 92); self.b_stop = b("Ferma", self.stop, "Ferma e torna all'inizio"); self.b_ind = b("−10 s", lambda: self.salta(-10), "Freccia sinistra"); self.b_av = b("+10 s", lambda: self.salta(10), "Freccia destra")
        h.addStretch(); self.b_lingua = b("Audio: italiano", self.lingua, "A: passa da italiano a originale", 126); self.b_sub = b("Testi: no", self.sottotitoli, "S: sottotitoli", 84); self.b_vivi = b("Traduci: no", self.vivi_cambia, "T: sottotitoli in italiano mentre guardi, da qualunque lingua", 92); self.b_int = b("Intero", self.intero, "F o doppio clic sul video: schermo intero")
        self.b_zoom = b("Zoom 1,0×", lambda: self.zooma(1), "Rotella: ingrandisci. Trascina: sposta. Doppio clic, 0 o questo tasto: vista intera", 96)
        self.b_gira = b("Gira", self.gira, "R: gira il video di 90 gradi"); self.b_qual = b("Qualità: sì", self.qualita, "Q: pulita = meno grana e meno blocchi; nitida = bordi più netti, per video buoni; no = spenta", 124)
        self.b_migl = b("Migliora", self.migliora, "Rifà pochi secondi della zona ingrandita con SeedVR2: lento, ma con più dettaglio")
        h.addSpacing(10); self.b_muto = b("Volume", self.muto, "M: silenzia"); self.volume = Cursore(Qt.Orientation.Horizontal); self.volume.setRange(0, 125); self.volume.setValue(90); self.volume.setFixedWidth(110); self.volume.valueChanged.connect(self.vol); h.addWidget(self.volume)
        self.l_vol = QLabel("90 %"); self.l_vol.setMinimumWidth(46); h.addWidget(self.l_vol); v.addLayout(h)
        for k, f in (("Space", self.play), ("Left", lambda: self.salta(-10)), ("Right", lambda: self.salta(10)), ("Up", lambda: self.volume.setValue(self.volume.value() + 5)), ("Down", lambda: self.volume.setValue(self.volume.value() - 5)),
                     ("F", self.intero), ("M", self.muto), ("A", self.lingua), ("S", self.sottotitoli), ("T", self.vivi_cambia), ("R", self.gira), ("Q", self.qualita), ("0", lambda: self.zooma(1)), ("+", lambda: self.zooma(self.zoom * 1.1)), ("-", lambda: self.zooma(self.zoom / 1.1)), ("Escape", lambda: self.isFullScreen() and self.intero())): QShortcut(QKeySequence(k), self, activated=f)

    def _menu(self):
        m = self.menuBar().addMenu("File")
        def voce(t, f, k=""):
            a = QAction(t, self); a.triggered.connect(lambda _=False: f()); m.addAction(a)
            if k: a.setShortcut(k)
            return a
        voce("Guarda un video…", lambda: self.scegli(False), "Ctrl+O"); voce("Doppia un video…", self.scegli, "Ctrl+D"); voce("Doppia un link…", self.scegli_link, "Ctrl+L"); voce("Multi cam: due video insieme…", self.multicam, "Ctrl+M"); m.addSeparator()
        self.a_rifai = voce("Doppia in italiano questo video", lambda: self.apri(self.sorgente, rifai=True)); self.a_copia = voce("Salva una copia con nome…", self.salva, "Ctrl+S"); self.a_srt = voce("Salva i sottotitoli tradotti…", lambda: self.testo.salva_srt(self)); voce("Apri la cartella dei video doppiati", lambda: (os.makedirs(USCITA, exist_ok=True), os.startfile(USCITA))); voce("Apri la cartella dei pezzi migliorati", lambda: (os.makedirs(os.path.join(HOME, "Videos", "Migliorati"), exist_ok=True), os.startfile(os.path.join(HOME, "Videos", "Migliorati")))); m.addSeparator(); voce("Esci", self.close, "Ctrl+Q"); self.m_audio = self.menuBar().addMenu("Uscita audio"); self.m_audio.aboutToShow.connect(self.uscite)

    def uscite(self):   # 28-12-26: con alcune cuffie VLC non si sentiva: qui si sceglie dove mandare il suono
        self.m_audio.clear(); ora = self.uscita_scelta()
        for d, n in [("", "Predefinita di Windows")] + self.elenco_uscite():
            a = QAction(n, self); a.setCheckable(True); a.setChecked(d == ora); a.triggered.connect(lambda _=False, d=d: self.usa_uscita(d, True)); self.m_audio.addAction(a)

    def elenco_uscite(self): return [(d["name"], d["description"]) for d in self.mp.audio_device_list if d["name"].startswith("wasapi/")]

    def uscita_scelta(self):
        try: d = json.load(open(USCITA_AUDIO, encoding="utf-8"))
        except (OSError, ValueError): return ""
        if not isinstance(d, str): return ""
        n = re.sub(r" \(\$\d+,\$\d+\)$", "", d); return next((i for i, t in self.elenco_uscite() if d == i or n == t), "")   # n = nome salvato quando il motore era VLC; cuffie staccate = predefinita

    def usa_uscita(self, d, salva=False):
        self.mp["audio-device"] = d or "auto"
        if salva:
            try: os.makedirs(USCITA, exist_ok=True); json.dump(d, open(USCITA_AUDIO, "w", encoding="utf-8"))
            except OSError: pass

    # ---- apertura e lavoro
    def scegli(self, doppia=True):
        f, _ = QFileDialog.getOpenFileName(self, "Scegli un video", os.path.join(HOME, "Downloads"), "Video (%s);;Tutti i file (*)" % " ".join("*" + e for e in ESTENSIONI))
        if f: self.apri(os.path.normpath(f)) if doppia else self.guarda(os.path.normpath(f))

    def pezzo(self):   # la zona che si vede adesso, per migliora.py
        from migliora import Pezzo
        if not self.misure() or self.mp.time_pos is None: return None
        g = self._vista(self.zoom, self.px, self.py); return Pezzo(self.file, self.mp.time_pos, (g["x0"], g["y0"], g["x1"], g["y1"]), self.dw, self.vh, self.giro, False, self.mp.container_fps)

    def migliora(self):   # 29-12-26: SeedVR2 su pochi secondi, migliora.py
        import migliora
        if self.pagine.currentIndex() != 2: return
        m = migliora.menu(self, [("", self.pezzo)], self.avviso, self.avvia_migliora)
        if m: m.exec(self.b_migl.mapToGlobal(self.b_migl.rect().topLeft()) - QPoint(0, m.sizeHint().height()))

    def avvia_migliora(self, pezzo, durata):
        import migliora
        if self.lavoro or any(not x.esito for x in getattr(self, "migl", [])): return self.avviso("Un lavoro è già in corso. Aspetta la fine o annullalo.")
        self.testo.spegni(); self.mp.pause = True; f = migliora.Finestra(pezzo, durata, STILE, orologio, self.windowIcon()); f.pronto.connect(self.prima_dopo); self.migl = [f]; f.show()

    def prima_dopo(self, a, b):
        from multicam import prima_e_dopo
        w = prima_e_dopo(a, b, STILE, Cursore, orologio, self.uscita_scelta(), self.volume.value(), self.windowIcon()); self.cam2 = [x for x in getattr(self, "cam2", []) if not x.chiusa] + [w]

    def multicam(self, file=None):   # 29-12-26: finestra a parte, multicam.py
        file = list(file or []); filtro = "Video (%s);;Tutti i file (*)" % " ".join("*" + e for e in ESTENSIONI)
        while len(file) < 2:
            f, _ = QFileDialog.getOpenFileNames(self, "Multi cam: scegli il video di %s" % ("destra" if file else "sinistra (oppure tutti e due)"), os.path.dirname(file[0]) if file else os.path.join(HOME, "Downloads"), filtro)
            if not f: return
            file += [os.path.normpath(x) for x in f]
        if len(file) > 2: return self.avviso("Multi cam usa 2 video. Scegline solo 2.")
        if self.stato() == "va": self.mp.pause = True
        from multicam import MultiCam
        w = MultiCam(file[0], file[1], STILE, Cursore, orologio, self.uscita_scelta(), self.volume.value()); w.setWindowIcon(self.windowIcon()); w.setAttribute(Qt.WidgetAttribute.WA_DeleteOnClose)
        self.cam2 = [x for x in getattr(self, "cam2", []) if not x.chiusa] + [w]; w.show()

    def guarda(self, f):   # video com'e', senza doppiaggio
        if self.lavoro: return self.avviso("Un doppiaggio è in corso. Aspetta la fine o annullalo.")
        if not os.path.isfile(f): return self.avviso("Il file non esiste più:\n" + f)
        self.sorgente = f; self.mostra(f)

    def scegli_link(self):
        t, ok = QInputDialog.getText(self, "Apri un link", "Indirizzo del video (https://…)"); t = t.strip()
        if ok and t: self.apri(t) if t.lower().startswith("https://") else self.avviso("Il link deve cominciare con https://")

    def apri(self, sorgente, rifai=False):
        if not sorgente: return self.avviso("Prima apri un video da doppiare.")
        if self.lavoro: return self.avviso("Un doppiaggio è già in corso. Aspetta la fine o annullalo.")
        if not os.path.isfile(MOTORI[self.tipo.currentData()]): return self.avviso("Il motore del doppiaggio non è incluso. Per i sottotitoli italiani: «Guarda un video», poi «Traduci».")
        link = sorgente.lower().startswith("https://")
        if not link and not os.path.isfile(sorgente): return self.avviso("Il file non esiste più:\n" + sorgente)
        v = self.voce.currentText().lower(); tipo = self.tipo.currentData(); self.sorgente = sorgente; gia = leggi_indice().get(chiave(sorgente, v, tipo), "")
        if gia and os.path.isfile(gia) and not rifai: return self.mostra(gia)
        self.testo.ferma(); self.mp.command("stop"); self.attiva(False); self.l_nome.setText(self.fontMetrics().elidedText(os.path.basename(sorgente) if not link else sorgente, Qt.TextElideMode.ElideMiddle, 600))
        self.inizio = time.time(); self.fine_prevista = 0; self.pct = 0.0; self.prog.setValue(0); self.l_resta.setText("--:--"); self.pagine.setCurrentIndex(1)
        self.lavoro = Lavoro(sorgente, v, tipo); self.lavoro.fase.connect(lambda p, t: self.l_fase.setText(t)); self.lavoro.resta.connect(self.nuova_stima); self.lavoro.finito.connect(self.pronto); self.lavoro.fallito.connect(self.errore); self.lavoro.avvia()

    def nuova_stima(self, s):   # il conto non salta: corregge metà della differenza per volta
        n = time.time() + s; self.fine_prevista = n if not self.fine_prevista else self.fine_prevista + (n - self.fine_prevista) * .5

    def pronto(self, file, info):
        try:
            i = leggi_indice(); i[chiave(self.lavoro.sorgente, self.lavoro.voce, self.lavoro.tipo)] = file; json.dump(i, open(INDICE, "w", encoding="utf-8"), ensure_ascii=False, indent=1)
        except OSError: pass
        self.lavoro = None; self.mostra(file); self.raise_(); self.activateWindow(); QApplication.alert(self)

    def errore(self, t):
        s = self.sorgente; self.lavoro = None; self.pagine.setCurrentIndex(0)
        if os.path.isfile(s) and ("gia' in italiano" in t or "parole da tradurre" in t): self.mostra(s); t = "Non serve il doppiaggio: " + t + ". Apro il video originale."
        self.avviso(t[:1].upper() + t[1:])

    def annulla(self):
        if self.lavoro: l, self.lavoro = self.lavoro, None; l.blockSignals(True); self.vecchio = l; threading.Thread(target=l.ferma, daemon=True).start()
        self.pagine.setCurrentIndex(0)

    # ---- riproduzione
    def mostra(self, file):
        self.testo.ferma()
        self.zoom, self.px, self.py, self.giro, self.lento = 1.0, 0.0, 0.0, 0, False; self.mp["video-rotate"] = 0; self.inquadra(); self.applica_qualita()
        self.file = file; self.audio, self.subs, self.letto = [], [], False; self.mp["sid"] = "no"; self.mp["aid"] = "auto"; self.mp.pause = False
        self.pagine.setCurrentIndex(2); self.setWindowTitle(os.path.basename(file) + " – Player Doppiaggio"); self.attiva(True); self.mp.command("loadfile", file, "replace"); self.vol(self.volume.value())
        self.b_sub.setEnabled(False); self.b_sub.setText("Testi: no"); self.b_lingua.setEnabled(False); self.b_lingua.setText("Audio: unico")

    def tracce(self):   # una volta sola, quando il file e' aperto
        self.letto = True; self.filtra();  srt = os.path.splitext(self.file)[0] + ".srt"
        if os.path.isfile(srt): self.mp.command("sub-add", srt, "auto")
        t = self.mp.track_list; self.audio = [x for x in t if x["type"] == "audio"]; self.subs = [x["id"] for x in t if x["type"] == "sub"]; self.b_sub.setEnabled(bool(self.subs)); self.b_lingua.setEnabled(len(self.audio) > 1); self.nome_audio()
        if self.testo.acceso: self.testo.accendi(self.file, self.mp)

    def nome_audio(self):
        if len(self.audio) < 2: return self.b_lingua.setText("Audio: unico" if self.audio else "Senza audio")
        i = next((k for k, x in enumerate(self.audio) if x["id"] == self.mp.aid), 0); l = (self.audio[i].get("lang") or "").lower(); n = {"it": "italiano", "ita": "italiano", "en": "inglese", "eng": "inglese"}.get(l[:3], l)
        if os.path.normcase(os.path.dirname(self.file)) == os.path.normcase(USCITA): n = "italiano" if i == 0 else "originale"
        self.b_lingua.setText("Audio: " + (n or "%d di %d" % (i + 1, len(self.audio))))

    def attiva(self, si):
        for x in (self.b_play, self.b_stop, self.b_ind, self.b_av, self.b_int, self.b_sub, self.b_vivi, self.b_lingua, self.b_zoom, self.b_gira, self.b_migl, self.tempo): x.setEnabled(si)
        self.a_copia.setEnabled(si); self.a_srt.setEnabled(si); self.a_rifai.setEnabled(si)
        if not si: self.tempo.setValue(0); self.l_ora.setText("0:00"); self.l_fine.setText("0:00")

    def play(self):
        if self.pagine.currentIndex() != 2: return
        st = self.stato()
        if st == "fermo": self.mostra(self.file)
        elif st == "fine": self.mp.command("seek", 0, "absolute"); self.mp.pause = False
        else: self.mp.pause = not self.mp.pause

    def stop(self): self.mp.command("stop"); self.tempo.setValue(0); self.l_ora.setText("0:00")
    def cerca(self, *a):
        if self.pagine.currentIndex() == 2 and self.mp.duration: self.mp.command_async("seek", *a)
    def vai(self, v): self.cerca(v / 100, "absolute-percent+exact")
    def salta(self, s): self.cerca(s, "relative+exact")
    def vol(self, v): self.mp.volume = v; self.l_vol.setText("%d %%" % v)
    def muto(self): self.mp.mute = not self.mp.mute; self.b_muto.setText("Muto" if self.mp.mute else "Volume")

    def lingua(self):
        if len(self.audio) < 2: return
        i = next((k for k, x in enumerate(self.audio) if x["id"] == self.mp.aid), 0); self.mp.aid = self.audio[(i + 1) % len(self.audio)]["id"]; self.nome_audio()
        if self.testo.acceso: self.testo.accendi(self.file, self.mp)

    def sottotitoli(self):
        if not self.subs: return
        if self.testo.acceso: self.testo.spegni()   # uno solo per volta: si coprono
        si = not self.mp.sid; self.mp["sid"] = self.subs[-1] if si else "no"; self.b_sub.setText("Testi: sì" if si else "Testi: no")

    # ---- 30-12-26: sottotitoli italiani mentre il video va (vivi.py, usato anche da Multi cam)
    def vivi_cambia(self):
        if self.pagine.currentIndex() != 2: return
        if self.testo.acceso: return self.testo.spegni()
        if self.stato() == "fermo" or not self.mp.duration: return
        if any(not x.esito for x in getattr(self, "migl", [])): return self.avviso("Migliora sta usando la scheda video. Aspetta la fine o annullalo.")
        if self.mp.sid: self.mp["sid"] = "no"; self.b_sub.setText("Testi: no")
        self.testo.accendi(self.file, self.mp)

    def vivi_scrivi(self, t, a):
        e = lambda x: x.replace("\\", "").replace("{", "(").replace("}", ")")
        d = "\n".join(x for x in (t and "{\\an2\\q0\\fnSegoe UI\\b1\\fs38\\bord2.4\\shad0.6\\1c&HFFFFFF&\\3c&H000000&}" + e(t), a and "{\\an7\\fnSegoe UI\\fs20\\bord1.5\\shad0\\1c&HE0E0E0&}" + e(a)) if x)
        self.mp.command("osd-overlay", id=7, format="ass-events" if d else "none", data=d, res_y=720)

    def intero(self):
        if self.isFullScreen(): self.showNormal(); self.barra.show(); self.menuBar().show()
        elif self.pagine.currentIndex() == 2: self.barra.hide(); self.menuBar().hide(); self.showFullScreen()

    def batti(self):
        if self.lavoro:
            t = time.time(); sp = t - self.inizio
            if self.fine_prevista:
                r = max(1, self.fine_prevista - t); self.pct = max(self.pct, min(.99, sp / (sp + r))); self.l_resta.setText(orologio(r))
            self.prog.setValue(int(self.pct * 1000)); self.l_pct.setText("%d %%" % (self.pct * 100)); self.l_spesi.setText("Lavoro iniziato da " + orologio(sp))
        elif self.pagine.currentIndex() == 2:
            st = self.stato(); self.b_play.setText("Pausa" if st == "va" else "Riproduci"); n = self.mp.duration
            if n and st != "fermo":
                if not self.letto: self.tracce()
                p = self.mp.time_pos or 0; self.l_fine.setText(orologio(n)); self.l_ora.setText(orologio(p)); self.sorveglia()
                if not self.tempo.isSliderDown(): self.tempo.setValue(int(p / n * 10000))
            if self.isFullScreen():   # la barra torna quando il mouse va in basso
                y = self.mapFromGlobal(self.cursor().pos()).y(); self.barra.setVisible(y > self.height() - (110 if self.barra.isVisible() else 40))

    def salva(self):
        if not self.file: return
        f, _ = QFileDialog.getSaveFileName(self, "Salva una copia", os.path.join(HOME, "Desktop", os.path.basename(self.file)), "Video (*.mp4)")
        if not f or os.path.normcase(os.path.abspath(f)) == os.path.normcase(os.path.abspath(self.file)): return
        def copia():
            try: shutil.copy2(self.file, f)
            except OSError as e: QTimer.singleShot(0, self, lambda: self.avviso("Copia non riuscita: %s" % e))
        threading.Thread(target=copia).start()

    def avviso(self, t): QMessageBox.information(self, "Player Doppiaggio", t)
    def dragEnterEvent(self, e):
        if e.mimeData().hasUrls(): e.acceptProposedAction()
    def dropEvent(self, e):
        due = [os.path.normpath(x.toLocalFile()) for x in e.mimeData().urls() if x.isLocalFile() and x.toLocalFile().lower().endswith(ESTENSIONI)]
        if len(due) == 2: e.acceptProposedAction(); return QTimer.singleShot(0, lambda: self.multicam(due))
        u = e.mimeData().urls()[0]; f = os.path.normpath(u.toLocalFile()) if u.isLocalFile() else u.toString()
        if f.startswith("https://"): return self.apri(f)
        if not f.lower().endswith(ESTENSIONI): return self.avviso("Questo file non è un video.")
        m = QMenu(self); g = m.addAction("Guarda subito"); d = m.addAction("Doppia in italiano"); e.acceptProposedAction()
        QTimer.singleShot(0, lambda: (lambda x: self.guarda(f) if x == g else self.apri(f) if x == d else None)(m.exec(self.cursor().pos())))

    def closeEvent(self, e):
        if self.lavoro:
            if QMessageBox.question(self, "Player Doppiaggio", "Il doppiaggio è in corso. Vuoi annullarlo e chiudere?") != QMessageBox.StandardButton.Yes: return e.ignore()
            l = self.lavoro; l.blockSignals(True); l.ferma(); l.chiuso.wait(10)
            if l.prenotata: l._gpu("release", l.nome)
        for x in getattr(self, "cam2", []):
            if not x.chiusa: x.close()
        for x in getattr(self, "migl", []): x.close()
        self.testo.chiudi(); self.orologio.stop(); self.mp.terminate(); e.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv); app.setApplicationName("Player Doppiaggio"); app.setWindowIcon(QIcon(os.path.join(os.path.dirname(os.path.abspath(__file__)), "icona.ico"))); w = Player(); w.show()
    v = [x for x in sys.argv[1:] if x != "--guarda"]
    if v: QTimer.singleShot(300, lambda: w.guarda(os.path.abspath(v[0])) if "--guarda" in sys.argv else w.apri(v[0]))
    sys.exit(app.exec())
