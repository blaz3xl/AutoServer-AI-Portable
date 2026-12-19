#!/bin/sh
# AutoServer AI - desinstalación total en Linux y macOS.
# Detiene el servidor y borra por completo esta carpeta (nada queda fuera de ella).
DIR="$(CDPATH= cd -- "$(dirname -- "$0")" && pwd)"
printf '%s\n' "AutoServer AI - Desinstalar / Uninstall"
printf '%s\n' "Se detendra el servidor y se borrara TODA la carpeta: $DIR"
printf '%s\n' "The server will stop and this WHOLE folder will be deleted."
printf "Continuar? / Continue? [s/N] "
read -r ans
case "$ans" in
    s|S|y|Y|si|Si|SI|yes|YES) ;;
    *) echo "Cancelado / Cancelled"; exit 0 ;;
esac
PY="python3"
[ -x "$DIR/runtime/venv/bin/python3" ] && PY="$DIR/runtime/venv/bin/python3"
"$PY" -B "$DIR/app/cli.py" stop >/dev/null 2>&1 || true
# Accesos directos creados en el escritorio
for d in "$HOME/Desktop" "$HOME/Escritorio" "$HOME/Área de trabajo"; do
    if [ -e "$d/AutoServer AI.desktop" ] || [ -L "$d/AutoServer AI.desktop" ]; then rm -f "$d/AutoServer AI.desktop"; fi
    if [ -e "$d/AutoServer AI.command" ] || [ -L "$d/AutoServer AI.command" ]; then
        if [ "$(readlink "$d/AutoServer AI.command" 2>/dev/null)" = "$DIR/AutoServer-AI.command" ]; then
            rm -f "$d/AutoServer AI.command"
        fi
    fi
done
# Entrada del menú de aplicaciones (solo si apunta a esta carpeta)
APPENTRY="$HOME/.local/share/applications/autoserver-ai.desktop"
if [ -f "$APPENTRY" ] && grep -Fq "$DIR" "$APPENTRY" 2>/dev/null; then rm -f "$APPENTRY"; fi
# Borrar la carpeta desde fuera del propio árbol
cd / || exit 1
rm -rf "$DIR"
echo "AutoServer AI eliminado. / AutoServer AI removed."
