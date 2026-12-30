# -*- coding: utf-8 -*-
"""Trova di quanto sono sfasati due video della stessa scena, dal suono (29-12-26, Multi cam del Player Doppiaggio).
Risultato: istante in B = istante in A * ritmo + scarto. Il ritmo corregge gli orologi diversi delle due telecamere.
Uso di prova: python sincronia.py video1 video2"""
import subprocess, sys, time
from concurrent.futures import ThreadPoolExecutor
import numpy as np

SR = 8000; PASSO = 80   # impronta: 100 valori al secondo
NOWIN = 0x08000000 if sys.platform == "win32" else 0


def durata(file):
    r = subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", file], stdin=subprocess.DEVNULL, capture_output=True, text=True, creationflags=NOWIN)
    try: return float(r.stdout)
    except ValueError: return 0.0


class Conto:
    """Quanto manca (s): lettura del suono misurata dal vivo, fasi dopo stimate dai tempi misurati il 29-12-26 (film di 1,6 ore)."""
    def __init__(self, dire, ore): self.dire, self.ore, self.t0, self.pct, self.letti = dire, ore, time.time(), 0.0, [0.0, 0.0]; self.dopo = 2.1 * sum(ore) + 1.5
    def manda(self, resta, testo):
        sp = time.time() - self.t0; self.pct = max(self.pct, min(.99, sp / (sp + max(resta, .05)))); self.dire(self.pct, resta, testo)
    def lettura(self, i, q):   # i 2 video si leggono insieme: conta il piu' lento
        self.letti[i] = min(1, q); m = min(self.letti); sp = time.time() - self.t0
        if m > .01: self.manda(sp * (1 - m) / m + self.dopo, "Ascolto i due video")


