# Wireless joystick mouse

This project reads the photographed analog joystick through a CD74HC4067,
shows its position on the photographed 128x64 OLED, and sends the readings to a
Raspberry Pi over Wi-Fi. The Pi creates a standard Linux relative mouse, so the
stick moves the pointer and a press of the stick sends a left click.

## Wire it

Use 3.3 V only. The complete rendered drawing is in
[`wiring.png`](wiring.png); its WireViz source is [`wiring.yml`](wiring.yml).
This is a direct-wired build: make insulated solder splices instead of using a
breadboard. Use the labels printed beside the ESP header pins, not a diagram's
pin-number position.

Make one insulated splice containing ESP **3V3**, mux **VCC**, joystick **VCC**,
and OLED **VCC**. Make a second splice containing ESP **GND**, mux **GND**, mux
**EN**, joystick **GND**, and OLED **GND**.

1. ESP8266 **3V3** feeds the mux, joystick, OLED, and the 10 kOhm pull-up.
2. ESP8266 **GND** is common to the mux, joystick, OLED, mux **EN**, and the
   switch return.
3. Wire the mux select pins: S0-D5, S1-D6, S2-D7, S3-D0.
4. Wire mux **SIG** to ESP **A0**.
5. Wire joystick VRX to **C0**, VRY to **C1**, and SW directly to ESP **D4**.
   D4 uses the ESP8266's internal pull-up; the switch shorts D4 to GND when
   pressed.
7. Wire OLED SCL-D1 and SDA-D2. It uses I2C address `0x3C`.
8. Power the ESP8266 through USB. The Raspberry Pi has no GPIO wiring because
   the link is wireless.

| From | To |
| --- | --- |
| ESP 3V3 | mux VCC, joystick VCC, OLED VCC |
| ESP GND | mux GND, mux EN, joystick GND, OLED GND |
| ESP A0 | mux SIG |
| ESP D5 | mux S0 |
| ESP D6 | mux S1 |
| ESP D7 | mux S2 |
| ESP D0 | mux S3 |
| ESP D1 | OLED SCL |
| ESP D2 | OLED SDA |
| joystick VRX | mux C0 |
| joystick VRY | mux C1 |
| joystick SW | ESP D4 |

Do not move SW to the mux rails. Leave mux C2 unused. Do not connect 5 V to the
joystick or display. No external resistor is required.

## Flash the ESP8266

Keep the joystick centered during power-up. The first 32 samples calibrate its
center.

```bash
cd hardware/joystick-mouse/firmware
pio run
pio run --target upload
pio device monitor --baud 115200
```

If an untracked `src/wifi_secrets.h` file defines
`RIDGELINE_WIFI_STATION_SSID` and `RIDGELINE_WIFI_STATION_PASSWORD`, the ESP
joins that Wi-Fi network without blocking joystick or OLED operation. It keeps
trying automatically and displays `OFFLINE` while Wi-Fi is unavailable. If no
local header exists, the firmware hosts this fallback network:

- SSID: `Ridgeline-Joystick`
- Password: `wireless-mouse`

The receiver listens for UDP broadcasts on port 42100 on either network. In AP
mode, connect the Pi to that fallback network; the ESP address is
`192.168.4.1`.

## Install the Raspberry Pi mouse bridge

```bash
cd hardware/joystick-mouse/pi
sudo ./install.sh
sudo journalctl -u ridgeline-joystick -f
```

Once the service is running, a 3.3 V joystick movement should move the pointer
and pressing the stick should produce a left click. Run the service with
`--sensitivity` in `joystick_mouse.service` if pointer speed needs adjustment;
the default is `0.012` with gentle analog acceleration for precise control.

## Packet behavior

The ESP samples at 200 Hz and refreshes the OLED at about 60 Hz. It filters the
joystick with minimal latency, removes a 24-count dead zone, and
broadcasts 12-byte CRC-protected packets at a fixed 100 Hz. Radio transmission
is
rate-limited independently so it cannot interrupt display motion. The Pi uses
acceleration and immediate integer event rounding for responsive movement. It rejects malformed packets
and releases the mouse button if packets stop for 350 ms. The OLED maps raw joystick position directly to the screen and displays a small
Between ESP packets, the Pi interpolates the held velocity at 125 Hz so pointer
motion remains continuous. Adaptive neutral calibration runs only inside the
dead zone, preventing center drift without slowing intentional movement. The OLED maps raw joystick position directly to the screen and displays a small
pulsing edge indicator at the physical limit. ADC extremes do not reset
calibration, so the crosshair never requires recentering to resume.
