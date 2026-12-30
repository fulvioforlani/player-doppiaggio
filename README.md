# Player Doppiaggio

Player video per Windows con **sottotitoli italiani creati mentre guardi**, tutto sul tuo PC. L'audio e il testo non escono dal computer.

*Windows video player that creates Italian subtitles while you watch, fully local (speech recognition + translation on your GPU). Interface in Italian.*

## Che cosa fa
- **Traduci (T):** ascolta il video in anticipo, traduce in italiano e mostra il testo insieme alla voce. Se salti a un altro punto, ricomincia da lì. La traduzione resta in memoria e si salva come `.srt`.
- **Multi cam (Ctrl+M):** due riprese della stessa scena affiancate, sincronizzate dal suono, con una sola barra. Zoom, giro e specchio sono separati. I sottotitoli stanno sotto i due video.
- **Zoom fino a 8×** con la rotella, giro di 90 gradi, filtri di ingrandimento sulla scheda video (ArtCNN, FSRCNNX).

## Che cosa serve
- Windows 10 o 11 e Python 3.11 o successivo.
- `ffmpeg` e `ffprobe` nel PATH.
- Scheda NVIDIA. Provato **solo** su una RTX 3060 da 12 GB: i sottotitoli usano circa 10 GB. Il player forza la scheda NVIDIA (`d3d11_adapter`).
- [Ollama](https://ollama.com) per la traduzione.

## Installazione
1. Installa le librerie del player: `pip install -r requirements.txt`
2. Scarica `libmpv-2.dll` (pacchetto `mpv-dev-x86_64`) da [mpv-winbuild-cmake](https://github.com/shinchiro/mpv-winbuild-cmake/releases) e mettilo nella cartella `mpv`.
3. Per i sottotitoli installa PyTorch con CUDA da [pytorch.org](https://pytorch.org), poi `pip install -r requirements-sottotitoli.txt`. Puoi usare un ambiente separato.
4. Scarica il modello di traduzione: `ollama pull gemma4:e4b`
5. Se usi un ambiente separato, copia `config.esempio.json` in `config.json` e scrivi il percorso del suo Python.
6. Avvia: `pythonw player.pyw`

Al primo uso il modello di ascolto (circa 4 GB) si scarica da Hugging Face.

## Tempi e limiti
- Prima battuta dopo circa 25-45 s, poi circa 20 volte più veloce del video (RTX 3060).
- Provato con inglese (voce sintetica), spagnolo, portoghese e cinese. La traduzione è automatica e contiene errori. Il cinese è meno preciso.
- Ascolto: Cohere Transcribe 2.0 per 13 lingue, Whisper large-v3 per le altre.
- **Il doppiaggio con voce italiana non è incluso.** Il player ha i pulsanti, ma i motori sono programmi a parte.
- «Migliora» richiede ComfyUI con SeedVR2 (`comfyui` in `config.json`). SeedVR2 inventa dettagli: non usarlo come prova.

## Licenza
Codice: MIT (vedi `LICENSE`). I filtri nella cartella `mpv` hanno le loro licenze:
- `nitida_1.glsl`: FSRCNNX di igv, LGPL 3.0 o successiva. Modificato il 29-12-2026: tolte le condizioni `WHEN`.
- `pulita_1.glsl`, `pulita_2.glsl`: ArtCNN di Joao Chrisostomo e Kacper Michajłow, MIT. Modificati il 29-12-2026.

PyQt6 (GPL 3.0), mpv, i modelli e le altre librerie si scaricano a parte e hanno le loro licenze.
