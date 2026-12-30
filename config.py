# -*- coding: utf-8 -*-
"""Percorsi e modelli. I valori di questo PC stanno in config.json (non pubblicato); senza file valgono quelli qui sotto. Esempio: config.esempio.json."""
import json, os, sys
QUI = os.path.dirname(os.path.abspath(__file__))
_BASE = dict(
    python_testi=os.path.join(os.path.dirname(sys.executable), "python.exe"),   # Python con torch, transformers e faster-whisper
    modello_ascolto="CohereLabs/cohere-transcribe-2.0",                          # nome su Hugging Face o cartella
    modelli_traduzione=["gemma4:e4b", "gemma3:4b"],                              # Ollama: vale il primo installato
    glossario=os.path.join(QUI, "glossario.txt"),                                # facoltativo: una riga "originale = italiano"
    gpu="",                                                                      # facoltativo: programma che prenota la scheda video
    motore_film="", motore_semplice="",                                          # facoltativi: motori del doppiaggio (non inclusi)
    comfyui="", libera_gpu="")                                                   # facoltativi: SeedVR2 per il tasto Migliora
try: _MIO = json.load(open(os.path.join(QUI, "config.json"), encoding="utf-8"))
except OSError: _MIO = {}
def leggi(k): v = _MIO.get(k, _BASE[k]); return os.path.expanduser(v) if isinstance(v, str) else v
