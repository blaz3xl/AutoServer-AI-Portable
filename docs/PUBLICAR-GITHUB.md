# Publicar AutoServer AI Portable en GitHub

**[Español](#español)** | **[English](#english)**

El repo local ya está iniciado en `main` con los commits listos. Para publicarlo hace falta
una cuenta de GitHub y credenciales; sigue estos pasos.

---

## Español

### Opción A · `gh` (recomendado)

```powershell
# 1. Instala GitHub CLI: https://cli.github.com/  (o winget install GitHub.cli)
gh auth login          # sigue el asistente (recomendado: HTTPS + navegador)

# 2. Crea el repo remoto y sube todo de una vez
cd C:\Users\User\AutoServer-AI-Portable
gh repo create AutoServer-AI-Portable --public --source=. --remote=origin --push
```

### Opción B · Manual (web de GitHub)

1. Crea un repositorio vacío en https://github.com/new
   (nombre p. ej. `AutoServer-AI-Portable`, **sin** README ni .gitignore).
2. Desde la carpeta del producto:

```powershell
cd C:\Users\User\AutoServer-AI-Portable
git remote add origin https://github.com/TU_USUARIO/AutoServer-AI-Portable.git
git branch -M main
git push -u origin main
```

Si GitHub pide contraseña, usa un **token de acceso personal**
(Settings → Developer settings → Personal access tokens → Tokens (classic),
permiso `repo`), no la contraseña de la cuenta.

### Comprobaciones antes de publicar

- [ ] `git status` sin archivos raros (ninguna carpeta `runtime/`, `engine/`, `model/`, `state/`, `logs/`, `config/`, `cache/`, `data/`, `client/`, `projects/`).
- [ ] Ninguna clave/token en el repo: `git grep -n "as-"` y revisa que solo haya código, no secretos.
- [ ] `python3 -m py_compile app/*.py` y `node --check web/panel/app.js` sin errores.
- [ ] `python3 tests/test_core.py` y `python3 tests/test_server.py` en verde.

### Después de publicar

- La gente solo tiene que **descargar/copiar la carpeta** y ejecutar
  `Start-AutoServer-AI.cmd` (Windows) o `./AutoServer-AI.sh` (Linux/macOS).
  Nada más: no hay instalador que ejecutar.
- Si añades cambios: `git add -A && git commit -m "..." && git push`.

---

## English

The local repo is already on `main` with commits ready. Publishing needs a GitHub account
and credentials; follow these steps.

### Option A · `gh` (recommended)

```powershell
# 1. Install GitHub CLI: https://cli.github.com/  (or winget install GitHub.cli)
gh auth login          # follow the wizard (recommended: HTTPS + browser)

# 2. Create the remote repo and push everything at once
cd C:\Users\User\AutoServer-AI-Portable
gh repo create AutoServer-AI-Portable --public --source=. --remote=origin --push
```

### Option B · Manual (GitHub website)

1. Create an empty repository at https://github.com/new
   (name e.g. `AutoServer-AI-Portable`, **without** README or .gitignore).
2. From the product folder:

```powershell
cd C:\Users\User\AutoServer-AI-Portable
git remote add origin https://github.com/YOUR_USER/AutoServer-AI-Portable.git
git branch -M main
git push -u origin main
```

If GitHub asks for a password, use a **personal access token**
(Settings → Developer settings → Personal access tokens → Tokens (classic),
scope `repo`), not your account password.

### Checks before publishing

- [ ] `git status` with no odd files (no `runtime/`, `engine/`, `model/`, `state/`, `logs/`, `config/`, `cache/`, `data/`, `client/`, `projects/` folders).
- [ ] No keys/tokens in the repo: `git grep -n "as-"` and confirm it is only code, not secrets.
- [ ] `python3 -m py_compile app/*.py` and `node --check web/panel/app.js` without errors.
- [ ] `python3 tests/test_core.py` and `python3 tests/test_server.py` green.

### After publishing

- Users only need to **download/copy the folder** and run
  `Start-AutoServer-AI.cmd` (Windows) or `./AutoServer-AI.sh` (Linux/macOS).
  Nothing else: there is no installer to run.
- To push changes: `git add -A && git commit -m "..." && git push`.