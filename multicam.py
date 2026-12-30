# -*- coding: utf-8 -*-
"""Multi cam (29-12-26): due video della stessa scena affiancati, sincronizzati dal suono. Una sola barra per tutti e due; zoom e spostamento separati.
Finestra a parte del Player Doppiaggio: si apre da File > Multi cam. Lo sfasamento lo trova sincronia.py. Tempi della barra = parte ripresa da tutte e due le telecamere."""
import locale, math, os, threading, time
from PyQt6.QtCore import QPoint, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QKeySequence, QShortcut
from PyQt6.QtWidgets import QFrame, QHBoxLayout, QLabel, QMainWindow, QMessageBox, QProgressBar, QPushButton, QSplitter, QVBoxLayout, QWidget
import mpv   # DOPO PyQt6, come nel player
import migliora, qualita, vivi
import sincronia   # cscale spline36 (qui e nel player): con ewa_lanczossharp anche sul colore, a 180 gradi i colori si sporcavano (misurato il 29-12-26)

QUI = os.path.dirname(os.path.abspath(__file__)); LATI = ("sinistra", "destra")


class Camera(QFrame):
    """Un video con il suo zoom: rotella = zoom verso il mouse, trascina = sposta, clic = pausa, doppio clic = vista intera."""
    clic = pyqtSignal(); doppio = pyqtSignal(); cambiato = pyqtSignal()

    def __init__(self, file, uscita):
        super().__init__(); self.setStyleSheet("background:#000"); self.setAttribute(Qt.WidgetAttribute.WA_NativeWindow); self.setMinimumSize(160, 120); self.file = file; self.zoom, self.px, self.py = 1.0, 0.0, 0.0; self.giro = 0; self.riflesso = False; self.modo = "pulita"; self.accesi = []; self.persi = []; self.lento = False; self.trasc = None
        self.attesa = QTimer(self); self.attesa.setSingleShot(True); self.attesa.timeout.connect(self.clic)
        locale.setlocale(locale.LC_NUMERIC, "C")
        self.mp = mpv.MPV(wid=str(int(self.winId())), vo="gpu", gpu_api="d3d11", d3d11_adapter="NVIDIA", hwdec="d3d11va", scale="ewa_lanczossharp", cscale="spline36", ao="wasapi", audio_channels="stereo", af="format=channels=stereo", audio_pitch_correction="no",
                          keep_open="yes", idle="yes", pause=True, mute=True, volume_max=130, sub_auto="no", sid="no", osc="no", osd_level=0, ytdl="no", input_default_bindings=False, input_vo_keyboard=False, input_cursor=False, load_scripts="no", gpu_shader_cache_dir=os.path.join(QUI, "mpv", "cache"))
        self.mp["audio-device"] = uscita or "auto"; self.mp.command("loadfile", file, "replace")

    def istante(self): return self.mp.time_pos
    def pronto(self): return bool(self.mp.duration) and not self.mp.seeking and self.mp.time_pos is not None

    def misure(self):
        w, h = self.mp.dwidth, self.mp.dheight
        if not w or not h: return False
        g = ((self.mp.video_params or {}).get("rotate") or 0) % 180; self.dw, self.vh = (h, w) if g else (w, h); return True

    def _vista(self, z, px, py):   # stessa geometria del player
        VW, VH = max(1, self.width()), max(1, self.height()); k = min(VW / self.dw, VH / self.vh); gw, gh = self.dw * k * z, self.vh * k * z
        def lim(c, g, V): return min(max(c - g / 2, 0), V - g) if g <= V else min(max(c - g / 2, V - g), 0)
        L, T = lim(VW / 2 - px * gw, gw, VW), lim(VH / 2 - py * gh, gh, VH); return L, T, gw, gh, (VW / 2 - (L + gw / 2)) / gw, (VH / 2 - (T + gh / 2)) / gh

    def zooma(self, z, mx=None, my=None):
        if not self.misure(): return
        z = max(1.0, min(8.0, round(z, 3)))
        if z <= 1.001: self.zoom, self.px, self.py = 1.0, 0.0, 0.0; return self.inquadra()
        W, H = self.width(), self.height(); mx = W / 2 if mx is None else mx; my = H / 2 if my is None else my
        L, T, gw, gh = self._vista(self.zoom, self.px, self.py)[:4]; fx, fy = (mx - L) / gw, (my - T) / gh; r = z / self.zoom; gw *= r; gh *= r   # il punto sotto il mouse resta fermo
        self.zoom, self.px, self.py = z, (W / 2 - (mx - fx * gw + gw / 2)) / gw, (H / 2 - (my - fy * gh + gh / 2)) / gh; self.inquadra()

    def gira(self): self.giro = (self.giro + (-90 if self.riflesso else 90)) % 360; self.mp["video-rotate"] = self.giro; self.zooma(1)

    def specchia(self):   # mpv applica lo specchio DOPO il giro (provato sui pixel): per questo gira() inverte il verso quando lo specchio e' acceso
        self.riflesso = not self.riflesso; self.px = -self.px; self.inquadra()

    def pezzo(self):   # la zona che si vede adesso, per migliora.py
        if not self.misure() or self.mp.time_pos is None: return None
        L, T, gw, gh = self._vista(self.zoom, self.px, self.py)[:4]; W, H = self.width(), self.height()
        return migliora.Pezzo(self.file, self.mp.time_pos, ((max(L, 0) - L) / gw, (max(T, 0) - T) / gh, (min(L + gw, W) - L) / gw, (min(T + gh, H) - T) / gh), self.dw, self.vh, self.giro, self.riflesso, self.mp.container_fps)

    def filtra(self):   # filtri in base all'ingrandimento vero di questo video
        if not self.misure(): return
        d = self.devicePixelRatioF(); k = min(self.width() * d / self.dw, self.height() * d / self.vh) * self.zoom
        f = ([os.path.join(QUI, "mpv", "specchia.glsl")] if self.riflesso else []) + qualita.filtri("no" if self.lento else self.modo, k, self.dw, self.vh, self.mp.container_fps, 2)
        if f != self.accesi: self.accesi = f; self.mp["glsl-shaders"] = f; self.persi = []

    def sorveglia(self):   # ogni 0,6 s: se la scheda video non ce la fa, spegne il miglioramento
        self.persi = (self.persi + [self.mp.frame_drop_count or 0])[-4:]
        if not self.lento and len(self.persi) == 4 and self.persi[-1] - self.persi[0] > 15 and self.accesi: self.lento = True; self.filtra(); self.cambiato.emit()

    def inquadra(self):
        if self.zoom > 1.001 and self.misure(): self.px, self.py = self._vista(self.zoom, self.px, self.py)[4:]
        self.mp["video-zoom"] = math.log2(self.zoom); self.mp["video-pan-x"] = -self.px; self.mp["video-pan-y"] = -self.py; self.filtra(); self.cambiato.emit()

    def wheelEvent(self, e):
        if e.angleDelta().y(): self.zooma(self.zoom * (1.1 if e.angleDelta().y() > 0 else 1 / 1.1), e.position().x(), e.position().y())
        e.accept()
    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton: self.trasc = [e.position().x(), e.position().y(), self.px, self.py, False]
    def mouseMoveEvent(self, e):
        if not self.trasc: return
        dx, dy = e.position().x() - self.trasc[0], e.position().y() - self.trasc[1]; self.trasc[4] |= abs(dx) + abs(dy) > 4
        if self.trasc[4] and self.zoom > 1 and self.misure(): gw, gh = self._vista(self.zoom, self.px, self.py)[2:4]; self.px, self.py = self.trasc[2] - dx / gw, self.trasc[3] - dy / gh; self.inquadra()
    def mouseReleaseEvent(self, e):
        if self.trasc and not self.trasc[4]: self.attesa.start(260)
        self.trasc = None
    def mouseDoubleClickEvent(self, e):
        self.attesa.stop(); self.trasc = None; self.zooma(1) if self.zoom > 1 else self.doppio.emit()
    def resizeEvent(self, e):
        super().resizeEvent(e)
        QTimer.singleShot(0, self.inquadra)


