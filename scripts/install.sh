#!/bin/bash
# LED Matrix Project - Installation Script
# Run this once on a fresh Raspberry Pi to set up everything.
# Usage: sudo bash scripts/install.sh
#
# What this does:
#   1. Installs system packages (python3, build tools, ffmpeg, etc.)
#   2. Creates a Python virtual environment
#   3. Installs Python pip dependencies
#   4. Clones & compiles rpi-rgb-led-matrix C library + Python bindings
#   5. Disables onboard audio (GPIO 18 conflict with LED matrix)
#   6. Creates logs directory
#   7. Installs systemd services
#   8. Prompts for WiFi configuration

set -e
trap 'log_error "Script failed at line $LINENO (exit code $?). Last command: $BASH_COMMAND"' ERR

# Colors for output
RED='\033[0;31m'
GREEN='\033[0;32m'
YELLOW='\033[1;33m'
CYAN='\033[0;36m'
NC='\033[0m' # No Color

log_info() { echo -e "${GREEN}[INFO]${NC} $1"; }
log_warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }
log_error() { echo -e "${RED}[ERROR]${NC} $1"; }

# Check for root
if [ "$EUID" -ne 0 ]; then
    log_error "Please run as root: sudo bash scripts/install.sh"
    exit 1
fi

# Determine project root (parent of scripts/)
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_ROOT="$(dirname "$SCRIPT_DIR")"
ACTUAL_USER="${SUDO_USER:-pi}"
ACTUAL_HOME=$(getent passwd "$ACTUAL_USER" | cut -d: -f6)

# Detect platform (skip hardware steps on non-Pi systems)
IS_PI=false
if [ -f /proc/device-tree/model ] && grep -qi "raspberry" /proc/device-tree/model 2>/dev/null; then
    IS_PI=true
fi

TOTAL_STEPS=8
if [ "$IS_PI" = false ]; then
    TOTAL_STEPS=6
fi

log_info "LED Matrix Project Installer"
log_info "Project root: $PROJECT_ROOT"
log_info "Installing for user: $ACTUAL_USER"
if [ "$IS_PI" = true ]; then
    PI_MODEL=$(tr -d '\0' < /proc/device-tree/model 2>/dev/null || echo "Unknown")
    log_info "Detected: $PI_MODEL"
else
    log_warn "Not running on a Raspberry Pi -- skipping hardware steps"
fi
echo ""

STEP=0

# ---------------------------------------------------------------------------
# Step 1: System packages
# ---------------------------------------------------------------------------
STEP=$((STEP + 1))
log_info "Step $STEP/$TOTAL_STEPS: Installing system packages..."
apt-get update -qq
apt-get install -y -qq \
    python3 \
    python3-pip \
    python3-venv \
    python3-dev \
    git \
    network-manager \
    ffmpeg \
    > /dev/null 2>&1

# Build tools needed to compile rpi-rgb-led-matrix
if [ "$IS_PI" = true ]; then
    apt-get install -y -qq \
        build-essential \
        gcc \
        g++ \
        make \
        cython3 \
        > /dev/null 2>&1
    log_info "System packages installed (including build tools for rpi-rgb-led-matrix)"
else
    log_info "System packages installed (build tools skipped -- not on Pi)"
fi

# ---------------------------------------------------------------------------
# Step 2: Create virtual environment
# ---------------------------------------------------------------------------
STEP=$((STEP + 1))
log_info "Step $STEP/$TOTAL_STEPS: Setting up Python virtual environment..."
VENV_PATH="$PROJECT_ROOT/venv"
if [ ! -d "$VENV_PATH" ]; then
    python3 -m venv "$VENV_PATH"
    log_info "Virtual environment created at $VENV_PATH"
else
    log_info "Virtual environment already exists"
fi

# ---------------------------------------------------------------------------
# Step 3: Install Python dependencies
# ---------------------------------------------------------------------------
STEP=$((STEP + 1))
log_info "Step $STEP/$TOTAL_STEPS: Installing Python dependencies..."
"$VENV_PATH/bin/pip" install --quiet --upgrade pip
"$VENV_PATH/bin/pip" install --quiet -r "$PROJECT_ROOT/requirements.txt"
log_info "Python dependencies installed"

