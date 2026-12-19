# EIDOL's body: ESP32 + HX1230

A small desk presence: an animated eye that mirrors EIDOL (sleeping / resting / listening / thinking /
speaking / has-something / muted), a glowing backlight, an optional radar so it *knows* you're there,
and the BOOT button as a physical mute.

## What you need
| Part | Notes |
|---|---|
| ESP32 dev board | the one you have (micro-USB) |
| HX1230 96×68 LCD | the one you have |
| 7 female-to-female jumper wires | no soldering if your boards have header pins |
| *(optional)* HLK-LD2410 / LD2410C mmWave radar | real presence: detects you even when you sit still |

## Wiring
| HX1230 pin | ESP32 pin |
|---|---|
| VCC | 3V3 |
| GND | GND |
| CLK | GPIO 18 |
| DIN | GPIO 23 |
| CE | GPIO 5 |
| RST | GPIO 4 |
| BL | GPIO 15 |
| N/C | — |

Optional LD2410: **VCC → VIN (5V)**, **GND → GND**, **OUT → GPIO 27**.

## Flash it (first time, ~15 min)
1. Install **Arduino IDE 2** from arduino.cc.
2. Arduino IDE → Settings → *Additional boards manager URLs*, paste:
   `https://espressif.github.io/arduino-esp32/package_esp32_index.json`
3. Tools → Board → Boards Manager → search **esp32** → install *esp32 by Espressif*.
4. Sketch → Include Library → Manage Libraries → search **U8g2** → install.
5. Open `firmware/eidol_body/eidol_body.ino`.
6. Fill in the top block. When you start EIDOL, its window prints the line
   `Body (ESP32) settings → EIDOL_HOST … EIDOL_PORT … EIDOL_TOKEN …`. Copy those three values,
   plus your Wi-Fi name and password. If you wired the radar, set `HAS_RADAR` to 1.
7. Tools → Board → **ESP32 Dev Module**, Tools → Port → the USB port that appeared.
8. Click **Upload** (→). If it hangs at "Connecting…", hold the BOOT button until it starts. On Windows, if no port shows up, install the "CP210x" or "CH340" USB driver for your board.

The first time EIDOL runs, your computer may ask whether Python can accept incoming connections (Windows Firewall / macOS). Click **Allow** (Private networks),
or the body can't reach it.

## What you'll see
| EIDOL is… | The eye |
|---|---|
| you're away | closed, slow breathing glow, floating z's |
| resting | open, glancing around, blinking |
| listening | wide, big pupil, bright |
| thinking | half-closed, pupil circling, pulsing glow |
| speaking | pupil pulses with the voice |
| has something for you | wide, "!" mark, blinking glow |
| muted (press BOOT) | closed with a slash, glow off |

The bottom line shows the time and how long you've been at your desk.
A tiny square in the top-left corner means it can't reach your computer.

## Troubleshooting
- **Blank screen:** try `u8g2.setContrast(` values between 100 and 180 in `setup()`. Check VCC/GND.
- **Backlight inverted:** set `BL_ACTIVE_LOW` to 1.
- **"bad token":** copy the token again from the EIDOL start window.
- **"mac asleep?":** the computer's IP changed or EIDOL isn't running. Check the printed EIDOL_HOST.

## Next evolution
Move EIDOL's ears and voice into the body: an INMP441 I2S mic and a MAX98357A I2S amp + speaker on an
ESP32-S3, streaming audio to the computer's local Whisper. Then the body hears you from across the room.
