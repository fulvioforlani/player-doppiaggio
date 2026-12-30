# -*- coding: utf-8 -*-
"""«Migliora questo pezzo» (29-12-26): prende pochi secondi della zona che si vede, li rifa' con SeedVR2 e apre Prima | Dopo.
Motore e modelli: SeedVR2 dentro ComfyUI (config.json). Una finestra mostra la fase (attesa, memoria, caricamento del modello, lavoro), quanto manca e l'uso della scheda video. Risultati in Videos/Migliorati."""
import json, math, os, re, subprocess, sys, threading, time
import config
from PyQt6.QtCore import QObject, Qt, QTimer, pyqtSignal
from PyQt6.QtWidgets import QHBoxLayout, QLabel, QMenu, QProgressBar, QPushButton, QVBoxLayout, QWidget

HOME = os.path.expanduser("~"); AI = config.leggi("comfyui"); PY = os.path.join(AI, "venv", "Scripts", "python.exe"); SEED = os.path.join(AI, "custom_nodes", "ComfyUI-SeedVR2_VideoUpscaler"); MODELLI = os.path.join(AI, "models", "SEEDVR2")
SERVONO = ("seedvr2_ema_3b_fp8_e4m3fn.safetensors", "ema_vae_fp16.safetensors"); USCITA = os.path.join(HOME, "Videos", "Migliorati"); TEMPI = os.path.join(USCITA, ".tempi.json"); BASH = r"C:\Program Files\Git\bin\bash.exe"; GPU = config.leggi("gpu").replace("\\", "/"); HOLDER = os.path.join(HOME, ".gpu-lock", "holder")
NOWIN = 0x08000000; BORDO = 8
FASI = ("avvio", "codifica", "modello", "ricostruzione", "decodifica", "finitura", "salvataggio")
NOMI = dict(avvio="Carico il primo modello nella scheda video", codifica="Leggo le immagini", modello="Carico SeedVR2 nella scheda video", ricostruzione="Ricostruisco i dettagli", decodifica="Creo le immagini nuove", finitura="Sistemo i colori", salvataggio="Salvo il video")
# secondi: fissi per le fasi di caricamento, per milione di punti e fotogramma per le altre. Dopo ogni lavoro si aggiornano con i tempi veri.
PARTENZA = dict(avvio=20, codifica=.5, modello=15, ricostruzione=1.7, decodifica=1.2, finitura=.1, salvataggio=6); FISSE = ("avvio", "modello", "salvataggio")


def tempi(classe):
    try: return {**PARTENZA, **json.load(open(TEMPI, encoding="utf-8")).get(classe, {})}
    except (OSError, ValueError): return dict(PARTENZA)


