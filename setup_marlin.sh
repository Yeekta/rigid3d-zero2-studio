#!/usr/bin/env bash
set -euo pipefail

MARLIN_DIR="$HOME/Marlin"
INVERT_X="false"
INVERT_Y="false"
INVERT_Z="false"
X_DIR=""
Y_DIR=""
Z_DIR=""
DO_COMPILE="0"
UPLOAD_PORT=""

usage() {
  cat << 'HELP'
Kullanim: ./setup_marlin.sh [secenekler]

Secenekler:
  --marlin-dir PATH    Marlin klasoru (varsayilan: ~/Marlin)
  --invert-x           X_MIN_ENDSTOP_INVERTING true yapar
  --invert-y           Y_MIN_ENDSTOP_INVERTING true yapar
  --invert-z           Z_MIN_ENDSTOP_INVERTING true yapar
  --x-dir true|false   INVERT_X_DIR degerini degistirir
  --y-dir true|false   INVERT_Y_DIR degerini degistirir
  --z-dir true|false   INVERT_Z_DIR degerini degistirir
  --compile            arduino-cli kuruluysa Arduino Mega icin derler
  --upload PORT        Derler ve PORT uzerinden yukler (orn: /dev/ttyACM0)
  -h, --help           Bu yardim metnini gosterir
HELP
}

while [[ $# -gt 0 ]]; do
  case "$1" in
    --marlin-dir) MARLIN_DIR="$2"; shift 2 ;;
    --invert-x)   INVERT_X="true"; shift ;;
    --invert-y)   INVERT_Y="true"; shift ;;
    --invert-z)   INVERT_Z="true"; shift ;;
    --x-dir)      X_DIR="$2"; shift 2 ;;
    --y-dir)      Y_DIR="$2"; shift 2 ;;
    --z-dir)      Z_DIR="$2"; shift 2 ;;
    --compile)    DO_COMPILE="1"; shift ;;
    --upload)     UPLOAD_PORT="$2"; DO_COMPILE="1"; shift 2 ;;
    -h|--help)    usage; exit 0 ;;
    *)            echo "[HATA] Bilinmeyen secenek: $1"; usage; exit 1 ;;
  esac
done

CFG="$MARLIN_DIR/Marlin/Configuration.h"
PINS="$MARLIN_DIR/Marlin/pins_RAMPS.h"
INO="$MARLIN_DIR/Marlin/Marlin.ino"

if [[ ! -f "$CFG" || ! -f "$PINS" ]]; then
  echo "[HATA] Marlin dosyalari bulunamadi: $MARLIN_DIR"
  echo "Indirmek icin: git clone --branch 1.1.9.1 --depth 1 https://github.com/MarlinFirmware/Marlin.git ~/Marlin"
  exit 1
fi

# Ilk calistirmada temiz orijinal yedek al
[[ -f "${CFG}.orig" ]]  || cp "$CFG" "${CFG}.orig"
[[ -f "${PINS}.orig" ]] || cp "$PINS" "${PINS}.orig"

python3 - "$CFG" "$PINS" "$INVERT_X" "$INVERT_Y" "$INVERT_Z" "$X_DIR" "$Y_DIR" "$Z_DIR" << 'PYEOF'
import re
import sys
from pathlib import Path

cfg_path = Path(sys.argv[1])
pins_path = Path(sys.argv[2])
inv_x, inv_y, inv_z = sys.argv[3], sys.argv[4], sys.argv[5]
x_dir, y_dir, z_dir = sys.argv[6], sys.argv[7], sys.argv[8]

def patch_define(text: str, name: str, value: str, allow_commented: bool = False, count: int = 1):
    if allow_commented:
        pattern = re.compile(
            rf"^([ \t]*)(?://[ \t]*)?#define[ \t]+{re.escape(name)}\b[^\n]*$",
            re.MULTILINE,
        )
    else:
        pattern = re.compile(
            rf"^([ \t]*)#define[ \t]+{re.escape(name)}\b[^\n]*$",
            re.MULTILINE,
        )
    replacement = (lambda m: f"{m.group(1)}#define {name} {value}") if value != "" else (lambda m: f"{m.group(1)}#define {name}")
    new_text, n = pattern.subn(replacement, text, count=count)
    status = "OK" if n > 0 else "UYARI: bulunamadi"
    shown = f"{name} {value}".strip()
    print(f"  [{status}] {shown}")
    return new_text, n

cfg = cfg_path.read_text(encoding="utf-8", errors="replace")
print("[*] Configuration.h yamalanıyor...")

