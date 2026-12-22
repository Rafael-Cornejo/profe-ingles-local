"""
Profe de inglés local · versión con interfaz web
================================================

Se abre en tu navegador, pero todo funciona en tu PC (http://127.0.0.1:7860).
Usa la misma lógica que profe_ingles_local.py: Whisper + Ollama + Piper.

La voz del tutor suena directamente por los altavoces o cascos del PC, frase a frase:
empieza a hablar en cuanto tiene la primera frase, sin esperar a la respuesta entera.

Uso:
    python app_web.py
"""

import os

# Privacidad: sin estadísticas de uso de Gradio ni telemetría de Hugging Face
os.environ["GRADIO_ANALYTICS_ENABLED"] = "False"
os.environ["HF_HUB_DISABLE_TELEMETRY"] = "1"
os.environ["HF_HUB_DISABLE_SYMLINKS_WARNING"] = "1"

import queue
import re
import threading
import time
import urllib.error
import uuid

import gradio as gr
import numpy as np

import profe_ingles_local as core

ESCENARIO_LIBRE = "Tema libre"
MODELOS = {}
SESIONES = {}                   # conversaciones abiertas, por identificador

# --- Ajustes del modo manos libres ---
SILENCIO_PARA_RESPONDER = 1.2   # segundos callado para que el tutor entienda que has terminado
VOZ_MINIMA = 0.4                # ignora ruidos más cortos que esto
FRASE_MAXIMA = 30               # corta frases demasiado largas
UMBRAL_MINIMO = 0.012           # sensibilidad del micro (más bajo = más sensible)
MARGEN_TRAS_TUTOR = 0.8         # segundos de espera tras hablar el tutor antes de volver a escuchar


# ----------------------------------------------------------------------------
# Carga de modelos (una sola vez, al arrancar)
# ----------------------------------------------------------------------------
def cargar_modelos():
    if MODELOS:
        return
    from faster_whisper import WhisperModel
    try:
        from piper_tts import PiperVoice, SynthesisConfig
    except ImportError:
        from piper import PiperVoice
        from piper.config import SynthesisConfig

    computo = "int8" if core.WHISPER_DISPOSITIVO == "cpu" else "float16"
    MODELOS.update(
        PiperVoice=PiperVoice,
        SynthesisConfig=SynthesisConfig,
        voces={},
        whisper=WhisperModel(core.WHISPER_MODELO, device=core.WHISPER_DISPOSITIVO,
                             compute_type=computo),
    )


def nombres_voces():
    return {nombre: archivo for nombre, archivo in core.voces_disponibles().values()}


def obtener_voz(nombre_voz):
    archivo = nombres_voces().get(nombre_voz) or next(iter(nombres_voces().values()))
    cache = MODELOS["voces"]
    if archivo not in cache:
        cache[archivo] = MODELOS["PiperVoice"].load(str(core.CARPETA_VOCES / f"{archivo}.onnx"))
    return cache[archivo]


def a_voz(texto, nombre_voz, velocidad):
    config = MODELOS["SynthesisConfig"](length_scale=float(velocidad))
    return core.sintetizar(np, obtener_voz(nombre_voz), config, texto)


# ----------------------------------------------------------------------------
# Reproductor: la voz del tutor suena por los altavoces del PC, frase a frase
# ----------------------------------------------------------------------------
class Reproductor:
    def __init__(self):
        self.cola = queue.Queue()
        self.sonando = False
        self.fin = 0.0
        self.tanda = 0                      # al empezar otra conversación se descarta lo pendiente
        threading.Thread(target=self._bucle, daemon=True).start()

    def _bucle(self):
        try:
            import sounddevice as sd
        except Exception as e:                       # sin tarjeta de sonido
            print(f"⚠️  No se puede usar el audio del PC: {e}", flush=True)
            sd = None
        while True:
            tanda, frecuencia, muestras = self.cola.get()
            if tanda != self.tanda or sd is None:
                self.sonando = not self.cola.empty()
                continue
            self.sonando = True
            try:
                sd.play(muestras, frecuencia)
                sd.wait()
            except Exception as e:
                print(f"⚠️  No se pudo reproducir la voz: {e}", flush=True)
            finally:
                self.fin = time.time()
                self.sonando = not self.cola.empty()

    def decir(self, audio):
        if audio:
            self.sonando = True
            self.cola.put((self.tanda, audio[0], audio[1]))

    def parar(self):
        self.tanda += 1
        while not self.cola.empty():
            try:
                self.cola.get_nowait()
            except queue.Empty:
                break
        try:
            import sounddevice as sd
            sd.stop()
        except Exception:
            pass
        self.sonando = False

    def hablando(self, margen=0.0):
        return self.sonando or not self.cola.empty() or time.time() < self.fin + margen


