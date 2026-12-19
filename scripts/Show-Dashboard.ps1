#requires -Version 5.1
# Panel nativo de Windows (WPF) de AutoServer AI Portable.
# Usa la misma API local del panel (127.0.0.1:8765 con X-Panel-Token) y es bilingue ES/EN.
param(
    [switch]$Verify,
    [switch]$SelfTest,
    [switch]$CheckXaml,
    [string]$Root = (Split-Path -Parent $PSScriptRoot)
)
$ErrorActionPreference = 'Stop'
$script:Root = ([string]$Root).TrimEnd('\', '/')
if (-not (Test-Path -LiteralPath (Join-Path $script:Root 'dashboard\Main.xaml'))) {
    $script:Root = Split-Path -Parent $PSScriptRoot
}
$script:CheckXaml = [bool]$CheckXaml
$script:SelfTest = [bool]$SelfTest
$script:Verify = [bool]$Verify

Add-Type -AssemblyName PresentationFramework, PresentationCore, WindowsBase, System.Security

# ------------------------------------------------------------------ textos ES/EN
$script:STR = @{
    es = @{
        'lang.btn' = 'English'
        'brand.sub' = 'Panel de Windows'
        'tab.home' = 'Inicio'; 'tab.models' = 'Modelos'; 'tab.clients' = 'Clientes'; 'tab.share' = 'Compartir'; 'tab.settings' = 'Ajustes'
        'status.stopped' = 'Detenido'; 'status.starting' = 'Iniciando…'; 'status.ready' = 'En marcha'; 'status.error' = 'Error'; 'status.stopping' = 'Deteniendo…'
        'common.copy' = 'Copiar'; 'common.copied' = 'Copiado'; 'common.open' = 'Abrir'; 'common.activate' = 'Activar'; 'common.apply' = 'Aplicar'; 'common.retry' = 'Reintentar'
        'common.busy' = 'Ya se está ejecutando una operación. Espera a que termine.'
        'copy' = 'Copiar'; 'copied' = 'Copiado'
        'setup.title' = 'Prepara AutoServer AI'
        'setup.text' = 'Faltan componentes para arrancar el modelo: {list}.'
        'setup.engine' = 'Motor {engine}'; 'setup.model' = 'Modelo {name}'
        'setup.btn' = 'Preparar e iniciar'
        'setup.note' = 'Todo se descarga dentro de esta carpeta. Puede tardar según tu conexión a Internet.'
        'server.start' = '▶ Iniciar servidor'; 'server.stop' = '■ Detener'; 'server.restart' = 'Reiniciar'
        'server.hintStopped' = 'El servidor está detenido. Inícialo para usar la API y el chat.'
        'server.hintStarting' = 'Cargando el modelo en memoria. Puede tardar unos segundos o minutos según el modelo.'
        'server.hintError' = 'El servidor se detuvo por un error. Reinícialo o revisa el registro en el panel web.'
        'server.alive' = 'La API y el chat están disponibles.'
        'server.noModel' = 'Sin modelo'
        'stat.model' = 'Modelo activo'; 'stat.context' = 'Contexto'; 'stat.requests' = 'Peticiones'; 'stat.speed' = 'Última respuesta'; 'stat.uptime' = 'En marcha desde hace'
        'tokens' = 'tokens/s'
        'api.title' = 'Conexión de tu equipo'
        'api.url' = 'URL local (API compatible con OpenAI)'
        'api.alias' = 'Nombre del modelo (alias)'
        'api.key' = 'Clave de API (Bearer)'
        'api.show' = 'Mostrar clave'; 'api.hide' = 'Ocultar clave'
        'api.rotate' = 'Renovar clave'
        'api.keyNote' = 'La clave se guarda cifrada en este equipo y nunca se muestra en registros. Los clientes lanzados desde el panel la reciben automáticamente.'
        'home.chat.title' = 'Chat para compartir'
        'home.chat.open' = 'Abrir chat'
        'home.chat.tunnelOn' = 'Túnel de Cloudflare activo: el enlace funciona desde cualquier lugar.'
        'home.chat.tunnelOff' = 'Túnel de Cloudflare desactivado: el enlace solo funciona en tu red.'
        'home.chat.disabled' = 'El chat compartido está desactivado en la pestaña Compartir.'
        'home.chat.notReady' = 'Inicia el servidor para tener un enlace activo.'
        'preview.title' = 'Panel web completo'
        'preview.text' = 'El panel web (en tu navegador) incluye todo: catálogo de modelos con requisitos, búsqueda en Hugging Face, GitHub y Google, clientes, compartir y registro.'
        'preview.open' = 'Abrir panel web'; 'preview.share' = 'Compartir (web)'; 'preview.models' = 'Modelos (web)'
        'confirm.rotateKey' = '¿Renovar la clave de API? Los clientes conectados necesitarán la nueva clave.'
        'confirm.restartProfile' = '¿Aplicar el perfil? Si el servidor está en marcha se reiniciará.'
        'confirm.changeModel' = '¿Activar «{name}»? Si el servidor está en marcha se reiniciará.'
        'confirm.engine' = '¿Instalar el motor {engine}?'
        'confirm.clientInstall' = '¿Descargar e instalar {client} dentro de esta carpeta?'
        'confirm.quit' = '¿Cerrar AutoServer AI? Se detendrán el servidor, el túnel y el panel.'
        'confirm.fw' = '¿Quitar la regla de firewall de AutoServer AI?'
        'confirm.rotateChat' = '¿Renovar el enlace del chat? Los enlaces anteriores dejarán de funcionar.'
        'models.active.title' = 'Modelo activo'
        'models.engine.installed' = 'Motor {engine} instalado ({v}).'
        'models.engine.installedPlain' = 'Motor {engine} instalado.'
        'models.engine.missing' = 'Falta el motor {engine} necesario para este modelo.'
        'models.engine.install' = 'Instalar {engine}'
        'models.installed.title' = 'Cambiar de modelo (descargados)'
        'models.installed.label' = 'Modelos y cuantizaciones descargados en esta carpeta'
        'models.installed.none' = 'No hay modelos descargados todavía. Instálalos desde el panel web.'
        'models.installed.hint' = 'Cada modelo indica entre paréntesis lo que necesita (VRAM + RAM) y consume.'
        'models.profile.label' = 'Perfil de rendimiento'
        'models.profile.hint' = 'El perfil cambia el contexto y el uso de memoria. Si el servidor está en marcha, se reinicia al aplicarlo.'
        'models.openweb' = 'Abrir panel web (Modelos)'
        'advisor.title' = 'Buscar modelos mejores'
        'advisor.tip' = 'Se analizan tu GPU, VRAM, RAM, disco libre, motor instalado y modelo actual, y se ordenan los modelos del catálogo que mejor encajan.'
        'advisor.btn' = '✨ Buscar modelos mejores'
        'advisor.loading' = 'Analizando tu hardware y los modelos disponibles…'
        'advisor.current' = 'Tu modelo actual'
        'advisor.better' = 'Alternativas que aprovechan mejor tu hardware'
        'advisor.none' = 'No se encontraron alternativas mejores para tu hardware.'
        'advisor.hint' = 'Para instalar o activar una alternativa, abre el panel web (Modelos).'
        'advisor.fit' = 'Encaje: {fit}'
        'fit.great' = 'Excelente'; 'fit.good' = 'Bueno'; 'fit.risky' = 'Justo'; 'fit.no' = 'No cabe'
        'clients.title' = 'Clientes de IA'
        'clients.note' = 'Abre OpenCode, Claude Code o Codex conectados a tu modelo local. Puedes usar la versión portable (dentro de esta carpeta) o una copia instalada en tu sistema o en WSL.'
        'clients.pick' = 'Cliente y forma de abrirlo'
        'clients.refresh' = 'Volver a detectar'; 'clients.detecting' = 'Detectando…'
        'clients.install' = 'Instalar portable'
        'clients.noOptions' = 'No hay clientes detectados. Instala la versión portable o pulsa «Volver a detectar».'
        'clients.none' = '—'
        'clients.portable' = 'Portable'
        'clients.wslNote' = 'Los clientes de WSL se conectan por HTTPS a través de la red local (activa «Compartir en la red local» en la pestaña Compartir).'
        'clients.desc.opencode' = 'Agente de programación en la terminal, open source. Ideal para trabajar con proyectos completos.'
        'clients.desc.claude' = 'Claude Code de Anthropic: agente de programación en la terminal, conectado a tu modelo local.'
        'clients.desc.codex' = 'Codex de OpenAI: agente de programación en la terminal, conectado a tu modelo local.'
        'clients.project.title' = 'Carpeta del proyecto'
        'clients.project.new' = 'Crear un proyecto nuevo'
        'clients.project.existing' = 'Usar una carpeta existente'
        'clients.project.name' = 'Nombre del proyecto nuevo'
        'clients.project.nameHint' = 'Se creará dentro de {dir}'
        'clients.project.path' = 'Ruta de la carpeta del proyecto'
        'clients.project.browse' = 'Examinar…'
        'clients.project.pathHint' = 'Escribe la ruta (puede contener espacios). El selector solo está disponible en Windows.'
        'clients.launch' = '▶ Abrir con el modelo local'
        'clients.launchNamed' = '▶ Abrir {client} con el modelo local'
        'clients.launching' = 'Abriendo…'
        'clients.needServer' = 'El servidor debe estar en marcha para abrir un cliente.'
        'clients.autoUpdate' = 'Los clientes portables se actualizan automáticamente al abrirlos (se configura en el panel web).'
        'share.chat.title' = 'Chat público (estilo ChatGPT)'
        'share.chat.desc' = 'Comparte un enlace para que otra persona hable con tu modelo desde el navegador, sin instalar nada y sin dar acceso a la API.'
        'share.chat.enabled' = 'Chat compartido activado'
        'share.chat.local' = 'Enlace en este equipo'
        'share.chat.prompt' = 'Instrucciones del asistente (system prompt)'
        'share.chat.promptPh' = 'Ej.: Eres un asistente útil que responde en español, con respuestas breves y claras.'
        'share.chat.max' = 'Longitud máxima de la respuesta (tokens)'
        'share.chat.save' = 'Guardar chat'
        'share.chat.saved' = 'Chat guardado.'
        'share.chat.invalidMax' = 'La longitud debe ser un número entre 64 y 4096.'
        'share.chat.limits' = 'Límites: 40 mensajes, 12 000 caracteres por mensaje y una conversación a la vez.'
        'share.chat.rotate' = 'Renovar enlace'
        'share.chat.rotateDone' = 'Enlace del chat renovado.'
        'share.tunnel.title' = 'Túnel de Cloudflare (acceso desde Internet)'
        'share.tunnel.desc' = 'Crea un enlace https://…trycloudflare.com temporal para enviárselo a cualquier persona. Solo expone el chat: la API /v1 y tus archivos quedan fuera.'
        'share.tunnel.toggle' = 'Activar túnel de Cloudflare'
        'share.tunnel.install' = 'Instalar cloudflared'
        'share.tunnel.preparing' = 'Preparando túnel…'
        'share.tunnel.installed' = 'cloudflared instalado'
        'share.tunnel.needInstall' = 'cloudflared no está instalado. Instálalo para poder compartir el chat por Internet.'
        'share.tunnel.needServer' = 'Inicia el servidor para poder activar el túnel.'
        'share.tunnel.stopped' = 'Detenido'
        'share.tunnel.error' = 'Error'
        'share.tunnel.copy' = 'Copiar enlace público'; 'share.tunnel.open' = 'Abrir chat'
        'share.tunnel.note' = 'El enlace cambia cada vez que se activa el túnel y solo funciona mientras el servidor y el túnel estén en marcha.'
        'share.tunnel.starting' = 'Iniciando túnel de Cloudflare…'
        'share.tunnel.stopping' = 'Deteniendo túnel…'
        'share.lan.title' = 'Red local (HTTPS)'
        'share.lan.desc' = 'Permite usar el servidor desde otros equipos de tu red privada y desde clientes en WSL. Solo red privada, TLS con certificado propio y clave obligatoria.'
        'share.lan.toggle' = 'Compartir en la red local (HTTPS)'
        'share.lan.off' = 'Desactivado. El servidor solo es accesible desde este equipo.'
        'share.lan.ready' = 'Activo en {addr}:{port}'
        'share.lan.starting' = 'Iniciando el acceso por red local…'
        'share.lan.waiting' = 'Activado; se abrirá al iniciar el servidor.'
        'share.lan.urlLabel' = 'URL en la red local'
        'share.lan.copy' = 'Copiar URL'
        'share.lan.copyCa' = 'Copiar ruta del certificado CA'
        'share.lan.copiedCa' = 'Ruta copiada'
        'share.lan.firewall' = 'Regla de firewall: {rule}'
        'share.lan.firewallNone' = 'Sin regla de firewall'
        'share.lan.noIp' = 'No hay una red privada disponible.'
        'share.lan.saved' = 'Red local actualizada.'
        'share.lan.tunnelOn' = 'Túnel de Cloudflare activado.'
        'share.lan.tunnelOff' = 'Túnel de Cloudflare desactivado.'
        'settings.lang.title' = 'Idioma'
        'settings.lang.note' = 'Se aplica al panel, al chatbot y a los mensajes del servidor.'
        'settings.server.title' = 'Servidor'
        'settings.profile' = 'Perfil de rendimiento'
        'settings.alias' = 'Alias del modelo (nombre que ven los clientes)'
        'settings.alias.hint' = 'Letras, números, punto, guion y guion bajo. Si cambia con el servidor en marcha, se reinicia.'
        'settings.context' = 'Contexto máximo (tokens) — vacío = automático'
        'settings.context.hint' = 'Solo usuarios avanzados. Debe caber en la memoria de tu equipo; vacío usa el valor del perfil.'
        'settings.save' = 'Guardar servidor'
        'settings.saved' = 'Ajustes guardados.'
        'settings.invalidAlias' = 'El alias solo puede tener letras, números, punto, guion y guion bajo (máx. 40).'
        'settings.invalidContext' = 'El contexto debe ser un número entre 4096 y 1048576, o quedar vacío.'
        'settings.security.title' = 'Seguridad y desinstalación'
        'settings.fw' = 'Regla de firewall de Windows'
        'settings.fw.remove' = 'Quitar regla'
        'settings.fw.removed' = 'Regla de firewall eliminada.'
        'settings.root' = 'Carpeta de AutoServer AI'
        'settings.copyRoot' = 'Copiar ruta'
        'settings.openFolder' = 'Abrir carpeta'
        'settings.portable' = 'Todo (modelos, motores, configuración, registros y clientes) vive dentro de esta carpeta. Para desinstalarlo por completo: detén el servidor, cierra AutoServer AI y borra la carpeta (o ejecuta Desinstalar-AutoServer-AI).'
        'settings.web' = 'Abrir panel web (Ajustes)'
        'settings.quit' = 'Cerrar AutoServer AI'
        'settings.quit.note' = 'Detiene el servidor, el túnel y este panel. Tus archivos y ajustes se conservan.'
        'settings.about.title' = 'Acerca de'
        'settings.about.text' = 'AutoServer AI {ver} · {platform}' + "`n" + '{summary}'
        'quit.degree' = 'Cerrando AutoServer AI…'
        'foot.idle' = 'Panel local conectado'
        'foot.connErr' = 'Sin conexión con el panel: {err}'
        'foot.job' = 'Tarea en curso: {what} {pct}'
        'foot.jobDone' = 'Tarea completada.'
        'foot.jobFailed' = 'La tarea falló: {err}'
        'job.op.install_pack' = 'Descargando modelo'; 'job.op.install_hf_quant' = 'Descargando modelo de Hugging Face'
        'job.op.install_engine' = 'Instalando motor'; 'job.op.install_client' = 'Instalando cliente'
        'job.op.update_client' = 'Actualizando cliente'; 'job.op.install_tool' = 'Instalando herramienta'
        'job.op.setup' = 'Preparando AutoServer AI'; 'job.op.generic' = 'Instalando'
        'ready' = 'Listo'
    }
    en = @{
        'lang.btn' = 'Español'
        'brand.sub' = 'Windows panel'
        'tab.home' = 'Home'; 'tab.models' = 'Models'; 'tab.clients' = 'Clients'; 'tab.share' = 'Share'; 'tab.settings' = 'Settings'
        'status.stopped' = 'Stopped'; 'status.starting' = 'Starting…'; 'status.ready' = 'Running'; 'status.error' = 'Error'; 'status.stopping' = 'Stopping…'
        'common.copy' = 'Copy'; 'common.copied' = 'Copied'; 'common.open' = 'Open'; 'common.activate' = 'Activate'; 'common.apply' = 'Apply'; 'common.retry' = 'Retry'
        'common.busy' = 'An operation is already running. Wait for it to finish.'
        'copy' = 'Copy'; 'copied' = 'Copied'
        'setup.title' = 'Prepare AutoServer AI'
        'setup.text' = 'Components needed to start the model are missing: {list}.'
        'setup.engine' = '{engine} engine'; 'setup.model' = 'Model {name}'
        'setup.btn' = 'Prepare and start'
        'setup.note' = 'Everything is downloaded inside this folder. It may take a while depending on your Internet connection.'
        'server.start' = '▶ Start server'; 'server.stop' = '■ Stop'; 'server.restart' = 'Restart'
        'server.hintStopped' = 'The server is stopped. Start it to use the API and the chat.'
        'server.hintStarting' = 'Loading the model into memory. This may take seconds or minutes depending on the model.'
        'server.hintError' = 'The server stopped because of an error. Restart it or check the log in the web panel.'
        'server.alive' = 'The API and the chat are available.'
        'server.noModel' = 'No model'
        'stat.model' = 'Active model'; 'stat.context' = 'Context'; 'stat.requests' = 'Requests'; 'stat.speed' = 'Last reply'; 'stat.uptime' = 'Running for'
        'tokens' = 'tokens/s'
        'api.title' = 'Connect your computer'
        'api.url' = 'Local URL (OpenAI-compatible API)'
        'api.alias' = 'Model name (alias)'
        'api.key' = 'API key (Bearer)'
        'api.show' = 'Show key'; 'api.hide' = 'Hide key'
        'api.rotate' = 'Rotate key'
        'api.keyNote' = 'The key is stored encrypted on this computer and never written to logs. Clients launched from the panel receive it automatically.'
        'home.chat.title' = 'Chat to share'
        'home.chat.open' = 'Open chat'
        'home.chat.tunnelOn' = 'Cloudflare tunnel active: the link works from anywhere.'
        'home.chat.tunnelOff' = 'Cloudflare tunnel off: the link only works on your network.'
        'home.chat.disabled' = 'Shared chat is disabled in the Share tab.'
        'home.chat.notReady' = 'Start the server to get an active link.'
        'preview.title' = 'Full web panel'
        'preview.text' = 'The web panel (in your browser) includes everything: model catalog with requirements, search on Hugging Face, GitHub and Google, clients, sharing and logs.'
        'preview.open' = 'Open web panel'; 'preview.share' = 'Share (web)'; 'preview.models' = 'Models (web)'
        'confirm.rotateKey' = 'Rotate the API key? Connected clients will need the new key.'
        'confirm.restartProfile' = 'Apply the profile? The server will restart if it is running.'
        'confirm.changeModel' = 'Activate “{name}”? If the server is running it will restart.'
        'confirm.engine' = 'Install the {engine} engine?'
        'confirm.clientInstall' = 'Download and install {client} inside this folder?'
        'confirm.quit' = 'Close AutoServer AI? The server, tunnel and panel will stop.'
        'confirm.fw' = 'Remove the AutoServer AI firewall rule?'
        'confirm.rotateChat' = 'Rotate the chat link? Previous links will stop working.'
        'models.active.title' = 'Active model'
        'models.engine.installed' = '{engine} engine installed ({v}).'
        'models.engine.installedPlain' = '{engine} engine installed.'
        'models.engine.missing' = 'The {engine} engine required by this model is missing.'
        'models.engine.install' = 'Install {engine}'
        'models.installed.title' = 'Switch model (downloaded)'
        'models.installed.label' = 'Models and quantizations downloaded in this folder'
        'models.installed.none' = 'No models downloaded yet. Install them from the web panel.'
        'models.installed.hint' = 'Each model shows in brackets what it needs (VRAM + RAM) and uses.'
        'models.profile.label' = 'Performance profile'
        'models.profile.hint' = 'The profile changes context size and memory use. If the server is running it restarts when applied.'
        'models.openweb' = 'Open web panel (Models)'
        'advisor.title' = 'Find better models'
        'advisor.tip' = 'Your GPU, VRAM, RAM, free disk, installed engine and current model are analysed, and catalog models that fit best are ranked.'
        'advisor.btn' = '✨ Find better models'
        'advisor.loading' = 'Analysing your hardware and the available models…'
        'advisor.current' = 'Your current model'
        'advisor.better' = 'Alternatives that make better use of your hardware'
        'advisor.none' = 'No better alternatives were found for your hardware.'
        'advisor.hint' = 'To install or activate an alternative, open the web panel (Models).'
        'advisor.fit' = 'Fit: {fit}'
        'fit.great' = 'Great fit'; 'fit.good' = 'Good fit'; 'fit.risky' = 'Tight'; 'fit.no' = "Won't fit"
        'clients.title' = 'AI clients'
        'clients.note' = 'Open OpenCode, Claude Code or Codex connected to your local model. You can use the portable version (inside this folder) or a copy installed on your system or in WSL.'
        'clients.pick' = 'Client and how to open it'
        'clients.refresh' = 'Detect again'; 'clients.detecting' = 'Detecting…'
        'clients.install' = 'Install portable'
        'clients.noOptions' = 'No clients found. Install the portable version or press “Detect again”.'
        'clients.none' = '—'
        'clients.portable' = 'Portable'
        'clients.wslNote' = 'WSL clients connect over HTTPS through the local network (enable “Share on the local network” in the Share tab).'
        'clients.desc.opencode' = 'Open-source coding agent for the terminal. Great for working with whole projects.'
        'clients.desc.claude' = "Anthropic's Claude Code: coding agent for the terminal, connected to your local model."
        'clients.desc.codex' = "OpenAI's Codex: coding agent for the terminal, connected to your local model."
        'clients.project.title' = 'Project folder'
        'clients.project.new' = 'Create a new project'
        'clients.project.existing' = 'Use an existing folder'
        'clients.project.name' = 'New project name'
        'clients.project.nameHint' = 'It will be created inside {dir}'
        'clients.project.path' = 'Project folder path'
        'clients.project.browse' = 'Browse…'
        'clients.project.pathHint' = 'Type the path (it may contain spaces). The picker is only available on Windows.'
        'clients.launch' = '▶ Open with the local model'
        'clients.launchNamed' = '▶ Open {client} with the local model'
        'clients.launching' = 'Opening…'
        'clients.needServer' = 'The server must be running to open a client.'
        'clients.autoUpdate' = 'Portable clients update automatically when opened (configured in the web panel).'
        'share.chat.title' = 'Public chat (ChatGPT-style)'
        'share.chat.desc' = 'Share a link so someone else can talk to your model from a browser, without installing anything and without access to the API.'
        'share.chat.enabled' = 'Shared chat enabled'
        'share.chat.local' = 'Link on this computer'
        'share.chat.prompt' = 'Assistant instructions (system prompt)'
        'share.chat.promptPh' = 'E.g.: You are a helpful assistant that answers concisely and clearly.'
        'share.chat.max' = 'Maximum reply length (tokens)'
        'share.chat.save' = 'Save chat'
        'share.chat.saved' = 'Chat saved.'
        'share.chat.invalidMax' = 'Length must be a number between 64 and 4096.'
        'share.chat.limits' = 'Limits: 40 messages, 12,000 characters per message and one conversation at a time.'
        'share.chat.rotate' = 'Rotate link'
        'share.chat.rotateDone' = 'Chat link rotated.'
        'share.tunnel.title' = 'Cloudflare tunnel (access from the Internet)'
        'share.tunnel.desc' = 'Creates a temporary https://…trycloudflare.com link to send to anyone. Only the chat is exposed: the /v1 API and your files stay private.'
        'share.tunnel.toggle' = 'Enable Cloudflare tunnel'
        'share.tunnel.install' = 'Install cloudflared'
        'share.tunnel.preparing' = 'Preparing tunnel…'
        'share.tunnel.installed' = 'cloudflared installed'
        'share.tunnel.needInstall' = 'cloudflared is not installed. Install it to share the chat over the Internet.'
        'share.tunnel.needServer' = 'Start the server to enable the tunnel.'
        'share.tunnel.stopped' = 'Stopped'
        'share.tunnel.error' = 'Error'
        'share.tunnel.copy' = 'Copy public link'; 'share.tunnel.open' = 'Open chat'
        'share.tunnel.note' = 'The link changes every time the tunnel is enabled and only works while the server and tunnel are running.'
        'share.tunnel.starting' = 'Starting Cloudflare tunnel…'
        'share.tunnel.stopping' = 'Stopping tunnel…'
        'share.lan.title' = 'Local network (HTTPS)'
        'share.lan.desc' = 'Lets other computers on your private network and WSL clients use the server. Private networks only, TLS with its own certificate and mandatory API key.'
        'share.lan.toggle' = 'Share on the local network (HTTPS)'
        'share.lan.off' = 'Off. The server is only reachable from this computer.'
        'share.lan.ready' = 'Active on {addr}:{port}'
        'share.lan.starting' = 'Starting local network access…'
        'share.lan.waiting' = 'Enabled; it will open when the server starts.'
        'share.lan.urlLabel' = 'Local network URL'
        'share.lan.copy' = 'Copy URL'
        'share.lan.copyCa' = 'Copy CA certificate path'
        'share.lan.copiedCa' = 'Path copied'
        'share.lan.firewall' = 'Firewall rule: {rule}'
        'share.lan.firewallNone' = 'No firewall rule'
        'share.lan.noIp' = 'No private network is available.'
        'share.lan.saved' = 'Local network updated.'
        'share.lan.tunnelOn' = 'Cloudflare tunnel enabled.'
        'share.lan.tunnelOff' = 'Cloudflare tunnel disabled.'
        'settings.lang.title' = 'Language'
        'settings.lang.note' = 'Applies to the panel, the chatbot and server messages.'
        'settings.server.title' = 'Server'
        'settings.profile' = 'Performance profile'
        'settings.alias' = 'Model alias (name seen by clients)'
        'settings.alias.hint' = 'Letters, digits, dot, hyphen and underscore. If it changes while the server is running, it restarts.'
        'settings.context' = 'Maximum context (tokens) — empty = automatic'
        'settings.context.hint' = "Advanced users only. It must fit in your computer's memory; empty uses the profile value."
        'settings.save' = 'Save server'
        'settings.saved' = 'Settings saved.'
        'settings.invalidAlias' = 'The alias may only contain letters, digits, dot, hyphen and underscore (max 40).'
        'settings.invalidContext' = 'Context must be a number between 4096 and 1048576, or empty.'
        'settings.security.title' = 'Security and uninstall'
        'settings.fw' = 'Windows firewall rule'
        'settings.fw.remove' = 'Remove rule'
        'settings.fw.removed' = 'Firewall rule removed.'
        'settings.root' = 'AutoServer AI folder'
        'settings.copyRoot' = 'Copy path'
        'settings.openFolder' = 'Open folder'
        'settings.portable' = 'Everything (models, engines, settings, logs and clients) lives inside this folder. To uninstall completely: stop the server, close AutoServer AI and delete the folder (or run Desinstalar-AutoServer-AI / the uninstall script).'
        'settings.web' = 'Open web panel (Settings)'
        'settings.quit' = 'Close AutoServer AI'
        'settings.quit.note' = 'Stops the server, the tunnel and this panel. Your files and settings are kept.'
        'settings.about.title' = 'About'
        'settings.about.text' = 'AutoServer AI {ver} · {platform}' + "`n" + '{summary}'
        'quit.degree' = 'Closing AutoServer AI…'
        'foot.idle' = 'Local panel connected'
        'foot.connErr' = 'No connection to the panel: {err}'
        'foot.job' = 'Task in progress: {what} {pct}'
        'foot.jobDone' = 'Task completed.'
        'foot.jobFailed' = 'The task failed: {err}'
        'job.op.install_pack' = 'Downloading model'; 'job.op.install_hf_quant' = 'Downloading model from Hugging Face'
        'job.op.install_engine' = 'Installing engine'; 'job.op.install_client' = 'Installing client'
        'job.op.update_client' = 'Updating client'; 'job.op.install_tool' = 'Installing tool'
        'job.op.setup' = 'Preparing AutoServer AI'; 'job.op.generic' = 'Installing'
        'ready' = 'Ready'
    }
}

function T([string]$key, $vars = $null) {
    $dict = $script:STR[$script:lang]
    if (-not $dict) { $dict = $script:STR.es }
    $s = $dict[$key]
    if ($null -eq $s) { $s = $script:STR.es[$key] }
    if ($null -eq $s) { $s = $key }
    if ($vars) {
        foreach ($k in $vars.Keys) { $s = $s.Replace('{' + $k + '}', [string]$vars[$k]) }
    }
    return [string]$s
}

function EngineName([string]$e) {
    if ($e -eq 'llamacpp') { return 'llama.cpp' }
    if ($e -eq 'basalt') { return 'Basalt' }
    return [string]$e
}

function Fmt-Bytes($n) {
    try { $v = [double]$n } catch { return '0 B' }
    if ($v -le 0) { return '0 B' }
    $u = @('B', 'KB', 'MB', 'GB', 'TB'); $i = 0
    while ($v -ge 1024 -and $i -lt $u.Length - 1) { $v = $v / 1024; $i++ }
    if ($i -eq 0) { return ([Math]::Round($v).ToString() + ' ' + $u[$i]) }
    if ($v -ge 100) { return ($v.ToString('0') + ' ' + $u[$i]) }
    return ($v.ToString('0.0') + ' ' + $u[$i])
}

function Fmt-Duration($s) {
    $v = [Math]::Max(0, [Math]::Round([double]$s))
    if ($v -lt 60) { return ([string][int]$v + ' s') }
    if ($v -lt 3600) { return ([string][Math]::Floor($v / 60) + ' min ' + [string]($v % 60) + ' s') }
    if ($v -lt 86400) { return ([string][Math]::Floor($v / 3600) + ' h ' + [string][Math]::Floor(($v % 3600) / 60) + ' min') }
    return ([string][Math]::Floor($v / 86400) + ' d ' + [string][Math]::Floor(($v % 86400) / 3600) + ' h')
}

function Fmt-Ctx($n) {
    if (-not $n) { return '—' }
    try { return ([int]$n).ToString('N0', [Globalization.CultureInfo]::InvariantCulture).Replace(',', '.') + ' tokens' } catch { return ([string]$n + ' tokens') }
}

# ------------------------------------------------------------------ carga de la ventana
$script:xml = $null
$script:win = $null
$script:ui = @{}
try {
    $xamlPath = Join-Path $script:Root 'dashboard\Main.xaml'
    [xml]$script:xml = [IO.File]::ReadAllText($xamlPath, [Text.Encoding]::UTF8)
    $reader = New-Object System.Xml.XmlNodeReader $script:xml
    $script:win = [Windows.Markup.XamlReader]::Load($reader)
    $reader.Close()
} catch {
    [Console]::Error.WriteLine('XAML: ' + $_.Exception.Message)
    exit 1
}
foreach ($item in $script:xml.SelectNodes('//*[@Name]')) {
    $n = $item.GetAttribute('Name')
    $c = $script:win.FindName($n)
    if ($c) { $script:ui[$n] = $c }
}
if ($script:CheckXaml) {
    $missing = @()
    foreach ($req in @('Tabs', 'StateText', 'StartBtn', 'StopBtn', 'KeyBox', 'ClientsCombo', 'TunnelCheck', 'LanCheck', 'ChatPromptBox', 'QuitBtn', 'FootText')) {
        if (-not $script:ui.ContainsKey($req)) { $missing += $req }
    }
    if ($missing.Count -gt 0) { [Console]::Error.WriteLine('Faltan controles: ' + ($missing -join ', ')); exit 1 }
    Write-Output ('XAML OK · ' + $script:ui.Count + ' controles')
    exit 0
}

$script:win.MinWidth = [Math]::Min([double]$script:win.MinWidth, [double][Windows.SystemParameters]::WorkArea.Width)
$script:win.MinHeight = [Math]::Min([double]$script:win.MinHeight, [double][Windows.SystemParameters]::WorkArea.Height)
$script:win.Width = [Math]::Min([double]$script:win.Width, [double][Windows.SystemParameters]::WorkArea.Width)
$script:win.Height = [Math]::Min([double]$script:win.Height, [double][Windows.SystemParameters]::WorkArea.Height)
$script:win.WindowStartupLocation = 'CenterScreen'
try {
    $iconPath = Join-Path $script:Root 'assets\autoserver.ico'
    if (Test-Path -LiteralPath $iconPath) {
        $script:win.Icon = [Windows.Media.Imaging.BitmapFrame]::Create((New-Object Uri($iconPath)))
    }
} catch {}

# TEMP dentro de la carpeta portable
try {
    $tmp = Join-Path $script:Root 'cache\temp'
    if (-not (Test-Path -LiteralPath $tmp)) { [void](New-Item -ItemType Directory -Path $tmp -Force) }
    $env:TEMP = $tmp; $env:TMP = $tmp
} catch {}

# ------------------------------------------------------------------ estado del script
$script:base = ''
$script:token = ''
$script:state = $null
$script:connErr = ''
$script:pending = $false
$script:key = ''
$script:keyShown = $false
$script:notice = ''
$script:noticeErr = $false
$script:noticeUntil = [DateTime]::MinValue
$script:models = $null
$script:needModels = $true
$script:packs = @()
$script:packsSig = ''
$script:profilesSig = ''
$script:clientOpts = @()
$script:clientsSig = ''
$script:clientKey = ''
$script:clientsBusy = $false
$script:jobSig = ''
$script:advisor = $null
$script:advisorLoading = $false
$script:advSig = ''
$script:lastServer = @{ prompt = $null; max = $null; alias = $null; ctx = $null; profile = $null }
$script:brushCache = @{}
$script:langApplied = ''
$script:closing = $false
$script:clock = $null
$script:testTimer = $null

function C([string]$hex) {
    if (-not $script:brushCache.ContainsKey($hex)) {
        $script:brushCache[$hex] = (New-Object Windows.Media.BrushConverter).ConvertFromString($hex)
    }
    return $script:brushCache[$hex]
}

# ------------------------------------------------------------------ utilidades UI
function Set-Txt([string]$name, [string]$text) {
    $c = $script:ui[$name]; if (-not $c) { return }
    if ($c -is [Windows.Controls.TextBox]) {
        if ($c.IsKeyboardFocused) { return }
        if ($c.Text -cne $text) { $c.Text = $text }
    } else {
        if ($c.Text -cne $text) { $c.Text = $text }
    }
}
function Set-Btn([string]$name, [string]$text) {
    $c = $script:ui[$name]; if (-not $c) { return }
    if ([string]$c.Content -cne $text) { $c.Content = $text }
}
function Set-En([string]$name, [bool]$en) {
    $c = $script:ui[$name]; if (-not $c) { return }
    if ($c.IsEnabled -ne $en) { $c.IsEnabled = $en }
}
function Set-Vis([string]$name, [bool]$show) {
    $c = $script:ui[$name]; if (-not $c) { return }
    $v = 'Collapsed'; if ($show) { $v = 'Visible' }
    if ([string]$c.Visibility -ne $v) { $c.Visibility = $v }
}
function Set-Style([string]$name, [string]$styleKey) {
    $c = $script:ui[$name]; if (-not $c) { return }
    if ($c.Tag -ne $styleKey) {
        $c.Style = $script:win.FindResource($styleKey)
        $c.Tag = $styleKey
    }
}

function Set-Notice([string]$text, [bool]$isErr) {
    $script:notice = $text
    $script:noticeErr = $isErr
    $extra = 6; if ($isErr) { $extra = 5 }
    $script:noticeUntil = [DateTime]::Now.AddSeconds($extra + 4)
    Update-Footer
}
function Confirm([string]$msg) {
    if ($script:SelfTest) { return $true }
    $r = [Windows.MessageBox]::Show($script:win, $msg, 'AutoServer AI', [Windows.MessageBoxButton]::YesNo, [Windows.MessageBoxImage]::Question)
    return ($r -eq [Windows.MessageBoxResult]::Yes)
}
function Show-UIError([string]$msg) {
    Set-Notice $msg $true
    if (-not $script:SelfTest) {
        [void][Windows.MessageBox]::Show($script:win, $msg, 'AutoServer AI', [Windows.MessageBoxButton]::OK, [Windows.MessageBoxImage]::Warning)
    }
}
function Copy-Clip([string]$text) {
    if (-not $text) { return }
    try {
        [Windows.Clipboard]::SetText($text)
        Set-Notice (T 'copied') $false
    } catch {
        Set-Notice ([string]$_.Exception.Message) $true
    }
}
function Open-Url([string]$url) {
    if (-not $url) { return }
    try { Start-Process -FilePath $url } catch { Set-Notice ([string]$_.Exception.Message) $true }
}
function Open-WebPanel([string]$hash = '') {
    try {
        $py = Join-Path $script:Root 'runtime\python.exe'
        if (-not (Test-Path -LiteralPath $py)) { [void][Windows.MessageBox]::Show($script:win, 'runtime\python.exe', 'AutoServer AI'); return }
        Start-Process -FilePath $py -ArgumentList @('-B', ('"' + (Join-Path $script:Root 'app\cli.py') + '"'), 'open-panel') -WorkingDirectory $script:Root -WindowStyle Hidden
    } catch { Set-Notice ([string]$_.Exception.Message) $true }
}

# ------------------------------------------------------------------ API del panel
function Initialize-Panel {
    $py = Join-Path $script:Root 'runtime\python.exe'
    if (-not (Test-Path -LiteralPath $py)) { throw ('runtime\python.exe') }
    $env:AUTOSERVER_ROOT = $script:Root
    $env:PYTHONIOENCODING = 'utf-8'
    $cli = Join-Path $script:Root 'app\cli.py'
    $p = Start-Process -FilePath $py -ArgumentList @('-B', ('"' + $cli + '"'), 'ensure-panel') -WorkingDirectory $script:Root -WindowStyle Hidden -PassThru -Wait
    if ($p.ExitCode -ne 0) { throw 'ensure-panel' }
    $port = 8765
    $stFile = Join-Path $script:Root 'state\panel.json'
    $tokFile = Join-Path $script:Root 'state\panel.token'
    if (Test-Path -LiteralPath $stFile) {
        try {
            $pj = [IO.File]::ReadAllText($stFile, [Text.Encoding]::UTF8) | ConvertFrom-Json
            if ($pj.port) { $port = [int]$pj.port }
        } catch {}
    }
    $script:base = 'http://127.0.0.1:' + $port
    $script:token = ([IO.File]::ReadAllText($tokFile, [Text.Encoding]::UTF8)).Trim()
    if (-not $script:token) { throw 'panel.token' }
}

function Invoke-Panel([string]$op, $argsObj = $null) {
    $json = '{}'
    if ($null -ne $argsObj) { $json = ($argsObj | ConvertTo-Json -Depth 8 -Compress) }
    $bytes = [Text.Encoding]::UTF8.GetBytes($json)
    $headers = @{ 'X-Panel-Token' = $script:token; 'Accept' = 'application/json' }
    try {
        return Invoke-RestMethod -Method Post -Uri ($script:base + '/api/' + $op) -Headers $headers -ContentType 'application/json; charset=utf-8' -Body $bytes -TimeoutSec 60 -UseBasicParsing
    } catch {
        $msg = $null
        try {
            $resp = $_.Exception.Response
            if ($resp) {
                $sr = New-Object IO.StreamReader($resp.GetResponseStream(), [Text.Encoding]::UTF8)
                $raw = $sr.ReadToEnd(); $sr.Close()
                $j = $raw | ConvertFrom-Json
                if ($j.error) { $msg = [string]$j.error } elseif ($j.error_key) { $msg = [string]$j.error_key }
            }
        } catch {}
        if (-not $msg) {
            try { if ($_.ErrorDetails -and $_.ErrorDetails.Message) { $msg = [string]$_.ErrorDetails.Message } } catch {}
        }
        if (-not $msg) { $msg = [string]$_.Exception.Message }
        throw $msg
    }
}

function Invoke-Action {
    param([string]$Op, $ArgsObj = $null, [string]$OkFallback = '', [scriptblock]$After = $null)
    if ($script:pending) { Set-Notice (T 'common.busy') $true; return }
    $script:pending = $true
    try {
        try { $script:win.Cursor = [Windows.Input.Cursors]::Wait } catch {}
        $res = $null
        try {
            $res = Invoke-Panel $Op $ArgsObj
        } catch {
            $script:pending = $false
            Show-UIError ([string]$_.Exception.Message)
            return
        }
        $txt = ''
        if ($res -and $res.text) { $txt = [string]$res.text } else { $txt = $OkFallback }
        if ($txt) { Set-Notice $txt $false }
        if ($After) { try { & $After $res } catch {} }
    } finally {
        $script:pending = $false
        try { $script:win.Cursor = [Windows.Input.Cursors]::Arrow } catch {}
        try { Refresh-State } catch {}
    }
}

# ------------------------------------------------------------------ cadenas de interfaz
function Apply-Lang {
    $L = $script:lang
    if ($script:langApplied -eq $L) { return }
    $script:langApplied = $L
    Set-Btn 'LangBtn' (T 'lang.btn')
    $script:ui['TabHome'].Header = T 'tab.home'
    $script:ui['TabModels'].Header = T 'tab.models'
    $script:ui['TabClients'].Header = T 'tab.clients'
    $script:ui['TabShare'].Header = T 'tab.share'
    $script:ui['TabSettings'].Header = T 'tab.settings'
    # inicio
    Set-Txt 'SetupTitle' (T 'setup.title'); Set-Btn 'SetupBtn' (T 'setup.btn'); Set-Txt 'SetupNote' (T 'setup.note')
    Set-Btn 'RestartBtn' (T 'server.restart'); Set-Btn 'StopBtn' (T 'server.stop')
    Set-Txt 'StatModelLabel' (T 'stat.model'); Set-Txt 'StatContextLabel' (T 'stat.context'); Set-Txt 'StatRequestsLabel' (T 'stat.requests')
    Set-Txt 'StatSpeedLabel' (T 'stat.speed'); Set-Txt 'StatUptimeLabel' (T 'stat.uptime')
    Set-Txt 'ApiTitle' (T 'api.title'); Set-Txt 'ApiUrlLabel' (T 'api.url'); Set-Txt 'ApiAliasLabel' (T 'api.alias'); Set-Txt 'ApiKeyLabel' (T 'api.key')
    Set-Btn 'CopyUrlBtn' (T 'copy'); Set-Btn 'CopyAliasBtn' (T 'copy'); Set-Btn 'CopyKeyBtn' (T 'copy')
    Set-Btn 'RotateKeyBtn' (T 'api.rotate'); Set-Txt 'ApiKeyNote' (T 'api.keyNote')
    Set-Txt 'HomeChatTitle' (T 'home.chat.title'); Set-Btn 'CopyChatBtn' (T 'copy'); Set-Btn 'OpenChatBtn' (T 'home.chat.open')
    Set-Txt 'PreviewTitle' (T 'preview.title'); Set-Txt 'PreviewText' (T 'preview.text')
    Set-Btn 'OpenWebPanelBtn' (T 'preview.open'); Set-Btn 'OpenWebShareBtn' (T 'preview.share'); Set-Btn 'OpenWebModelsBtn' (T 'preview.models')
    Set-Btn 'KeyShowBtn' (T 'api.show')
    # modelos
    Set-Txt 'ModelsActiveTitle' (T 'models.active.title')
    Set-Btn 'OpenWebModelsBtn2' (T 'models.openweb')
    Set-Txt 'ModelsInstalledTitle' (T 'models.installed.title'); Set-Txt 'ModelsInstalledLabel' (T 'models.installed.label')
    Set-Btn 'ActivatePackBtn' (T 'common.activate'); Set-Txt 'ModelsInstalledHint' (T 'models.installed.hint')
    Set-Txt 'ProfileLabelModels' (T 'models.profile.label'); Set-Btn 'ApplyProfileBtn' (T 'common.apply'); Set-Txt 'ProfileHint' (T 'models.profile.hint')
    Set-Txt 'AdvisorTitle' (T 'advisor.title'); Set-Txt 'AdvisorTip' (T 'advisor.tip')
    if (-not $script:advisorLoading) { Set-Btn 'AdvisorBtn' (T 'advisor.btn') }
    Set-Txt 'AdvisorHint' (T 'advisor.hint')
    # clientes
    Set-Txt 'ClientsTitle' (T 'clients.title'); Set-Txt 'ClientsNote' (T 'clients.note'); Set-Txt 'ClientsPickLabel' (T 'clients.pick')
    Set-Btn 'RefreshClientsBtn' (T 'clients.refresh'); Set-Btn 'InstallPortableBtn' (T 'clients.install')
    Set-Txt 'ClientsWslNote' (T 'clients.wslNote'); Set-Txt 'ClientsProjectTitle' (T 'clients.project.title')
    $script:ui['RadNew'].Content = T 'clients.project.new'
    $script:ui['RadExisting'].Content = T 'clients.project.existing'
    $script:ui['RadNew'].Content = T 'clients.project.new'
    Set-Txt 'NewNameLabel' (T 'clients.project.name'); Set-Btn 'BrowseBtn' (T 'clients.project.browse')
    Set-Txt 'ProjectPathLabel' (T 'clients.project.path'); Set-Txt 'ProjectPathHint' (T 'clients.project.pathHint')
    Set-Txt 'ClientsAutoUpdateHint' (T 'clients.autoUpdate')
    # compartir
    Set-Txt 'ShareChatTitle' (T 'share.chat.title'); Set-Txt 'ShareChatDesc' (T 'share.chat.desc')
    $script:ui['ChatEnabledCheck'].Content = T 'share.chat.enabled'
    Set-Txt 'ShareChatLocalLabel' (T 'share.chat.local'); Set-Btn 'CopyChatLocalBtn' (T 'copy'); Set-Btn 'OpenChatLocalBtn' (T 'common.open'); Set-Btn 'RotateChatBtn' (T 'share.chat.rotate')
    Set-Txt 'ChatPromptLabel' (T 'share.chat.prompt'); Set-Txt 'ChatMaxLabel' (T 'share.chat.max'); Set-Btn 'SaveChatBtn' (T 'share.chat.save'); Set-Txt 'ChatLimits' (T 'share.chat.limits')
    Set-Txt 'TunnelTitle' (T 'share.tunnel.title'); Set-Txt 'TunnelDesc' (T 'share.tunnel.desc')
    $script:ui['TunnelCheck'].Content = T 'share.tunnel.toggle'
    Set-Btn 'InstallCfBtn' (T 'share.tunnel.install'); Set-Btn 'CopyTunnelBtn' (T 'share.tunnel.copy'); Set-Btn 'OpenTunnelBtn' (T 'share.tunnel.open'); Set-Btn 'TunnelRetryBtn' (T 'common.retry')
    Set-Txt 'TunnelNote' (T 'share.tunnel.note')
    Set-Txt 'LanTitle' (T 'share.lan.title'); Set-Txt 'LanHint' (T 'share.lan.desc')
    $script:ui['LanCheck'].Content = T 'share.lan.toggle'
    Set-Txt 'LanUrlLabel' (T 'share.lan.urlLabel'); Set-Btn 'CopyLanBtn' (T 'share.lan.copy'); Set-Btn 'CopyCaBtn' (T 'share.lan.copyCa')
    # ajustes
    Set-Txt 'SettingsLangTitle' (T 'settings.lang.title'); Set-Txt 'SettingsLangNote' (T 'settings.lang.note')
    Set-Txt 'SettingsServerTitle' (T 'settings.server.title'); Set-Txt 'SettingsProfileLabel' (T 'settings.profile')
    Set-Txt 'SettingsAliasLabel' (T 'settings.alias'); Set-Txt 'SettingsAliasHint' (T 'settings.alias.hint')
    Set-Txt 'SettingsContextLabel' (T 'settings.context'); Set-Txt 'SettingsContextHint' (T 'settings.context.hint'); Set-Btn 'SaveServerBtn' (T 'settings.save')
    Set-Txt 'SettingsSecurityTitle' (T 'settings.security.title'); Set-Txt 'SettingsFwLabel' (T 'settings.fw'); Set-Btn 'FwRemoveBtn' (T 'settings.fw.remove')
    Set-Txt 'SettingsRootLabel' (T 'settings.root'); Set-Btn 'CopyRootBtn' (T 'settings.copyRoot'); Set-Btn 'OpenFolderBtn' (T 'settings.openFolder')
    Set-Txt 'SettingsPortable' (T 'settings.portable'); Set-Btn 'OpenWebSettingsBtn' (T 'settings.web'); Set-Btn 'QuitBtn' (T 'settings.quit'); Set-Txt 'QuitNote' (T 'settings.quit.note')
    Set-Txt 'AboutTitle' (T 'settings.about.title')
    Set-Txt 'SetupNote' (T 'setup.note')
    $script:profilesSig = ''; $script:packsSig = ''; $script:clientsSig = ''; $script:advSig = ''; $script:langApplied = $L
    $script:lastServer.prompt = $null; $script:lastServer.max = $null; $script:lastServer.alias = $null; $script:lastServer.ctx = $null; $script:lastServer.profile = $null
}

# ------------------------------------------------------------------ refresco de estado
function Refresh-State {
    try {
        $r = Invoke-Panel 'state' @{}
        if (-not $r -or -not $r.state) { throw 'state' }
        $script:state = $r.state
        $script:connErr = ''
        if ($script:state.lang -eq 'en' -or $script:state.lang -eq 'es') { $script:lang = [string]$script:state.lang }
    } catch {
        $script:connErr = [string]$_.Exception.Message
        Update-Footer
        return
    }
    Update-Ui
}

function Load-Models {
    try {
        $m = Invoke-Panel 'models.list' @{}
        if ($m -and $m.ok) { $script:models = $m }
    } catch {}
}

function Update-Ui {
    $st = $script:state
    if (-not $st) { return }
    Apply-Lang
    Update-Chrome
    Update-Home
    Update-Models
    Update-Clients
    Update-Share
    Update-Settings
    Update-Footer
}

function JobActive {
    $job = $null
    if ($script:state) { $job = $script:state.job }
    if ($job -and ($job.status -eq 'queued' -or $job.status -eq 'running')) { return $true }
    return $false
}

function Update-Chrome {
    $st = $script:state
    $app = $st.app; $srv = $st.server; $hw = $st.hardware
    Set-Txt 'HeaderBrandSub' ((T 'brand.sub') + ' · v' + [string]$app.version)
    Set-Txt 'HwText' ([string]$hw.summary)
    Set-Txt 'FootVersion' ('v' + [string]$app.version + ' · ' + [string]$app.platform + ' · ' + [string]$app.os)
    $status = [string]$srv.status
    $label = T ('status.' + $status)
    Set-Txt 'StateText' $label
    $bg = '#121D2B'; $bd = '#223145'; $fg = '#9DAEC5'
    if ($status -eq 'ready') { $bg = '#10312E'; $bd = '#1E554C'; $fg = '#61E7CB' }
    elseif ($status -eq 'starting' -or $status -eq 'stopping') { $bg = '#33290F'; $bd = '#5A4716'; $fg = '#FFD27A' }
    elseif ($status -eq 'error') { $bg = '#351A1F'; $bd = '#642F37'; $fg = '#FF8D8D' }
    $pill = $script:ui['StatePill']
    if ($pill.Background -ne (C $bg)) { $pill.Background = C $bg; $pill.BorderBrush = C $bd }
    $stt = $script:ui['StateText']
    if ($stt.Foreground -ne (C $fg)) { $stt.Foreground = C $fg }

    # trabajos
    $job = $st.job
    $sig = ''
    if ($job) { $sig = [string]$job.id + ':' + [string]$job.status }
    if ($script:jobSig -ne '' -and $sig -ne $script:jobSig) {
        if ($job -and $job.status -eq 'done') { $script:models = $null; $script:needModels = $true; Set-Notice (T 'foot.jobDone') $false }
        elseif ($job -and $job.status -eq 'error') {
            $script:models = $null; $script:needModels = $true; $script:clientsSig = ''
            Set-Notice ((T 'foot.jobFailed').Replace('{err}', [string]$job.error_text)) $true
        }
    }
    $script:jobSig = $sig
    if ($script:needModels -and -not (JobActive)) {
        if ($null -eq $script:models) { Load-Models }
        if ($null -ne $script:models) { $script:needModels = $false }
    }
}

function Set-TabEnabledByName {
    $busy = ($script:pending -or (JobActive))
    $srv = $script:state.server
    $alive = [bool]$srv.alive
    $ready = ($srv.status -eq 'ready')
    Set-En 'StartBtn' ((-not $alive) -and (-not $busy))
    Set-En 'RestartBtn' ($alive -and (-not $busy))
    Set-En 'StopBtn' ($alive -and (-not $busy))
    Set-En 'SetupBtn' ((-not $busy) -and (-not $ready))
    Set-En 'OpenChatBtn' ([bool]($script:state.urls.chat_local))
    Set-En 'OpenChatLocalBtn' ([bool]($script:state.urls.chat_local))
    Set-En 'RotateChatBtn' (-not $busy)
    Set-En 'SaveChatBtn' (-not $busy)
    Set-En 'ChatEnabledCheck' (-not $busy)
    Set-En 'TunnelCheck' (-not $busy)
    Set-En 'LanCheck' (-not $busy)
    Set-En 'InstallCfBtn' (-not $busy)
    Set-En 'TunnelRetryBtn' (-not $busy)
    Set-En 'SaveServerBtn' (-not $busy)
    Set-En 'RotateKeyBtn' (-not $busy)
    Set-En 'FwRemoveBtn' (-not $busy)
    Set-En 'QuitBtn' (-not $busy)
    Set-En 'RefreshClientsBtn' ((-not $busy) -and (-not $script:clientsBusy))
    Set-En 'InstallPortableBtn' ((-not $busy) -and (-not $script:clientsBusy))
    Set-En 'AdvisorBtn' ((-not $busy) -and (-not $script:advisorLoading))
}

function Update-Home {
    $st = $script:state
    $srv = $st.server; $act = $st.active; $urls = $st.urls
    $engine = [string]$act.engine; if (-not $engine) { $engine = 'basalt' }
    $engInfo = $st.engines.$engine
    $engInst = $false
    if ($engInfo) { $engInst = [bool]$engInfo.installed }
    $modelInst = [bool]$act.installed
    $jobActive = JobActive

    # aviso de preparacion
    $needSetup = ((-not $modelInst) -or (-not $engInst)) -and (-not $jobActive)
    Set-Vis 'SetupCard' $needSetup
    if ($needSetup) {
        $missing = @()
        if (-not $engInst) { $missing += (T 'setup.engine' @{ engine = (EngineName $engine) }) }
        if (-not $modelInst) { $missing += (T 'setup.model' @{ name = [string]$act.name }) }
        Set-Txt 'SetupText' ((T 'setup.text').Replace('{list}', ($missing -join ' · ')))
        Set-Btn 'SetupBtn' (T 'setup.btn')
    }

    $status = [string]$srv.status
    Set-Txt 'BigStatus' (T ('status.' + $status))
    $modelLine = ''
    if ($act.name) { $modelLine = [string]$act.name + ' · ' + (EngineName $engine) + ' · ' + (Fmt-Ctx ($srv.context)) }
    else { $modelLine = T 'server.noModel' }
    Set-Txt 'ServerModel' $modelLine
    if ($status -eq 'error') {
        $msg = [string]$srv.error_text
        if (-not $msg) { $msg = T 'server.hintError' }
        Set-Txt 'ServerMessage' $msg
        Set-Vis 'ServerMessage' $true
    } else { Set-Vis 'ServerMessage' $false }
    $hint = ''
    if ($status -eq 'stopped') { $hint = T 'server.hintStopped' }
    elseif ($status -eq 'starting') { $hint = T 'server.hintStarting' }
    elseif ($status -eq 'ready') { $hint = T 'server.alive' }
    elseif ($status -eq 'error') { $hint = T 'server.hintError' }
    Set-Txt 'ServerHint' $hint

    Set-Btn 'StartBtn' (T 'server.start')
    Set-En 'StartBtn' ((-not [bool]$srv.alive) -and (-not ($script:pending -or $jobActive)))
    Set-En 'RestartBtn' ([bool]$srv.alive -and (-not ($script:pending -or $jobActive)))
    Set-En 'StopBtn' ([bool]$srv.alive -and (-not ($script:pending -or $jobActive)))
    Set-Btn 'StopBtn' (T 'server.stop'); Set-Btn 'RestartBtn' (T 'server.restart')

    $stats = $srv.stats
    $tps = '—'
    if ($stats -and $stats.last) {
        $last = $stats.last
        if ($null -ne $last.predicted_per_second -and [double]$last.predicted_per_second -gt 0) { $tps = ([string][Math]::Round([double]$last.predicted_per_second)) + ' ' + (T 'tokens') }
        elseif ($last.output -and $last.seconds) { $tps = ([string][Math]::Round([double]$last.output / [double]$last.seconds)) + ' ' + (T 'tokens') }
    }
    Set-Txt 'StatModel' ([string]$act.name)
    Set-Txt 'StatContext' (Fmt-Ctx ($srv.context))
    $total = 0
    if ($stats) { $total = $stats.total }
    Set-Txt 'StatRequests' ([string]$total)
    Set-Txt 'StatSpeed' $tps
    if ($srv.alive) { Set-Txt 'StatUptime' (Fmt-Duration $srv.uptime) } else { Set-Txt 'StatUptime' '—' }

    # API
    Set-Txt 'UrlBox' ([string]$urls.local_v1)
    Set-Txt 'AliasBox' ([string]$srv.alias)
    if ($script:keyShown -and $script:key) { Set-Txt 'KeyBox' $script:key } else { Set-Txt 'KeyBox' '••••••••••••••••' }
    Set-Btn 'KeyShowBtn' (T 'api.show')
    if ($script:keyShown) { Set-Btn 'KeyShowBtn' (T 'api.hide') }
    Set-Btn 'CopyUrlBtn' (T 'copy'); Set-Btn 'CopyAliasBtn' (T 'copy'); Set-Btn 'CopyKeyBtn' (T 'copy')

    # chat
    $chatOn = ($st.chat.enabled -ne $false)
    $ready = ($status -eq 'ready')
    $share = ''
    $note = ''
    if (-not $chatOn) {
        $note = T 'home.chat.disabled'
    } else {
        if ($st.tunnel.status -eq 'running' -and $st.tunnel.url) { $share = [string]$st.tunnel.url; $note = T 'home.chat.tunnelOn' }
        elseif ($st.lan.enabled -and $st.lan.front_active -and $urls.chat_lan) { $share = [string]$urls.chat_lan; $note = T 'home.chat.tunnelOff' }
        else { $share = [string]$urls.chat_local; $note = T 'home.chat.tunnelOff' }
        if (-not $ready) { $note = $note + ' ' + (T 'home.chat.notReady') }
    }
    Set-Txt 'ChatLinkBox' $share
    Set-Txt 'ChatNote' $note
    Set-En 'CopyChatBtn' ([bool]$share)
    Set-En 'OpenChatBtn' ([bool]($urls.chat_local))

    Set-TabEnabledByName
    Set-Btn 'SetupBtn' (T 'setup.btn')
    Set-En 'SetupBtn' ((-not ($script:pending -or $jobActive)) -and (-not $ready))
}

function Update-ProfileCombos {
    $st = $script:state
    $profs = @($st.profiles)
    $sig = ''
    foreach ($p in $profs) { $sig += [string]$p.key + '|' + [string]$p.name + '|' + [string]$p.context + ';' }
    $changed = ($sig -ne $script:profilesSig) -or (-not $script:profilesSig)
    $cur = [string]$st.settings.profile
    foreach ($name in @('ProfileCombo', 'ProfileSetCombo')) {
        $cb = $script:ui[$name]; if (-not $cb) { continue }
        if ($changed -and -not $cb.IsDropDownOpen) {
            $items = @()
            foreach ($p in $profs) { $items += ([string]$p.name + ' · ' + (Fmt-Ctx $p.context)) }
            $cb.ItemsSource = $items
        }
        if (-not $cb.IsDropDownOpen) {
            $idx = -1
            for ($i = 0; $i -lt $profs.Count; $i++) { if ($profs[$i].key -eq $cur) { $idx = $i } }
            if ($idx -ge 0 -and $cb.SelectedIndex -ne $idx) { $cb.SelectedIndex = $idx }
        }
    }
    if ($changed) { $script:profilesSig = $sig }
}

function Update-Models {
    $st = $script:state
    $act = $st.active
    $engine = [string]$act.engine; if (-not $engine) { $engine = 'basalt' }
    $eName = EngineName $engine
    $engInfo = $st.engines.$engine
    $engInst = $false
    if ($engInfo) { $engInst = [bool]$engInfo.installed }
    $jobActive = JobActive
    Set-Txt 'ActiveModelText' ([string]$act.name + '  [' + $eName + ']')
    Set-Txt 'ActiveReqText' ('(' + [string]$act.requirements + ')')
    if ($engInst) {
        $ver = ''
        if ($engInfo.version) { $ver = [string]$engInfo.version }
        elseif ($engInfo.tag) { $ver = [string]$engInfo.tag }
        if ($ver) { Set-Txt 'EngineStatusText' (T 'models.engine.installed' @{ engine = $eName; v = $ver }) }
        else { Set-Txt 'EngineStatusText' (T 'models.engine.installedPlain' @{ engine = $eName }) }
    } else { Set-Txt 'EngineStatusText' (T 'models.engine.missing' @{ engine = $eName }) }
    Set-Vis 'InstallEngineBtn' (-not $engInst)
    Set-Btn 'InstallEngineBtn' (T 'models.engine.install' @{ engine = $eName })
    Set-En 'InstallEngineBtn' (-not ($script:pending -or $jobActive))

    Update-ProfileCombos

    # modelos descargados (models.list)
    if ($script:needModels -and $null -eq $script:models -and (-not $jobActive)) { Load-Models }
    $packs = @()
    if ($script:models -and $script:models.models) {
        foreach ($m in $script:models.models) {
            foreach ($p in $m.packs) { if ($p.installed) { $packs += $p } }
        }
    }
    $sig = ''
    foreach ($p in $packs) { $sig += [string]$p.id + '|' + [string]$p.line + '|' + [string]$p.download_bytes + ';' }
    $sig += '#' + [string]$st.settings.model
    $changed = ($sig -ne $script:packsSig)
    $script:packs = $packs
    $cb = $script:ui['InstalledPacksCombo']
    if ($cb) {
        if ($changed -and -not $cb.IsDropDownOpen) {
            $items = @()
            foreach ($p in $packs) { $items += ([string]$p.line + '  —  ' + (Fmt-Bytes $p.download_bytes)) }
            $cb.ItemsSource = $items
        }
        if (-not $cb.IsDropDownOpen) {
            $idx = -1
            for ($i = 0; $i -lt $packs.Count; $i++) {
                if (($packs[$i].id -eq [string]$st.settings.model) -or [bool]$packs[$i].active) { $idx = $i; break }
            }
            if ($idx -ge 0 -and $cb.SelectedIndex -ne $idx) { $cb.SelectedIndex = $idx }
        }
    }
    if ($changed) { $script:packsSig = $sig }
    if ($packs.Count -eq 0) { Set-Txt 'ModelsInstalledHint' ((T 'models.installed.none') + ' ' + (T 'models.installed.hint')) }
    else { Set-Txt 'ModelsInstalledHint' (T 'models.installed.hint') }
    $selIdx = -1
    if ($cb) { $selIdx = $cb.SelectedIndex }
    $canAct = ($selIdx -ge 0 -and $selIdx -lt $packs.Count)
    if ($canAct) {
        $sel = $packs[$selIdx]
        if ([string]$sel.id -eq [string]$st.settings.model) { $canAct = $false }
    }
    Set-En 'ActivatePackBtn' ($canAct -and (-not ($script:pending -or $jobActive)))
    Set-En 'ApplyProfileBtn' (-not ($script:pending -or $jobActive))
    Set-En 'ProfileCombo' (-not ($script:pending -or $jobActive))
    Set-En 'ProfileSetCombo' (-not ($script:pending -or $jobActive))
    Set-En 'InstalledPacksCombo' (-not ($script:pending -or $jobActive))

    # asesor
    Set-Btn 'AdvisorBtn' (T 'advisor.btn')
    if ($script:advisorLoading) { Set-Btn 'AdvisorBtn' (T 'advisor.loading'); Set-En 'AdvisorBtn' $false }
    else { Set-En 'AdvisorBtn' (-not ($script:pending -or $jobActive)) }
    if ($script:advisor) {
        $txt = Render-Advisor $script:advisor
        Set-Txt 'AdvisorResult' $txt
        Set-Vis 'AdvisorResult' $true
        Set-Vis 'AdvisorHint' $true
    } else { Set-Vis 'AdvisorResult' $false; Set-Vis 'AdvisorHint' $false }
}

function Render-Advisor($rec) {
    $lines = @()
    $items = @($rec.items)
    $cur = @(); $better = @()
    foreach ($it in $items) {
        if ($it.active) { $cur += $it }
        elseif ($it.fit -and $better.Count -lt 5) { $better += $it }
    }
    if ($cur.Count -gt 0) {
        $lines += (T 'advisor.current') + ':'
        foreach ($it in $cur) { $lines += ('  • ' + [string]$it.name + '  (' + [string]$it.requirements + ')') }
    }
    if ($better.Count -gt 0) {
        $lines += ''
        $lines += (T 'advisor.better') + ':'
        foreach ($it in $better) {
            $fitKey = 'good'
            if ([bool]$it.recommended) { $fitKey = 'great' }
            $fitTxt = T ('fit.' + $fitKey)
            $lines += ('  • ' + [string]$it.name + '  (' + [string]$it.requirements + ')  —  ' + (T 'advisor.fit' @{ fit = $fitTxt }))
        }
    }
    if ($better.Count -eq 0) { $lines += ('  ' + (T 'advisor.none')) }
    return ($lines -join "`r`n")
}

function Update-ProfilesAndEngines {
}

function ClientNameOf([string]$c) {
    $items = $script:state.clients.items
    $info = $null
    if ($items) { $info = $items.$c }
    if ($info -and $info.name) { return [string]$info.name }
    if ($c -eq 'opencode') { return 'OpenCode' }
    if ($c -eq 'claude') { return 'Claude Code' }
    if ($c -eq 'codex') { return 'Codex' }
    return $c
}

function Update-Clients {
    $st = $script:state
    $items = $st.clients.items
    $opts = @()
    foreach ($c in @('opencode', 'claude', 'codex')) {
        $info = $null
        if ($items) { $info = $items.$c }
        if (-not $info) { continue }
        $cname = [string]$info.name
        $portable = $info.portable
        if ($portable -and [bool]$portable.installed) {
            $ver = ''
            if ($portable.version) { $ver = ' ' + [string]$portable.version }
            $opts += [pscustomobject]@{ key = ($c + '|portable'); client = $c; mode = 'portable'; distro = $null; label = ($cname + ' · ' + (T 'clients.portable') + $ver) }
        }
        if ($info.options) {
            foreach ($o in $info.options) {
                if ($o.mode -eq 'portable') { continue }
                $short = $cname + ' · '
                if ($o.mode -eq 'wsl') { $short += 'WSL · ' + [string]$o.distro + ' · ' + [string]$o.path }
                else { $short += [string]$o.label }
                $opts += [pscustomobject]@{ key = ($c + '|' + [string]$o.mode + '|' + [string]$o.distro + '|' + [string]$o.path); client = $c; mode = [string]$o.mode; distro = $o.distro; label = $short }
            }
        }
    }
    $sig = [string]$st.clients.at + '#'
    foreach ($o in $opts) { $sig += $o.key + ';' }
    $cb = $script:ui['ClientsCombo']
    $changed = ($sig -ne $script:clientsSig)
    if ($changed -and (-not $cb.IsDropDownOpen)) {
        $labels = @()
        foreach ($o in $opts) { $labels += $o.label }
        $cb.ItemsSource = $labels
        $script:clientsSig = $sig
        $script:clientOpts = $opts
        # conservar seleccion si sigue existiendo
        $keep = -1
        for ($i = 0; $i -lt $opts.Count; $i++) { if ($opts[$i].key -eq $script:clientKey) { $keep = $i } }
        if ($keep -lt 0) { $keep = 0 }
        if ($opts.Count -gt 0) {
            if ($cb.SelectedIndex -ne $keep) { $cb.SelectedIndex = $keep }
            $script:clientKey = $opts[$keep].key
        } else { $script:clientKey = '' }
    }
    Set-En 'RefreshClientsBtn' ((-not ($script:pending -or (JobActive))) -and (-not $script:clientsBusy))
    Set-Btn 'RefreshClientsBtn' (T 'clients.refresh')
    if ($script:clientsBusy) { Set-Btn 'RefreshClientsBtn' (T 'clients.detecting') }

    $sel = $null
    $idx = $cb.SelectedIndex
    if ($idx -ge 0 -and $idx -lt $script:clientOpts.Count) { $sel = $script:clientOpts[$idx] }
    $clientName = 'Cliente'
    $mode = ''
    $distro = $null
    if ($sel) { $clientName = ClientNameOf $sel.client; $mode = $sel.mode; $distro = $sel.distro }

    if ($sel) {
        $desc = T ('clients.desc.' + $sel.client)
        $info = $items.($sel.client)
        if ($info -and $info.portable -and [bool]$info.portable.installed -and $info.portable.version) {
            $desc += ' · ' + (T 'clients.portable') + ' ' + [string]$info.portable.version
        }
        Set-Txt 'ClientDescText' $desc
    } else {
        Set-Txt 'ClientDescText' (T 'clients.noOptions')
    }
    Set-Vis 'ClientsWslNote' ($mode -eq 'wsl')
    $portableInstalled = $false
    if ($sel) {
        $info = $items.($sel.client)
        if ($info -and $info.portable) { $portableInstalled = [bool]$info.portable.installed }
    }
    Set-Vis 'InstallPortableBtn' ($null -ne $sel -and (-not $portableInstalled))
    Set-Btn 'InstallPortableBtn' (T 'clients.install')
    Set-En 'InstallPortableBtn' ((-not ($script:pending -or (JobActive))) -and $null -ne $sel -and (-not $script:clientsBusy))

    # proyecto
    $newMode = [bool]$script:ui['RadNew'].IsChecked
    Set-Vis 'NewNamePanel' $newMode
    Set-Vis 'ExistingPanel' (-not $newMode)
    Set-Txt 'NewNameHint' ((T 'clients.project.nameHint').Replace('{dir}', [string]$st.projects_dir))
    $pathHint = T 'clients.project.pathHint'
    if ($st.app.os -eq 'windows') { $pathHint = '' }
    Set-Txt 'ProjectPathHint' $pathHint
    Set-Vis 'BrowseBtn' ($st.app.os -eq 'windows')

    $srvReady = ([bool]$st.server.alive -and $st.server.status -eq 'ready')
    Set-Txt 'ClientsStatus' ''
    if (-not $srvReady) { Set-Txt 'ClientsStatus' (T 'clients.needServer') }
    Set-Btn 'LaunchBtn' (T 'clients.launchNamed' @{ client = $clientName })
    Set-En 'LaunchBtn' ($srvReady -and $null -ne $sel -and (-not ($script:pending -or (JobActive))) -and (-not $script:clientsBusy))
}

function Update-Share {
    $st = $script:state
    $chat = $st.chat
    $cfgChat = $st.settings.chat
    $urls = $st.urls
    $tun = $st.tunnel
    $lan = $st.lan
    $srv = $st.server
    $busy = ($script:pending -or (JobActive))
    $ready = ([bool]$srv.alive -and $srv.status -eq 'ready')

    $chk = $script:ui['ChatEnabledCheck']
    $want = ($chat.enabled -ne $false)
    if ([bool]$chk.IsChecked -ne $want) { $chk.IsChecked = $want }
    Set-En 'ChatEnabledCheck' (-not $busy)
    Set-Txt 'ChatLocalBox' ([string]$urls.chat_local)
    Set-En 'CopyChatLocalBtn' ([bool]$urls.chat_local)
    Set-En 'OpenChatLocalBtn' ([bool]$urls.chat_local)
    Set-En 'RotateChatBtn' (-not $busy)

    # campos editables: solo se actualizan cuando el servidor cambia (no pisan lo que escribes)
    $sp = [string]$cfgChat.system_prompt
    if ($null -eq $script:lastServer.prompt -or [string]$script:lastServer.prompt -cne $sp) {
        $script:lastServer.prompt = $sp
        $tp = $script:ui['ChatPromptBox']
        if (-not $tp.IsKeyboardFocused -and $tp.Text -cne $sp) { $tp.Text = $sp }
    }
    $mt = [string]$cfgChat.max_tokens
    if ($null -eq $script:lastServer.max -or [string]$script:lastServer.max -cne $mt) {
        $script:lastServer.max = $mt
        $tm = $script:ui['ChatMaxBox']
        if (-not $tm.IsKeyboardFocused -and $tm.Text -cne $mt) { $tm.Text = $mt }
    }
    Set-En 'ChatPromptBox' (-not $busy); Set-En 'ChatMaxBox' (-not $busy)
    Set-En 'SaveChatBtn' (-not $busy)

    # tunel
    $installed = [bool]$tun.installed
    $tunnelOn = [bool]$cfgChat.tunnel
    $tchk = $script:ui['TunnelCheck']
    if ([bool]$tchk.IsChecked -ne $tunnelOn) { $tchk.IsChecked = $tunnelOn }
    Set-En 'TunnelCheck' ($installed -and (-not $busy) -and ($ready -or $tunnelOn))
    Set-Vis 'InstallCfBtn' (-not $installed)
    Set-En 'InstallCfBtn' (-not $busy)
    Set-Btn 'InstallCfBtn' (T 'share.tunnel.install')
    $tstatus = [string]$tun.status
    $tlabel = ''
    if ($tstatus -eq 'running') { $tlabel = T 'share.tunnel.installed' }
    elseif ($tstatus -eq 'starting' -or $tstatus -eq 'pending') { $tlabel = T 'share.tunnel.preparing' }
    elseif ($tstatus -eq 'stopping') { $tlabel = T 'share.tunnel.stopping' }
    elseif ($tstatus -eq 'error') { $tlabel = T 'share.tunnel.error' }
    else { $tlabel = T 'share.tunnel.stopped' }
    if (-not $installed) { $tlabel = T 'share.tunnel.needInstall' }
    elseif (($tstatus -eq 'stopped' -or $tstatus -eq '') -and (-not $ready) -and $tunnelOn) { $tlabel = T 'share.tunnel.needServer' }
    Set-Txt 'TunnelStatusText' $tlabel
    $turl = ''
    if ($tstatus -eq 'running' -and $tun.url) { $turl = [string]$tun.url }
    Set-Txt 'TunnelUrlBox' $turl
    Set-En 'CopyTunnelBtn' ([bool]$turl); Set-En 'OpenTunnelBtn' ([bool]$turl)
    Set-Txt 'TunnelErrorText' ''
    Set-Vis 'TunnelErrorText' $false
    Set-Vis 'TunnelRetryBtn' $false
    if ($tstatus -eq 'error') {
        $emsg = [string]$tun.error_text
        if ($tun.error_key -eq 'missing') { $emsg = T 'share.tunnel.needInstall' }
        if (-not $emsg) { $emsg = T 'share.tunnel.error' }
        Set-Txt 'TunnelErrorText' $emsg
        Set-Vis 'TunnelErrorText' $true
        Set-Vis 'TunnelRetryBtn' ($installed)
    }
    Set-En 'TunnelRetryBtn' (-not $busy)
    Set-Txt 'TunnelNote' (T 'share.tunnel.note')

    # red local
    $lchk = $script:ui['LanCheck']
    if ([bool]$lchk.IsChecked -ne [bool]$lan.enabled) { $lchk.IsChecked = [bool]$lan.enabled }
    Set-En 'LanCheck' (-not $busy)
    $lst = ''
    if (-not [bool]$lan.enabled) { $lst = T 'share.lan.off' }
    elseif ($lan.front_active -and $urls.lan) { $lst = (T 'share.lan.ready' @{ addr = [string]$lan.address; port = [string]$lan.port }) }
    elseif ([bool]$srv.alive) { $lst = T 'share.lan.starting' }
    else { $lst = T 'share.lan.waiting' }
    Set-Txt 'LanStatusText' $lst
    Set-Txt 'LanUrlBox' ([string]$urls.lan)
    Set-En 'CopyLanBtn' ([bool]$urls.lan)
    Set-En 'CopyCaBtn' ([bool]$lan.ca_exists)
    if ($lan.ca_exists) { Set-Txt 'CaPathText' ([string]$lan.ca_file) } else { Set-Txt 'CaPathText' '' }
    if ($srv.lan_error_text) { Set-Txt 'LanErrorText' ([string]$srv.lan_error_text); Set-Vis 'LanErrorText' $true }
    else { Set-Vis 'LanErrorText' $false }
}

function Update-Settings {
    $st = $script:state
    $cfg = $st.settings
    $busy = ($script:pending -or (JobActive))
    $es = ($script:lang -eq 'es')
    if ($es) { Set-Style 'LangEsBtn' 'BtnPrimary'; Set-Style 'LangEnBtn' 'BtnGhost' }
    else { Set-Style 'LangEsBtn' 'BtnGhost'; Set-Style 'LangEnBtn' 'BtnPrimary' }
    Set-En 'LangEsBtn' (-not $busy); Set-En 'LangEnBtn' (-not $busy)

    Update-ProfileCombos
    Set-En 'ProfileSetCombo' (-not $busy)

    $alias = [string]$cfg.alias
    if ($null -eq $script:lastServer.alias -or [string]$script:lastServer.alias -cne $alias) {
        $script:lastServer.alias = $alias
        $ta = $script:ui['AliasSetBox']
        if (-not $ta.IsKeyboardFocused -and $ta.Text -cne $alias) { $ta.Text = $alias }
    }
    $ctx = ''
    if ($null -ne $cfg.context) { $ctx = [string]$cfg.context }
    if ($null -eq $script:lastServer.ctx -or [string]$script:lastServer.ctx -cne $ctx) {
        $script:lastServer.ctx = $ctx
        $tc = $script:ui['ContextSetBox']
        if (-not $tc.IsKeyboardFocused -and $tc.Text -cne $ctx) { $tc.Text = $ctx }
    }
    Set-En 'AliasSetBox' (-not $busy); Set-En 'ContextSetBox' (-not $busy); Set-En 'SaveServerBtn' (-not $busy)

    $fw = $st.lan.firewall
    if ($fw -and $fw.rule) { Set-Txt 'FwText' ([string]$fw.rule + ' · ' + [string]$fw.subnet); Set-Vis 'FwRemoveBtn' $true }
    else { Set-Txt 'FwText' (T 'share.lan.firewallNone'); Set-Vis 'FwRemoveBtn' $false }
    Set-En 'FwRemoveBtn' (-not $busy)
    Set-Txt 'RootText' ([string]$st.app.root)
    Set-En 'CopyRootBtn' $true; Set-En 'OpenFolderBtn' $true
    $about = (T 'settings.about.text').Replace('{ver}', [string]$st.app.version).Replace('{platform}', [string]$st.app.platform).Replace('{summary}', [string]$st.hardware.summary)
    Set-Txt 'AboutText' $about
}

function Update-Footer {
    $txt = ''
    $err = $false
    if ($script:closing) { $txt = T 'quit.degree'; $err = $false }
    elseif ($script:connErr) { $txt = (T 'foot.connErr').Replace('{err}', $script:connErr); $err = $true }
    elseif ($script:notice -and [DateTime]::Now -lt $script:noticeUntil) { $txt = $script:notice; $err = $script:noticeErr }
    else {
        $job = $null
        if ($script:state) { $job = $script:state.job }
        if ($job -and ($job.status -eq 'queued' -or $job.status -eq 'running')) {
            $opKey = 'job.op.' + [string]$job.op
            $what = T $opKey
            if ($what -eq $opKey) { $what = T 'job.op.generic' }
            $pct = ''
            if ($script:state.progress -and $null -ne $script:state.progress.percent) {
                $pct = [string][Math]::Round([double]$script:state.progress.percent) + '%'
            } elseif ($script:state.progress -and $script:state.progress.done -and $script:state.progress.total) {
                $pct = [string][Math]::Round(100 * [double]$script:state.progress.done / [double]$script:state.progress.total) + '%'
            }
            $txt = (T 'foot.job').Replace('{what}', $what).Replace('{pct}', $pct).Trim()
        } else { $txt = T 'foot.idle' }
    }
    $ft = $script:ui['FootText']
    if ($ft) {
        if ($ft.Text -cne $txt) { $ft.Text = $txt }
        $col = '#7C8EA6'
        if ($err) { $col = '#FF8D8D' } elseif ($script:notice -and [DateTime]::Now -lt $script:noticeUntil -and -not $script:connErr -and -not $script:closing) { $col = '#61E7CB' }
        if ($ft.Foreground -ne (C $col)) { $ft.Foreground = C $col }
    }
}

# ------------------------------------------------------------------ acciones de usuario
function On-Start { Invoke-Action 'server.start' @{} '' }
function On-Stop { Invoke-Action 'server.stop' @{} '' }
function On-Restart { Invoke-Action 'server.restart' @{} '' }
function On-Setup { Invoke-Action 'setup.start' @{} '' }

function On-KeyToggle {
    if ($script:keyShown) { $script:keyShown = $false; Update-Home; return }
    try {
        $r = Invoke-Panel 'key.get' @{}
        $script:key = [string]$r.key
        $script:keyShown = $true
        Update-Home
    } catch { Show-UIError ([string]$_.Exception.Message) }
}
function On-KeyCopy {
    try {
        if (-not $script:key) { $r = Invoke-Panel 'key.get' @{}; $script:key = [string]$r.key }
        Copy-Clip $script:key
    } catch { Show-UIError ([string]$_.Exception.Message) }
}
function On-KeyRotate {
    if (-not (Confirm (T 'confirm.rotateKey'))) { return }
    Invoke-Action 'key.rotate' @{} (T 'settings.saved') {
        $script:key = ''; $script:keyShown = $false
    }
}

function On-SetupStart { On-Setup }

function On-EngineInstall {
    $act = $script:state.active
    $engine = [string]$act.engine; if (-not $engine) { $engine = 'basalt' }
    $eName = EngineName $engine
    if (-not (Confirm (T 'confirm.engine' @{ engine = $eName }))) { return }
    Invoke-Action 'engines.install' @{ engine = $engine } ''
}

function Get-SelectedPackId {
    $cb = $script:ui['InstalledPacksCombo']
    $idx = -1
    if ($cb) { $idx = $cb.SelectedIndex }
    if ($idx -ge 0 -and $idx -lt $script:packs.Count) { return [string]$script:packs[$idx].id }
    return ''
}
function On-ActivatePack {
    $id = Get-SelectedPackId
    if (-not $id) { return }
    $name = $id
    foreach ($p in $script:packs) { if ([string]$p.id -eq $id) { $name = [string]$p.line } }
    if (-not (Confirm (T 'confirm.changeModel' @{ name = $name }))) { return }
    Invoke-Action 'model.activate' @{ pack_id = $id } (T 'settings.saved') {
        $script:needModels = $true; $script:packsSig = ''
    }
}
function On-ApplyProfileFrom([string]$comboName) {
    $cb = $script:ui[$comboName]
    $idx = -1
    if ($cb) { $idx = $cb.SelectedIndex }
    $profs = @($script:state.profiles)
    if ($idx -lt 0 -or $idx -ge $profs.Count) { return }
    $key = [string]$profs[$idx].key
    if ($key -eq [string]$script:state.settings.profile) { Set-Notice (T 'settings.saved') $false; return }
    if ([bool]$script:state.server.alive -and -not (Confirm (T 'confirm.restartProfile'))) { $script:profilesSig = ''; Update-ProfileCombos; return }
    Invoke-Action 'settings.set' @{ profile = $key } (T 'settings.saved') {
        $script:profilesSig = ''; $script:needModels = $true
    }
}

function On-Advisor {
    if ($script:advisorLoading) { return }
    $script:advisorLoading = $true
    $script:ui['AdvisorBtn'].IsEnabled = $false
    Set-Btn 'AdvisorBtn' (T 'advisor.loading')
    try { $script:win.Cursor = [Windows.Input.Cursors]::Wait } catch {}
    try {
        $res = Invoke-Panel 'advisor.recommend' @{ refresh = $true }
        $script:advisor = $res
    } catch {
        Show-UIError ([string]$_.Exception.Message)
    } finally {
        $script:advisorLoading = $false
        try { $script:win.Cursor = [Windows.Input.Cursors]::Arrow } catch {}
        try { Update-Ui } catch {}
    }
}

# ---- clientes
function On-ClientsRefresh {
    if ($script:clientsBusy) { return }
    $script:clientsBusy = $true
    Set-En 'RefreshClientsBtn' $false
    Set-Btn 'RefreshClientsBtn' (T 'clients.detecting')
    try {
        $res = Invoke-Panel 'clients.detect' @{}
        if ($res -and $res.clients -and $script:state) {
            $script:state.clients = $res.clients
            $script:clientsSig = ''
        }
    } catch { Show-UIError ([string]$_.Exception.Message) }
    finally {
        $script:clientsBusy = $false
        try { Update-Ui } catch {}
    }
}
function On-ClientsInstall {
    $cb = $script:ui['ClientsCombo']
    $idx = $cb.SelectedIndex
    if ($idx -lt 0 -or $idx -ge $script:clientOpts.Count) { return }
    $opt = $script:clientOpts[$idx]
    $cname = ClientNameOf $opt.client
    if (-not (Confirm (T 'confirm.clientInstall' @{ client = $cname }))) { return }
    Invoke-Action 'clients.install' @{ client = $opt.client } '' {
        $script:clientsSig = ''
    }
}
function On-ClientsBrowse {
    try {
        $initial = [string]$script:ui['ProjectPathBox'].Text
        if (-not $initial) { $initial = [string]$script:state.projects_dir }
        $r = Invoke-Panel 'clients.pick_folder' @{ initial = $initial }
        if ($r -and $r.path) {
            $script:ui['RadExisting'].IsChecked = $true
            $script:ui['ProjectPathBox'].Text = [string]$r.path
            Update-Clients
        }
    } catch { Show-UIError ([string]$_.Exception.Message) }
}
function On-ClientsLaunch {
    $cb = $script:ui['ClientsCombo']
    $idx = $cb.SelectedIndex
    if ($idx -lt 0 -or $idx -ge $script:clientOpts.Count) { return }
    $opt = $script:clientOpts[$idx]
    $argsObj = @{ client = $opt.client; mode = $opt.mode }
    if ($opt.mode -eq 'wsl' -and $opt.distro) { $argsObj.distro = [string]$opt.distro }
    if ([bool]$script:ui['RadNew'].IsChecked) {
        $nm = ([string]$script:ui['NewNameBox'].Text).Trim()
        if (-not $nm) { if ($script:lang -eq 'es') { $nm = 'mi-proyecto' } else { $nm = 'my-project' } }
        $argsObj.create_name = $nm
    } else {
        $pth = ([string]$script:ui['ProjectPathBox'].Text).Trim()
        if (-not $pth) { Show-UIError (T 'clients.project.path'); return }
        $argsObj.project = $pth
    }
    Invoke-Action 'clients.launch' $argsObj ''
}

# ---- compartir
function On-ChatEnabledClick {
    $on = [bool]$script:ui['ChatEnabledCheck'].IsChecked
    Invoke-Action 'settings.set' @{ chat = @{ enabled = $on } } (T 'settings.saved')
}
function On-TunnelClick {
    $on = [bool]$script:ui['TunnelCheck'].IsChecked
    if ($on -and -not ([bool]$script:state.server.alive -and $script:state.server.status -eq 'ready')) {
        $script:ui['TunnelCheck'].IsChecked = $false
        Show-UIError (T 'share.tunnel.needServer')
        return
    }
    $msg = T 'share.lan.tunnelOff'
    if ($on) { $msg = T 'share.tunnel.starting' }
    Invoke-Action 'tunnel.set' @{ enabled = $on } $msg
}
function On-InstallCf {
    Invoke-Action 'tool.install' @{ tool = 'cloudflared' } ''
}
function On-TunnelRetry {
    Invoke-Action 'tunnel.set' @{ enabled = $true } (T 'share.tunnel.starting')
}
function On-ChatSave {
    $sp = [string]$script:ui['ChatPromptBox'].Text
    $mtRaw = ([string]$script:ui['ChatMaxBox'].Text).Trim()
    $mt = 0
    if (-not [int]::TryParse($mtRaw, [ref]$mt)) { $mt = -1 }
    if ($mt -lt 64 -or $mt -gt 4096) { Show-UIError (T 'share.chat.invalidMax'); return }
    $script:lastServer.max = [string]$mt
    Invoke-Action 'settings.set' @{ chat = @{ system_prompt = $sp; max_tokens = $mt } } (T 'share.chat.saved')
}
function On-ChatRotate {
    if (-not (Confirm (T 'confirm.rotateChat'))) { return }
    Invoke-Action 'chat.rotate' @{} (T 'share.chat.rotateDone')
}
function On-LanClick {
    $on = [bool]$script:ui['LanCheck'].IsChecked
    Invoke-Action 'lan.set' @{ enabled = $on } (T 'share.lan.saved')
}
function On-CopyCa {
    $ca = ''
    if ($script:state) { $ca = [string]$script:state.lan.ca_file }
    if ($ca) { Copy-Clip $ca; Set-Notice (T 'share.lan.copiedCa') $false }
}
function On-FwRemove {
    if (-not (Confirm (T 'confirm.fw'))) { return }
    Invoke-Action 'firewall.remove' @{} (T 'settings.fw.removed')
}

# ---- ajustes
function On-SetLang([string]$lang) {
    if ($lang -eq $script:lang) { return }
    Invoke-Action 'settings.set' @{ language = $lang } (T 'settings.saved')
}
function On-SaveServer {
    $alias = ([string]$script:ui['AliasSetBox'].Text).Trim()
    if ($alias -notmatch '^[A-Za-z0-9._-]{1,40}$') { Show-UIError (T 'settings.invalidAlias'); return }
    $ctxRaw = ([string]$script:ui['ContextSetBox'].Text).Trim()
    $ctx = $null
    if ($ctxRaw -ne '') {
        $n = 0
        if (-not [int]::TryParse($ctxRaw, [ref]$n) -or $n -lt 4096 -or $n -gt 1048576) { Show-UIError (T 'settings.invalidContext'); return }
        $ctx = $n
    }
    $cb = $script:ui['ProfileSetCombo']
    $profs = @($script:state.profiles)
    $profKey = [string]$script:state.settings.profile
    if ($cb.SelectedIndex -ge 0 -and $cb.SelectedIndex -lt $profs.Count) { $profKey = [string]$profs[$cb.SelectedIndex].key }
    $cfg = $script:state.settings
    $oldCtx = $cfg.context
    $aliasChanged = ($alias -ne [string]$cfg.alias)
    $ctxChanged = ($ctx -ne $oldCtx)
    $profChanged = ($profKey -ne [string]$cfg.profile)
    if ([bool]$script:state.server.alive -and ($aliasChanged -or $ctxChanged -or $profChanged)) {
        if (-not (Confirm (T 'confirm.restartProfile'))) { return }
    }
    $body = @{ alias = $alias; context = $ctx; profile = $profKey }
    Invoke-Action 'settings.set' $body (T 'settings.saved') {
        $script:lastServer.alias = [string]$alias
        if ($null -eq $ctx) { $script:lastServer.ctx = '' } else { $script:lastServer.ctx = [string]$ctx }
        $script:profilesSig = ''; $script:needModels = $true
    }
}
function On-Quit {
    if (-not (Confirm (T 'confirm.quit'))) { return }
    $script:closing = $true
    Update-Footer
    try { [void](Invoke-Panel 'panel.quit' @{}) } catch {}
    $script:closing = $false
    $script:win.Close()
}

# ------------------------------------------------------------------ eventos
function Initialize-Events {
    $ui = $script:ui
    $ui['StartBtn'].Add_Click({ On-Start })
    $ui['StopBtn'].Add_Click({ On-Stop })
    $ui['RestartBtn'].Add_Click({ On-Restart })
    $ui['SetupBtn'].Add_Click({ On-SetupStart })
    $ui['CopyUrlBtn'].Add_Click({ Copy-Clip ([string]$ui['UrlBox'].Text) })
    $ui['CopyAliasBtn'].Add_Click({ Copy-Clip ([string]$ui['AliasBox'].Text) })
    $ui['CopyKeyBtn'].Add_Click({ On-KeyCopy })
    $ui['KeyShowBtn'].Add_Click({ On-KeyToggle })
    $ui['RotateKeyBtn'].Add_Click({ On-KeyRotate })
    $ui['CopyChatBtn'].Add_Click({ Copy-Clip ([string]$ui['ChatLinkBox'].Text) })
    $ui['OpenChatBtn'].Add_Click({
        if ($script:state -and $script:state.urls.chat_local) { Open-Url ([string]$script:state.urls.chat_local) }
    })
    $ui['OpenWebPanelBtn'].Add_Click({ Open-WebPanel })
    $ui['OpenWebShareBtn'].Add_Click({ Open-WebPanel })
    $ui['OpenWebModelsBtn'].Add_Click({ Open-WebPanel })
    $ui['OpenWebModelsBtn2'].Add_Click({ Open-WebPanel })
    $ui['OpenWebSettingsBtn'].Add_Click({ Open-WebPanel })
    $ui['OpenFolderBtn'].Add_Click({
        try { if ($script:state) { Start-Process -FilePath 'explorer.exe' -ArgumentList ('"' + [string]$script:state.app.root + '"') } } catch {}
    })
    $ui['CopyRootBtn'].Add_Click({ if ($script:state) { Copy-Clip ([string]$script:state.app.root) } })
    $ui['LangBtn'].Add_Click({
        if ($script:pending) { return }
        $other = 'es'; if ($script:lang -eq 'es') { $other = 'en' }
        On-SetLang $other
    })
    $ui['LangEsBtn'].Add_Click({
        if ($script:pending -or $script:lang -eq 'es') { return }
        On-SetLang 'es'
    })
    $ui['LangEnBtn'].Add_Click({
        if ($script:pending -or $script:lang -eq 'en') { return }
        On-SetLang 'en'
    })

    $ui['InstallEngineBtn'].Add_Click({ On-EngineInstall })
    $ui['ActivatePackBtn'].Add_Click({ On-ActivatePack })
    $ui['ApplyProfileBtn'].Add_Click({ On-ApplyProfileFrom 'ProfileCombo' })
    $ui['AdvisorBtn'].Add_Click({ On-Advisor })
    $ui['InstalledPacksCombo'].Add_SelectionChanged({ try { Update-Models } catch {} })

    $ui['RefreshClientsBtn'].Add_Click({ On-ClientsRefresh })
    $ui['InstallPortableBtn'].Add_Click({ On-ClientsInstall })
    $ui['BrowseBtn'].Add_Click({ On-ClientsBrowse })
    $ui['LaunchBtn'].Add_Click({ On-ClientsLaunch })
    $ui['ClientsCombo'].Add_SelectionChanged({
        try {
            $cb = $script:ui['ClientsCombo']
            $idx = $cb.SelectedIndex
            if ($idx -ge 0 -and $idx -lt $script:clientOpts.Count) { $script:clientKey = [string]$script:clientOpts[$idx].key }
            Update-Clients
        } catch {}
    })
    $ui['RadNew'].Add_Checked({ try { Update-Clients } catch {} })
    $ui['RadExisting'].Add_Checked({ try { Update-Clients } catch {} })

    $ui['ChatEnabledCheck'].Add_Click({ On-ChatEnabledClick })
    $ui['TunnelCheck'].Add_Click({ On-TunnelClick })
    $ui['InstallCfBtn'].Add_Click({ On-InstallCf })
    $ui['TunnelRetryBtn'].Add_Click({ On-TunnelRetry })
    $ui['SaveChatBtn'].Add_Click({ On-ChatSave })
    $ui['RotateChatBtn'].Add_Click({ On-ChatRotate })
    $ui['CopyChatLocalBtn'].Add_Click({ if ($script:state) { Copy-Clip ([string]$script:state.urls.chat_local) } })
    $ui['OpenChatLocalBtn'].Add_Click({
        if ($script:state -and $script:state.urls.chat_local) { Open-Url ([string]$script:state.urls.chat_local) }
    })
    $ui['CopyTunnelBtn'].Add_Click({ Copy-Clip ([string]$ui['TunnelUrlBox'].Text) })
    $ui['OpenTunnelBtn'].Add_Click({ if ([string]$ui['TunnelUrlBox'].Text) { Open-Url ([string]$ui['TunnelUrlBox'].Text) } })
    $ui['LanCheck'].Add_Click({ On-LanClick })
    $ui['CopyLanBtn'].Add_Click({ if ($script:state -and $script:state.urls.lan) { Copy-Clip ([string]$script:state.urls.lan) } })
    $ui['CopyCaBtn'].Add_Click({ On-CopyCa })

    $ui['SaveServerBtn'].Add_Click({ On-SaveServer })
    $ui['FwRemoveBtn'].Add_Click({ On-FwRemove })
    $ui['QuitBtn'].Add_Click({ On-Quit })
}

# ------------------------------------------------------------------ arranque
$script:guard = $null
if (-not $script:CheckXaml) {
    $made = $false
    $mutexName = 'Local\AutoServerAI-Portable-WPF'
    if ($script:SelfTest) { $mutexName = 'Local\AutoServerAI-Portable-WPF-Test' }
    $script:guard = New-Object System.Threading.Mutex($true, $mutexName, [ref]$made)
    if (-not $made) {
        if ($script:Verify) { exit 2 }
        exit 0
    }
    try { Initialize-Panel } catch {
        [Console]::Error.WriteLine('No se pudo iniciar el panel local: ' + $_.Exception.Message)
        try { $script:guard.ReleaseMutex() } catch {}
        exit 1
    }
    Initialize-Events
    try { Refresh-State } catch {}
    try { $script:ui['ChatPromptBox'].Text = '' } catch {}

    $script:clock = New-Object Windows.Threading.DispatcherTimer
    $script:clock.Interval = [TimeSpan]::FromMilliseconds(1800)
    $script:clock.Add_Tick({
        try { Refresh-State } catch {}
    })
    $script:clock.Start()

    if ($script:SelfTest) {
        $script:testTimer = New-Object Windows.Threading.DispatcherTimer
        $script:testTimer.Interval = [TimeSpan]::FromMilliseconds(3500)
        $script:testTimer.Add_Tick({
            $script:testTimer.Stop()
            $out = 'SELFTEST lang=' + $script:lang
            if ($script:state) {
                $out += ' status=' + [string]$script:state.server.status + ' model=' + [string]$script:state.active.name + ' clients=' + [string]$script:clientOpts.Count + ' packs=' + [string]$script:packs.Count + ' tabs=' + [string]$script:ui['Tabs'].Items.Count + ' err=' + $script:connErr
            }
            Write-Output $out
            $script:win.Close()
        })
        $script:testTimer.Start()
    }

    $script:win.Add_Loaded({
        try { Refresh-State } catch {}
    })
    $script:win.Add_Closed({
        try { if ($script:clock) { $script:clock.Stop() } } catch {}
        try { if ($script:testTimer) { $script:testTimer.Stop() } } catch {}
        try { if (-not $script:closing) { $script:closing = $true } } catch {}
    })
    [void]$script:win.ShowDialog()
    try { $script:guard.ReleaseMutex() } catch {}
    try { $script:guard.Dispose() } catch {}
    exit 0
}
