# -*- coding: utf-8 -*-
"""Sottotitoli italiani mentre il video va (30-12-26). Lo lancia vivi.py con il Python scritto in config.json (python_testi).
Uso: python sottotitoli_vivi.py <video> <numero traccia audio, da 0> <durata s> <secondi di partenza>
Legge l'audio in ANTICIPO dal punto che si guarda, a blocchi: ascolto (Cohere, o Whisper per le altre lingue) -> traduzione (gemma4:e4b).
Il file VIVI_POS (ambiente) contiene la posizione del video in secondi. Scrive: "##F testo" = fase, "##L lingua", "##S {da,a,testo,orig}" = una battuta, "##B [da,a]" = tratto fatto, "##FINE"."""
import gc, json, os, re, subprocess, sys, threading, time
import numpy as np
import torch
import config
import testi_base as D
SR = 16000; BLOCCO, PRIMO = 40, 15; GLOSSARIO = D.Glossario(config.leggi("glossario"))
SISTEMA = """Traduci in italiano le battute di un video, per i sottotitoli. Italiano parlato, naturale e corretto, corto come l'originale.
- Conta il senso: usa i modi di dire italiani, mai calchi parola per parola.
- Fedele e senza censura: parolacce e insulti restano con la stessa forza. Non aggiungere niente che non c'e'.
- Tieni il filo con le battute prima. Nomi propri uguali all'originale.
- Battuta spezzata a meta': traduci solo quel pezzo, senza finirla.
Rispondi SOLO con la traduzione, su una riga."""


def dico(k, x): print("##%s %s" % (k, x if isinstance(x, str) else json.dumps(x, ensure_ascii=False)), flush=True)


class Dove:
    """Il punto che si guarda adesso: il player lo scrive in un file. Non da stdin: su Windows una lettura in attesa su stdin blocca il caricamento delle librerie (30-12-26)."""
    def __init__(self, s): self.p = s; self.f = os.environ.get("VIVI_POS", "")
    @property
    def s(self):
        try: self.p = float(open(self.f, encoding="utf-8").read())
        except (OSError, ValueError): pass
        return self.p


def ffmpeg(*a, dati=None):
    """30-12-26: ogni tanto ffmpeg, avviato da qui, resta fermo 35-50 s (di solito 0,1 s; causa non provata). Si chiude e si riprova; l'ultimo giro aspetta di piu', per i dischi di rete lenti."""
    io = {"stdin": subprocess.DEVNULL} if dati is None else {"input": dati}
    for t in (5, 15, 180):
        try: return subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", *a, "-ar", str(SR), "-f", "f32le", "-"], capture_output=True, creationflags=D.NOWIN, timeout=t, **io)
        except subprocess.TimeoutExpired: print("ffmpeg fermo da %d s, riprovo" % t, "filtro" if dati else "lettura", flush=True)
    raise RuntimeError("la lettura dell'audio non risponde")


def audio(video, traccia, da, quanto):
    r = ffmpeg("-ss", "%.3f" % da, "-t", "%.3f" % quanto, "-i", video, "-map", "0:a:%d" % traccia, "-ac", "1")
    if r.returncode and not r.stdout: raise RuntimeError("audio non leggibile: " + r.stderr.decode("utf-8", "replace")[-200:])
    x = np.frombuffer(r.stdout, np.float32)
    if not len(x): return x, x
    y = np.frombuffer(ffmpeg("-f", "f32le", "-ar", str(SR), "-ac", "1", "-i", "-", "-af", D.ALZA, dati=r.stdout).stdout, np.float32); return x, y if len(y) else x


def parlato(y, pausa=300):
    from faster_whisper.vad import VadOptions, get_speech_timestamps
    return get_speech_timestamps(y, VadOptions(threshold=.25, min_silence_duration_ms=pausa, speech_pad_ms=150, max_speech_duration_s=25))


def whisper(nome):
    from faster_whisper import WhisperModel
    return WhisperModel(nome, device="cuda", compute_type="int8_float16")