REPRODUCTOR = Reproductor()


# ----------------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------------
def tip_html(consejo):
    return f"### 💡 Corrección\n{consejo}" if consejo else "### 💡 Corrección\n—"


def lista_tips(tips):
    if len(tips) <= 1:
        return "_Todavía no hay correcciones anteriores._"
    return "\n".join(f"- {t}" for t in tips[1:])


def nada(n=7):
    return (gr.skip(),) * n


def medir(etiqueta, inicio):
    """Muestra en la terminal cuánto ha tardado cada paso."""
    print(f"   ⏱  {etiqueta}: {time.perf_counter() - inicio:.1f} s", flush=True)


def avisar(mensaje):
    print(f"⚠️  {mensaje}", flush=True)
    try:
        gr.Warning(mensaje)
    except Exception:
        pass


def transcribir(audio):
    inicio = time.perf_counter()
    segmentos, _ = MODELOS["whisper"].transcribe(audio, language="en",
                                                 beam_size=core.WHISPER_PRECISION, vad_filter=True)
    texto = " ".join(s.text.strip() for s in segmentos).strip()
    medir("Whisper (tu voz → texto)", inicio)
    return texto


FIN_DE_FRASE = re.compile(r".+?[.!?…]+[\"'”’)\]]*(?=\s)", re.S)
MARCA_TIP = re.compile(r"\n?\s*\**\s*TIP\s*\**\s*:", re.I)


def partir_respuesta(texto):
    """Separa lo escrito hasta ahora en (respuesta, ¿ya empezó la corrección?)."""
    texto = re.sub(r"<think>.*?(</think>|$)", "", texto, flags=re.S)
    marca = MARCA_TIP.search(texto)
    if marca:
        return texto[:marca.start()], True
    # Oculta una marca "TIP" a medio escribir al final
    return re.sub(r"\n\s*\**\s*T?I?P?\s*$", "", texto), False


# ----------------------------------------------------------------------------
# El turno del tutor: escribe y habla frase a frase
# ----------------------------------------------------------------------------
def turno_tutor(sesion, nombre_voz, velocidad):
    """Generador: va mostrando la respuesta y diciendo cada frase en cuanto está completa."""
    mensajes = [sesion["sistema"]] + sesion["historial"][-core.MAX_MENSAJES_HISTORIAL:]
    sid = sesion["id"]
    texto, dicho, audios = "", 0, []
    inicio = time.perf_counter()

    def decir(frase):
        frase = frase.strip()
        if not frase:
            return
        audio = a_voz(frase, nombre_voz, velocidad)
        if audio:
            if not audios:
                medir("Primera frase sonando", inicio)
            audios.append(audio)
            REPRODUCTOR.decir(audio)

    try:
        mostrado = None
        for trozo in core.preguntar_ollama_por_partes(mensajes):
            texto += trozo
            respuesta, cerrada = partir_respuesta(texto)
            for frase in FIN_DE_FRASE.finditer(respuesta, dicho):
                decir(frase.group(0))
                dicho = frase.end()
            if cerrada and dicho < len(respuesta):
                decir(respuesta[dicho:])
                dicho = len(respuesta)
            visible = respuesta.strip()
            if visible and visible != mostrado:
                mostrado = visible
                sesion["chat"][-1] = {"role": "assistant", "content": visible}
                yield (list(sesion["chat"]), sid) + nada(5)
    except (urllib.error.URLError, OSError, KeyError, ValueError) as e:
        avisar(f"Ollama no ha respondido ({e}). ¿Está abierto?")
        sesion["chat"].pop()
        if sesion["historial"] and sesion["historial"][-1]["role"] == "user":
            sesion["historial"].pop()
        yield (list(sesion["chat"]), sid) + nada(5)
        return

    medir("Respuesta completa", inicio)
    respuesta, _ = partir_respuesta(texto)
    if dicho < len(respuesta):
        decir(respuesta[dicho:])
    _, consejo = core.separar_respuesta(re.sub(r"<think>.*?</think>", "", texto, flags=re.S))
    respuesta = respuesta.strip()

    sesion["historial"].append({"role": "assistant", "content": texto})
    sesion["chat"][-1] = {"role": "assistant", "content": respuesta}
    if consejo:
        sesion["tips"].insert(0, consejo)
        if core.DECIR_CORRECCION_EN_VOZ:
            decir(consejo)
    sesion["registro"].escribir(f"\n**Tutor:** {respuesta}")
    if consejo:
        sesion["registro"].escribir(f"> 💡 {consejo}")

    # Respuesta completa en el reproductor, para poder repetirla
    completo = None
    if audios:
        completo = (audios[0][0], np.concatenate([a[1] for a in audios]))
    yield (list(sesion["chat"]), sid, completo, tip_html(consejo),
           lista_tips(sesion["tips"]), gr.skip(), gr.skip())


