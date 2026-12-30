# -*- coding: utf-8 -*-
"""Pezzi comuni dei sottotitoli: pulizia dell'audio, frasi inventate da Whisper, glossario, Ollama separato."""
import json, os, re, shutil, subprocess, time, urllib.request
NOWIN = 0x08000000 if os.name == "nt" else 0; OLL = "http://127.0.0.1:11434"
COHERE = ("ar", "de", "el", "en", "es", "fr", "it", "ja", "ko", "nl", "pl", "pt", "vi")   # le altre lingue, cinese compreso, vanno a Whisper
ALZA = "highpass=f=120,afftdn=nf=-30,dynaudnorm=f=250:g=11:m=40:p=0.7"   # toglie rombo e fruscio, alza le voci basse
# Su musica e silenzio Whisper scrive saluti e ringraziamenti che nessuno ha detto
SOLI = re.compile(r"^\W*((thank you( so much| very much)?|thanks( a lot)?|bye|goodbye|hello|hi|ok(ay)?|gracias|adi[oó]s|hola|merci|au revoir|danke|tsch[uü]ss|ciao|grazie( mille)?|arrivederci|obrigad[oa]|ありがとう(ございま(す|した))?|谢谢|再见|拜拜|m+h*m*|h+m+|u+h+|a+h+|o+h+)\W*)+$", re.I)
FINALI = re.compile(r"ご視聴ありがとう|チャンネル登録|请不吝点赞|字幕|謝謝觀看|谢谢观看|시청해 ?주셔서|gracias por ver|thanks? (you )?(so much )?for watching|merci d.avoir regard|grazie per (la visione|aver guardato)|amara\.org|sottotitoli (creati|a cura)|^\W*(\[?music\]?|♪.*)\W*$", re.I)
ESEMPI = [("I told you, this road goes nowhere.", "Te l'avevo detto, questa strada non porta da nessuna parte."), ("It's raining cats and dogs!", "Piove a dirotto!"), ("¿Y tú qué haces aquí?", "E tu che ci fai qui?"), ("Give me a hand, will you?", "Mi dai una mano?")]


def inventato(s, suono):
    """Segmento di Whisper da buttare? Un saluto da solo resta se si sente bene; si butta se l'ascolto e' poco sicuro o quasi muto."""
    t = s.text.strip()
    if not t or FINALI.search(t) or s.compression_ratio > 2.6: return True
    if s.avg_logprob < -1.1 or (s.no_speech_prob > .6 and s.avg_logprob < -.6): return True
    if not SOLI.match(t): return False
    x = suono[int(s.start * 16000):int(s.end * 16000)]; return s.avg_logprob < -.5 or s.no_speech_prob > .2 or not len(x) or float((x ** 2).mean()) ** .5 < .004


class Glossario:
    """Righe "originale = italiano"; # = commento. Restituisce solo le voci presenti nella battuta, prima le piu' lunghe."""
    def __init__(self, file):
        try: v = [r.split("=", 1) for r in open(file, encoding="utf-8-sig").read().splitlines() if "=" in r and not r.startswith("#")]
        except OSError: v = []
        self.v = sorted(((re.compile(r"(?<!\w)" + re.escape(a.strip()) + r"(?!\w)", re.I), a.strip(), b.strip()) for a, b in v if a.strip() and b.strip() and not b.strip().startswith("(")), key=lambda x: -len(x[1]))
    def trova(self, t):
        o = []; t = t.replace("’", "'")
        for e, a, b in self.v:
            if e.search(t): o.append("%s = %s" % (a, b)); t = e.sub(" ", t)
        return o[:4]


MIO = {"p": None, "url": "http://127.0.0.1:11437"}   # un Ollama solo per i sottotitoli: quello comune puo' scaricare il modello a meta' lavoro
def ferma_mio():
    if MIO["p"]: subprocess.run(["taskkill", "/PID", str(MIO["p"].pid), "/T", "/F"], capture_output=True, creationflags=NOWIN); MIO["p"] = None
def _chiedi(url, d=None, t=300): return json.load(urllib.request.urlopen(urllib.request.Request(url, json.dumps(d).encode() if d else None, {"Content-Type": "application/json"}), timeout=t))
def oll_mio(via, d=None):
    if not MIO["p"] or MIO["p"].poll() is not None:
        exe = shutil.which("ollama") or os.path.join(os.path.expanduser("~"), "AppData", "Local", "Programs", "Ollama", "ollama.exe")
        if not os.path.isfile(exe): raise RuntimeError("Ollama non è installato (serve per tradurre)")
        MIO["p"] = subprocess.Popen([exe, "serve"], env=dict(os.environ, OLLAMA_HOST="127.0.0.1:11437"), stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NOWIN)
        for _ in range(60):
            try: urllib.request.urlopen(MIO["url"] + "/api/version", timeout=2); break
            except OSError: time.sleep(.5)
        else: raise RuntimeError("il traduttore non parte")
    return _chiedi(MIO["url"] + via, d)
