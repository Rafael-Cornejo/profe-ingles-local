# 🎙 Profe de inglés local · Local AI English tutor

**[Español](#español) · [English](#english)**

```
 🎙 Micrófono / Mic ──► Whisper ──► Ollama ──► Piper ──► 🔊
                     voz→texto    tutor     texto→voz
                     speech→text            text→speech
```

![Interfaz del profe de inglés](docs/captura.png)
![Modo manos libres](docs/manos_libres.png)

---

## Español

Tutor de conversación en inglés que funciona **100 % en tu ordenador**. Hablas, te responde en voz alta y te corrige la gramática. Ni tu voz ni lo que dices salen del PC.

### Qué hace
- Tiene **dos formas de uso**: una **interfaz web** amigable (se abre en tu navegador, pero funciona en local) o la **terminal**.
- Conversa contigo por voz o por texto. Cuando escribes, también corrige ortografía y puntuación.
- Muestra un **💡 TIP** con tu error más importante en cada turno.
- Tiene 4 voces (americana y británica, de mujer y de hombre) y 7 escenarios: charla sobre IA, entrevista de trabajo, explicar un concepto técnico, dar una clase, daily stand-up, explicar tu proyecto y tema libre.
- Guarda cada sesión en `conversaciones/` para que repases. Esa carpeta nunca se sube a Git.

### Requisitos
- **Python 3.10–3.14** (en Windows, marca *Add Python to PATH*).
- **Ollama** (ollama.com).
- 8 GB de RAM como mínimo, unos 4 GB libres en disco, micrófono y, mejor, cascos.
- En Linux, además: `sudo apt install libportaudio2`.

### Instalación y uso
| | Windows | Mac / Linux |
|---|---|---|
| Instalar (una vez) | doble clic en `instalar.bat` | `./instalar.sh` |
| Empezar con interfaz | doble clic en `iniciar_web.bat` | `./iniciar_web.sh` |
| Empezar en terminal | doble clic en `iniciar.bat` | `./iniciar.sh` |
| Desde VS Code | `python app_web.py` o `python profe_ingles_local.py` en la terminal, con el `.venv` activado | igual |

La instalación descarga las librerías, las 4 voces (~250 MB) y el modelo `llama3.2:3b` (~2 GB). En el primer arranque también se descarga Whisper (~500 MB). A partir de ahí, todo funciona sin internet.

**Interfaz web:** se abre sola en `http://127.0.0.1:7860`. Elige qué practicar y una voz, y luego uno de los dos modos:
- **▶ Empezar conversación:** en cada turno pulsas **Grabar**, hablas y pulsas **Detener** (o escribes en el cuadro de texto).
- **🎧 Manos libres:** pulsas **Grabar** una sola vez y conversas con normalidad. Cuando te callas algo más de un segundo, el tutor responde solo, y mientras habla deja de escuchar. Funciona mejor con cascos.
 La corrección aparece en la tarjeta amarilla. La primera vez, el navegador te pedirá permiso para usar el micrófono.

**Controles en la terminal:** `ENTER` para hablar y `ENTER` otra vez para terminar · escribir texto para enviarlo escrito · `r` para que repita · `q` para salir.

### Ajustes (al principio de `profe_ingles_local.py`)
| Ajuste | Para qué |
|---|---|
| `OLLAMA_MODELO` | `llama3.2:3b` es rápido. `gemma3:4b` o `qwen2.5:7b` corrigen y conversan mejor (antes, `ollama pull <modelo>`). |
| `WHISPER_MODELO` | `base.en` es más rápido. `medium.en` entiende mejor los acentos fuertes. |
| `VELOCIDAD_VOZ` | `1.0` es la velocidad normal; `1.3` habla más despacio. |
| `NIVEL` | `A2`, `B1-B2`, `C1`… |
| `VOCES` / `ESCENARIOS` | Añade más voces (https://rhasspy.github.io/piper-samples/) o tus propios escenarios. |
| `DECIR_CORRECCION_EN_VOZ` | `True` para que también lea el TIP en voz alta. |
| `GUARDAR_CONVERSACION` | `False` si no quieres guardar nada. |

### Velocidad
El tutor **empieza a hablar con la primera frase** mientras escribe el resto (en un PC sin tarjeta gráfica, en 1–2 segundos en lugar de 7–8). Su voz suena directamente por la **salida de audio predeterminada de Windows** (altavoces o cascos), no por el navegador. El reproductor «Repetir la última respuesta» sirve para volver a escucharla.

En la terminal verás cuánto tarda cada paso (`⏱ Whisper…`, `⏱ Ollama…`, `⏱ Piper…`). Para que conteste antes:
- `WHISPER_PRECISION = 1` pasa tu voz a texto más rápido (y algo menos preciso).
- `WHISPER_MODELO = "base.en"` es más rápido que `small.en`.
- `MAX_PALABRAS_RESPUESTA` más bajo hace que las respuestas sean más cortas y rápidas.
- En manos libres, `SILENCIO_PARA_RESPONDER` (en `app_web.py`) es cuánto tienes que callarte para que conteste.

### Limitaciones
- **No evalúa la pronunciación.** Corrige lo que Whisper ha entendido, y Whisper a veces "arregla" errores pequeños sin querer.
- **No tiene acceso a internet**, así que no sabe nada de la actualidad.
- **Con el modelo pequeño, algunas correcciones pueden fallar.** Un modelo de 7B lo hace mejor.

### Si algo falla
- **"No encuentro Ollama":** abre la app de Ollama.
- **No te entiende:** revisa en el sistema cuál es el micrófono por defecto.
- **Va lento:** usa `base.en` y cierra otros programas pesados (Docker, por ejemplo).
- **Error al instalar:** comprueba con `python --version` que tu Python está entre la 3.10 y la 3.14.

### Privacidad
Todo funciona en local. La interfaz web solo escucha en `127.0.0.1`, así que es accesible solo desde tu PC, y no crea enlaces públicos ni envía estadísticas de uso. Aun así, si practicas contando situaciones reales del trabajo o de clase, no uses nombres de personas: las conversaciones se guardan en texto.

---

## English

A spoken English conversation tutor that runs **100% on your computer**. You talk, it answers out loud and corrects your grammar. Your voice and your words never leave your machine.

### Features
- Talk by voice or type. Typed messages also get spelling and punctuation feedback.
- A **💡 TIP** with your most important mistake after every turn.
- 4 voices (US/UK, female/male) and 7 scenarios: AI chat, job interview, explain a tech concept, teach a class, daily stand-up, explain your project and free topic.
- Each session is saved to `conversaciones/` for review (git-ignored).

### Requirements
Python 3.10–3.14, Ollama, 8 GB RAM or more, ~4 GB of free disk space, a microphone (headphones recommended). On Linux: `sudo apt install libportaudio2`.

### Install & run
- **Windows:** `instalar.bat` once, then `iniciar_web.bat` (web UI) or `iniciar.bat` (terminal).
- **Mac/Linux:** `./instalar.sh` once, then `./iniciar_web.sh` or `./iniciar.sh`.

The web UI opens at `http://127.0.0.1:7860`. It runs locally, is reachable only from your own machine and sends no analytics.

The first install downloads the models; after that it works offline. Each turn: `ENTER` to talk, `ENTER` to stop, type to send text, `r` to repeat, `q` to quit. All settings are at the top of `profe_ingles_local.py`.

### Built with
[faster-whisper](https://github.com/SYSTRAN/faster-whisper) · [Gradio](https://www.gradio.app) · [Ollama](https://ollama.com) · [Piper](https://github.com/OHF-Voice/piper1-gpl) · [sounddevice](https://python-sounddevice.readthedocs.io)

---

## Licencia · License
GPL-3.0, the same licence as Piper. See [LICENSE](LICENSE).