# ----------------------------------------------------------------------------
# Empezar y turnos del alumno
# ----------------------------------------------------------------------------
def nuevo_estado_vivo():
    return {"trozos": [], "voz": 0.0, "silencio": 0.0, "ruido": None, "estado": ""}


def empezar(escenario, tema, nombre_voz, velocidad, modo="normal"):
    REPRODUCTOR.parar()
    if escenario == ESCENARIO_LIBRE:
        nombre, descripcion = core.tema_libre(tema)
    else:
        nombre, descripcion = next(v for v in core.ESCENARIOS.values() if v[0] == escenario)

    sid = uuid.uuid4().hex
    sesion = SESIONES[sid] = {
        "id": sid,
        "sistema": {"role": "system",
                    "content": core.PROMPT_SISTEMA.format(nivel=core.NIVEL, escenario=descripcion)},
        "historial": [{"role": "user", "content": "(Start the conversation now.)"}],
        "chat": [{"role": "assistant", "content": "⏳ _Preparando la conversación…_"}],
        "tips": [],
        "registro": core.Registro(nombre),
        "modo": modo,
        "vivo": nuevo_estado_vivo(),
        "procesando": True,
        "salida_pendiente": None,
    }
    yield (list(sesion["chat"]), sid, None, tip_html(""), lista_tips([]), None, "")
    try:
        yield from turno_tutor(sesion, nombre_voz, velocidad)
    finally:
        sesion["procesando"] = False


def empezar_normal(escenario, tema, nombre_voz, velocidad):
    yield from empezar(escenario, tema, nombre_voz, velocidad, modo="normal")


def empezar_manos_libres(escenario, tema, nombre_voz, velocidad):
    yield from empezar(escenario, tema, nombre_voz, velocidad, modo="libre")


def anotar_alumno(sesion, texto, origen):
    sesion["chat"] += [{"role": "user", "content": texto},
                       {"role": "assistant", "content": "⏳ _Pensando…_"}]
    sesion["historial"].append({"role": "user", "content": f"[{origen}] {texto}"})
    sesion["registro"].escribir(f"\n**Tú:** {texto}")


def turno_alumno(texto, origen, sesion, nombre_voz, velocidad):
    anotar_alumno(sesion, texto, origen)
    yield (list(sesion["chat"]), sesion["id"]) + nada(3) + (None, "")
    sesion["procesando"] = True
    try:
        yield from turno_tutor(sesion, nombre_voz, velocidad)
    finally:
        sesion["procesando"] = False


def responder_voz(ruta_audio, sid, nombre_voz, velocidad):
    sesion = SESIONES.get(sid)
    if not ruta_audio:
        yield nada()
        return
    if sesion is None:
        avisar("Primero pulsa «Empezar conversación».")
        yield nada(5) + (None, gr.skip())
        return
    texto = transcribir(ruta_audio)
    if not texto:
        avisar("No te he entendido. Prueba otra vez, un poco más cerca del micro.")
        yield nada(5) + (None, gr.skip())
        return
    yield from turno_alumno(texto, "spoken", sesion, nombre_voz, velocidad)


def responder_texto(texto, sid, nombre_voz, velocidad):
    sesion = SESIONES.get(sid)
    texto = (texto or "").strip()
    if not texto:
        yield nada()
        return
    if sesion is None:
        avisar("Primero pulsa «Empezar conversación».")
        yield nada()
        return
    yield from turno_alumno(texto, "typed", sesion, nombre_voz, velocidad)


