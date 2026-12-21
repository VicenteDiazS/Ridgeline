# Ridgeline OBD-II bridge

This bridge lets the Raspberry Pi issue read-only OBD-II requests through an
ESP8266 NodeMCU and the photographed Waveshare RS485/CAN HAT (B). The Pi talks to
the ESP8266 over Wi-Fi. The ESP talks to the HAT's MCP2515
over 3.3 V SPI and the HAT talks to the truck over high-speed CAN at 500 kbit/s.
The ESP and Pi communicate over the existing Wi-Fi network. USB is used only
for ESP power and firmware updates; diagnostic commands do not use USB serial.

The truck's diagnostic connector is **CAN**, not RS485. Do not connect the OBD
wires to the green `A B G` RS485 terminals or either RS485 channel. Use only the
terminal marked `H L G CAN_0`.

## Safety

- Work with the ignition off, the key outside the truck, and the OBD plug
  disconnected while making changes.
- Confirm every pigtail pin with a continuity meter. Connector wire colors can
  vary; the pin number is authoritative.
- Power the ESP/HAT from the Pi USB port. Do not connect OBD pin 16 (switched
  battery) to this circuit. USB supplies power only; diagnostic commands use
  Wi-Fi.
- Do not connect 12 V to the ESP or any 3.3 V ESP pin.
- Preserve the CAN ground reference by connecting HAT `CAN_0 G` to OBD pin 5.
- The firmware accepts only read-only modes `01` (live data), `03` (stored
  DTCs), and `09` (vehicle information). It cannot clear DTCs or run actuator
  tests.
- Disconnect the adapter before service work, module programming, or battery
  charging.

## Wiring

Use the labels printed beside the board's pins, not physical pin positions in a
diagram. The HAT's `*_0` SPI lines are its CAN/MCP2515 SPI0 channel.

### ESP8266 to Waveshare HAT

The HAT remains on its own board; no Raspberry Pi GPIO header is used.

| ESP8266 NodeMCU | Waveshare RS485/CAN HAT (B) | Notes |
| --- | --- | --- |
| `D5` / GPIO14 | `SCLK_0` | SPI clock |
| `D6` / GPIO12 | `MISO_0` | MCP2515 to ESP |
| `D7` / GPIO13 | `MOSI_0` | ESP to MCP2515 |
| `D8` / GPIO15 | `CE_0` | MCP2515 chip select |
| `GND` | `GND` | Common logic ground |
| `Vin` | `5V` | 5 V from ESP's USB regulator/port |

Do not use `CE_1`, `SCLK_1`, `MOSI_1`, or `MISO_1`; those lines are the RS485
interface. The MCP2515 is polled, so `INT_0` is intentionally left disconnected.
`D8` must not be hard-pulled high or low because GPIO15 is an ESP8266 boot
strap pin; the HAT's normal chip-select pull-up is sufficient.

### HAT to OBD-II

Use the three-position terminal on the HAT marked `H L G CAN_0`.

| HAT terminal | OBD-II pin | Purpose |
| --- | --- | --- |
| `H` | 6 | CAN high |
| `L` | 14 | CAN low |
| `G` | 5 | Signal ground |

Leave the following OBD-II pigtail wires unused and individually insulated:

- Pin 4: chassis ground (do not use as signal ground for this build)
- Pin 16: unswitched 12 V battery (do not connect)
- All other OBD-II pins

### Verify before powering the truck side

1. Keep the connector unplugged and the ignition off.
2. Meter the pigtail and write the actual wire color beside each OBD pin.
3. Confirm pin 6 goes only to HAT `CAN_0 H`, pin 14 only to `L`, and pin 5
   only to `G`.
4. Confirm there is no continuity between OBD pin 6 or 14 and board logic
   ground.
5. Confirm the ESP `3V3` pin is not connected to 5 V or 12 V.
6. Power the ESP from the Pi, then run `Q 01 00` with the truck side still
   disconnected; the expected result is `ERR timeout`, not a power/reset fault.
7. Plug the OBD connector in, turn the ignition on, and query a safe live PID.

## Flash and test

PlatformIO builds the firmware for the NodeMCU ESP8266:

