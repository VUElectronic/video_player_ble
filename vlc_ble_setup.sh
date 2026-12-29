#!/usr/bin/env bash
set -Eeuo pipefail

# =========================================================
# Raspberry Pi VLC BLE Service Setup
# =========================================================

PLAYER_USER="vu"
PROJECT_DIR="/home/vu/vlc_ble"
VENV_DIR="$PROJECT_DIR/.venv"
REQ_FILE="$PROJECT_DIR/requirements.txt"
MAIN_FILE="$PROJECT_DIR/main.py"

SERVICE_NAME="vlc_ble"
SERVICE_FILE="/etc/systemd/system/${SERVICE_NAME}.service"

CONFIG_CHANGED=0

# =========================================================
# 1. Validate user and project
# =========================================================

if ! id "$PLAYER_USER" >/dev/null 2>&1; then
    printf 'Required player account does not exist: %s\n' "$PLAYER_USER" >&2
    exit 1
fi

if [[ ! -d "$PROJECT_DIR" ]]; then
    printf 'Project directory does not exist: %s\n' "$PROJECT_DIR" >&2
    exit 1
fi

if [[ ! -f "$MAIN_FILE" ]]; then
    printf 'Application file not found: %s\n' "$MAIN_FILE" >&2
    exit 1
fi

# Request sudo credentials
sudo -v

# =========================================================
# 2. Detect Raspberry Pi boot configuration
# =========================================================

if [[ -f /boot/firmware/config.txt ]]; then
    CONFIG_FILE="/boot/firmware/config.txt"
elif [[ -f /boot/config.txt ]]; then
    CONFIG_FILE="/boot/config.txt"
else
    printf 'Could not find Raspberry Pi boot config file.\n' >&2
    exit 1
fi

# =========================================================
# 3. Configure HDMI
# =========================================================

CONFIG_BEGIN="# BEGIN pi_video_looper_4k display settings"
CONFIG_END="# END pi_video_looper_4k display settings"

if ! sudo grep -Fqx "$CONFIG_BEGIN" "$CONFIG_FILE"; then

    echo "Adding HDMI configuration..."

    sudo tee -a "$CONFIG_FILE" >/dev/null <<'EOF'

# BEGIN pi_video_looper_4k display settings
hdmi_force_hotplug=1
hdmi_drive=2
hdmi_enable_4kp60=0
enable_tvout=0
disable_overscan=1
# END pi_video_looper_4k display settings
EOF

    CONFIG_CHANGED=1

else
    echo "HDMI configuration already exists."
fi

# =========================================================
# 4. Update system and install dependencies
# =========================================================

echo "Updating Raspberry Pi packages..."

sudo apt update

sudo apt install -y \
    vlc-bin \
    vlc-plugin-base \
    python3 \
    python3-venv \
    python3-pip \
    bluez \
    rfkill

# =========================================================
# 5. Enable Bluetooth
# =========================================================

echo "Configuring Bluetooth..."

sudo systemctl enable bluetooth.service
sudo rfkill unblock bluetooth

# =========================================================
# 6. Create Python virtual environment
# =========================================================

if [[ ! -d "$VENV_DIR" ]]; then
    echo "Creating Python virtual environment..."

    sudo -u "$PLAYER_USER" \
        python3 -m venv --system-site-packages "$VENV_DIR"
else
    echo "Virtual environment already exists."
fi

# =========================================================
# 7. Install Python dependencies
# =========================================================

echo "Upgrading pip..."

sudo -u "$PLAYER_USER" \
    "$VENV_DIR/bin/python3" -m pip install --upgrade pip

if [[ -f "$REQ_FILE" ]]; then
    echo "Installing Python requirements..."

    sudo -u "$PLAYER_USER" \
        "$VENV_DIR/bin/python3" -m pip install -r "$REQ_FILE"
else
    echo "Warning: requirements.txt not found."
fi

# =========================================================
# 8. Set project ownership
# =========================================================

echo "Setting project permissions..."

sudo chown -R "$PLAYER_USER":"$(id -gn "$PLAYER_USER")" "$PROJECT_DIR"

# =========================================================
# 9. Create systemd service
# =========================================================

echo "Installing systemd service..."

sudo tee "$SERVICE_FILE" >/dev/null <<'EOF'
[Unit]
Description=VLC BLE Service
After=bluetooth.service network.target
Wants=bluetooth.service

[Service]
Type=simple
User=vu
WorkingDirectory=/home/vu/vlc_ble

ExecStart=/home/vu/vlc_ble/.venv/bin/python3 /home/vu/vlc_ble/main.py

Restart=always
RestartSec=5

Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

# =========================================================
# 10. Enable service
# =========================================================

sudo systemctl daemon-reload
sudo systemctl enable "$SERVICE_NAME.service"

# =========================================================
# 11. Finish
# =========================================================

echo
echo "========================================"
echo " Raspberry Pi Setup Complete"
echo "========================================"
echo "Project: $PROJECT_DIR"
echo "Python:  $VENV_DIR/bin/python3"
echo "Service: $SERVICE_NAME"
echo

if [[ "$CONFIG_CHANGED" -eq 1 ]]; then
    echo "HDMI configuration changed."
    echo "Rebooting Raspberry Pi..."
    sudo reboot
else
    echo "Starting VLC BLE service..."
    sudo systemctl restart "$SERVICE_NAME.service"
    sudo systemctl status "$SERVICE_NAME.service" --no-pager || true
fi
