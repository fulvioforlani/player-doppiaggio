# -*- coding: utf-8 -*-
"""Sottotitoli italiani mentre il video va (30-12-26): parte comune del player e di Multi cam. Il motore e' sottotitoli_vivi.py."""
import hashlib, json, math, os, subprocess, tempfile, threading, time
from PyQt6.QtCore import QObject, QTimer, pyqtSignal
from PyQt6.QtWidgets import QFileDialog
import config
from migliora import lega

QUI = os.path.dirname(os.path.abspath(__file__)); HOME = os.path.expanduser("~"); GPU = config.leggi("gpu").replace("\\", "/"); BASH = r"C:\Program Files\Git\bin\bash.exe"; NOWIN = 0x08000000
ASCOLTO = config.leggi("python_testi"); REGISTRO = os.path.join(QUI, "sottotitoli.log"); MEMORIA = os.path.join(HOME, "Videos", "Doppiati", ".sottotitoli")


class Lavoro(QObject):
    """30-12-26: sottotitoli italiani mentre il video va (sottotitoli_vivi.py). Legge in anticipo dal punto che si guarda, poi finisce il resto e lascia la scheda."""
    fase = pyqtSignal(str); riga = pyqtSignal(object); fatto = pyqtSignal(object); parla = pyqtSignal(str); finito = pyqtSignal(str); fallito = pyqtSignal(str)

    def __init__(self, file, traccia, durata, da, lingua, fatti):
        super().__init__(); self.sorgente = file; self.p = None; self.fermo = threading.Event(); self.chiuso = threading.Event(); self.prenotata = False; self.nome = "player-sottotitoli-%d" % (time.time() * 10 % 1e6); self.dati = (traccia, durata, da, lingua, fatti); self.pos = os.path.join(tempfile.gettempdir(), self.nome + ".txt"); self.dove(da)

    def avvia(self): threading.Thread(target=self._gira, daemon=True).start()

    def _gpu(self, *a):   # GPU_PRIORITA come il traduttore del plugin: chi guarda passa davanti agli altri lavori
        if not GPU: return 0
        return subprocess.run([BASH, GPU, *a], stdin=subprocess.DEVNULL, capture_output=True, env=dict(os.environ, GPU_OWNER_PID=str(os.getpid()), GPU_PRIORITA="1"), creationflags=NOWIN).returncode

    def _tieni(self):   # il blocco scade dopo 30 minuti: si rinnova
        f = os.path.join(HOME, ".gpu-lock", "holder")
        while not self.chiuso.wait(600):
            try:
                c = open(f, encoding="utf-8").read().rstrip("\n").split("\t")
                if c[0] == self.nome: c[2] = str(int(time.time())); open(f, "w", encoding="utf-8", newline="\n").write("\t".join(c) + "\n")
            except (OSError, IndexError): pass

    def ferma(self):
        self.fermo.set()
        if self.p and self.p.poll() is None: subprocess.run(["taskkill", "/PID", str(self.p.pid), "/T", "/F"], capture_output=True, creationflags=NOWIN)

    def dove(self, s):
        try: open(self.pos, "w", encoding="utf-8").write("%.2f" % s)
        except OSError: pass

    def _gira(self):
        try:
            tr, dur, da, lingua, fatti = self.dati; self.fase.emit("Sottotitoli: aspetto la scheda video"); 
            while not self.fermo.is_set():
                if self._gpu("acquire", self.nome, "--wait", "3") == 0: self.prenotata = True; break
            if self.fermo.is_set(): return
            threading.Thread(target=self._tieni, daemon=True).start()
            self.p = subprocess.Popen([ASCOLTO, "-X", "utf8", "-u", os.path.join(QUI, "sottotitoli_vivi.py"), self.sorgente, str(tr), str(dur), str(da)], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace",
                                      env=dict(os.environ, VIVI_POS=self.pos, VIVI_LINGUA=lingua, VIVI_FATTI=json.dumps(fatti)), creationflags=NOWIN)
            self.gruppo = lega(self.p); err = "il motore si è fermato"; fine = None; righe = ["--- " + time.strftime("%d-%m-%y")]
            if self.fermo.is_set(): self.ferma()
            for r in self.p.stdout:
                k, _, t = r.rstrip().partition(" ")
                if k == "##S": self.riga.emit(json.loads(t))
                elif k == "##B": self.fatto.emit(json.loads(t))
                elif k == "##L": self.parla.emit(t)
                elif k == "##F": self.fase.emit("Sottotitoli: " + t[:1].lower() + t[1:])
                elif k == "##FINE": fine = t
                elif k == "ERRORE:": err = t
                if k != "##S" and k != "##B" and not k.startswith("W1"): righe.append("%s %s" % (time.strftime("%H:%M:%S"), r.rstrip()[:300]))
            self.p.wait()
            if self.fermo.is_set(): return
            self.finito.emit(fine) if fine is not None else self.fallito.emit(err)
        except Exception as e:
            if not self.fermo.is_set(): self.fallito.emit(str(e))
        finally:
            self.chiuso.set()
            try: open(REGISTRO, "a", encoding="utf-8").write("\n".join(righe) + "\n") if "righe" in locals() else None
            except OSError: pass
            if self.prenotata: self._gpu("release", self.nome)
            try: os.remove(self.pos)
            except OSError: pass