def suono(file, passo=None, attesi=0):
    """Traccia audio mono a 8 kHz. first_pts=0: se il suono comincia dopo l'immagine, il ritardo resta."""
    p = subprocess.Popen(["ffmpeg", "-v", "error", "-i", file, "-map", "0:a:0", "-vn", "-ac", "1", "-af", "aresample=%d:async=1:first_pts=0" % SR, "-f", "s16le", "-"],
                       stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, creationflags=NOWIN); x = bytearray()
    while b := p.stdout.read(1 << 18):
        x += b
        if passo and attesi: passo(len(x) / (attesi * SR * 2))
    p.wait()
    if passo: passo(1)
    return np.frombuffer(bytes(x[:len(x) // 2 * 2]), np.int16)


def impronta(x, passo=None):
    """Aumenti di energia in 12 bande: resiste a volume, microfono ed eco diversi."""
    n = (len(x) - 256) // PASSO; fin = np.hanning(256).astype(np.float32); bordi = np.unique(np.geomspace(4, 128, 13).astype(int)); parti = []
    for i in range(0, n, 20000):
        k = np.arange(i, min(n, i + 20000))[:, None] * PASSO + np.arange(256)
        s = np.abs(np.fft.rfft(x[k].astype(np.float32) * fin, axis=1)) ** 2
        parti.append(np.log(np.add.reduceat(s[:, :128], bordi[:-1], axis=1) + 1e3).astype(np.float32))
        if passo: passo(min(1, (i + 20000) / n))
    f = np.maximum(np.diff(np.concatenate(parti), axis=0), 0); return (f - f.mean(0)) / (f.std(0) + 1e-6)


def candidati(a, b, minimo, quanti=8):
    """Sfasamenti possibili (s), dal piu' probabile."""
    n = 1 << int(np.ceil(np.log2(len(a) + len(b)))); c = np.zeros(n)
    for j in range(a.shape[1]): c += np.fft.irfft(np.conj(np.fft.rfft(a[:, j], n)) * np.fft.rfft(b[:, j], n), n)
    lag = np.arange(n); lag[lag > len(b)] -= n; comune = np.minimum(len(a), len(b) - lag) - np.maximum(0, -lag)
    c = np.where(comune >= minimo * 100, c / np.sqrt(np.maximum(comune, 1)), -np.inf); fuori = []
    for _ in range(quanti):
        i = int(np.argmax(c))
        if not np.isfinite(c[i]): break
        fuori.append(lag[i] / 100); c[np.abs(lag - lag[i]) < 30] = -np.inf
    return fuori


def rifinisci(a, b, d):
    """Misura lo sfasamento al millesimo in piu' punti e controlla che i punti siano d'accordo. -> (quota, scarto, ritmo)"""
    i, f = max(0, -d), min(len(a) / SR, len(b) / SR - d); w = min(8, (f - i) / 4); n = min(24, int((f - i - w) / (w / 2)) + 1); t, l, forti = [], [], []; W = int(w * SR); R = int(.5 * SR); N = 1 << int(np.ceil(np.log2(2 * W)))
    for s in np.linspace(i, f - w, n):
        p, q = int(s * SR), int(round((s + d) * SR)); x, y = a[p:p + W].astype(float), b[max(q, 0):max(q, 0) + W].astype(float); m = min(len(x), len(y))
        if m < W * .8 or x.std() < 3 or y.std() < 3: continue
        X, Y = np.fft.rfft(x[:m] - x[:m].mean(), N), np.fft.rfft(y[:m] - y[:m].mean(), N); G = np.conj(X) * Y; G /= np.abs(G) + 1e-9; h = np.fft.rfftfreq(N, 1 / SR); G[(h < 100) | (h > 3600)] = 0
        c = np.fft.irfft(G, N); c = np.concatenate([c[-R:], c[:R]]); forti.append(c.max() > 5.5 * c.std()); t.append(s + w / 2); l.append((int(np.argmax(c)) - R) / SR + (max(q, 0) / SR - p / SR))
    if len(t) < 4: return 0, d, 1.0
    t, l, forti = np.array(t), np.array(l), np.array(forti); meglio = np.zeros(len(t), bool); lungo = t[-1] - t[0] > 120
    for x in range(len(t)):
        prove = [0.0] + ([(l[y] - l[x]) / (t[y] - t[x]) for y in range(len(t)) if abs(t[y] - t[x]) > 60] if lungo else [])
        for k in prove:
            if abs(k) > 4e-4: continue
            ok = (np.abs(l - l[x] - k * (t - t[x])) < .012) & forti   # solo i picchi netti contano
            if ok.sum() > meglio.sum(): meglio = ok
    if meglio.sum() < 4: return 0, d, 1.0
    u, z = t[meglio], l[meglio]; k = 0.0
    if lungo and len(u) > 5 and u[-1] - u[0] > 120:
        k = float(np.polyfit(u, z, 1)[0]); k = k if abs(k) * (t[-1] - t[0]) > .008 else 0.0
    return float(meglio.sum() / len(t)), float(np.median(z - k * u)), 1 + k


def trova(fa, fb, dire=lambda quota, resta, testo: None):
    """-> dict(ok, scarto, ritmo, quota, perche)"""
    d = [durata(f) for f in (fa, fb)]; ore = [x / 3600 for x in d]; k = Conto(dire, ore)
    with ThreadPoolExecutor(2) as e: a, b = e.map(lambda i: suono((fa, fb)[i], lambda q: k.lettura(i, q), d[i]), (0, 1))
    no = lambda p: dict(ok=False, scarto=0.0, ritmo=1.0, quota=0.0, perche=p)
    if min(len(a), len(b)) < 2 * SR: return no("un video non ha il suono" if min(len(a), len(b)) == 0 else "un video è troppo corto")
    if a.std() < 3 or b.std() < 3: return no("un video ha il suono muto")
    corto = min(len(a), len(b)) / SR; imp = [1.55 * x for x in ore]; fin = .55 * sum(ore) + 1.5; T = "Confronto i suoni"
    A = impronta(a, lambda q: k.manda(imp[0] * (1 - q) + imp[1] + fin, T)); B = impronta(b, lambda q: k.manda(imp[1] * (1 - q) + fin, T)); c = candidati(A, B, min(corto * .5, max(3, corto * .1))); prove = []
    for i, x in enumerate(c): k.manda(1.5 * (1 - i / len(c)), "Controllo la sincronia"); prove.append(rifinisci(a, b, x))
    q, d, r = max(prove, default=(0, 0, 1)); dire(1.0, 0, "Fatto")
    return dict(ok=True, scarto=d, ritmo=r, quota=q, perche="") if q >= (.4 if corto > 60 else .6) else dict(no("i suoni non combaciano"), quota=float(q))


if __name__ == "__main__": print(trova(*sys.argv[1:3]))