class MultiCam(QMainWindow):
    trovato = pyqtSignal(dict); avanza = pyqtSignal(float, float, str)

    def __init__(self, fa, fb, stile, Cursore, orologio, uscita="", volume=90, noto=None):   # noto = sfasamento gia' conosciuto (Prima e dopo): niente ricerca, si ripete da capo
        super().__init__(); self.setWindowTitle("Multi cam – %s  |  %s" % (os.path.basename(fa), os.path.basename(fb))); self.resize(1500, 760); self.stile, self.noto, self.Cursore, self.uscita = stile, noto, Cursore, uscita; self.figlie = []; self.setMinimumSize(1130, 420); self.setStyleSheet(stile + "QSplitter::handle{background:#343943}"); self.orologio = orologio
        self.scarto, self.ritmo = 0.0, 1.0; self.va = False; self.meta = None; self.dopo = 0; self.diff = []; self.inizio = self.fine = 0.0; self.analisi = True; self.sente = 0; self.ultimo = 0; self.chiusa = False; self.sfaso = 0.0
        self.cam = [Camera(f, uscita) for f in (fa, fb)]; self.lati = QSplitter(Qt.Orientation.Horizontal); self.lati.setChildrenCollapsible(False); self.lati.setHandleWidth(5)
        for c in self.cam: self.lati.addWidget(c); c.clic.connect(self.play); c.doppio.connect(self.intero); c.cambiato.connect(self.scritte)
        self.lati.setSizes([700, 700])
        self.barra = QWidget(); v = QVBoxLayout(self.barra); v.setContentsMargins(14, 8, 14, 12); v.setSpacing(6); h = QHBoxLayout(); self.l_ora = QLabel("0:00"); self.l_ora.setMinimumWidth(56); h.addWidget(self.l_ora)
        self.tempo = Cursore(Qt.Orientation.Horizontal); self.tempo.setRange(0, 10000); self.tempo.scelto.connect(lambda x: self.vai(self.inizio + (self.fine - self.inizio) * x / 10000)); h.addWidget(self.tempo, 1); self.l_fine = QLabel("0:00"); self.l_fine.setMinimumWidth(62); self.l_fine.setAlignment(Qt.AlignmentFlag.AlignRight); h.addWidget(self.l_fine); v.addLayout(h); h = QHBoxLayout(); h.setSpacing(8)
        def b(t, f, aiuto, w=0):
            x = QPushButton(t); x.clicked.connect(lambda _=False: f()); x.setToolTip(aiuto); x.setFocusPolicy(Qt.FocusPolicy.NoFocus); x.setMinimumWidth(w); h.addWidget(x); return x
        self.b_play = b("Riproduci", self.play, "Spazio", 92); b("−10 s", lambda: self.salta(-10), "Freccia sinistra"); b("+10 s", lambda: self.salta(10), "Freccia destra"); h.addStretch()
        self.b_vivi = b("Traduci: no", self.traduci, "T: sottotitoli in italiano dal video che si sente adesso, mostrati sotto i due video", 92); self.b_migl = b("Migliora", self.migliora, "Rifà pochi secondi della zona ingrandita con SeedVR2: lento, ma con più dettaglio"); self.b_qual = b("", self.cambia_qualita, "Q: pulita = meno grana e meno blocchi; nitida = bordi più netti, per video buoni; no = spenta", 124); b("Scambia", self.scambia, "Il video di sinistra va a destra"); self.b_audio = b("", self.cambia_audio, "A: scegli quale video si sente", 118); b("Intero", self.intero, "F o doppio clic: schermo intero")
        self.volume = Cursore(Qt.Orientation.Horizontal); self.volume.setRange(0, 125); self.volume.setFixedWidth(90); self.volume.setToolTip("Volume"); self.volume.valueChanged.connect(self.vol); h.addWidget(self.volume); v.addLayout(h); h = QHBoxLayout(); h.setSpacing(8)
        self.l_sinc = QLabel(""); self.l_sinc.setObjectName("piano"); h.addWidget(self.l_sinc)
        self.b_ritocchi = [b(t, lambda s=s: self.ritocca(s), "Anticipa o ritarda il secondo video scelto, se le immagini non combaciano") for t, s in (("−1 s", -1), ("−0,04", -.04), ("+0,04", .04), ("+1 s", 1))]; h.addStretch()
        self.b_zoom = []
        for i in (0, 1): self.b_zoom.append(b("", lambda i=i: self.a_lato(i).zooma(1), "Rotella: ingrandisci. Trascina: sposta. Questo tasto: vista intera", 104)); b("Gira", lambda i=i: self.a_lato(i).gira(), "Gira di 90 gradi solo il video di %s. Tasto R: gira il video sotto il mouse" % LATI[i]); b("Specchia", lambda i=i: self.a_lato(i).specchia(), "Scambia destra e sinistra nell'immagine di %s. Tasto X: specchia il video sotto il mouse" % LATI[i])
        v.addLayout(h)
        c = QWidget(); v = QVBoxLayout(c); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0); v.addWidget(self.lati, 1); self.l_testo = QLabel(""); self.l_testo.setAlignment(Qt.AlignmentFlag.AlignCenter); self.l_testo.setWordWrap(True); self.l_testo.setFixedHeight(84); self.l_testo.hide(); v.addWidget(self.l_testo); self.striscia = QWidget(); h = QHBoxLayout(self.striscia); h.setContentsMargins(14, 12, 14, 4); h.setSpacing(14); self.l_fase = QLabel("Apro i due video"); self.l_fase.setMinimumWidth(190); h.addWidget(self.l_fase)
        self.prog = QProgressBar(); self.prog.setRange(0, 1000); self.prog.setTextVisible(False); h.addWidget(self.prog, 1); self.l_manca = QLabel("calcolo il tempo"); self.l_manca.setMinimumWidth(190); self.l_manca.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter); h.addWidget(self.l_manca); v.addWidget(self.striscia); self.t0 = time.time(); self.termine = 0; v.addWidget(self.barra); self.setCentralWidget(c); self.volume.setValue(volume); self.vol(volume); self.barra.setEnabled(False); self.scritte()
        for k, f in (("Space", self.play), ("Left", lambda: self.salta(-10)), ("Right", lambda: self.salta(10)), ("Up", lambda: self.volume.setValue(self.volume.value() + 5)), ("Down", lambda: self.volume.setValue(self.volume.value() - 5)), ("A", self.cambia_audio), ("T", self.traduci), ("R", lambda: self.sotto("gira")), ("Q", self.cambia_qualita), ("X", lambda: self.sotto("specchia")), ("F", self.intero), ("0", lambda: [x.zooma(1) for x in self.cam]), ("Escape", lambda: self.isFullScreen() and self.intero())): QShortcut(QKeySequence(k), self, activated=f)
        self.tradotto = self.cam[0]; self.testo = vivi.Testo(self, lambda: None if self.analisi or self.meta is not None else self.tradotto.istante(), self.scrivi, self.avviso, self.traduci_stato)
        if self.noto: self.b_vivi.hide()
        self.trovato.connect(self.sincronizza); self.avanza.connect(self.avanzamento); self.batte = QTimer(self); self.batte.timeout.connect(self.batti); self.batte.start(40)
        def cerca():
            try: r = noto or sincronia.trova(fa, fb, lambda *x: self.chiusa or self.avanza.emit(*x))
            except Exception as e: r = dict(ok=False, scarto=0.0, ritmo=1.0, perche="errore: %s" % e)
            if not self.chiusa: self.trovato.emit(r)
        threading.Thread(target=cerca, daemon=True).start()

    # ---- sincronia: istante in B = istante in A * ritmo + scarto
    def in_b(self, t): return t * self.ritmo + self.scarto

    def avanzamento(self, quota, resta, testo):   # il conto non salta: corregge meta' della differenza per volta
        n = time.time() + resta; self.termine = n if not self.termine else self.termine + (n - self.termine) * .5; self.l_fase.setText(testo)

    def muovi_barra(self):   # 25 volte al secondo, anche tra una misura e l'altra
        if not self.termine: return
        ora = time.time(); r = max(0.0, self.termine - ora); q = min(.99, (ora - self.t0) / max(.1, ora - self.t0 + r)); v = max(self.prog.value(), int(q * 1000))
        self.prog.setValue(v); self.l_manca.setText("%d %%  ·  %s" % (v // 10, "mancano " + self.orologio(math.ceil(r)) if r > .5 else "quasi pronto"))

    def sincronizza(self, r):
        self.scarto, self.ritmo, self.analisi, self.esito = r["scarto"], r["ritmo"], False, r

    def limiti(self):
        self.inizio = max(0.0, -self.scarto / self.ritmo); self.fine = min(self.cam[0].mp.duration, (self.cam[1].mp.duration - self.scarto) / self.ritmo); return self.fine - self.inizio > .3

    def ritocca(self, s):
        v = self.scarto; self.scarto += s
        if not self.limiti(): self.scarto = v; self.limiti(); return
        self.sinc_testo("Ritocco a mano"); self.vai(self.ora())

    def sinc_testo(self, t): self.l_sinc.setText("%s: %s s" % (t, ("%+.2f" % self.scarto).replace(".", ",")))
    def ora(self): return self.meta if self.meta is not None else min(max(self.cam[0].istante() or 0, self.inizio), self.fine)

    def vai(self, t):
        """Porta tutti e due allo stesso istante della scena. Ripartono solo quando sono pronti tutti e due."""
        if self.fine <= self.inizio: return
        t = min(max(t, self.inizio), self.fine); self.meta = t; self.dopo = 3; self.diff = []
        for c, x in zip(self.cam, (t, self.in_b(t))): c.mp.pause = True; c.mp.command_async("seek", max(0, x), "absolute+exact")

    def salta(self, s): self.vai(self.ora() + s)

    def play(self):
        if self.fine <= self.inizio: return
        self.va = not self.va
        if self.va: self.vai(self.inizio if self.ora() > self.fine - .15 else self.ora())
        else:
            if self.meta is None: self.vai(self.ora())   # in pausa i due fotogrammi si riallineano
        self.b_play.setText("Pausa" if self.va else "Riproduci")

    def passo(self, extra=0.0):   # corregge il video che NON si sente, cosi' il suono resta pulito
        b = self.ritmo * (1 + extra) if self.sente == 0 else 1.0; a = 1.0 if self.sente == 0 else 1 / (self.ritmo * (1 + extra)); self.cam[0].mp.speed, self.cam[1].mp.speed = a, b

    def batti(self):
        if self.analisi: self.muovi_barra()
        if self.analisi or not all(c.mp.duration for c in self.cam): return
        if not self.barra.isEnabled():
            r = self.esito; self.barra.setEnabled(True); self.striscia.hide()
            if not self.limiti(): self.scarto, self.ritmo = 0.0, 1.0; self.limiti(); r = dict(ok=False, perche="nessuna parte in comune")
            if self.noto: self.l_sinc.setText("Prima a sinistra, dopo a destra"); [x.hide() for x in self.b_ritocchi]
            elif r["ok"]: self.sinc_testo("Sincronizzati")
            else: self.l_sinc.setText("Non sincronizzati: %s. Regola tu:" % r["perche"])
            [c.filtra() for c in self.cam]; self.passo(); self.l_fine.setText(self.orologio(self.fine - self.inizio)); self.va = True; self.b_play.setText("Pausa"); self.vai(self.inizio); return
        if self.meta is not None:
            self.dopo -= 1
            if self.dopo <= 0 and all(c.pronto() for c in self.cam) and not self.tempo.isSliderDown():
                self.meta = None; self.passo()
                if self.va:
                    for c in self.cam: c.mp.pause = False
        elif self.va:
            a, b = self.cam[0].istante(), self.cam[1].istante()
            if a is None or b is None: return
            if a >= self.fine - .05 or any(c.mp.eof_reached for c in self.cam):
                if self.noto: return self.vai(self.inizio)
                self.va = False; self.b_play.setText("Riproduci")
                for c in self.cam: c.mp.pause = True
            else: self.controlla(a, b)
        t = self.ora(); self.l_ora.setText(self.orologio(t - self.inizio)); self.l_fine.setText(self.orologio(self.fine - self.inizio))
        if not self.tempo.isSliderDown(): self.tempo.setValue(int((t - self.inizio) / (self.fine - self.inizio) * 10000))
        if self.isFullScreen(): y = self.mapFromGlobal(self.cursor().pos()).y(); self.barra.setVisible(y > self.height() - (110 if self.barra.isVisible() else 40))

    def controlla(self, a, b):
        """Ogni istante letto e' quello dell'ultimo fotogramma mostrato: la media di 15 letture toglie l'errore di mezzo fotogramma."""
        m = [.5 / (c.mp.container_fps or 25) for c in self.cam]; self.diff.append((b + m[1]) - self.in_b(a + m[0]))
        if len(self.diff) < 15: return
        for c in self.cam: c.sorveglia()
        d = sum(self.diff) / len(self.diff); self.diff = []; self.sfaso = d
        if abs(d) > .3:
            if time.time() - self.ultimo > 3: self.ultimo = time.time(); self.vai(a)
        else: self.passo(-max(-.04, min(.04, d)) if abs(d) > .008 else 0.0)

    # ---- comandi
    def a_lato(self, i): return self.lati.widget(i)
    def sotto(self, che):   # tasti R e X: il video sotto il mouse
        for c in self.cam:
            if c.rect().contains(c.mapFromGlobal(self.cursor().pos())): getattr(c, che)()
    def scambia(self): self.lati.insertWidget(0, self.lati.widget(1)); self.scritte()
    def cambia_audio(self): self.sente = 1 - self.sente; self.passo(); self.scritte()
    def traduci(self):   # 30-12-26: stesso suono nei due video: basta tradurne uno. Cambiare l'audio non ricomincia il lavoro
        if self.noto or not self.barra.isEnabled(): return
        if self.testo.acceso: return self.testo.spegni()
        if any(isinstance(x, migliora.Finestra) and not x.esito for x in self.figlie): return self.avviso("Migliora sta usando la scheda video. Aspetta la fine o annullalo.")
        self.tradotto = self.cam[self.sente]; self.testo.accendi(self.tradotto.file, self.tradotto.mp)

    def traduci_stato(self, si): self.b_vivi.setText("Traduci: " + ("sì" if si else "no")); self.l_testo.setVisible(si)

    def scrivi(self, t, a): self.l_testo.setStyleSheet("background:#000;font-size:%s" % ("26px;font-weight:600;color:#fff" if t else "15px;color:#a4a9b3")); self.l_testo.setText(t or a)

    def migliora(self):
        m = migliora.menu(self, [("Video di " + LATI[i], self.a_lato(i).pezzo) for i in (0, 1)], self.avviso, self.avvia_migliora)
        if m: m.exec(self.b_migl.mapToGlobal(self.b_migl.rect().topLeft()) - QPoint(0, m.sizeHint().height()))

    def avviso(self, t): QMessageBox.information(self, "Multi cam", t)

    def avvia_migliora(self, pezzo, durata):
        if any(isinstance(x, migliora.Finestra) and not x.esito for x in self.figlie): return self.avviso("Un lavoro è già in corso. Aspetta la fine o annullalo.")
        self.testo.spegni()
        if self.va: self.play()   # in pausa: la scheda video serve tutta a SeedVR2
        f = migliora.Finestra(pezzo, durata, self.stile, self.orologio, self.windowIcon()); f.pronto.connect(self.prima_dopo); self.figlie = [x for x in self.figlie if x.isVisible()] + [f]; f.show()

    def prima_dopo(self, a, b): w = prima_e_dopo(a, b, self.stile, self.Cursore, self.orologio, self.uscita, self.volume.value(), self.windowIcon()); self.figlie.append(w)

    def cambia_qualita(self):
        n = qualita.MODI[(qualita.MODI.index(self.cam[0].modo) + 1) % 3]
        for c in self.cam: c.modo = n; c.lento = False; c.filtra()
        self.scritte()
    def vol(self, v):
        for c in self.cam: c.mp.volume = v

    def scritte(self):
        for i in (0, 1): self.b_zoom[i].setText(("%s %.1f×" % (LATI[i].capitalize(), self.a_lato(i).zoom)).replace(".", ","))
        for i, c in enumerate(self.cam): c.mp.mute = i != self.sente
        self.b_qual.setText("Qualità: " + ("ridotta" if any(c.lento for c in self.cam) else self.cam[0].modo))
        self.b_audio.setText("Audio: " + LATI[self.lati.indexOf(self.cam[self.sente])])

    def intero(self):
        if self.isFullScreen(): self.showNormal(); self.barra.show()
        else: self.barra.hide(); self.showFullScreen()

    def closeEvent(self, e):
        self.chiusa = True; self.batte.stop(); self.testo.chiudi()
        for x in self.figlie:
            if x.isVisible(): x.close()
        for c in self.cam: c.attesa.stop(); c.mp.terminate()
        e.accept()


def prima_e_dopo(a, b, stile, Cursore, orologio, uscita, volume, icona):
    """I due pezzi di migliora.py affiancati: a sinistra prima, a destra dopo, sempre allineati, si ripetono."""
    w = MultiCam(a, b, stile, Cursore, orologio, uscita, volume, noto=dict(ok=True, scarto=0.0, ritmo=1.0, quota=1.0, perche="")); w.setWindowTitle("Prima (sinistra) e dopo (destra) – " + os.path.basename(b)); w.setWindowIcon(icona); w.show(); w.raise_(); return w
