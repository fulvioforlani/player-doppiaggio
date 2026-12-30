# -*- coding: utf-8 -*-
"""Filtri della scheda video per l'immagine ingrandita (29-12-26), usati dal player e da Multi cam.
I filtri originali si accendevano solo in base alla grandezza della finestra: con lo zoom su un video 1080p restavano spenti. Qui la condizione WHEN e' tolta e decide l'ingrandimento vero = punti dello schermo per punto del video.
pulita = ArtCNN DN, poi ArtCNN: meno grana e meno blocchi. nitida = FSRCNNX: bordi piu' netti, un po' di grana in piu'.
Scelte misurate a 2,5 e 3,5 ingrandimenti su 4 video (prove/qual/gara2.py): la seconda passata di FSRCNNX non serve; la nitidezza aggiunta riporta la grana; il filtro anti-grana prima della rete cancella dettaglio.
FSRCNNX 8 (leggera) dava immagine BIANCA: non rimetterla. Ogni catena nuova va guardata, non solo cronometrata."""
import os
MPV = os.path.join(os.path.dirname(os.path.abspath(__file__)), "mpv"); MODI = ("pulita", "nitida", "no")

def filtri(modo, ingrandimento, w, h, fps=30, video=1):
    """Peso = milioni di punti al secondo di tutti i video aperti. Oltre 70 la RTX 3060 non regge senza scatti (misurato il 29-12-26): filtro spento."""
    if modo == "no" or ingrandimento <= 1.3: return []
    peso = w * h * min(fps or 30, 60) * video / 1e6
    if peso > 70: return []
    n = [modo + "_1"] + (["pulita_2"] if modo == "pulita" and ingrandimento > 2 and peso * 4 <= 70 else [])   # la seconda passata lavora su un'immagine 4 volte piu' grande
    return [os.path.join(MPV, x + ".glsl") for x in n]