class Pezzo:
    """Che cosa fare: file, istante, durata, zona visibile (x0, y0, x1, y1 da 0 a 1 sull'immagine gia' girata e specchiata) e misure dell'immagine girata."""
    def __init__(self, file, inizio, zona, w, h, giro=0, specchio=False, fps=30):
        self.file, self.inizio, self.giro, self.specchio, self.fps = file, inizio, giro, specchio, min(fps or 30, 30.0); p = lambda v: int(round(v / 2)) * 2
        x0, y0, x1, y1 = p(zona[0] * w), p(zona[1] * h), p(zona[2] * w), p(zona[3] * h); self.zona = (x0, y0, max(32, min(x1, p(w - .99)) - x0), max(32, min(y1, p(h - .99)) - y0))
        a, b = max(0, x0 - BORDO), max(0, y0 - BORDO); self.larga = (a, b, min(p(w - .99), x0 + self.zona[2] + BORDO) - a, min(p(h - .99), y0 + self.zona[3] + BORDO) - b)
        c, l = sorted(self.larga[2:]); self.corto = c
        m = 1080 if c > 540 else 720; self.uscita = int(min(4 * c, m, math.sqrt((2.1e6 if m == 1080 else .95e6) * c / l)) // 2 * 2); self.mpx = self.uscita ** 2 * l / c / 1e6
        self.classe = "piccola" if self.mpx <= .7 else "media" if self.mpx <= 1 else "grande"

    def troppo_grande(self): return self.uscita < self.corto   # l'uscita sarebbe piu' piccola dell'originale

    def stima(self, durata):
        t = tempi(self.classe); n = durata * self.fps; return {k: t[k] if k in FISSE else t[k] * n * self.mpx for k in FASI}

    def filtro(self, z):
        g = {0: "", 90: "transpose=1,", 180: "hflip,vflip,", 270: "transpose=2,"}[self.giro % 360]
        return "scale=trunc(iw*sar/2)*2:ih,setsar=1," + g + ("hflip," if self.specchio else "") + "crop=%d:%d:%d:%d" % (z[2], z[3], z[0], z[1])


def durata_a_parole(s): return "meno di 1 minuto" if s < 50 else "circa %d minut%s" % (round(s / 60), "o" if round(s / 60) == 1 else "i") if s < 5400 else ("circa %.1f ore" % (s / 3600)).replace(".", ",")


class Lavoro(QObject):
    fase = pyqtSignal(str, float); finito = pyqtSignal(str, str); fallito = pyqtSignal(str)   # testo, secondi che mancano (-1 = non si sa)

    def __init__(self, pezzo, durata):
        super().__init__(); self.pz, self.durata = pezzo, durata; self.fermo = threading.Event(); self.chiuso = threading.Event(); self.p = None; self.gruppo = None; self.nome = "migliora-pezzo-%d" % (time.time() * 10 % 1e6); self.mia = False

    def avvia(self): threading.Thread(target=self._gira, daemon=True).start()
    def _gpu(self, *a): return 0 if not GPU else subprocess.run([BASH, GPU, *a], stdin=subprocess.DEVNULL, capture_output=True, env=dict(os.environ, GPU_OWNER_PID=str(os.getpid())), creationflags=NOWIN).returncode

    def _chi(self):
        try: return open(HOLDER, encoding="utf-8").read().split("\t")[0]
        except OSError: return ""

    def _attesa(self):   # finche' la scheda non e' nostra: dice chi la usa; poi rinnova la prenotazione, che scade dopo 30 minuti
        nostra = 0
        while not self.mia and not self.chiuso.wait(.7):
            c = self._chi(); nostra = nostra or (time.time() if c == self.nome else 0)
            self.fase.emit(("Libero la memoria della scheda video" if time.time() - nostra < 8 else "L'AI locale sta rispondendo: aspetto al massimo 5 minuti (%d:%02d)" % divmod(int(time.time() - nostra), 60)) if c == self.nome else "Aspetto: la scheda video è occupata" + (" da «%s»" % c if c else ""), -1)
        while not self.chiuso.wait(600):
            try:
                c = open(HOLDER, encoding="utf-8").read().rstrip("\n").split("\t")
                if c[0] == self.nome: c[2] = str(int(time.time())); open(HOLDER, "w", encoding="utf-8", newline="\n").write("\t".join(c) + "\n")
            except (OSError, IndexError): pass

    def _ff(self, *a):
        r = subprocess.run(["ffmpeg", "-y", "-v", "error", *a], stdin=subprocess.DEVNULL, capture_output=True, text=True, encoding="utf-8", errors="replace", creationflags=NOWIN)
        if r.returncode: raise RuntimeError("ffmpeg: " + r.stderr.strip()[-300:])

    def _gira(self):
        pz = self.pz; tmp = os.path.join(USCITA, ".lavoro", self.nome); base = os.path.join(USCITA, "%s_%02d-%02d_%s" % (re.sub(r"[^\w\- ]", "_", os.path.splitext(os.path.basename(pz.file))[0])[:60], pz.inizio // 60, pz.inizio % 60, time.strftime("%H%M%S")))
        prima, dopo, ing, usc = base + "_prima.mp4", base + "_dopo.mp4", os.path.join(tmp, "in.mp4"), os.path.join(tmp, "out.mp4"); bene = False
        try:
            os.makedirs(tmp, exist_ok=True); self.fase.emit("Preparo il pezzo", -1); taglio = ("-ss", "%.3f" % pz.inizio, "-i", pz.file, "-t", str(self.durata))
            self._ff(*taglio, "-an", "-vf", pz.filtro(pz.larga), "-r", "%.4f" % pz.fps, "-c:v", "libx264", "-crf", "2", "-preset", "veryfast", "-pix_fmt", "yuv420p", ing)
            self._ff(*taglio, "-map", "0:v:0", "-map", "0:a:0?", "-vf", pz.filtro(pz.zona), "-r", "%.4f" % pz.fps, "-c:v", "libx264", "-crf", "10", "-preset", "fast", "-pix_fmt", "yuv420p", "-c:a", "aac", prima)
            threading.Thread(target=self._attesa, daemon=True).start()
            while not self.fermo.is_set() and self._gpu("acquire", self.nome, "--wait", "3"): pass
            if self.fermo.is_set(): return
            if config.leggi("libera_gpu"): sys.path.insert(0, config.leggi("libera_gpu")); import elabora; elabora.libera_gpu()
            self.mia = True
            for prova in (0, 1):
                if self.fermo.is_set(): return
                testo = self._seed(ing, usc, prova)
                if os.path.isfile(usc) and os.path.getsize(usc): break
            if self.fermo.is_set(): return
            if not os.path.isfile(usc) or not os.path.getsize(usc): raise RuntimeError("la memoria della scheda video non basta. Chiudi gli altri programmi AI e riprova, oppure ingrandisci di più." if "out of memory" in testo.lower() else "SeedVR2 si è fermato: " + testo[-300:])
            self.fase.emit(NOMI["salvataggio"], 4); r = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0", usc], capture_output=True, text=True, stdin=subprocess.DEVNULL, creationflags=NOWIN).stdout.strip().split(",")
            k, q = int(r[0]) / pz.larga[2], int(r[1]) / pz.larga[3]; e = lambda v: int(v // 2 * 2)   # toglie il bordo in piu', che serviva solo da contesto
            self._ff("-i", usc, "-i", prima, "-map", "0:v", "-map", "1:a?", "-vf", "crop=%d:%d:%d:%d" % (e(pz.zona[2] * k), e(pz.zona[3] * q), e((pz.zona[0] - pz.larga[0]) * k), e((pz.zona[1] - pz.larga[1]) * q)), "-c:v", "libx264", "-crf", "14", "-preset", "medium", "-pix_fmt", "yuv420p", "-c:a", "copy", dopo)
            bene = True; self.finito.emit(prima, dopo)
        except Exception as e:
            if not self.fermo.is_set(): self.fallito.emit(str(e))
        finally:
            self.chiuso.set(); self._gpu("release", self.nome) if self._chi() == self.nome else None
            for f in (ing, usc) + (() if bene else (prima, dopo)):
                try: os.remove(f)
                except OSError: pass
            try: os.rmdir(tmp)
            except OSError: pass

    def _seed(self, ing, usc, prova):
        """Lancia SeedVR2 e ricava fase e tempo dalle sue righe. prova 1 = opzioni con meno memoria."""
        c = self.pz.classe; opz = {"piccola": ["--batch_size", "21", "--blocks_to_swap", "16", "--cache_dit", "--cache_vae"], "media": ["--batch_size", "9", "--blocks_to_swap", "16", "--vae_encode_tiled", "--vae_decode_tiled", "--vae_encode_tile_size", "768", "--vae_decode_tile_size", "512"],
               "grande": ["--batch_size", "5", "--temporal_overlap", "1", "--blocks_to_swap", "32", "--vae_encode_tiled", "--vae_decode_tiled", "--vae_encode_tile_size", "512", "--vae_decode_tile_size", "512", "--vae_offload_device", "cpu"]}[c]
        if prova: opz = ["--batch_size", "5", "--blocks_to_swap", "32", "--vae_encode_tiled", "--vae_decode_tiled", "--vae_encode_tile_size", "512", "--vae_decode_tile_size", "512", "--vae_offload_device", "cpu"]
        st = self.pz.stima(self.durata); ora = {"fase": "avvio", "da": time.time(), "k": 0, "n": 0}; veri = {}; fatto = threading.Event()
        def passa(f):
            if f == ora["fase"] or FASI.index(f) < FASI.index(ora["fase"]): return
            veri[ora["fase"]] = time.time() - ora["da"]; ora.update(fase=f, da=time.time(), k=0, n=0)
        def dillo():
            while not fatto.wait(.5):
                f = ora["fase"]; sp = time.time() - ora["da"]; k, n = ora["k"], ora["n"]; resta = sp / k * (n - k) if k and n else max(st[f] - sp, st[f] * .05)
                self.fase.emit(NOMI[f] + (" (%d di %d)" % (min(k + 1, n), n) if n > 1 else ""), resta + sum(st[x] for x in FASI[FASI.index(f) + 1:]))
        self.p = subprocess.Popen([PY, "inference_cli.py", ing, "--output", usc, "--model_dir", MODELLI, "--dit_model", SERVONO[0], "--resolution", str(self.pz.uscita), "--dit_offload_device", "cpu", "--color_correction", "lab", "--video_backend", "ffmpeg"] + opz, cwd=SEED, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                                  env=dict(os.environ, PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONUNBUFFERED="1"), text=True, encoding="utf-8", errors="replace", creationflags=NOWIN); self.gruppo = lega(self.p)
        if self.fermo.is_set(): self.ferma()
        threading.Thread(target=dillo, daemon=True).start(); righe = []
        for r in self.p.stdout:
            righe.append(r)
            if m := re.search(r"(Encoding|Upscaling|Decoding|Post-processing) batch (\d+)/(\d+)", r): passa({"Encoding": "codifica", "Upscaling": "ricostruzione", "Decoding": "decodifica", "Post-processing": "finitura"}[m[1]]); ora["k"], ora["n"] = int(m[2]) - 1, int(m[3])
            elif "Phase 2" in r: passa("modello")
            elif "Phase 3" in r: passa("decodifica")
            elif "Phase 4" in r: passa("finitura")
        self.p.wait(); fatto.set(); veri[ora["fase"]] = time.time() - ora["da"]; self.righe = righe
        if self.p.returncode == 0 and not prova and os.path.isfile(usc): self._impara(veri)
        return "".join(righe[-40:])

    def _impara(self, veri):   # la stima del prossimo lavoro usa i tempi di questo
        try: d = json.load(open(TEMPI, encoding="utf-8"))
        except (OSError, ValueError): d = {}
        u = self.durata * self.pz.fps * self.pz.mpx; d[self.pz.classe] = {k: round(v if k in FISSE else v / u, 4) for k, v in veri.items()}
        try: json.dump(d, open(TEMPI, "w", encoding="utf-8"), indent=1)
        except OSError: pass

    def ferma(self):
        self.fermo.set()
        if self.p and self.p.poll() is None: subprocess.run(["taskkill", "/PID", str(self.p.pid), "/T", "/F"], stdin=subprocess.DEVNULL, capture_output=True, creationflags=NOWIN)


def lega(p):   # il motore muore con il player (come in player.pyw)
    import ctypes; k = ctypes.WinDLL("kernel32", use_last_error=True); k.CreateJobObjectW.restype = ctypes.c_void_p
    j = k.CreateJobObjectW(None, None); b = (ctypes.c_ubyte * 144)(); b[17] = 0x20
    if not k.SetInformationJobObject(ctypes.c_void_p(j), 9, b, 144) or not k.AssignProcessToJobObject(ctypes.c_void_p(j), ctypes.c_void_p(int(p._handle))): return None
    return j


class Finestra(QWidget):
    """Avanzamento: barra del lavoro, quanto manca, uso della scheda video dal vivo."""
    scheda = pyqtSignal(int, int, int); pronto = pyqtSignal(str, str); chiusa_ora = pyqtSignal()

    def __init__(self, pezzo, durata, stile, orologio, icona=None):
        super().__init__(); self.setWindowTitle("Migliora questo pezzo"); self.setFixedSize(620, 330); self.setStyleSheet(stile + "QProgressBar#scheda::chunk{background:#6f9f8c}"); self.orologio = orologio; self.t0 = time.time(); self.termine = 0; self.viva = True; self.esito = ""
        if icona: self.setWindowIcon(icona)
        v = QVBoxLayout(self); v.setContentsMargins(26, 20, 26, 20); v.setSpacing(8); l = QLabel(self.fontMetrics().elidedText(os.path.basename(pezzo.file), Qt.TextElideMode.ElideMiddle, 560)); l.setObjectName("piano"); v.addWidget(l)
        self.l_resta = QLabel("--:--"); self.l_resta.setObjectName("grande"); v.addWidget(self.l_resta); self.l_sotto = QLabel("%s secondi, da %s. Tempo stimato: %s" % (durata, orologio(pezzo.inizio), durata_a_parole(sum(pezzo.stima(durata).values())))); self.l_sotto.setObjectName("piano"); v.addWidget(self.l_sotto); v.addSpacing(8)
        self.prog = QProgressBar(); self.prog.setRange(0, 0); self.prog.setTextVisible(False); v.addWidget(self.prog); h = QHBoxLayout(); self.l_fase = QLabel("Preparo il pezzo"); h.addWidget(self.l_fase, 1); self.l_pct = QLabel(""); h.addWidget(self.l_pct); v.addLayout(h); v.addSpacing(8)
        h = QHBoxLayout(); self.l_gpu = QLabel("Scheda video"); self.l_gpu.setMinimumWidth(330); self.l_gpu.setObjectName("piano"); h.addWidget(self.l_gpu); self.p_gpu = QProgressBar(); self.p_gpu.setObjectName("scheda"); self.p_gpu.setRange(0, 100); self.p_gpu.setTextVisible(False); h.addWidget(self.p_gpu, 1); v.addLayout(h); v.addStretch()
        h = QHBoxLayout(); h.addStretch(); self.b_ann = QPushButton("Annulla"); self.b_ann.clicked.connect(self.close); h.addWidget(self.b_ann); v.addLayout(h)
        self.lav = Lavoro(pezzo, durata); self.lav.fase.connect(self.passo); self.lav.finito.connect(self.fine); self.lav.fallito.connect(self.errore); self.scheda.connect(self.uso); self.batte = QTimer(self); self.batte.timeout.connect(self.batti); self.batte.start(100)
        threading.Thread(target=self._misura, daemon=True).start(); self.lav.avvia()

    def _misura(self):
        while self.viva:
            try: r = subprocess.run(["nvidia-smi", "--query-gpu=utilization.gpu,memory.used,memory.total", "--format=csv,noheader,nounits"], stdin=subprocess.DEVNULL, capture_output=True, text=True, creationflags=NOWIN, timeout=10).stdout.split(","); a = [int(x) for x in r]
            except (OSError, ValueError, subprocess.SubprocessError): a = []
            if self.viva and len(a) == 3: self.scheda.emit(*a)
            time.sleep(1)

    def uso(self, u, m, t): self.p_gpu.setValue(u); self.l_gpu.setText(("Scheda video al %d %%  ·  memoria %.1f di %.0f GB" % (u, m / 1024, t / 1024)).replace(".", ","))

    def passo(self, testo, resta):
        self.l_fase.setText(testo)
        if resta < 0: return
        n = time.time() + resta
        if not self.termine: self.termine = n; self.t0 = time.time(); self.prog.setRange(0, 1000)
        else: self.termine += (n - self.termine) * .15   # mezzo secondo per volta: corregge piano, senza salti

    def batti(self):
        if not self.termine or self.esito: return
        ora = time.time(); r = max(1, self.termine - ora); q = max(self.prog.value(), int(min(.99, (ora - self.t0) / (ora - self.t0 + r)) * 1000)); self.prog.setValue(q); self.l_pct.setText("%d %%" % (q // 10)); self.l_resta.setText(self.orologio(r))

    def fine(self, prima, dopo): self.esito = "fatto"; self.pronto.emit(prima, dopo); self.close()
    def errore(self, t):
        self.esito = "errore"; self.prog.setRange(0, 1000); self.prog.setValue(0); self.l_resta.setText("Non riuscito"); self.l_pct.setText(""); self.l_fase.setText(""); self.l_sotto.setWordWrap(True); self.l_sotto.setText(t[:300]); self.b_ann.setText("Chiudi")

    def closeEvent(self, e):
        self.viva = False; self.batte.stop()
        if not self.esito: self.esito = "annullato"; self.lav.blockSignals(True); threading.Thread(target=self.lav.ferma).start()
        self.chiusa_ora.emit(); e.accept()


def menu(chi, lati, avvisa, avvia):
    """Tendina: per ogni video, 3, 5 o 10 secondi con il tempo di lavoro. lati = [(nome, funzione che da' il Pezzo)]."""
    manca = [f for f in SERVONO if not os.path.isfile(os.path.join(MODELLI, f))]
    if manca: return avvisa("Manca il modello di SeedVR2: " + ", ".join(manca))
    m = QMenu(chi); t = m.addAction("Rifà la zona che vedi, da questo punto in avanti"); t.setEnabled(False)
    for nome, dammi in lati:
        p = dammi()
        if p is None: continue
        s = m.addMenu(nome) if nome else m
        if p.troppo_grande(): a = s.addAction("Zona troppo grande: ingrandisci con la rotella"); a.setEnabled(False); continue
        for d in (3, 5, 10): s.addAction("%d secondi: %s" % (d, durata_a_parole(sum(p.stima(d).values())))).triggered.connect(lambda _=False, p=p, d=d: avvia(p, d))
    return m
