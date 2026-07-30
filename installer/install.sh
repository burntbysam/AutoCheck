#!/usr/bin/env bash
# AutoCheck installer for Linux / macOS.
#
# Brings in every prerequisite and leaves a desktop shortcut:
#   1. Python 3.11+ with Tkinter   (checked; install hint if missing)
#   2. Tesseract OCR               (apt / dnf / brew)
#   3. The autocheck package       (into a private venv)
#   4. Desktop shortcut            (.desktop entry, or an .app-style launcher)
#
# Usage:  ./install.sh            (or:  bash install.sh --no-shortcut)

set -euo pipefail

REPO_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
INSTALL_DIR="${AUTOCHECK_HOME:-$HOME/.local/share/autocheck}"
VENV_DIR="$INSTALL_DIR/venv"
NO_SHORTCUT=0
[[ "${1:-}" == "--no-shortcut" ]] && NO_SHORTCUT=1

step() { printf '\n==> %s\n' "$1"; }
ok()   { printf '    \033[32m%s\033[0m\n' "$1"; }
warn() { printf '    \033[33m%s\033[0m\n' "$1"; }

echo "======================================================"
echo " AutoCheck installer"
echo " Checks AutoCAD drawings for BOM / title-block errors."
echo "======================================================"

# --------------------------------------------------------------------------- #
# 1. Python 3.11+ with Tkinter
# --------------------------------------------------------------------------- #
step "Checking for Python 3.11 or newer (with Tkinter)"
PY=""
for c in python3.13 python3.12 python3.11 python3; do
    if command -v "$c" >/dev/null 2>&1; then
        if "$c" -c 'import sys; sys.exit(0 if sys.version_info[:2] >= (3,11) else 1)' 2>/dev/null; then
            if "$c" -c 'import tkinter' 2>/dev/null; then PY="$c"; break; fi
            [[ -z "$PY" ]] && PY_NOTK="$c"
        fi
    fi
done

if [[ -z "$PY" ]]; then
    if [[ -n "${PY_NOTK:-}" ]]; then
        warn "Found ${PY_NOTK} but it has no Tkinter, which the AutoCheck window needs."
        if command -v apt-get >/dev/null 2>&1; then
            warn "Installing python3-tk..."
            sudo apt-get update -qq && sudo apt-get install -y python3-tk
        elif command -v dnf >/dev/null 2>&1; then
            sudo dnf install -y python3-tkinter
        elif command -v brew >/dev/null 2>&1; then
            brew install python-tk
        fi
        "$PY_NOTK" -c 'import tkinter' 2>/dev/null && PY="$PY_NOTK"
    fi
fi

if [[ -z "$PY" ]]; then
    echo "ERROR: Python 3.11+ with Tkinter is required."
    echo "  Debian/Ubuntu: sudo apt-get install python3 python3-venv python3-tk"
    echo "  Fedora:        sudo dnf install python3 python3-tkinter"
    echo "  macOS:         brew install python python-tk"
    exit 1
fi
ok "Using Python: $("$PY" -c 'import sys; print(sys.executable)')"

# --------------------------------------------------------------------------- #
# 2. Tesseract OCR
# --------------------------------------------------------------------------- #
step "Checking for Tesseract OCR"
if command -v tesseract >/dev/null 2>&1; then
    ok "Tesseract OCR found: $(tesseract --version 2>&1 | head -1)"
else
    warn "Tesseract not found. Installing..."
    if command -v apt-get >/dev/null 2>&1; then
        sudo apt-get update -qq && sudo apt-get install -y tesseract-ocr
    elif command -v dnf >/dev/null 2>&1; then
        sudo dnf install -y tesseract
    elif command -v brew >/dev/null 2>&1; then
        brew install tesseract
    fi
    if command -v tesseract >/dev/null 2>&1; then
        ok "Tesseract OCR installed."
    else
        # Not fatal, but these are exactly the drawings that hide errors.
        warn "Tesseract OCR could NOT be installed."
        warn "AutoCheck will still run, but drawings whose text is drawn as line"
        warn "geometry cannot be read; those sheets come back as NEEDS REVIEW."
    fi
fi

# --------------------------------------------------------------------------- #
# 3. AutoCheck itself
# --------------------------------------------------------------------------- #
step "Installing AutoCheck into $INSTALL_DIR"
mkdir -p "$INSTALL_DIR"
[[ -d "$VENV_DIR" ]] || "$PY" -m venv "$VENV_DIR"
"$VENV_DIR/bin/python" -m pip install --upgrade pip --quiet
"$VENV_DIR/bin/python" -m pip install --upgrade "$REPO_ROOT" --quiet
ok "AutoCheck installed."

mkdir -p "$INSTALL_DIR/jobs"
cp -f "$REPO_ROOT"/corpus/job*.yaml "$INSTALL_DIR/jobs/" 2>/dev/null || true
ok "Sample job file(s) copied to $INSTALL_DIR/jobs"

cp -f "$REPO_ROOT/installer/autocheck.png" "$INSTALL_DIR/autocheck.png" 2>/dev/null || true

# Smoke test: if the rules cannot load, the install is not usable.
"$VENV_DIR/bin/python" -m autocheck.cli rules test

# Convenience symlink so `autocheck` works from a terminal too.
mkdir -p "$HOME/.local/bin"
ln -sf "$VENV_DIR/bin/autocheck" "$HOME/.local/bin/autocheck"

# --------------------------------------------------------------------------- #
# 4. Desktop shortcut
# --------------------------------------------------------------------------- #
if [[ "$NO_SHORTCUT" -eq 0 ]]; then
    step "Creating the desktop shortcut"
    DESKTOP="$(xdg-user-dir DESKTOP 2>/dev/null || echo "$HOME/Desktop")"
    mkdir -p "$DESKTOP"
    LAUNCHER="$DESKTOP/AutoCheck.desktop"
    cat > "$LAUNCHER" <<EOF
[Desktop Entry]
Type=Application
Name=AutoCheck
Comment=Check AutoCAD drawings for BOM and title-block errors
Exec=$VENV_DIR/bin/autocheck-gui
Icon=$INSTALL_DIR/autocheck.png
Terminal=false
Categories=Office;Engineering;
EOF
    chmod +x "$LAUNCHER"
    # Mark trusted so GNOME does not show "Untrusted application launcher".
    gio set "$LAUNCHER" metadata::trusted true 2>/dev/null || true
    # Also register it in the application menu.
    mkdir -p "$HOME/.local/share/applications"
    cp -f "$LAUNCHER" "$HOME/.local/share/applications/autocheck.desktop"
    update-desktop-database "$HOME/.local/share/applications" 2>/dev/null || true
    ok "Shortcut created: $LAUNCHER"
fi

echo
echo -e "\033[32m======================================================\033[0m"
echo -e "\033[32m Done. Open AutoCheck from your desktop to start.\033[0m"
echo -e "\033[32m======================================================\033[0m"
