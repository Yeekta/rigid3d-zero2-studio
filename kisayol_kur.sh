#!/usr/bin/env bash
# Rigid3D Zero2 Studio icin masaustu ve uygulama menusu kisayolu olusturur.
set -euo pipefail
DIR="$(cd "$(dirname "$0")" && pwd)"
[[ -f "$DIR/run.sh" ]] || { echo "Bu betigi run.sh ile ayni klasore koyun."; exit 1; }
[[ -d "$DIR/.venv" ]] || { echo "Once .venv kurulumunu yapin."; exit 1; }
chmod +x "$DIR/run.sh"

APPS="$HOME/.local/share/applications"
DESK="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
FILE="$APPS/rigid3d-studio.desktop"
mkdir -p "$APPS" "$DESK"

cat > "$FILE" <<DESKTOP
[Desktop Entry]
Type=Application
Name=Rigid3D Zero2 Studio
Comment=3D yazici kontrol uygulamasi
Exec="$DIR/run.sh"
Path=$DIR
Icon=printer
Terminal=false
Categories=Utility;
DESKTOP

cp "$FILE" "$DESK/"
chmod +x "$DESK/rigid3d-studio.desktop"
gio set "$DESK/rigid3d-studio.desktop" metadata::trusted true 2>/dev/null || true
echo "Kisayol olusturuldu: $DESK/rigid3d-studio.desktop"
