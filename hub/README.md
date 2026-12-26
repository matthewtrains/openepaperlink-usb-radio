# Desktop hub with a color touchscreen

![The closed hub on a table, with its touchscreen showing 16 tags, an orange light bar and the antenna mast up](images/case.jpg)

The ESP32-S3 dongle in a small desk case with a 3.5 inch touchscreen. It is meant to show your tags and their pictures, send
a picture again with one tap, and warn you when a tag goes quiet. It connects to the same server over the same USB cable.

> **Nobody has built this yet.** The firmware compiles and was tried in an emulator, which has no such screen, and the server
> was tested with a simulated one. No real touchscreen, light strip, buzzer or sensor was ever connected, and the case has
> not been printed. The screen's size comes from its maker's drawing. The pictures here are renders.
> For something proven, build the [normal one](../README.md#case). If you build this one, please report how it goes.

**[Try the touchscreen in your browser](https://matthewtrains.github.io/openepaperlink-usb-radio/hub/screen-mockup.html)**, at its
real size and with made-up tags.

![Six pages of the touchscreen: home, tags, one tag, activity, settings and a red alert](images/pages.png)

1. [Parts](#parts)
2. [Flash it](#1-flash-it)
3. [Print the case](#2-print-the-case)
4. [Wire it](#3-wire-it)
5. [Put it together](#4-put-it-together)
6. [Use it](#5-use-it)
7. [If something is wrong](#if-something-is-wrong)

## Parts

**Needed**

- **ESP32-S3 board and CC1101 module:** the same as [in the main README](../README.md#parts), with the module's wire antenna, 82 mm for 915 MHz.
- **Touchscreen:** Hosyond 3.5 inch, 320 × 480, IPS, capacitive touch, SPI, ST7796U,
  [this one on Amazon](https://www.amazon.com/dp/B0CMD7Y55M). Its touch chip has to be an FT6336U. Similar screens with a
  resistive touch panel (XPT2046) or without touch do not work.
- **19 Dupont wires**, 20 cm, socket on both ends: 8 for the radio and 11 for the screen.
- **8 screws, M3 × 6 mm**, with a round or flat-bottomed head. Not longer: they could push through the front. They cut their own thread.

**Optional.** Leave out what you like. The sensors are found by themselves, and nothing else changes.

| Part | What to look for | What it adds | Wires |
|---|---|---|---|
| Light strip | WS2812B stick, 8 LEDs, about 54 × 10 mm | A light bar whose color shows how things are | 3, soldered on the strip |
| Buzzer | Bare piezo disc, 20 mm, with two wires. No "active" buzzer | Clicks and an alert sound | 2 |
| Light sensor | GY-302 board with a BH1750 | Dims the screen with the room | 4 |
| Temperature sensor | SHT40 board, 4 pins | Room temperature and humidity | 4 |

Double-sided foam tape holds the two sensors, and a little glue the buzzer. Four stick-on rubber feet keep the hub from sliding.
The links are not sponsored, and listings can change.

## 1. Flash it

Before anything is connected. The hub needs firmware **44** or newer, and it is the same firmware as for the normal ESP32-S3:

- **In the browser:** the [install page](https://matthewtrains.github.io/openepaperlink-usb-radio/), in Chrome or Edge.
- **With esptool:** `esptool --chip esp32s3 --port PORT write_flash 0x0 firmware-bin/oepl_usb_radio_usb.bin`
- **An S3 that is already on your server** with firmware 41 or newer: Settings, Updates.

The [main README](../README.md#1-flash-the-s3) says more, also on saving what was on the board. The firmware finds the touchscreen by itself.

## 2. Print the case

![The hub taken apart, with the name of each part](images/exploded.jpg)

Closed it is 128 mm wide, 80 mm high and 80 mm deep, or 148 mm high with the mast. It takes about 130 g of plastic, and no part
should need supports.

**Print the fit test first**, and lay the screen in it, glass down. The four holes have to line up, and the whole picture has
to show in the window. Screens from other sellers can differ.

![The fit test, a thin frame with four posts](images/fit-test.jpg)

| File | Plastic | Note |
|---|---|---|
| `1-screen-fit-test` | any | 5 g |
| `2-front` | PLA or PETG | Two colors, the second only in the first three layers |
| `3-back` | PETG | It gets a little warm inside |
| `4-foot` | PETG | Do not leave it out. Without it, a tap could tip the hub backward |
| `5-light-cover` | white PLA or PETG | Also needed without a light strip, to close the slot. Then glue it in |
| `6-antenna-mast` | PLA or PETG, without metal or carbon | With a brim |
| `7-s3-holding-tab` | PETG | |
| `8-radio-holding-tab` | PETG | |

The files already lie the right way up. `stl/` has the same parts as plain STL files, the front in one color. `source/` has the
CAD source: the board sizes are at the top of `source/back.part` and `source/screen.part`.

## 3. Wire it

Do this with the USB cable unplugged. Connect everything on the table first, try it, and only then build it in.

![Which pin of each part goes to which pin of the ESP32-S3](images/wiring.png)

Each wire has a pin of its own, so nothing has to be joined. The board has two 3V3 pins, four GND pins and one 5V pin, and all
are used. It does not matter which part gets which GND.

> **The radio and the touchscreen go to 3V3, never to 5V.** 5V destroys the radio. The seller's own examples for the screen
> use 5V, but its touch pins would then put 5V on the ESP32, which stands only 3.3V. At 3.3V the screen is a little less bright.

<details><summary>The same as tables</summary>

| CC1101 module | ESP32-S3 |
|---|---|
| VCC | 3V3 |
| GND | GND |
| SCK | 12 |
| MOSI | 11 |
| MISO | 13 |
| CSN | 10 |
| GDO0 | 5 |
| GDO2 | 6 |

| Touchscreen | ESP32-S3 |
|---|---|
| 1 VCC | 3V3 |
| 2 GND | GND |
| 3 LCD_CS | 41 |
| 4 LCD_RST | 38 |
| 5 LCD_RS | 40 |
| 6 SDI (MOSI) | 39 |
| 7 SCK | 47 |
| 8 LED | 21 |
| 9 SDO | not connected |
| 10 CTP_SCL | 1 |
| 11 CTP_RST | 42 |
| 12 CTP_SDA | 2 |
| 13 CTP_INT | not connected |
| 14 SD_CS | not connected |

| Light strip | ESP32-S3 |
|---|---|
| DIN (not DOUT) | 48 |
| 5V | 5V |
| GND | GND |

| Buzzer | ESP32-S3 |
|---|---|
| one wire | 9 |
| other wire | 14 |

| Light sensor | ESP32-S3 |
|---|---|
| VCC | 4 |
| GND | GND |
| SCL | 7 |
| SDA | 15 |
| ADDR | not connected |

| Temperature sensor | ESP32-S3 |
|---|---|
| VIN | 16 |
| GND | 17 |
| SCL | 18 |
| SDA | 8 |

</details>

Pins 4, 16 and 17 power the two sensors. Go by the names printed on your boards, since their order can differ.

**Try it now:** plug it into the server. The screen should say "Starting" and then show the home page. If it stays dark, see [below](#if-something-is-wrong).

## 4. Put it together

Unplug the USB cable first. You can leave the wires on, or take them off and put them back one part at a time.

![The open hub: the boards in the back, and the screen, light strip, buzzer and light sensor in the front](images/inside.jpg)

*Only the radio's wires are drawn.*

**The front, face down on something soft:**

1. Press the light cover into its slot from inside. Lay the light strip on it with the LEDs down. Two ribs in the back hold it
   once the case is closed.
2. Glue the buzzer on the round step, by its edge only.
3. Stick the light sensor beside the buzzer, with its small chip right over the hole.
4. Peel the film off the screen and lay it in, with its pins toward the buzzer. Fasten it with four screws, just until they stop.

**The back, lying flat:**

![The back with both boards, their holding tabs and the wires between them](images/boards.jpg)

5. Screw the foot on from below with two screws. The long side goes to the back.
6. Put the ESP32-S3 in face down, USB ports into their opening first, then push the other end down. Screw the long tab over its end.
7. Lay the radio in face down, antenna end up. Screw its tab over the edge.
8. Stick the temperature sensor on the upright fin, on the side of the air slots.
9. Lead the antenna wire out through the keyhole and slide the mast over it. Push the mast in with its two ears in the slots, then
   turn it a quarter until it sits firmly.

**Close it:** connect the remaining wires and fold them into the free space in the middle, not over the light strip's ribs. Press the
front on at both ends until it clicks. The slots in the two sides are for opening it again with a coin.

## 5. Use it

![The hub from behind, with its air slots, foot and mast](images/back.jpg)

- **Home** shows how many tags talk, what needs a look, and the latest pictures. Tap a picture for its tag.
- **Tags** lists them all, those that need a look first. Swipe up for more, or drag the bar at the right.
- **A tag's page** can send its picture again, restart it, or switch off its alerts. Tags do these things at their next check-in.
- Swipe right to go back. After a minute it goes back to Home by itself.

| Light bar | Meaning |
|---|---|
| Green | All is well |
| Orange | A tag is quiet or low on battery |
| Red, pulsing | A new alert is on the screen |
| Blue, pulsing | A picture is being sent |

At night, 10 PM to 7 AM, the screen and the light bar are dim and the hub makes no sound. All of this can be changed on the web page
under Settings, Touchscreen, which appears once a hub is connected. There is also a correction for the temperature, since the case warms the sensor a little.

**In Home Assistant**, the sensors can be read like this:

```yaml
rest:
  - resource: http://ADDRESS/sysinfo
    scan_interval: 60
    sensor:
      - name: Hub temperature
        value_template: "{{ value_json.hub.temperature }}"
        unit_of_measurement: "°C"
        device_class: temperature
      - name: Hub humidity
        value_template: "{{ value_json.hub.humidity }}"
        unit_of_measurement: "%"
        device_class: humidity
      - name: Hub light
        value_template: "{{ value_json.hub.lux }}"
        unit_of_measurement: "lx"
        device_class: illuminance
```

## If something is wrong

| What you see | What to try |
|---|---|
| The screen stays dark | Look at the firmware's number under Settings, Updates: it has to be 44 or newer. Then check VCC, GND, CTP_SCL, CTP_SDA and CTP_RST, since the hub finds the screen by its touch chip. Replug the USB cable after each change |
| The screen is lit but white | Check LCD_CS, LCD_RST, LCD_RS, SDI and SCK |
| The picture is upside down | Settings, Touchscreen, Turn the picture |
| It reacts in the wrong place | Settings, Touchscreen, Mirror the touches |
| The light strip stays dark | Many of these boards give no 5V on their 5V pin until the two pads marked **IN-OUT** are joined with solder. Also check that the wire is on DIN, not DOUT |
| No sound | An "active" buzzer does not work, only a bare piezo disc. It is also silent at night |
| A sensor is missing | Check its wires, with the USB cable unplugged. A sensor shows up a few seconds after the start |
| The radio reports an error | Check the eight wires of the CC1101 |
