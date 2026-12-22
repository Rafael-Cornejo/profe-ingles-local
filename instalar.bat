@echo off
chcp 65001 >nul
cd /d "%~dp0"
echo === Instalando el profe de ingles local ===
echo.
where python >nul 2>nul || (echo Falta Python. Instalalo desde python.org marcando "Add Python to PATH". & pause & exit /b)
where ollama >nul 2>nul || (echo Falta Ollama. Instalalo desde ollama.com y vuelve a ejecutar este archivo. & pause & exit /b)
echo [1/4] Creando entorno virtual...
python -m venv .venv
call .venv\Scripts\activate.bat
echo [2/4] Instalando librerias...
python -m pip install --upgrade pip
pip install -r requirements.txt
echo [3/4] Descargando las voces en ingles de Piper...
python -m piper_tts.download_voices --download-dir voces en_US-lessac-medium en_US-ryan-medium en_GB-cori-medium en_GB-alan-medium
echo [4/4] Descargando el modelo de Ollama...
ollama pull llama3.2:3b
echo.
echo Instalacion terminada. Ejecuta iniciar_web.bat (interfaz) o iniciar.bat (terminal).
pause