cfg_updates = [
    ("BAUDRATE", "115200", False),
    ("MOTHERBOARD", "BOARD_RAMPS_14_EFB", False),
    ("CUSTOM_MACHINE_NAME", '"Rigid3D Zero2"', True),
    ("TEMP_SENSOR_0", "1", False),
    ("TEMP_SENSOR_BED", "1", False),
    ("EEPROM_SETTINGS", "", True),
    ("EEPROM_CHITCHAT", "", True),
    ("REPRAP_DISCOUNT_SMART_CONTROLLER", "", True),
    ("DEFAULT_AXIS_STEPS_PER_UNIT", "{ 100, 100, 400, 100 }", False),
    ("DEFAULT_MAX_FEEDRATE", "{ 100, 100, 3, 3 }", False),
    ("DEFAULT_MAX_ACCELERATION", "{ 1000, 1000, 100, 10000 }", False),
    ("DEFAULT_ACCELERATION", "1000", False),
    ("DEFAULT_RETRACT_ACCELERATION", "3000", False),
    ("DEFAULT_TRAVEL_ACCELERATION", "1000", False),
    ("DEFAULT_XJERK", "20.0", False),
    ("DEFAULT_YJERK", "20.0", False),
    ("DEFAULT_ZJERK", "0.4", False),
    ("DEFAULT_EJERK", "5.0", False),
    ("DEFAULT_Kp", "16.41", False),
    ("DEFAULT_Ki", "0.94", False),
    ("DEFAULT_Kd", "71.79", False),
    ("X_MIN_ENDSTOP_INVERTING", inv_x, False),
    ("Y_MIN_ENDSTOP_INVERTING", inv_y, False),
    ("Z_MIN_ENDSTOP_INVERTING", inv_z, False),
]

if x_dir in ("true", "false"):
    cfg_updates.append(("INVERT_X_DIR", x_dir, False))
if y_dir in ("true", "false"):
    cfg_updates.append(("INVERT_Y_DIR", y_dir, False))
if z_dir in ("true", "false"):
    cfg_updates.append(("INVERT_Z_DIR", z_dir, False))

warnings = 0
for name, val, allow_cmt in cfg_updates:
    cfg, n = patch_define(cfg, name, val, allow_commented=allow_cmt, count=1)
    if n == 0:
        warnings += 1

cfg_path.write_text(cfg, encoding="utf-8")

pins = pins_path.read_text(encoding="utf-8", errors="replace")
print("\n[*] pins_RAMPS.h yamalanıyor (Nozul=T2/15, Tabla=T1/14, Bos T0/13)...")
for name, val in [
    ("TEMP_0_PIN", "15   // T2 (Rigid3D Zero2 nozul)"),
    ("TEMP_1_PIN", "13   // Bos T0 (pin cakismasini onlemek icin)"),
    ("TEMP_BED_PIN", "14   // T1 (Rigid3D Zero2 tabla)"),
]:
    pins, n = patch_define(pins, name, val, allow_commented=False, count=1)
    if n == 0:
        warnings += 1

pins_path.write_text(pins, encoding="utf-8")

print(f"\n[*] Tamamlandi ({warnings} uyari).")
if warnings > 0:
    print("Uyari olan satirlari kontrol edin.")
PYEOF

echo ""
echo "[*] Dogrulama ozeti:"
grep -E "^[[:space:]]*#define[[:space:]]+(BAUDRATE|MOTHERBOARD|CUSTOM_MACHINE_NAME|TEMP_SENSOR_0|TEMP_SENSOR_BED|EEPROM_SETTINGS|REPRAP_DISCOUNT_SMART_CONTROLLER|DEFAULT_AXIS_STEPS_PER_UNIT|DEFAULT_MAX_FEEDRATE|DEFAULT_Kp|DEFAULT_Ki|DEFAULT_Kd|[XYZ]_MIN_ENDSTOP_INVERTING)\b" "$CFG" || true
grep -E "^[[:space:]]*#define[[:space:]]+(TEMP_0_PIN|TEMP_1_PIN|TEMP_BED_PIN)\b" "$PINS" || true

if [[ "$DO_COMPILE" == "1" ]]; then
  if ! command -v arduino-cli >/dev/null 2>&1; then
    echo ""
    echo "[UYARI] arduino-cli bulunamadi. Arduino IDE ile su dosyayi acip yukleyin:"
    echo "  $INO  (Kart: Arduino Mega or Mega 2560)"
    exit 0
  fi
  echo ""
  echo "[*] arduino-cli ile derleniyor..."
  arduino-cli compile --fqbn arduino:avr:mega "$MARLIN_DIR/Marlin"
  if [[ -n "$UPLOAD_PORT" ]]; then
    echo "[*] $UPLOAD_PORT uzerine yukleniyor..."
    arduino-cli upload -p "$UPLOAD_PORT" --fqbn arduino:avr:mega "$MARLIN_DIR/Marlin"
  fi
else
  echo ""
  echo "Sonraki adim:"
  echo "  Arduino IDE ile '$INO' acip Arduino Mega 2560'a yukleyin."
  echo "  (arduino-cli varsa: ./setup_marlin.sh --upload /dev/ttyACM0)"
fi