# ----------------------------------------------------------------------------
# Modo manos libres: escucha continua y detección de pausas
# ----------------------------------------------------------------------------
def a_mono_16k(frecuencia, datos):
    """Convierte un trozo de audio del navegador a mono, float32 y 16 kHz (lo que usa Whisper)."""
    x = np.asarray(datos)
    if np.issubdtype(x.dtype, np.integer):
        x = x.astype(np.float32) / float(np.iinfo(x.dtype).max)
    else:
        x = x.astype(np.float32)
    if x.ndim > 1:
        x = x.mean(axis=1)
    if frecuencia != 16000 and len(x):
        n = max(1, int(len(x) * 16000 / frecuencia))
        x = np.interp(np.linspace(0, len(x) - 1, n), np.arange(len(x)), x).astype(np.float32)
    return x


def mensaje_estado(texto):
    return f"<div class='estado-vivo'>{texto}</div>"


ESCUCHANDO = "👂 Te escucho. Habla cuando quieras…"


def escuchar(trozo, sid, nombre_voz, velocidad):
    """Se llama cada medio segundo con lo que capta el micro en modo manos libres."""
    sesion = SESIONES.get(sid)
    if trozo is None or sesion is None or sesion.get("modo") != "libre":
        return nada(6)
    vivo = sesion["vivo"]

    def con_estado(texto, salida=None):
        cambio = vivo["estado"] != texto
        vivo["estado"] = texto
        base = salida[:5] if salida else nada(5)
        return base + ((mensaje_estado(texto),) if cambio else (gr.skip(),))

    # 1) Novedades del tutor, que trabaja en segundo plano
    salida = sesion.get("salida_pendiente")
    if salida is not None:
        sesion["salida_pendiente"] = None
    ocupado = sesion["procesando"] or REPRODUCTOR.hablando(MARGEN_TRAS_TUTOR)

    # 2) Mientras piensa o habla, no escuchamos (para no grabar su propia voz)
    if ocupado:
        vivo.update(trozos=[], voz=0.0, silencio=0.0)
        estado = "🔊 Habla el tutor…" if REPRODUCTOR.hablando() else "🤔 Pensando…"
        return con_estado(estado, salida)

    frecuencia, datos = trozo
    x = a_mono_16k(frecuencia, datos)
    if not len(x):
        return con_estado(ESCUCHANDO, salida)
    duracion = len(x) / 16000
    volumen = float(np.sqrt(np.mean(x ** 2)))
    ruido = vivo["ruido"] if vivo["ruido"] is not None else volumen
    es_voz = volumen > max(UMBRAL_MINIMO, ruido * 3)

    if not es_voz and not vivo["trozos"]:
        vivo["ruido"] = 0.9 * ruido + 0.1 * volumen      # aprende el ruido de fondo
        return con_estado(ESCUCHANDO, salida)

    vivo["trozos"].append(x)
    if es_voz:
        vivo["voz"] += duracion
        vivo["silencio"] = 0.0
    else:
        vivo["silencio"] += duracion

    total = sum(len(t) for t in vivo["trozos"]) / 16000
    if vivo["silencio"] < SILENCIO_PARA_RESPONDER and total < FRASE_MAXIMA:
        return con_estado("🎙️ Hablando…", salida)

    # Has terminado la frase: la procesamos
    audio = np.concatenate(vivo["trozos"])
    hubo_voz = vivo["voz"] >= VOZ_MINIMA
    vivo.update(trozos=[], voz=0.0, silencio=0.0)
    if not hubo_voz:
        return con_estado(ESCUCHANDO, salida)

    texto = transcribir(audio)
    if not texto:
        return con_estado(ESCUCHANDO, salida)

    anotar_alumno(sesion, texto, "spoken")
    sesion["procesando"] = True

    def trabajar():
        try:
            for parcial in turno_tutor(sesion, nombre_voz, velocidad):
                sesion["salida_pendiente"] = parcial
        except Exception as e:
            avisar(f"Error al responder: {e}")
        finally:
            sesion["procesando"] = False

    threading.Thread(target=trabajar, daemon=True).start()
    return con_estado("🤔 Pensando…", (list(sesion["chat"]),) + nada(4))


