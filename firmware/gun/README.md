# Gun firmware (ESP32-S3 Super Mini)

## What it does

The board sits inside the blaster. It is powered from the phone's USB-C port
and talks to the app over Bluetooth Low Energy. There is no Wi-Fi and no
server in this.

- Two magnetic (Hall) switches tell it when the trigger is pulled and when
  the magazine is slapped up (reload).
- It sends each change to the phone at once, as an 8-byte packet.
- The app can pulse an LED and a rumble motor. Both are optional.
- With no phone connected, the LED shows the sensors directly, so the magnets
  can be checked without the app.

The wire contract is `docs/protocols.md`, section 1. This firmware follows it.

## Wiring

Each sensor has three legs.

| Part | Leg | Goes to |
|---|---|---|
| Trigger sensor | VCC | 3V3 |
| | GND | GND |
| | OUT | GPIO 4 |
| Magazine sensor | VCC | 3V3 |
| | GND | GND |
| | OUT | GPIO 5 |
| LED (optional) | | GPIO 6, then a 330 Ω resistor, then the LED, then GND |
| Rumble motor (optional) | | GPIO 7 drives a transistor. The transistor switches the motor |

- Use Hall switches that run on 3.3 V, work with either pole of the magnet,
  and pull their output low when the magnet is near. The DRV5033 is one.
- Which leg is which depends on the part. On the DRV5033 with three legs,
  hold it with the printed face towards you and the legs down. The legs are
  then VCC, GND, OUT from left to right. Check the datasheet of the part you
  have.
- The pull-ups are internal. The firmware switches on the board's own pull-up
  on GPIO 4 and GPIO 5. The 10 kΩ resistors in the schematic are not needed.
  They do no harm if fitted.
- Put a 100 nF capacitor across each sensor's supply, from VCC to GND, close
  to the sensor.
- The LED is lit when GPIO 6 is high.
- The motor is on when GPIO 7 is high. Do not connect a motor straight to the
  pin. If the transistor is a MOSFET, add 10 kΩ from its gate to GND, so the
  motor stays off while the board starts.

Pins and a few other settings can be changed in `include/config.h`. Copy
`include/config.example.h` to start. The firmware builds without it.

## Flash

Every gun gets the same build.

```sh
python3 -m venv ~/pio && ~/pio/bin/pip install platformio      # once
cd firmware/gun
~/pio/bin/pio run                                              # build only, no board needed
~/pio/bin/pio run -t upload                                    # board plugged into the computer by USB
~/pio/bin/pio device monitor                                   # see what it is doing
```

The first build downloads the compiler, the Arduino core and the Bluetooth
library (NimBLE-Arduino), so it needs the internet.

If upload can't find the board: hold BOOT, plug in, release, retry.
For an ESP32-C3 board use `~/pio/bin/pio run -e esp32-c3 -t upload`.