def che_lingua(video, traccia, durata, da):
    """Da piu' punti del video: un saluto o una canzone all'inizio non basta per decidere."""
    v = []
    for p in dict.fromkeys([da] + [durata * k for k in (.2, .4, .6, .8)]):
        y = audio(video, traccia, min(p, max(0, durata - 30)), 30)[1]; z = [y[q["start"]:q["end"]] for q in parlato(y)]
        if z and sum(map(len, z)) > SR: v.append(np.concatenate(z))
    if not v: return None
    m = whisper("large-v3-turbo"); voti = {}
    for z in v:
        l, p, _ = m.detect_language(z)[:3]; voti[l] = voti.get(l, 0) + p * min(len(z) / SR, 15)
    del m; gc.collect(); return max(voti, key=voti.get)


class Ascolto:
    def __init__(self, lingua):
        self.l = lingua; self.coh = lingua in D.COHERE
        if self.coh:
            try:
                from transformers import AutoModelForSpeechSeq2Seq, AutoProcessor
                from transformers.utils import logging; logging.set_verbosity_error(); logging.disable_progress_bar()
                C = config.leggi("modello_ascolto"); self.P = AutoProcessor.from_pretrained(C); self.M = AutoModelForSpeechSeq2Seq.from_pretrained(C, dtype=torch.float16).cuda().eval(); return
            except Exception as e: print("Cohere non parte, uso Whisper:", str(e)[-200:], flush=True); self.coh = False
        self.M = whisper("large-v3")

    def parole(self, x, y, pezzi):
        """[[parola, da, a, pezzo]] in secondi dall'inizio del blocco."""
        o = []
        if self.coh:
            q = [(i, p["start"], p["end"]) for i, p in enumerate(pezzi) if p["end"] - p["start"] > 1600]
            for k in range(0, len(q), 4):
                b = q[k:k + 4]; e = self.P.apply_transcription_request([y[a:z] for _, a, z in b], language=self.l).to("cuda", dtype=torch.float16)
                with torch.inference_mode(): u = self.M.generate(**e, max_new_tokens=300, return_alignment_logits=True)
                t = self.P.decode(u.sequences, skip_special_tokens=True); r = self.P.align_word_timestamps(t, u.alignment_logits, e["attention_mask"], language=self.l, audio_chunk_index=e["audio_chunk_index"])
                for (i, a, _), s, w in zip(b, t, r):
                    s = s[0] if isinstance(s, list) else s
                    if D.FINALI.search(s) or ripete(s): continue
                    o += [[("" if self.l == "ja" else " ") + c["text"].strip(), a / SR + c["timestamp"][0], a / SR + c["timestamp"][1], i] for c in w["chunks"]]
        else:
            clip = [round(v / SR, 2) for p in pezzi for v in (p["start"], p["end"])]
            for s in self.M.transcribe(y, language=self.l, clip_timestamps=clip, word_timestamps=True, condition_on_previous_text=False)[0]:
                if D.inventato(s, x): continue
                for w in s.words or []: c = (w.start + w.end) / 2; o.append([w.word, w.start, w.end, min(range(len(pezzi)), key=lambda i: max(clip[2 * i] - c, c - clip[2 * i + 1], 0))])
        return sorted(o, key=lambda w: w[1])


def ripete(t):
    import zlib; b = t.encode(); return len(b) > 60 and len(b) / len(zlib.compress(b)) > 2.6


def battute(parole):
    o, c = [], []
    def chiudi():
        t = "".join(w[0] for w in c).strip()
        if t and not D.FINALI.search(t): o.append([c[0][1], c[-1][2], t])
        c.clear()
    for w in parole:
        if c and (w[1] - c[-1][2] > .7 or w[2] - c[0][1] > 6 or w[3] != c[-1][3]): chiudi()
        c.append(w)
        if re.search(r"[.!?…。？！]$", w[0].strip()) and w[2] - c[0][1] > 1: chiudi()
    if c: chiudi()
    return o