def mostrar_modo(modo):
    libre = modo == "libre"
    return (gr.update(visible=not libre),            # micro normal
            gr.update(visible=libre, value=None),    # micro manos libres
            gr.update(visible=libre,
                      value=mensaje_estado("👉 Pulsa <b>Grabar</b> en el micro de manos libres "
                                           "y habla con normalidad.") if libre else ""))


# ----------------------------------------------------------------------------
# Interfaz
# ----------------------------------------------------------------------------
CABECERA = """
<div class="hero">
  <div class="chips">
    <span class="chip chip-ok">🔒 100 % en tu PC</span>
    <span class="chip">Whisper</span><span class="chip">Ollama</span><span class="chip">Piper</span>
  </div>
  <h1><span class="degradado">Profe de inglés</span> local</h1>
  <p>Habla en inglés, escucha la respuesta y aprende de cada corrección.</p>
</div>
"""

CSS = """
/* ---- Fondo: azul noche con dos brillos muy suaves ---- */
body, .gradio-container {
    background:
        radial-gradient(ellipse 55% 45% at 12% 18%, rgba(37,99,235,.16), transparent 70%),
        radial-gradient(ellipse 45% 40% at 92% 55%, rgba(234,88,12,.10), transparent 70%),
        #0a0e18 !important;
    background-attachment: fixed !important;
}

/* ---- Cabecera (sin caja alrededor) ---- */
.block.hero-wrap, .hero-wrap {background:transparent !important; border:none !important; box-shadow:none !important;
            backdrop-filter:none !important;}
.hero {text-align:center; padding:26px 12px 8px;}
.hero h1 {font-size:2.6rem; font-weight:800; letter-spacing:-.02em; margin:14px 0 6px; color:#f1f4fa !important;}
.hero p {color:#94a0b8 !important; font-size:1.05rem; margin:0;}
.degradado {background:linear-gradient(90deg,#3b82f6 0%,#818cf8 45%,#f97316 100%);
            -webkit-background-clip:text; background-clip:text; color:transparent;}
.chips {display:flex; gap:8px; justify-content:center; flex-wrap:wrap;}
.chip {font-size:.8rem; padding:4px 12px; border-radius:999px; color:#c7cfdd;
       background:rgba(148,163,184,.07); border:1px solid rgba(148,163,184,.16);}
.chip-ok {color:#93c5fd; border-color:rgba(59,130,246,.35); background:rgba(37,99,235,.10);}

/* ---- Tarjetas de cristal ---- */
.block, .panel-ajustes {
    backdrop-filter: blur(10px);
    box-shadow: 0 1px 0 rgba(255,255,255,.03) inset, 0 10px 30px rgba(0,0,0,.25) !important;
}
.panel-ajustes {border:1px solid rgba(148,163,184,.14); border-radius:18px; padding:14px !important;
                background:rgba(17,22,34,.55);}

/* Etiquetas discretas en vez de "pastillas" de color */
label > span, .block-label, [data-testid="block-label"] {font-weight:600 !important; color:#aab4c8 !important;}

/* ---- Burbujas del chat ---- */
.message.user {background:rgba(37,99,235,.16) !important; border:1px solid rgba(59,130,246,.35) !important;
               padding:10px 16px !important; border-radius:16px !important;}
.message.bot {background:rgba(148,163,184,.06) !important; border:1px solid rgba(148,163,184,.14) !important;
              padding:10px 16px !important; border-radius:16px !important;}

/* ---- Botón principal: azul sólido, sin degradados ---- */
button.primary {box-shadow:0 6px 20px rgba(37,99,235,.30) !important; font-weight:600 !important;}

/* ---- Tarjeta de corrección: cristal con un fino acento ámbar ---- */
.tip-card {background:rgba(148,163,184,.05) !important; border:1px solid rgba(148,163,184,.14);
           border-left:3px solid #f59e0b; border-radius:16px; padding:8px 20px;}
.tip-card * {background:transparent !important; box-shadow:none !important;}
.tip-card .prose, .tip-card .md {border:none !important;}
.tip-card h3 {color:#fbbf24 !important; font-size:1rem !important; margin-top:6px !important;}
.tip-card p {color:#e5e9f2 !important; font-size:1.02rem;}

.nota, .nota p {font-size:.85rem; color:#8590a6 !important;}
.estado-vivo {text-align:center; padding:10px 14px; border-radius:14px; font-size:1.02rem;
               color:#c7d2fe; background:rgba(37,99,235,.10); border:1px solid rgba(59,130,246,.30);}
footer {display:none !important;}
"""