The build step has been checked. Upload and the monitor have not. See
[What has been checked](#what-has-been-checked).

## Test without the app

### 1. The sensor test (needs only power)

Plug the board into any USB power: a charger, a computer, or the phone.

1. The LED gives a short dim flash every two seconds. The board is running
   and waiting for a phone.
2. Pull the trigger. The LED is bright for as long as the trigger is held.
3. Slap the magazine up. The LED is bright for as long as the magazine is up.

If the LED does not go bright, the magnet does not reach the sensor, or the
sensor is wired wrongly. If it is bright all the time, a sensor output is
stuck low. If it works with one face of the magnet and not the other, the
sensor is not the either-pole kind.

This test stops while a phone is connected.

### 2. A Bluetooth scanner app

Use a general scanner such as nRF Connect or LightBlue.

1. Scan. The gun shows as `FortIRL-XXXX`. XXXX is the last two bytes of the
   board's Bluetooth address. It advertises the service
   `7e1a0001-5c0f-4b6e-9a3d-f0271b1c0de0`.
2. Connect. The LED goes dim and steady.
3. Under Device Information the model number reads `FortIRL blaster` and the
   firmware revision reads `2.0.0`.
4. In the gun service, find the characteristic
   `7e1a0002-5c0f-4b6e-9a3d-f0271b1c0de0` and subscribe to it. One packet
   arrives at once. It reports the state as it is.
5. Pull the trigger. A packet arrives when you pull and another when you let
   go. The magazine does the same.

The 8 bytes of a packet:

| Byte | Meaning |
|---|---|
| 0 | Protocol version. Always `01` |
| 1 | State now. `01` trigger pulled, `02` magazine up, `03` both, `00` neither |
| 2 | What changed to cause this packet, with the same bits. `00` for the report sent on subscribe |
| 3 | Packet number. Counts up by one and goes from `FF` back to `00` |
| 4 to 7 | Milliseconds since the gun was powered, lowest byte first |

Example: `01 01 01 05 10 27 00 00` is packet number 5. The trigger was
pulled, 10 000 ms after power-on.

A change is sent the moment it happens. The input is then ignored for 25 ms.
If the change did not last that long, a second packet follows that puts the
state right.

To try the outputs, write two bytes to the characteristic
`7e1a0003-5c0f-4b6e-9a3d-f0271b1c0de0`:

| Write | What happens |
|---|---|
| `01 14` | LED and motor on for 200 ms. The second byte is the length in units of 10 ms |
| `02 0A` | Debounce time set to 10 ms until power-off. Allowed: 5 to 100 ms |
| `03 00` | Identify. The LED blinks fast for two seconds |

## What the LED shows

| LED | Meaning |
|---|---|
| Short dim flash every two seconds | Waiting for a phone |
| Bright while a magnet is at a sensor | Sensor test. Only while no phone is connected |
| Dim and steady | A phone is connected |
| Bright for a moment | The app sent a pulse |
| Bright, blinking fast for two seconds | The app sent identify |
| Dark all the time | No power, or the LED is the wrong way round |

The status light is dim on purpose, so a pulse shows against it.
`LED_STATUS_BRIGHTNESS` in `config.h` changes how dim.

## The serial log

`pio device monitor` shows short lines:

- `status: waiting for a phone as FortIRL-3FA2`, every five seconds.
- `ble: connected to ...` and `ble: disconnected (reason ...), advertising again`.
- `status: connected, interval 15.00 ms`, every five seconds. The interval is
  how often the phone and the gun exchange data. Shorter means less delay
  between the trigger and the shot. The gun asks for 7.5 to 15 ms. If the
  phone gives more, the gun asks again for exactly 15 ms.
- `event 12: trigger pulled, magazine down`, for every packet.
- `command: pulse 200 ms`, for every command.

## Pairing

There is nothing to set up on the gun. The app scans for the gun service,
connects, and binds to the gun whose trigger is pulled.

## Host tests

The debounce, the packets, the commands and the LED timing are in
`include/gun_core.h`. That file needs no board. Its tests run on a computer
with `g++`. PlatformIO is not needed.

```sh
sh firmware/gun/test/run_host_tests.sh
```

It prints one line per test and a total. It exits with an error if a test
fails.

## What has been checked

The firmware builds. It has not yet run on a board.

| Check | Result |
|---|---|
| Host tests of `gun_core.h` | 29 pass |
| Build for `esp32-s3`, compile and link | Passes. About 566 000 bytes of flash and 33 000 bytes of RAM |
| Build for `esp32-c3`, compile and link | Passes. About 590 000 bytes of flash and 24 000 bytes of RAM |
| `main.cpp` with `-Wall -Wextra`, both boards | No warnings |
| Upload, the monitor, and everything the gun does once it runs | Not checked. No board was connected |

There is room for 1 310 720 bytes of flash, so both builds are under half
of it.

The builds used PlatformIO Core 6.2.0, Arduino core 3.3.12 (ESP-IDF 5.5.5),
GCC 14.2.0 (`esp-14.2.0_20260121`) and NimBLE-Arduino 2.3.9.

They differ from the steps under [Flash](#flash) in one way. The machine
that ran them could not reach the PlatformIO registry, so it could not
download the platform that `platformio.ini` names (`espressif32`, version 8).
It used the pioarduino release `55.03.312` in its place, which brings the
same Arduino core and the same compiler, and it took NimBLE-Arduino from its
`2.3.9` tag on GitHub. So the registry platform itself is untried. If it
gives trouble, a comment in `platformio.ini` shows the line to swap in.

Use NimBLE-Arduino 2.3.8 or later, which is what `platformio.ini` asks for.
With an older one the firmware still builds, but this Arduino core frees the
Bluetooth memory at start-up and Bluetooth then fails to start.

## Files

| File | What it holds |
|---|---|
| `include/gun_core.h` | Every decision that needs no hardware |
| `src/main.cpp` | Pins and Bluetooth, joined to the core |
| `include/config.example.h` | The settings that can be changed |
| `test/host/test_core.cpp` | The host tests |
| `test/run_host_tests.sh` | Builds and runs them |
| `platformio.ini` | The build: `esp32-s3` by default, `esp32-c3` as well |
