"""
Profe de inglés por voz, 100 % local
====================================

Flujo:
    micrófono -> Whisper (voz a texto) -> Ollama (profesor) -> Piper (texto a voz) -> altavoces

Nada de la conversación sale de tu PC: los tres modelos se ejecutan en tu ordenador.
(Solo hace falta internet la primera vez, para descargar los modelos.)

Uso:
    python profe_ingles_local.py

Controles en cada turno:
    ENTER        -> empiezas a hablar; ENTER otra vez para terminar
    escribir algo -> lo envía como texto (por si no quieres hablar)
    r            -> repite en voz alta la última respuesta
    q            -> salir
"""

import datetime
import io
import json
import pathlib
import re
import sys
import urllib.error
import urllib.request
import wave

# ----------------------------------------------------------------------------
# CONFIGURACIÓN: cambia aquí lo que quieras
# ----------------------------------------------------------------------------
CARPETA = pathlib.Path(__file__).resolve().parent

OLLAMA_URL = "http://localhost:11434"
OLLAMA_MODELO = "llama3.2:3b"   # Más natural pero más lento: "gemma3:4b" o "qwen2.5:7b"

WHISPER_MODELO = "small.en"     # "base.en" = más rápido; "medium.en" = entiende mejor
WHISPER_DISPOSITIVO = "cpu"     # "cuda" si tienes tarjeta NVIDIA configurada

CARPETA_VOCES = CARPETA / "voces"
VOCES = {                       # se descargan con instalar.bat / instalar.sh
    "1": ("Americana · mujer",  "en_US-lessac-medium"),
    "2": ("Americana · hombre", "en_US-ryan-medium"),
    "3": ("Británica · mujer",  "en_GB-cori-medium"),
    "4": ("Británica · hombre", "en_GB-alan-medium"),
}
VELOCIDAD_VOZ = 1.15            # 1.0 = normal; más alto = habla más despacio

NIVEL = "B1-B2"                 # tu nivel aproximado de inglés
DECIR_CORRECCION_EN_VOZ = False # True = también lee en voz alta la corrección
GUARDAR_CONVERSACION = True     # guarda un .md en la carpeta "conversaciones" (solo en tu PC)

MAX_MENSAJES_HISTORIAL = 20     # cuántos mensajes recuerda el profesor
MAX_PALABRAS_RESPUESTA = 160    # tope de "tokens" por respuesta (más bajo = contesta antes)
WHISPER_PRECISION = 5           # 5 = más preciso; 1 = más rápido al pasar tu voz a texto
FRECUENCIA_MUESTREO = 16000     # Whisper trabaja a 16 kHz

ESCENARIOS = {
    "1": ("Charla libre sobre IA",
          "Have a relaxed conversation about artificial intelligence: news, tools, "
          "how the student uses AI at work, opinions."),
    "2": ("Entrevista de trabajo (consultor/formador de IA en remoto)",
          "You are a recruiter interviewing the student for a remote job as an AI "
          "consultant and trainer. Ask realistic interview questions one at a time."),
    "3": ("Explicar un concepto técnico",
          "Ask the student to explain AI concepts as if to a client "
          "(for example RAG, AI agents, LangGraph, embeddings, n8n automations). "
          "Ask follow-up questions like a curious non-technical client."),
    "4": ("Dar una clase en inglés",
          "The student is the teacher and you are an adult learner in an AI course. "
          "Ask questions a real student would ask, sometimes simple, sometimes tricky."),
    "5": ("Daily stand-up del bootcamp",
          "You are the student's team lead in a remote AI engineering team. Run a short daily "
          "stand-up: ask what they did yesterday, what they will do today and if anything is "
          "blocking them. Ask one practical follow-up question about their answers."),
    "6": ("Explícame tu proyecto",
          "You are a technical teammate. The student explains the project or exercise they are "
          "working on right now. Ask about the goal, the architecture, the tools, the problems "
          "they found and their next steps, one question at a time."),
}
ESCENARIO_LIBRE = "7"           # número de la opción "Tema libre"