class Testo(QObject):
    """Accende, spegne e mostra. istante() = secondi del video tradotto, o None; scrivi(testo, avviso) lo mette sullo schermo; cambiato(si) aggiorna il pulsante."""
    ultimo = None   # la scheda video regge un lavoro alla volta: chi si accende spegne l'altra finestra

    def __init__(self, padre, istante, scrivi, avviso, cambiato):
        super().__init__(padre); self.istante, self.scrivi, self.avviso, self.cambiato = istante, scrivi, avviso, cambiato; self.acceso = False; self.lav = None; self.vecchi = []; self.vuota(); self.vista = ("", ""); self.pos = -9
        self.t = QTimer(self); self.t.timeout.connect(self.mostra); self.t.start(60)

    def vuota(self): self.righe, self.tratti, self.lingua, self.msg, self.file = [], [], "", "", ""

    def accendi(self, file, mp):
        """file aperto in mp: traduce la traccia audio che si sente."""
        self.ferma(); tr = [x["id"] for x in mp.track_list if x["type"] == "audio"]
        if not tr: self.spegni(); return self.avviso("Questo video non ha audio: non c'è niente da tradurre.")
        if Testo.ultimo and Testo.ultimo is not self and Testo.ultimo.acceso: Testo.ultimo.spegni()
        Testo.ultimo = self; self.acceso = True; self.cambiato(True); i = tr.index(mp.aid) if mp.aid in tr else 0; n = self.durata = mp.duration; self.file = file
        st = os.stat(file); k = "%s|%d|%d|traccia%d|vivi" % (os.path.abspath(file).lower(), st.st_size, int(st.st_mtime), tr[i]); self.memo = os.path.join(MEMORIA, hashlib.sha1(k.encode()).hexdigest()[:20] + ".json")
        try: d = json.load(open(self.memo, encoding="utf-8")); self.righe, self.tratti, self.lingua = d["righe"], d["tratti"], d["lingua"]   # quello che e' gia' tradotto resta
        except (OSError, ValueError, KeyError): pass
        p = 0.0
        for a, b in sorted(self.tratti): p = max(p, b) if a <= p + .5 else p
        if p >= n - .5: return   # tutto gia' pronto
        v = self.lav = Lavoro(file, i, n, self.istante() or 0, self.lingua, self.tratti); v.fase.connect(lambda t: setattr(self, "msg", t)); v.parla.connect(lambda t: setattr(self, "lingua", t))
        v.riga.connect(self.nuova); v.fatto.connect(lambda t: (self.tratti.append(t), self.ricorda())); v.finito.connect(self.finito); v.fallito.connect(self.errore); v.avvia()

    def spegni(self): self.acceso = False; self.ferma(); self.cambiato(False)

    def ferma(self):
        if self.lav: v, self.lav = self.lav, None; self.ricorda(); v.blockSignals(True); self.vecchi = [x for x in self.vecchi if not x.chiuso.is_set()] + [v]; threading.Thread(target=v.ferma, daemon=True).start()
        self.vuota()

    def chiudi(self):
        self.t.stop(); self.acceso = False; self.ferma()
        for v in self.vecchi: v.chiuso.wait(10)
        if Testo.ultimo is self: Testo.ultimo = None

    def ricorda(self):
        if not self.tratti: return
        try: os.makedirs(MEMORIA, exist_ok=True); t = self.memo + ".tmp"; json.dump({"lingua": self.lingua, "tratti": self.tratti, "righe": self.righe}, open(t, "w", encoding="utf-8"), ensure_ascii=False); os.replace(t, self.memo)
        except OSError: pass

    def nuova(self, r): self.righe = sorted([x for x in self.righe if abs(x["da"] - r["da"]) > .05] + [r], key=lambda x: x["da"])

    def finito(self, t):
        self.ricorda(); self.lav = None; self.msg = ""
        if t: self.spegni(); self.avviso(t + " in questo video.")

    def errore(self, t): self.spegni(); self.avviso("Sottotitoli non riusciti: " + t)

    def quale(self, p):
        for i, r in enumerate(self.righe):
            if r["da"] > p: break
            dopo = self.righe[i + 1]["da"] if i + 1 < len(self.righe) else 1e9; t = r["testo"]; fine = min(dopo, max(r["a"] + .25, r["da"] + max(1, len(t) / 16)))   # resta il tempo di leggerla
            if p < fine:
                if len(t) <= 84: return t
                n = math.ceil(len(t) / 84); pezzi = [""]   # battuta lunga: un pezzo per volta, al massimo due righe
                for w in t.split():
                    if len(pezzi[-1]) + len(w) > len(t) / n + 6 and len(pezzi) < n: pezzi.append("")
                    pezzi[-1] = (pezzi[-1] + " " + w).strip()
                return pezzi[min(len(pezzi) - 1, int((p - r["da"]) / (fine - r["da"]) * len(pezzi)))]
        return ""

    def mostra(self):
        t = a = ""; p = self.istante() if self.acceso else None
        if p is not None:
            t = self.quale(p)
            if self.lav:
                if abs(p - self.pos) > .5: self.pos = p; self.lav.dove(p)
                if self.msg and not t and not any(x <= p + .1 and p < y for x, y in self.tratti): a = self.msg + "…"
        if (t, a) != self.vista: self.vista = (t, a); self.scrivi(t, a)

    def srt(self):
        def o(s): m = round(s * 1000); return "%02d:%02d:%02d,%03d" % (m // 3600000, m // 60000 % 60, m // 1000 % 60, m % 1000)
        r = self.righe; return "".join("%d\n%s --> %s\n%s\n\n" % (i + 1, o(x["da"]), o(min(r[i + 1]["da"] if i + 1 < len(r) else 1e9, max(x["a"] + .25, x["da"] + 1))), x["testo"]) for i, x in enumerate(r))

    def salva_srt(self, finestra):
        if not self.acceso: return self.avviso("Prima accendi «Traduci» (tasto T).")
        if self.lav: return self.avviso("I sottotitoli sono pronti al %d %%. Riprova quando il lavoro è finito." % min(99, 100 * sum(b - a for a, b in self.tratti) / (self.durata or 1)))
        f, _ = QFileDialog.getSaveFileName(finestra, "Salva i sottotitoli", os.path.splitext(self.file)[0] + ".srt", "Sottotitoli (*.srt)")
        if f:
            try: open(f, "w", encoding="utf-8-sig").write(self.srt())
            except OSError as e: self.avviso("Salvataggio non riuscito: %s" % e)
