#!/usr/bin/env bash
# Instalación para Mac y Linux
set -e
cd "$(dirname "$0")"
echo "=== Instalando el profe de inglés local ==="
command -v python3 >/dev/null || { echo "Falta Python 3.10-3.12"; exit 1; }
command -v ollama  >/dev/null || { echo "Falta Ollama: instálalo desde ollama.com"; exit 1; }
if [ "$(uname)" = "Linux" ] && ! ldconfig -p 2>/dev/null | grep -q libportaudio; then
  echo "Aviso: en Linux necesitas PortAudio (Debian/Ubuntu: sudo apt install libportaudio2)"
fi
echo "[1/4] Creando entorno virtual..."
python3 -m venv .venv
source .venv/bin/activate
echo "[2/4] Instalando librerías..."
python -m pip install --upgrade pip
pip install -r requirements.txt
echo "[3/4] Descargando las voces en inglés de Piper..."
python -m piper_tts.download_voices --download-dir voces en_US-lessac-medium en_US-ryan-medium en_GB-cori-medium en_GB-alan-medium
echo "[4/4] Descargando el modelo de Ollama..."
ollama pull llama3.2:3b
echo
echo "Instalación terminada. Ejecuta ./iniciar_web.sh (interfaz) o ./iniciar.sh (terminal)."