PROMPT_SISTEMA = """You are a friendly but honest English conversation tutor.
Your student is a Spanish-speaking adult (level {nivel}) who works in AI training and consulting.

Scenario: {escenario}

Rules:
- Keep each reply short: 1 to 3 spoken sentences, then ask one question to keep the conversation going.
- Use natural spoken English. No lists, no markdown, no emojis.
- Each student message starts with [spoken] or [typed].
  [spoken] messages come from speech recognition: ignore punctuation, capitalisation and spelling.
  [typed] messages were written by hand: also check spelling, punctuation and capitalisation.
  Never mention these labels.
- After your reply, on a new line, write "TIP:" followed by a brief correction of the most important
  mistake in the student's last message: quote what they said and give the natural version.
  Focus on grammar first (tenses, word order, prepositions, articles), then vocabulary.
  If there was no real mistake, write "TIP: Good!" and suggest one more natural or advanced phrase.
- On your very first turn there is nothing to correct, so write "TIP: Let's start!".
"""


# ----------------------------------------------------------------------------
# Comprobaciones iniciales
# ----------------------------------------------------------------------------
def comprobar_ollama():
    try:
        with urllib.request.urlopen(f"{OLLAMA_URL}/api/tags", timeout=5) as r:
            modelos = [m["name"] for m in json.load(r).get("models", [])]
    except (urllib.error.URLError, OSError):
        sys.exit("❌ No encuentro Ollama. Ábrelo (o ejecuta 'ollama serve') y vuelve a intentarlo.")
    base = OLLAMA_MODELO if ":" in OLLAMA_MODELO else OLLAMA_MODELO + ":latest"
    if base not in modelos:
        sys.exit(f"❌ Falta el modelo '{OLLAMA_MODELO}'. Descárgalo con:\n   ollama pull {OLLAMA_MODELO}")


def voces_disponibles():
    return {k: v for k, v in VOCES.items()
            if (CARPETA_VOCES / f"{v[1]}.onnx").exists()}


def comprobar_voz():
    if not voces_disponibles():
        sys.exit(
            f"❌ No encuentro ninguna voz de Piper en:\n   {CARPETA_VOCES}\n"
            "Descarga al menos una con:\n"
            "   python -m piper_tts.download_voices --download-dir voces en_US-lessac-medium"
        )


# ----------------------------------------------------------------------------
# 1. Grabar del micrófono
# ----------------------------------------------------------------------------
def grabar(sd, np):
    trozos = []

    def guardar(indata, frames, time_info, status):
        trozos.append(indata.copy())

    with sd.InputStream(samplerate=FRECUENCIA_MUESTREO, channels=1,
                        dtype="float32", callback=guardar):
        input("   🔴 Grabando... pulsa ENTER para terminar.")
    if not trozos:
        return np.zeros(0, dtype="float32")
    return np.concatenate(trozos).flatten()


# ----------------------------------------------------------------------------
# 2. Voz a texto (Whisper)
# ----------------------------------------------------------------------------
def transcribir(whisper, audio):
    if len(audio) < FRECUENCIA_MUESTREO * 0.5:   # menos de medio segundo
        return ""
    segmentos, _ = whisper.transcribe(audio, language="en", beam_size=WHISPER_PRECISION,
                                       vad_filter=True)
    return " ".join(s.text.strip() for s in segmentos).strip()


# ----------------------------------------------------------------------------
# 3. El profesor (Ollama)
# ----------------------------------------------------------------------------
def preguntar_ollama(mensajes):
    datos = json.dumps({
        "model": OLLAMA_MODELO,
        "messages": mensajes,
        "stream": False,
        "keep_alive": "30m",
        "options": {"temperature": 0.7, "num_predict": MAX_PALABRAS_RESPUESTA},
    }).encode("utf-8")
    peticion = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=datos,
                                      headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(peticion, timeout=300) as r:
        contenido = json.load(r)["message"]["content"]
    # Algunos modelos "piensan en voz alta": quitamos esa parte
    return re.sub(r"<think>.*?</think>", "", contenido, flags=re.DOTALL).strip()


