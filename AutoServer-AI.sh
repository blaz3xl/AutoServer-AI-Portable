#!/bin/sh
# AutoServer AI - lanzador para Linux y macOS.
# Abre el panel en el navegador (inicia el panel si no estaba activo).
DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
cd "$DIR" || exit 1

PY=""
for c in "$DIR/runtime/venv/bin/python3" "$DIR/runtime/venv/bin/python" python3.13 python3.12 python3.11 python3; do
    case "$c" in
        /*) if [ -x "$c" ]; then PY="$c"; break; fi ;;
        *)  if command -v "$c" >/dev/null 2>&1; then PY="$(command -v "$c")"; break; fi ;;
    esac
done

if [ -z "$PY" ]; then
    echo "AutoServer AI necesita Python 3 (3.12 o superior para Basalt)."
    echo "AutoServer AI needs Python 3 (3.12 or newer for Basalt)."
    echo "  Debian/Ubuntu: sudo apt install python3 python3-venv"
    echo "  macOS:         xcode-select --install   (o https://www.python.org/downloads/)"
    exit 1
fi

exec "$PY" -B "$DIR/app/cli.py" open-panel "$@"