```bash
cd hardware/OBD2/firmware
pio run
pio run --target upload --upload-port /dev/serial/by-id/usb-Silicon_Labs_CP2102_USB_to_UART_Bridge_Controller_0001-if00-port0
```

On the Pi:

```bash
cd hardware/OBD2/pi
python3 -m unittest -v
python3 obd2_wifi.py --json 01 0C
```

The ESP joins the same configured Wi-Fi network as the Pi. The client
broadcasts a small UDP discovery packet and connects to the responding ESP over
TCP port 42102, so its address does not need to be configured. To bypass
discovery, specify `--host <ESP-IP>`.

The default request is mode `01`, PID `0C`, so running
`python3 obd2_wifi.py` asks for engine RPM. A response such as
`41 0C 12 34` means 1165 RPM using the SAE formula
`((A * 256) + B) / 4`.

## Home screen telemetry

The Pi's OBD-II telemetry service polls the wireless bridge and exposes a
read-only JSON endpoint on port `42104`. The Ridgeline home screen automatically
displays RPM, speed, coolant temperature, throttle, fuel level, battery voltage,
and check-engine status.

RPM, vehicle speed, and throttle are sampled continuously as the gauge stream,
typically four to five times per second. The browser requests that stream every
150 ms. Slow and optional sensors are polled in the background, with unsupported
PIDs retried at a five-minute interval so they do not interrupt gauge updates.

The live-data page also reports the standard PID values advertised by the
truck's ECU:

- calculated and absolute engine load;
- short and long fuel trims for both banks, including secondary O2 trims;
- ignition timing, commanded air/fuel equivalence, and fuel-system state;
- manifold, barometric, fuel-rail, and EVAP vapor pressure;
- accelerator pedal positions and secondary throttle command;
- oxygen-sensor locations, O2 voltage, and wideband equivalence/voltage;
- EGR command/error and EVAP purge command;
- catalyst temperatures for both banks;
- engine run time, warm-up cycles, distance since codes, and distance with MIL;
- OBD compliance and readiness-monitor status records;
- PCM calibration ID and calibration verification number.

The local workshop manual confirms Honda HDS-specific data such as `ECT SENSOR 1`
and `ECT SENSOR 2`, but this ECU does not advertise the corresponding standard
OBD coolant PIDs. They therefore remain unavailable through the current
read-only OBD command set. Passive CAN traffic is observed on the verified
Honda F-CAN bus, including the manual's `ENG_17C` engine frame, but Honda/HDS
payloads are not assigned meanings unless their byte encoding is verified.

Install and start the user service:

```bash
mkdir -p ~/.config/systemd/user
cp hardware/OBD2/pi/ridgeline-obd2.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now ridgeline-obd2.service
curl http://127.0.0.1:42104/api/obd
```

The truck uses 29-bit extended ISO-TP addressing, so the firmware first tries
the 11-bit OBD-II request IDs and then requests `0x18DB33F1`. Extended
responses are reassembled for multi-frame data such as the VIN.

The public GitHub Pages site cannot access a Pi-local HTTP endpoint when loaded
as HTTPS. Live telemetry is therefore intended for the Pi-hosted local app;
the card shows a clear waiting state everywhere else.

Other read-only examples:

```bash
python3 obd2_wifi.py 01 00  # supported PID bitmap
python3 obd2_wifi.py 01 05  # coolant temperature
python3 obd2_wifi.py 01 0D  # vehicle speed
python3 obd2_wifi.py 03     # stored diagnostic trouble codes
python3 obd2_wifi.py 09 02  # VIN request
```

Some mode `09` responses contain more than one ISO-TP frame; the firmware
automatically sends the OBD flow-control frame and reassembles consecutive
frames.

## Wireless protocol

The application protocol is the same line-oriented ASCII protocol over
either Wi-Fi TCP or USB serial. Wi-Fi TCP listens on port 42102 and discovery
uses UDP port 42103:

| Request | Success response |
| --- | --- |
| `PING` | `PONG RIDGELINE-OBD2` |
| `STATUS` | `OK can=ready` |
| `Q 01 0C` | `OK ECU=7E8 DATA=41 0C AA BB` |

Failures begin with `ERR`. The ESP broadcasts requests to CAN ID `0x7DF` and
accepts physical responses from `0x7E8` through `0x7EF`.