TEMA = gr.themes.Soft(
    primary_hue="blue",
    secondary_hue="slate",
    neutral_hue="slate",
    radius_size="lg",
    font=["Segoe UI Variable Display", "Segoe UI", "system-ui", "sans-serif"],  # sin Google Fonts
    font_mono=["Cascadia Code", "Consolas", "monospace"],
).set(
    # Paleta oscura sobria: azul noche, cristal y un único color de acción (azul)
    body_background_fill_dark="#0a0e18",
    body_text_color_dark="#e5e9f2",
    body_text_color_subdued_dark="#8590a6",
    background_fill_primary_dark="rgba(17,22,34,0.72)",
    background_fill_secondary_dark="rgba(22,28,42,0.72)",
    block_background_fill_dark="rgba(17,22,34,0.62)",
    panel_background_fill_dark="rgba(17,22,34,0.62)",
    border_color_primary_dark="rgba(148,163,184,0.14)",
    block_border_color_dark="rgba(148,163,184,0.14)",
    block_label_background_fill_dark="transparent",
    block_label_border_color_dark="transparent",
    block_title_background_fill_dark="transparent",
    block_title_text_color_dark="#aab4c8",
    block_label_text_color_dark="#aab4c8",
    input_background_fill_dark="rgba(8,11,20,0.65)",
    input_background_fill_focus_dark="rgba(8,11,20,0.85)",
    input_border_color_dark="rgba(148,163,184,0.16)",
    input_border_color_focus_dark="rgba(59,130,246,0.55)",
    checkbox_label_background_fill_dark="rgba(148,163,184,0.06)",
    checkbox_label_background_fill_selected_dark="rgba(37,99,235,0.22)",
    checkbox_label_border_color_selected_dark="rgba(59,130,246,0.6)",
    checkbox_background_color_selected_dark="#2563eb",
    slider_color_dark="#3b82f6",
    button_primary_background_fill_dark="#2563eb",
    button_primary_background_fill_hover_dark="#3b82f6",
    button_primary_text_color_dark="#ffffff",
    button_primary_border_color_dark="#2563eb",
    button_secondary_background_fill_dark="rgba(148,163,184,0.06)",
    button_secondary_background_fill_hover_dark="rgba(148,163,184,0.12)",
    button_secondary_border_color_dark="rgba(148,163,184,0.2)",
    button_secondary_text_color_dark="#e5e9f2",
)

# Abre siempre la interfaz en modo oscuro
MODO_OSCURO_JS = """
() => {
    const url = new URL(window.location);
    if (url.searchParams.get('__theme') !== 'dark') {
        url.searchParams.set('__theme', 'dark');
        window.location.href = url.href;
    }
}
"""