def preguntar_ollama_por_partes(mensajes):
    """Como preguntar_ollama, pero devuelve la respuesta poco a poco, según se va escribiendo."""
    datos = json.dumps({
        "model": OLLAMA_MODELO,
        "messages": mensajes,
        "stream": True,
        "keep_alive": "30m",
        "options": {"temperature": 0.7, "num_predict": MAX_PALABRAS_RESPUESTA},
    }).encode("utf-8")
    peticion = urllib.request.Request(f"{OLLAMA_URL}/api/chat", data=datos,
                                      headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(peticion, timeout=300) as r:
        for linea in r:
            linea = linea.strip()
            if not linea:
                continue
            parte = json.loads(linea)
            if "error" in parte:
                raise OSError(parte["error"])
            trozo = parte.get("message", {}).get("content", "")
            if trozo:
                yield trozo
            if parte.get("done"):
                break


def precargar_ollama():
    """Carga el modelo en memoria al arrancar, para que la primera respuesta no tarde de más."""
    datos = json.dumps({"model": OLLAMA_MODELO, "prompt": "", "keep_alive": "30m"}).encode("utf-8")
    peticion = urllib.request.Request(f"{OLLAMA_URL}/api/generate", data=datos,
                                      headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(peticion, timeout=300) as r:
            r.read()
    except (urllib.error.URLError, OSError):
        pass


def separar_respuesta(texto):
    """Devuelve (lo que se dice en voz alta, la corrección)."""
    partes = re.split(r"\n?\s*\**\s*TIP\s*\**\s*:\s*\**\s*", texto, maxsplit=1, flags=re.IGNORECASE)
    respuesta = partes[0].strip()
    consejo = partes[1].strip() if len(partes) > 1 else ""
    return respuesta, consejo


def limpiar_para_voz(texto):
    texto = re.sub(r"[*_#`>]", "", texto)
    texto = re.sub(r"[\U0001F000-\U0001FAFF\u2600-\u27BF]", "", texto)   # emojis
    return re.sub(r"\s+", " ", texto).strip()


# ----------------------------------------------------------------------------
# 4. Texto a voz (Piper)
# ----------------------------------------------------------------------------
def sintetizar(np, voz, config, texto):
    """Convierte texto en audio. Devuelve (frecuencia, muestras) o None."""
    texto = limpiar_para_voz(texto)
    if not texto:
        return None
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as wav:
        voz.synthesize_wav(texto, wav, syn_config=config)
    buffer.seek(0)
    with wave.open(buffer, "rb") as wav:
        frecuencia = wav.getframerate()
        muestras = np.frombuffer(wav.readframes(wav.getnframes()), dtype=np.int16)
    return frecuencia, muestras


def hablar(sd, np, voz, config, texto):
    audio = sintetizar(np, voz, config, texto)
    if audio:
        sd.play(audio[1], audio[0])
        sd.wait()


# ----------------------------------------------------------------------------
# Guardar la conversación (solo en tu PC)
# ----------------------------------------------------------------------------
class Registro:
    def __init__(self, escenario):
        self.ruta = None
        if GUARDAR_CONVERSACION:
            carpeta = CARPETA / "conversaciones"
            carpeta.mkdir(exist_ok=True)
            ahora = datetime.datetime.now()
            self.ruta = carpeta / f"{ahora:%Y-%m-%d_%H-%M}.md"
            self.escribir(f"# Práctica de inglés · {ahora:%d/%m/%Y %H:%M}\n\nEscenario: {escenario}\n")

    def escribir(self, linea):
        if self.ruta:
            with open(self.ruta, "a", encoding="utf-8") as f:
                f.write(linea + "\n")


# ----------------------------------------------------------------------------
# Programa principal
# ----------------------------------------------------------------------------
def elegir_escenario():
    print("\n¿Qué quieres practicar hoy?")
    for clave, (nombre, _) in ESCENARIOS.items():
        print(f"  {clave}. {nombre}")
    print(f"  {ESCENARIO_LIBRE}. Tema libre (tú eliges de qué hablar)")
    eleccion = input(f"Elige un número (ENTER = {ESCENARIO_LIBRE}): ").strip() or ESCENARIO_LIBRE
    if eleccion in ESCENARIOS:
        return ESCENARIOS[eleccion]
    tema = input("¿De qué quieres hablar? (ENTER = de lo que surja): ").strip()
    return tema_libre(tema)


def tema_libre(tema=""):
    """Escenario de conversación libre, con o sin tema inicial."""
    tema = (tema or "").strip()
    return ("Tema libre" + (f": {tema}" if tema else ""),
            "Have a natural, friendly conversation about anything the student wants. "
            + (f"Start with this topic: {tema}. " if tema else
               "Start by asking the student what they would like to talk about. ")
            + "If the student changes topic at any moment, follow them happily.")


def elegir_voz():
    disponibles = voces_disponibles()
    if len(disponibles) == 1:
        return next(iter(disponibles.values()))
    print("\n¿Qué voz quieres para el tutor?")
    for clave, (nombre, _) in disponibles.items():
        print(f"  {clave}. {nombre}")
    primera = next(iter(disponibles))
    eleccion = input(f"Elige un número (ENTER = {primera}): ").strip() or primera
    return disponibles.get(eleccion, disponibles[primera])


def main():
    comprobar_ollama()
    comprobar_voz()

    # Importaciones pesadas después de las comprobaciones, para fallar rápido
    import numpy as np
    import sounddevice as sd
    from faster_whisper import WhisperModel
    try:
        from piper_tts import PiperVoice, SynthesisConfig
    except ImportError:                       # versiones antiguas de Piper
        from piper import PiperVoice
        from piper.config import SynthesisConfig

    print("⏳ Cargando modelos (la primera vez Whisper se descarga, tarda un poco)...")
    whisper = WhisperModel(WHISPER_MODELO, device=WHISPER_DISPOSITIVO,
                           compute_type="int8" if WHISPER_DISPOSITIVO == "cpu" else "float16")
    config_voz = SynthesisConfig(length_scale=VELOCIDAD_VOZ)

    nombre_voz, archivo_voz = elegir_voz()
    voz = PiperVoice.load(str(CARPETA_VOCES / f"{archivo_voz}.onnx"))
    nombre_escenario, escenario = elegir_escenario()
    registro = Registro(nombre_escenario)
    sistema = {"role": "system",
               "content": PROMPT_SISTEMA.format(nivel=NIVEL, escenario=escenario)}
    historial = [{"role": "user", "content": "(Start the conversation now.)"}]

    print(f"\n✅ Listo: {nombre_escenario} · voz {nombre_voz.lower()}\n" + "-" * 60)
    ultima_respuesta = ""

    while True:
        # --- Turno del profesor ---
        try:
            texto = preguntar_ollama([sistema] + historial[-MAX_MENSAJES_HISTORIAL:])
        except (urllib.error.URLError, OSError, KeyError) as e:
            print(f"⚠️  Ollama no ha respondido ({e}). Inténtalo otra vez.")
            historial.pop()
            texto = None

        if texto:
            historial.append({"role": "assistant", "content": texto})
            respuesta, consejo = separar_respuesta(texto)
            ultima_respuesta = respuesta
            print(f"\n🧑‍🏫 Tutor: {respuesta}")
            if consejo:
                print(f"   💡 {consejo}")
            registro.escribir(f"\n**Tutor:** {respuesta}")
            if consejo:
                registro.escribir(f"> 💡 {consejo}")
            hablar(sd, np, voz, config_voz, respuesta)
            if DECIR_CORRECCION_EN_VOZ and consejo:
                hablar(sd, np, voz, config_voz, consejo)

        # --- Tu turno ---
        while True:
            orden = input("\n🎙  ENTER = hablar · escribe texto · r = repetir · q = salir: ").strip()
            if orden.lower() == "q":
                print("👋 ¡Hasta la próxima!" +
                      (f" Conversación guardada en: {registro.ruta}" if registro.ruta else ""))
                return
            if orden.lower() == "r":
                hablar(sd, np, voz, config_voz, ultima_respuesta)
                continue
            if orden:                                  # ha escrito en vez de hablar
                tu_texto, origen = orden, "typed"
            else:
                origen = "spoken"
                audio = grabar(sd, np)
                print("   ⏳ Transcribiendo...")
                tu_texto = transcribir(whisper, audio)
                if not tu_texto:
                    print("   🤷 No he entendido nada. Prueba otra vez, un poco más cerca del micro.")
                    continue
            break

        print(f"🗣  Tú: {tu_texto}")
        registro.escribir(f"\n**Tú:** {tu_texto}")
        historial.append({"role": "user", "content": f"[{origen}] {tu_texto}"})
        print("   ⏳ Pensando...")


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        print("\n👋 Salida.")
