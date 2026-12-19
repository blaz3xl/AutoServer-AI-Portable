# AutoServer AI · Portable

**[Español](#español)** | **[English](#english)**

---

## Español

**AutoServer AI Portable** es un servidor de IA local **todo-en-uno y totalmente portable**: motor de inferencia, panel de control, chatbot para compartir y clientes de código (OpenCode, Claude Code, Codex) viven en **una sola carpeta**. Borrar la carpeta lo borra todo: no queda nada en el registro, ni servicios, ni configuraciones fuera.

### Características

- 🖥️ **Un solo PC, todo local.** El modelo se ejecuta en tu máquina; nada sale a Internet (salvo las descargas que tú lances y el túnel opcional).
- 🌐 **Una sola interfaz para todos los sistemas**: el panel web (SPA) es idéntico en Windows, Linux y macOS, bilingüe español/inglés.
- 🧠 **Motor Basalt** para GPUs NVIDIA Blackwell (series 50) y **llama.cpp GGUF** para cualquier hardware (CPU, CUDA, Metal en macOS).
- 🔍 **Asesor de modelos**: analiza tu hardware (GPU, VRAM, RAM, disco) y recomienda modelos, con requisitos indicados entre paréntesis en cada modelo y cuantización.
- 🔎 **Búsqueda de modelos** en Hugging Face, GitHub y Google, con instalación directa de cuantizaciones GGUF.
- 💬 **Chatbot público**: botón para abrir el chat en tu red local y **túnel de Cloudflare automático** para enviar una URL a otra persona (como un ChatGPT rápido).
- 🌐 **Red local privada opcional**: expón el servidor en tu red con TLS validado (CA local), Bearer obligatorio y firewall configurado automáticamente en Windows.
- 🤖 **Clientes de código** integrados: detecta OpenCode, Claude Code y Codex (nativo, WSL o portable), con configuraciones aisladas y lanzadores contra tu modelo local.
- 🧹 **Portable de verdad**: Python, motores, modelos y datos dentro de la carpeta. Desinstalador incluido que borra la carpeta completa.

### Instalación y uso

#### Windows

1. Copia la carpeta `AutoServer-AI-Portable` a donde quieras (p. ej. `C:\AutoServer-AI`).
2. Doble clic en **`Start-AutoServer-AI.cmd`**.
   La primera vez se descarga un Python embebido (con verificación SHA-256) y crea el acceso directo **AutoServer AI** en el escritorio.
3. Se abre el panel de control en tu navegador. Desde ahí puedes instalar el motor, descargar un modelo, activarlo y compartir el chat.

#### Linux / macOS

1. Copia la carpeta a donde quieras.
2. Ejecuta `./AutoServer-AI.sh` (o doble clic en `AutoServer-AI.command` en macOS).
   Necesita Python 3.12+ en el sistema (`sudo apt install python3 python3-venv` en Debian/Ubuntu).
3. Se abre el panel web en tu navegador y se crea el acceso directo de escritorio.

### Cómo se enciende y se apaga

- **Encender**: doble clic en el lanzador (o el acceso directo de escritorio) → arranca el panel y abre el navegador. En el panel: **▶ Iniciar servidor** (gateway + motor + túnel; el resto es interno).
- **Apagar**: el botón **■ Detener** para el servidor; **«Apagar todo»** (en Inicio) corta servidor, túnel y panel de una vez. No deja procesos huérfanos en ningún sistema.
- **Cerrar la pestaña del navegador NO apaga el servidor**: el chat público y el túnel siguen funcionando. Usa «Apagar todo» para cortarlo.
- Último recurso si algo se queda colgado: `runtime\python.exe app\cli.py stop` (parada total).

### Desinstalar

- **Windows**: doble clic en `Desinstalar-AutoServer-AI.cmd` → borra la carpeta y el acceso directo.
- **Linux/macOS**: `./Desinstalar-AutoServer-AI.sh` → detiene el servidor, borra el acceso directo del escritorio/menú y borra la carpeta.

No hay desinstalador "limpio" posible: al ser portable, **borrar la carpeta es la desinstalación**.

### Puertos (todos configurables)

| Servicio | Puerto | Alcance |
|---|---|---|
| Pasarela API local (`/v1/...`) | 8080 | solo 127.0.0.1 |
| Motor interno | 18080 | solo 127.0.0.1 |
| Panel web | 8765 | solo 127.0.0.1 |
| Pasarela LAN opcional (HTTPS) | 8443 | solo red privada /24 |

### Seguridad

- Clave de API (Bearer) generada automáticamente; se puede rotar desde el panel.
- Claves y tokens nunca se guardan en claro ni en el repositorio: credencial cifrada (DPAPI en Windows / 0600 en Unix), token del panel 0600.
- El panel solo acepta conexiones desde 127.0.0.1 y valida Host/Origin.
- El front LAN solo acepta conexiones de la subred privada /24 y exige TLS con certificado de la CA local (`client/AutoServer-CA.pem`, exportable desde el panel).
- El chat público tiene límite de concurrencia (1), de tamaño de mensajes y se puede desactivar.

### Estructura

```
AutoServer-AI-Portable/
├── Start-AutoServer-AI.cmd      # arranque Windows
├── AutoServer-AI.sh / .command  # arranque Linux/macOS
├── Desinstalar-AutoServer-AI.*  # desinstaladores
├── app/                         # Python (daemon, gateway, panel, clientes…)
├── scripts/                     # scripts de arranque de Windows
├── web/                         # panel web (SPA, única interfaz) y chatbot público
├── catalog/ + profiles/         # catálogo de modelos y perfiles verificados
├── assets/                      # iconos
├── tests/                       # pruebas aisladas (no tocan instalaciones reales)
└── runtime/ engine/ model/ …    # se crean en el primer uso (no se versionan)
```

### Desarrollo / pruebas

```bash
python3 -m py_compile app/*.py          # compilación
node --check web/panel/app.js           # sintaxis del panel web
python3 tests/test_core.py              # núcleo (catálogo, TLS, instalador, API)
python3 tests/test_server.py            # gateway, panel y daemon con motor simulado
```

Las pruebas usan copias temporales (`AUTOSERVER_ROOT`) y nunca tocan una instalación real.

---

## English

**AutoServer AI Portable** is an all-in-one, **fully portable** local AI server: inference engine, control panel, shareable chatbot and coding clients (OpenCode, Claude Code, Codex) live in **a single folder**. Delete the folder and everything is gone: nothing in the registry, no services, no configs outside.

### Features

- 🖥️ **One PC, everything local.** The model runs on your machine; nothing leaves it (except downloads you trigger and the optional tunnel).
- 🌐 **One single interface on every OS**: the web panel (SPA) is identical on Windows, Linux and macOS, bilingual Spanish/English.
- 🧠 **Basalt engine** for NVIDIA Blackwell GPUs (50 series) and **llama.cpp GGUF** for any hardware (CPU, CUDA, Metal on macOS).
- 🔍 **Model advisor**: analyzes your hardware (GPU, VRAM, RAM, disk) and recommends models, with requirements shown in parentheses for every model and quantization.
- 🔎 **Model search** across Hugging Face, GitHub and Google, with direct GGUF quantization installs.
- 💬 **Public chatbot**: one-click chat on your local network and **automatic Cloudflare tunnel** to send a URL to anyone (like a quick ChatGPT).
- 🌐 **Optional private LAN**: expose the server on your network with validated TLS (local CA), mandatory Bearer auth and automatic firewall rules on Windows.
- 🤖 **Integrated coding clients**: detects OpenCode, Claude Code and Codex (native, WSL or portable), with isolated configs and launchers pointed at your local model.
- 🧹 **Truly portable**: Python, engines, models and data inside the folder. Includes an uninstaller that deletes the whole folder.

### Install & use

#### Windows

1. Copy the `AutoServer-AI-Portable` folder anywhere (e.g. `C:\AutoServer-AI`).
2. Double-click **`Start-AutoServer-AI.cmd`**.
   The first run downloads an embedded Python (SHA-256 verified) and creates the **AutoServer AI** desktop shortcut.
3. The control panel opens in your browser. From there you can install the engine, download a model, activate it and share the chat.

#### Linux / macOS

1. Copy the folder anywhere.
2. Run `./AutoServer-AI.sh` (or double-click `AutoServer-AI.command` on macOS).
   Needs Python 3.12+ on the system (`sudo apt install python3 python3-venv` on Debian/Ubuntu).
3. The web panel opens in your browser and a desktop shortcut is created.

### How it starts and stops

- **Start**: double-click the launcher (or the desktop shortcut) → the panel starts and your browser opens. In the panel: **▶ Start server** (gateway + engine + tunnel; the rest is internal).
- **Stop**: **■ Stop** stops the server; **"Shut everything down"** (on Home) cuts the server, tunnel and panel at once. No orphan processes on any OS.
- **Closing the browser tab does NOT stop the server**: the public chat and tunnel keep working. Use "Shut everything down" to cut it.
- Last resort if anything hangs: `runtime\python.exe app\cli.py stop` (full stop).

### Uninstall

- **Windows**: double-click `Desinstalar-AutoServer-AI.cmd` → deletes the folder and the shortcut.
- **Linux/macOS**: `./Desinstalar-AutoServer-AI.sh` → stops the server, removes the desktop/menu shortcut and deletes the folder.

There is no "clean" uninstaller to have: being portable, **deleting the folder IS the uninstall**.

### Ports (all configurable)

| Service | Port | Scope |
|---|---|---|
| Local API gateway (`/v1/...`) | 8080 | 127.0.0.1 only |
| Internal engine | 18080 | 127.0.0.1 only |
| Web panel | 8765 | 127.0.0.1 only |
| Optional LAN gateway (HTTPS) | 8443 | private /24 network only |

### Security

- API key (Bearer) generated automatically; rotatable from the panel.
- Keys and tokens are never stored in clear text nor in the repo: credential encrypted (DPAPI on Windows / 0600 on Unix), panel token 0600.
- The panel only accepts connections from 127.0.0.1 and validates Host/Origin.
- The LAN front only accepts connections from the private /24 subnet and requires TLS with the local CA certificate (`client/AutoServer-CA.pem`, exportable from the panel).
- The public chat has a concurrency limit (1), message size limits and can be disabled.

### Layout

```
AutoServer-AI-Portable/
├── Start-AutoServer-AI.cmd      # Windows launcher
├── AutoServer-AI.sh / .command  # Linux/macOS launcher
├── Desinstalar-AutoServer-AI.*  # uninstallers
├── app/                         # Python (daemon, gateway, panel, clients…)
├── scripts/                     # Windows bootstrap scripts
├── web/                         # web panel (SPA, the only UI) and public chatbot
├── catalog/ + profiles/         # model catalog and verified profiles
├── assets/                      # icons
├── tests/                       # isolated tests (never touch real installs)
└── runtime/ engine/ model/ …    # created on first use (not versioned)
```

### Development / tests

```bash
python3 -m py_compile app/*.py          # compile check
node --check web/panel/app.js           # web panel syntax
python3 tests/test_core.py              # core (catalog, TLS, installer, API)
python3 tests/test_server.py            # gateway, panel and daemon with a fake engine
```

Tests use temporary copies (`AUTOSERVER_ROOT`) and never touch a real installation.

---

## License / Licencia

Personal project for local use. Model weights and third-party engines (Basalt, llama.cpp, cloudflared, OpenCode, Claude Code, Codex) keep their own licenses.