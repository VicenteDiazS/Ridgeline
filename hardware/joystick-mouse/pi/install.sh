#!/usr/bin/env bash
set -euo pipefail

if [[ ${EUID} -ne 0 ]]; then
  echo "Run this installer as root: sudo $0" >&2
  exit 1
fi

install -d /usr/local/lib/ridgeline-joystick
install -m 0755 joystick_mouse.py /usr/local/lib/ridgeline-joystick/joystick_mouse.py
install -m 0644 joystick_mouse.service /etc/systemd/system/ridgeline-joystick.service
printf '%s\n' uinput > /etc/modules-load.d/ridgeline-uinput.conf
modprobe uinput
systemctl daemon-reload
systemctl enable --now ridgeline-joystick.service
systemctl --no-pager --full status ridgeline-joystick.service