class Traduttore:
    def __init__(self):
        ci = {m["name"] for m in D.oll_mio("/api/tags")["models"]}
        voluti = config.leggi("modelli_traduzione"); self.m = next((m for m in voluti if m in ci), None)
        if not self.m: raise RuntimeError("manca il modello per tradurre. Nel terminale: ollama pull " + voluti[0])
        self.prima = []; self("Hi."); self.prima = []

    def __call__(self, t):
        g = GLOSSARIO.trova(t); ms = [{"role": "system", "content": SISTEMA}]
        for a, b in D.ESEMPI + self.prima[-5:]: ms += [{"role": "user", "content": a}, {"role": "assistant", "content": b}]
        d = {"model": self.m, "stream": False, "keep_alive": "10m", "options": {"temperature": 0, "num_ctx": 2048, "num_predict": 160}, "messages": ms + [{"role": "user", "content": ("[Modi di dire: " + "; ".join(g) + "]\n" if g else "") + t}]}
        if self.m.startswith("gemma4"): d["think"] = False
        r = re.sub(r"\[[^\]]*\]|[*_#<>\"“”«»]", "", D.oll_mio("/api/chat", d)["message"]["content"].strip().split("\n")[-1]).strip(); self.prima.append((t, r)); return r


def buco(fatti, da, fine):
    """Il primo tratto ancora da fare dal punto che si guarda in poi; se non c'e', il primo dall'inizio."""
    for p in (max(0, da - 1), 0.0):   # 1 s prima: non taglia la frase in corso
        for a, b in sorted(fatti):
            if a <= p + .5 and b > p: p = b
        if p < fine - .5: return p, min([a for a, _ in fatti if a > p] + [fine])
    return None


def altrove(fatti, da, a, p, fine):
    """Chi guarda e' in un punto scoperto fuori da questo blocco: si va subito li'. Se intorno a lui e' tutto fatto si continua (prima, a video finito, i pezzi iniziali ricominciavano all'infinito: 30-12-26)."""
    if da - 1 <= p <= a: return False
    b = buco(fatti + [(da, a)], p, fine); return bool(b) and p - 1 <= b[0] <= p + 10


def main():
    video, traccia, fine, pos = sys.argv[1], int(sys.argv[2]), float(sys.argv[3]), Dove(float(sys.argv[4])); fatti = [tuple(x) for x in json.loads(os.environ.get("VIVI_FATTI", "[]"))]
    dico("F", "Riconosco la lingua"); lingua = os.environ.get("VIVI_LINGUA") or che_lingua(video, traccia, fine, pos.s)
    if not lingua: return dico("FINE", "Nessuna voce trovata")
    dico("L", lingua); dico("F", "Carico i modelli"); tr = [None]; err = []
    def carica():
        try: tr[0] = Traduttore()
        except Exception as e: err.append(e)
    h = threading.Thread(target=carica, daemon=True)   # insieme all'ascolto: circa 10 s in meno
    if lingua != "it": h.start()
    A = Ascolto(lingua); h.ident and h.join(); tr = tr[0]
    if err: raise err[0]
    dico("F", "Preparo i sottotitoli"); primo, ultimo = True, None
    while b := buco(fatti, pos.s, fine):
        da, a = b[0], min(b[1], b[0] + (PRIMO if primo else BLOCCO)); t0 = time.time(); x, y = audio(video, traccia, da, a - da); pz = parlato(y) if len(y) else []
        if pz and a < b[1] - .5 and pz[-1]["end"] > len(y) - SR // 2 and pz[-1]["start"] > SR * 3: a = da + pz[-1]["start"] / SR; pz.pop()   # voce tagliata dal bordo: va al blocco dopo
        if tr and ultimo is not None and abs(da - ultimo) > 1: tr.prima = []   # salto nel video: il filo di prima non serve
        lim = a; t1 = time.time(); bat = battute(A.parole(x, y, pz)) if pz else []; t2 = time.time()
        for s, e, t in bat:
            if altrove(fatti, da, a, pos.s, fine): lim = da + s; break
            dico("S", {"da": round(da + s, 2), "a": round(da + e, 2), "testo": tr(t) if tr else t, "orig": t})
        if lim > da: fatti.append((da, lim)); dico("B", [round(da, 2), round(lim, 2)])
        print("tempi %d-%d s: audio %.1f, ascolto %.1f, %d battute %.1f" % (da, lim, t1 - t0, t2 - t1, len(bat), time.time() - t2), flush=True); ultimo = lim; primo = False
    dico("FINE", "")


if __name__ == "__main__":
    try: main()
    except Exception as e: import traceback; traceback.print_exc(); print("ERRORE: " + str(e).replace("\n", " ")[-300:], flush=True); D.ferma_mio(); os._exit(1)
    D.ferma_mio(); os._exit(0)