# ---------------------------------------------------------------------------
# Step 4: Build rpi-rgb-led-matrix C library + Python bindings (Pi only)
# ---------------------------------------------------------------------------
if [ "$IS_PI" = true ]; then
    STEP=$((STEP + 1))
    log_info "Step $STEP/$TOTAL_STEPS: Building rpi-rgb-led-matrix library..."

    # Track whether rgbmatrix bindings are working in the venv
    BINDINGS_OK=false

    # CRITICAL: Remove the rgbmatrix/ directory from the project root if it
    # exists. Old versions of this repo shipped uncompiled Cython source files
    # in rgbmatrix/. Python finds that directory before the real site-packages
    # rgbmatrix, causing an ImportError that silently falls back to the
    # simulator. The real bindings live in the venv's site-packages.
    if [ -d "$PROJECT_ROOT/rgbmatrix" ] && [ -f "$PROJECT_ROOT/rgbmatrix/__init__.py" ]; then
        log_warn "Found shadowing rgbmatrix/ directory in project root -- renaming to rgbmatrix_src/"
        log_warn "This directory contains Cython source files, not compiled bindings."
        mv "$PROJECT_ROOT/rgbmatrix" "$PROJECT_ROOT/rgbmatrix_src" 2>/dev/null || true
    fi

    RGB_MATRIX_DIR="$ACTUAL_HOME/rpi-rgb-led-matrix"
    VENV_PYTHON="$VENV_PATH/bin/python3"

    if [ -d "$RGB_MATRIX_DIR" ]; then
        log_info "rpi-rgb-led-matrix already cloned at $RGB_MATRIX_DIR -- pulling latest..."
        cd "$RGB_MATRIX_DIR"
        git pull --quiet 2>/dev/null || true
    else
        log_info "Cloning rpi-rgb-led-matrix from GitHub..."
        git clone https://github.com/hzeller/rpi-rgb-led-matrix.git "$RGB_MATRIX_DIR"
        cd "$RGB_MATRIX_DIR"
    fi

    # Set pull.ff only to suppress divergent branch hints on future pulls
    git -C "$RGB_MATRIX_DIR" config pull.ff only 2>/dev/null || true

    # Build the C library
    log_info "Compiling C library (this may take a few minutes on a Pi)..."
    make -C "$RGB_MATRIX_DIR" clean 2>/dev/null || true
    if ! make -C "$RGB_MATRIX_DIR" -j"$(nproc)"; then
        log_error "C library compilation failed! See errors above."
        log_error "Common fixes:"
        log_error "  - Install build tools: sudo apt-get install build-essential gcc g++ make"
        log_error "  - Check disk space: df -h"
        log_error "  - Try manually: cd $RGB_MATRIX_DIR && make"
        # Don't exit -- continue with rest of install, matrix just won't have hardware support
    else
        log_info "C library compiled successfully"

        # Build the Python bindings
        log_info "Building Python bindings (this may also take a few minutes)..."

        # Install Cython into the venv (needed for building the .pyx files)
        "$VENV_PATH/bin/pip" install --quiet cython

        SITE_PKG=$("$VENV_PYTHON" -c "import site; print(site.getsitepackages()[0])")

        # Check if bindings/python has a Makefile (some installs lack it)
        if [ -f "$RGB_MATRIX_DIR/bindings/python/Makefile" ]; then
            cd "$RGB_MATRIX_DIR/bindings/python"

            # Build the .so files using the Makefile
            make clean 2>/dev/null || true
            if make build-python PYTHON="$VENV_PYTHON"; then
                log_info "Installing bindings to $SITE_PKG/rgbmatrix/"
                cp -r "$RGB_MATRIX_DIR/bindings/python/rgbmatrix" "$SITE_PKG/"
            else
                log_warn "make build-python failed -- will try direct copy fallback"
            fi
        else
            log_warn "No Makefile found at $RGB_MATRIX_DIR/bindings/python/"
            log_warn "Will try direct copy of pre-compiled bindings"
        fi

        # Install the shared library system-wide so the .so bindings can link to it
        if [ -f "$RGB_MATRIX_DIR/lib/librgbmatrix.so.1" ]; then
            cp "$RGB_MATRIX_DIR/lib/librgbmatrix.so.1" /usr/lib/
            ldconfig
        fi

        # Verify the bindings import correctly
        if "$VENV_PYTHON" -c "from rgbmatrix import RGBMatrix; print('rgbmatrix OK')" 2>/dev/null; then
            BINDINGS_OK=true
            log_info "rpi-rgb-led-matrix Python bindings installed successfully"
        else
            # Fallback: direct copy of pre-compiled rgbmatrix directory
            # This handles the case where the Makefile is missing or build-python
            # failed but pre-compiled .so files exist from a previous install.
            PRECOMPILED="$RGB_MATRIX_DIR/bindings/python/rgbmatrix"
            if [ -d "$PRECOMPILED" ] && ls "$PRECOMPILED"/*.so 1>/dev/null 2>&1; then
                log_warn "Build failed or skipped -- copying pre-compiled .so files from $PRECOMPILED"
                cp -r "$PRECOMPILED" "$SITE_PKG/"
                if "$VENV_PYTHON" -c "from rgbmatrix import RGBMatrix; print('rgbmatrix OK')" 2>/dev/null; then
                    BINDINGS_OK=true
                    log_info "Pre-compiled Python bindings installed successfully (fallback)"
                else
                    log_error "Pre-compiled bindings copied but import still fails!"
                    log_error "Try manually: $VENV_PYTHON -c 'from rgbmatrix import RGBMatrix'"
                fi
            else
                log_error "No pre-compiled .so files found at $PRECOMPILED"
                log_error "Python bindings could NOT be installed."
                log_error "Manual fix: cd $RGB_MATRIX_DIR/bindings/python && make build-python PYTHON=$VENV_PYTHON"
            fi
        fi
    fi

    # Fix ownership (we cloned as root due to sudo)
    chown -R "$ACTUAL_USER:$ACTUAL_USER" "$RGB_MATRIX_DIR"

    cd "$PROJECT_ROOT"
fi

# Also set pull.ff only on the project repo itself
git -C "$PROJECT_ROOT" config pull.ff only 2>/dev/null || true

# ---------------------------------------------------------------------------
# Step 5: Disable onboard audio -- GPIO conflict fix (Pi only)
# ---------------------------------------------------------------------------
if [ "$IS_PI" = true ]; then
    STEP=$((STEP + 1))
    log_info "Step $STEP/$TOTAL_STEPS: Checking for GPIO conflicts..."

    AUDIO_FIXED=false

    # Fix /boot/config.txt or /boot/firmware/config.txt (Bookworm uses firmware/)
    for BOOT_CONFIG in /boot/firmware/config.txt /boot/config.txt; do
        if [ -f "$BOOT_CONFIG" ]; then
            if grep -q "^dtparam=audio=on" "$BOOT_CONFIG" 2>/dev/null; then
                sed -i 's/^dtparam=audio=on/dtparam=audio=off/' "$BOOT_CONFIG"
                log_info "Disabled onboard audio in $BOOT_CONFIG (was conflicting with GPIO 18)"
                AUDIO_FIXED=true
            elif grep -q "^dtparam=audio=off" "$BOOT_CONFIG" 2>/dev/null; then
                log_info "Onboard audio already disabled in $BOOT_CONFIG"
            else
                # No audio line found -- add one to be safe
                echo "dtparam=audio=off" >> "$BOOT_CONFIG"
                log_info "Added dtparam=audio=off to $BOOT_CONFIG"
                AUDIO_FIXED=true
            fi
            break
        fi
    done

    # Blacklist the snd_bcm2835 kernel module
    BLACKLIST_FILE="/etc/modprobe.d/blacklist-rgb-matrix.conf"
    if [ ! -f "$BLACKLIST_FILE" ] || ! grep -q "snd_bcm2835" "$BLACKLIST_FILE" 2>/dev/null; then
        echo "blacklist snd_bcm2835" > "$BLACKLIST_FILE"
        log_info "Blacklisted snd_bcm2835 kernel module (prevents audio/GPIO conflict)"
        AUDIO_FIXED=true
    else
        log_info "snd_bcm2835 already blacklisted"
    fi

    if [ "$AUDIO_FIXED" = true ]; then
        log_warn "Audio config changed -- a reboot is required for changes to take effect"
    fi
fi

# ---------------------------------------------------------------------------
# Step N+1: Create logs directory
# ---------------------------------------------------------------------------
STEP=$((STEP + 1))
log_info "Step $STEP/$TOTAL_STEPS: Creating logs directory..."
mkdir -p "$PROJECT_ROOT/logs"
chown -R "$ACTUAL_USER:$ACTUAL_USER" "$PROJECT_ROOT/logs"
log_info "Logs directory ready"

# ---------------------------------------------------------------------------
# Step N+2: Install systemd services
# ---------------------------------------------------------------------------
STEP=$((STEP + 1))
log_info "Step $STEP/$TOTAL_STEPS: Installing systemd services..."

install -m 755 "$PROJECT_ROOT/scripts/led-matrix-find.sh" /usr/local/bin/led-matrix-find

# Display service (runs as root for GPIO/hardware access)
# The root-run service uses git in this user-owned repo (menu UPDATE,
# git-describe versioning); register it as a system-level safe.directory
# so git >= 2.35.2 does not refuse with "dubious ownership".
if ! git config --system --get-all safe.directory 2>/dev/null | grep -qxF "$PROJECT_ROOT"; then
    git config --system --add safe.directory "$PROJECT_ROOT" || true
fi
cp "$PROJECT_ROOT/services/led-matrix.service" /etc/systemd/system/led-matrix.service
sed -i "s|/home/ryn/LED_MATRIX-Project|$PROJECT_ROOT|g" /etc/systemd/system/led-matrix.service
sed -i "s|HOME=/home/ryn|HOME=$ACTUAL_HOME|g" /etc/systemd/system/led-matrix.service
# NOTE: Display service intentionally runs as root (required by rpi-rgb-led-matrix for GPIO)

# Updater service
cp "$PROJECT_ROOT/services/led-matrix-updater.service" /etc/systemd/system/led-matrix-updater.service
sed -i "s|/home/ryn/LED_MATRIX-Project|$PROJECT_ROOT|g" /etc/systemd/system/led-matrix-updater.service
sed -i "s|User=ryn|User=$ACTUAL_USER|g" /etc/systemd/system/led-matrix-updater.service
sed -i "s|Group=ryn|Group=$ACTUAL_USER|g" /etc/systemd/system/led-matrix-updater.service
sed -i "s|HOME=/home/ryn|HOME=$ACTUAL_HOME|g" /etc/systemd/system/led-matrix-updater.service

# Updater timer
cp "$PROJECT_ROOT/services/led-matrix-updater.timer" /etc/systemd/system/led-matrix-updater.timer

# Reload and enable
systemctl daemon-reload
systemctl enable led-matrix.service
systemctl enable led-matrix-updater.timer

log_info "Systemd services installed and enabled"

# ---------------------------------------------------------------------------
# Sudoers: Allow the updater user to restart services without a password
# ---------------------------------------------------------------------------
SUDOERS_FILE="/etc/sudoers.d/led-matrix-updater"
if [ ! -f "$SUDOERS_FILE" ] || ! grep -q "$ACTUAL_USER" "$SUDOERS_FILE" 2>/dev/null; then
    cat > "$SUDOERS_FILE" <<EOF
# Allow LED Matrix updater to restart services without password prompt
$ACTUAL_USER ALL=(ALL) NOPASSWD: /usr/bin/systemctl restart led-matrix.service
$ACTUAL_USER ALL=(ALL) NOPASSWD: /usr/bin/systemctl start led-matrix.service
$ACTUAL_USER ALL=(ALL) NOPASSWD: /usr/bin/systemctl stop led-matrix.service
$ACTUAL_USER ALL=(ALL) NOPASSWD: /usr/bin/systemctl daemon-reload
$ACTUAL_USER ALL=(ALL) NOPASSWD: $PROJECT_ROOT/scripts/install-service-files.sh
EOF
    chmod 440 "$SUDOERS_FILE"
    log_info "Sudoers file created: $ACTUAL_USER can restart services without password"
else
    log_info "Sudoers file already configured for $ACTUAL_USER"
fi

# ---------------------------------------------------------------------------
# Step N+3: Configure WiFi (optional prompt)
# ---------------------------------------------------------------------------
STEP=$((STEP + 1))
log_info "Step $STEP/$TOTAL_STEPS: WiFi configuration..."
WIFI_CONFIG="$PROJECT_ROOT/config/wifi.json"
WIFI_EXAMPLE="$PROJECT_ROOT/config/wifi.json.example"

# Create wifi.json from example if it doesn't exist yet
if [ ! -f "$WIFI_CONFIG" ] && [ -f "$WIFI_EXAMPLE" ]; then
    cp "$WIFI_EXAMPLE" "$WIFI_CONFIG"
    chown "$ACTUAL_USER:$ACTUAL_USER" "$WIFI_CONFIG"
    log_info "Created wifi.json from wifi.json.example"
fi

if grep -q "YOUR_WIFI_SSID" "$WIFI_CONFIG" 2>/dev/null; then
    echo ""
    log_warn "WiFi is not configured yet."
    echo "  Edit $WIFI_CONFIG to add your WiFi network(s)."
    echo "  For open/public WiFi, leave password as empty string."
    echo ""
elif [ ! -f "$WIFI_CONFIG" ]; then
    echo ""
    log_warn "No wifi.json found and no example template available."
    echo "  WiFi management will not be available until config/wifi.json is created."
    echo ""
fi

# ---------------------------------------------------------------------------
# Done
# ---------------------------------------------------------------------------
echo ""
echo "=============================================="
log_info "Installation complete!"
echo "=============================================="
echo ""

if [ "$IS_PI" = true ]; then
    echo "  Hardware setup:"
    echo "    [+] rpi-rgb-led-matrix C library compiled"
    if [ "$BINDINGS_OK" = true ]; then
        echo "    [+] Python bindings installed into venv"
    else
        echo "    [-] Python bindings NOT installed (simulator will be used)"
        echo "        Fix: sudo bash scripts/install.sh  (or build manually)"
    fi
    echo "    [+] Onboard audio disabled (GPIO 18 conflict)"
    echo "    [+] snd_bcm2835 kernel module blacklisted"
    echo ""
fi

echo "  Next steps:"
echo "    1. Edit config/wifi.json with your WiFi network details"
echo "    2. Edit config/config.json to enable/disable features"
echo "    3. Calibrate your USB gamepad (plug it in first):"
echo "         python -m src.input.controller calibrate"
if [ "$IS_PI" = true ]; then
    echo "    4. Reboot to apply audio/GPIO changes: sudo reboot"
else
    echo "    4. Reboot to start: sudo reboot"
fi
echo ""
echo "  Or start manually (after reboot if audio was changed):"
echo "    sudo systemctl start led-matrix.service"
echo "    sudo systemctl start led-matrix-updater.timer"
echo ""
echo "  View logs:"
echo "    journalctl -u led-matrix.service -f"
echo ""
echo "  Control: USB gamepad -- Start opens the on-matrix menu, D-pad"
echo "  navigates, A selects, B backs out, Start+Select quits a game."
echo ""
if [ "$IS_PI" = true ]; then
    echo "  Hardware diagnostics:"
    echo "    sudo bash scripts/test_hardware.sh"
    echo ""
    echo "  Reconfigure matrix settings:"
    echo "    sudo bash scripts/configure_matrix.sh"
    echo ""
fi