def crear_interfaz():
    escenarios = [v[0] for v in core.ESCENARIOS.values()] + [ESCENARIO_LIBRE]
    voces = list(nombres_voces())

    # Privacidad y espacio: borra cada hora los audios temporales (tu voz y la del tutor)
    # con más de una hora; al reiniciar la app se borran todos.
    with gr.Blocks(title="Profe de inglés local", delete_cache=(3600, 3600)) as demo:
        sesion = gr.State(None)
        gr.HTML(CABECERA, elem_classes="hero-wrap")

        with gr.Row(equal_height=False):
            # --- Panel izquierdo: preparar la práctica ---
            with gr.Column(scale=1, min_width=280, elem_classes="panel-ajustes"):
                gr.Markdown("### ⚙️ Prepara tu práctica")
                escenario = gr.Dropdown(escenarios, value=ESCENARIO_LIBRE,
                                        label="¿Qué quieres practicar?")
                tema = gr.Textbox(label="Tema (opcional)",
                                  placeholder="football, Netflix series, my bootcamp…")
                voz = gr.Radio(voces, value=voces[0], label="Voz del tutor")
                velocidad = gr.Slider(0.8, 1.6, value=core.VELOCIDAD_VOZ, step=0.05,
                                      label="Ritmo de la voz",
                                      info="Más a la derecha = habla más despacio")
                boton_empezar = gr.Button("▶  Empezar conversación", variant="primary", size="lg")
                boton_libre = gr.Button("🎧  Manos libres", variant="secondary", size="lg")
                gr.Markdown(f"Nivel: **{core.NIVEL}** · Modelo: `{core.OLLAMA_MODELO}`\n\n"
                            "**Empezar conversación:** pulsas Grabar y Detener en cada turno.\n\n"
                            "**Manos libres:** hablas con normalidad; cuando te callas, el tutor responde. "
                            "Mejor con cascos.\n\n"
                            "Puedes cambiar de voz y de ritmo en cualquier momento.",
                            elem_classes="nota")

            # --- Panel derecho: la conversación ---
            with gr.Column(scale=3):
                chat = gr.Chatbot(height=420, label="Conversación", layout="bubble",
                                  feedback_options=None,
                                  buttons=["copy", "copy_all"],   # sin botón de compartir
                                  placeholder="### 👋 Hi!\nElige qué practicar y una voz, "
                                              "y pulsa **Empezar conversación**.")
                with gr.Row():
                    mic = gr.Audio(sources=["microphone"], type="filepath", scale=3, buttons=[],
                                   waveform_options=gr.WaveformOptions(
                                       waveform_color="#334155", waveform_progress_color="#3b82f6",
                                       trim_region_color="#2563eb"),
                                   label="🎙 Tu turno: pulsa grabar, habla y pulsa parar")
                    audio_tutor = gr.Audio(label="🔁 Repetir la última respuesta",
                                           autoplay=False, interactive=False, scale=2,
                                           buttons=["download"],
                                           waveform_options=gr.WaveformOptions(
                                               waveform_color="#334155",
                                               waveform_progress_color="#3b82f6"))
                mic_vivo = gr.Audio(sources=["microphone"], type="numpy", streaming=True,
                                    visible=False, buttons=[],
                                    waveform_options=gr.WaveformOptions(
                                        waveform_color="#334155", waveform_progress_color="#3b82f6"),
                                    label="🎧 Manos libres: pulsa Grabar una sola vez y conversa")
                estado_vivo = gr.HTML(visible=False)
                texto = gr.Textbox(show_label=False, submit_btn="Enviar",
                                   placeholder="…o escribe tu respuesta en inglés y pulsa Enter")
                tip = gr.Markdown(tip_html(""), elem_classes="tip-card")
                with gr.Accordion("📚 Correcciones anteriores", open=False):
                    tips_previos = gr.Markdown(lista_tips([]))

        salidas = [chat, sesion, audio_tutor, tip, tips_previos, mic, texto]
        ajustes = [voz, velocidad]

        escenario.change(lambda e: gr.update(visible=e == ESCENARIO_LIBRE), escenario, tema)
        modo_normal = gr.State("normal")
        modo_libre = gr.State("libre")
        boton_empezar.click(mostrar_modo, modo_normal, [mic, mic_vivo, estado_vivo]).then(
            empezar_normal, [escenario, tema, *ajustes], salidas)
        boton_libre.click(mostrar_modo, modo_libre, [mic, mic_vivo, estado_vivo]).then(
            empezar_manos_libres, [escenario, tema, *ajustes], salidas)
        mic_vivo.stream(escuchar, [mic_vivo, sesion, *ajustes],
                        [chat, sesion, audio_tutor, tip, tips_previos, estado_vivo],
                        stream_every=0.5, show_progress="hidden")
        mic.stop_recording(responder_voz, [mic, sesion, *ajustes], salidas)
        texto.submit(responder_texto, [texto, sesion, *ajustes], salidas)

    return demo


if __name__ == "__main__":
    core.comprobar_ollama()
    core.comprobar_voz()
    print("⏳ Cargando modelos (la primera vez Whisper se descarga, tarda un poco)...")
    cargar_modelos()
    print("⏳ Cargando el modelo del tutor en memoria...")
    core.precargar_ollama()
    print("✅ Abriendo http://127.0.0.1:7860 en tu navegador. Para cerrar: Ctrl+C aquí.")
    crear_interfaz().launch(
        server_name="127.0.0.1",   # solo accesible desde tu PC
        share=False,               # nunca crear un enlace público
        inbrowser=True,
        theme=TEMA,
        css=CSS,
        js=MODO_OSCURO_JS,
    )
