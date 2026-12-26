# OpenEPaperLink on your own server, with an ESP32 as a sub-GHz USB dongle

This replaces the usual ESP32 access point. The server runs on your computer, VM or container, and an ESP32-S3 with a
CC1101 module is the sub-GHz dongle that reaches the tags. The web page was overhauled, the original one is still
included, and the Home Assistant integration works with it.

> **AI disclaimer:** this project was modified using AI, and the changes have not been reviewed by a human.
> Use it at your own risk.

**[Try the demo](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/)**: click through the web page in your browser, with made-up tags. No hardware
or installation needed.

![The assembled 3D-printed case](docs/case.jpg)

```
Home Assistant / browser  ->  server (Linux container)  ->  USB  ->  ESP32-S3 + CC1101  ->  tags
```

> **Early version.** It works with real 2.9" tags, but it is new and has not run for long. It is an
> independent project based on OpenEPaperLink, not an official part of it.

> **2.4 GHz and Bluetooth tags are untested on this setup.** The ESP32-S3 has code for Bluetooth tags, and there is
> firmware for an ESP32-C6 that is meant to reach all three kinds. It compiles and the server passes with simulated tags,
> but none of it has met a real tag, and the ESP32-C6 firmware has never run on a board. Expect problems.
> [More about it](#24-ghz-and-bluetooth-tags-untested)

## What works

- **Tags:** every sub-GHz tag type of OpenEPaperLink, with its firmware on the tag. The server gets the type from the
  tag and uses the right size and colors.

  | Size | Pixels | Third color | OpenEPaperLink's name | Type | Tried on a real tag |
  |---|---|---|---|---|---|
  | 2.1" | 212 × 104 | yellow | Chroma21 | 85 | not yet |
  | 2.9" | 296 × 128 | red | Chroma29 | 82 | **yes** |
  | 4.2" | 400 × 300 | red | Chroma42 | 83 | not yet |
  | 5.8" | 600 × 448 | red | Chroma60 | 84 | not yet |
  | 7.4" | 640 × 384 | red | Chroma 7.4" | 80 | not yet |
  | 7.4" | 800 × 480 | red | Chroma Aeon 74 | 81 | not yet |

  The others pass with simulated tags only. If you have one, please report how it goes.
- **Overhauled web page:** a new modern layout, and the default. It groups tags by room, edits them, sends text,
  pictures or drawings, and lists recent activity. It clearly marks tags with an update waiting, and shows what is
  on a tag next to what is waiting. A button switches to OpenEPaperLink's original page and back.
- **Health history:** charts of the signal, battery and check-ins of each tag, for a day up to a year, with a rough battery
  forecast after two weeks. They also show when the radio was off and when a tag was missed.
- **Updates:** the server looks for a new release on GitHub once a day and shows a banner. You install it with one
  click under Settings. It is tried out first, and the server goes back by itself if it does not start or loses the
  radio.
- **Updates of the ESP32:** also with one click under Settings, over the same USB cable. The ESP32 keeps its old firmware
  next to the new one and goes back to it by itself if the new one does not work. This needs firmware 41 or newer on the
  ESP32, so one from before has to be [flashed](#1-flash-the-s3) once more. Tried on a real ESP32-S3, not on an ESP32-C6.
- **Home Assistant:** the OpenEPaperLink integration connects, and pictures sent from it reach a tag.
- **Holidays:** the page dresses up for a day, with a string of lights: one for each tag, lit while the radio hears it. The
  optional screen joins in. Settings has a switch for each. Try them in the demo: [New Year](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/?holiday=newyear),
  [Valentine's Day](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/?holiday=valentine), [St. Patrick's Day](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/?holiday=patrick), [Easter](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/?holiday=easter), [Fourth of July](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/?holiday=july),
  [Halloween](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/?holiday=halloween), [Thanksgiving](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/?holiday=thanks), [Christmas](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/?holiday=christmas). Each has its own effect: fireworks,
  a drone show, snow that piles up and can be swept off, an egg hunt and more.
- **Commands:** reboot, scan, reset, refresh and clear.
- **New tags:** a tag on the radio's channel joins the list by itself at its next check-in. Under Settings, New tags can
  be limited to tags that are just starting up, or switched off. You can also add a tag by its address.
- **Old tag list:** restore the old access point's `tagDB.json` on the settings page (addresses and names).

## What does not

- The access point's own content (weather, calendar, clock and so on). Draw it in Home Assistant instead.
- 2.4 GHz tags, such as those from Solum and Hanshow, with an ESP32-S3: it has no radio for them. They need an ESP32-C6, which
  is [untested](#24-ghz-and-bluetooth-tags-untested).
- Flashing a tag's LED, and updating a tag's own firmware over the air. Neither is needed for normal use.
- A password. As with the original, anyone on your network can use it. Do not open it to the internet.

Tested for 24 hours with 17 real tags: the radio had no errors. Tags heard at about -80 dBm or weaker missed many
check-ins. Not tested yet: more real tags at once (60 simulated tags pass).

## Parts

- ESP32-S3 board with 16 MB flash and 8 MB PSRAM (N16R8) and its own USB port.
  Used here: [this board on AliExpress](https://www.aliexpress.us/item/3256807133391305.html), N16R8 version.
- CC1101 module for your region. Used here: Ebyte E07-900M10S (868/915 MHz) on an 8-pin adapter board,
  [this one on eBay](https://www.ebay.com/itm/144715454017).
- Optional: 0.96 inch OLED screen, 128 × 64, I2C, 4 pins (SSD1306), and four more Dupont wires. It shows the
  time, tags, updates being sent and radio problems. Everything works without it.

The case was designed around this board and module. The links are not sponsored, and listings can change, so check the version before
buying.

![The ESP32-S3 and the CC1101 module, connected with eight Dupont wires](docs/wiring.png)

The wire colors are only an example. Go by the names printed on your boards, since the pin order can differ.

| CC1101 module | ESP32-S3 |
|---|---|
| VCC | 3V3 (**never 5V**, it destroys the module) |
| GND | GND |
| SCK | GPIO 12 |
| MOSI | GPIO 11 |
| MISO | GPIO 13 |
| CSN | GPIO 10 |
| GDO0 | GPIO 5 |
| GDO2 | GPIO 6 |

The optional screen uses four more wires:

| Screen | ESP32-S3 |
|---|---|
| GND | GND |
| VCC | 3V3 |
| SCL | GPIO 1 |
| SDA | GPIO 2 |

Then switch it on under Settings, Screen. It needs server 1.3.0 and the radio firmware that came with it, so an S3
flashed before that has to be flashed again.

Connect the antenna before powering the module. GPIO 35-37 are used by the N16R8's PSRAM.

## 1. Flash the S3

**In the browser:** open the [install page](https://matthewtrains.github.io/openepaperlink-usb-radio/) in Chrome or
Edge, plug in the S3 and click Install. This replaces what is on the board.

**With esptool:** the files in `firmware-bin/` are complete images for address 0:

```
esptool --chip esp32s3 --port PORT write_flash 0x0 firmware-bin/oepl_usb_radio_usb.bin
```

Use the `usb` file for the port marked **USB**, and `uart` only for boards without one. If the board stays in
boot mode afterwards, add `--after watchdog_reset` or replug it. To save the original first:
`esptool --port PORT read_flash 0 ALL backup.bin`. That backup can contain Wi-Fi passwords, so keep it private.

## 2. Test it

In `host/`, after `pip install -r requirements.txt`:

```
python oepl_usb.py ports
python oepl_usb.py check  --port PORT
python oepl_usb.py listen --port PORT --channel 203
python oepl_usb.py send   --port PORT --channel 203 --repeat 1 --mac TAG_MAC --type 82
```

`--type` is the tag's type from the table above. `check` tests USB and every wire with the radio off, and `listen` never transmits. Channels 100-105 are
868 MHz and 200-205 are 915 MHz. **Use only the ones allowed in your country.** The old access point's settings
page shows which one your tags use.

## 3. Install the server

On Debian 13, copy `host/` over and run as root, with your channel:

```
sh install.sh 203
```

The web page is then at `http://ADDRESS/`, and that address is the host for the Home Assistant integration.
Data is in `/var/lib/oepl`. Turn the old access point off first, or both answer the same tags.

**Releasing a new version:** raise the number in `host/VERSION`, then publish a GitHub release whose tag is the same
number with a `v`, such as `v1.1.0`. Its description is shown as "What is new". A fork sets its own name as `REPO` in
`host/updates.py`.

**In a container (tested on TrueNAS, unprivileged):** pass the S3 through as a USB device. The container needs no
serial port. After the S3 is unplugged and plugged in again, restart the container, because the S3 gets a new
USB number. If the same happens after an update of the S3's firmware, the server restarts the container by itself, once.
That part comes from `install.sh`, so run it again if you installed the server before version 1.7.0.

A tag that lost its access point looks for one about once an hour. Taking its battery out and putting it back in
makes it search at once.

## 2.4 GHz and Bluetooth tags (untested)

**Nobody has tried this with real tags yet.** The code follows OpenEPaperLink's own, and passes with simulated tags
only. If you have such a tag, please report how it goes, also if it fails.

| Tags | ESP32-S3 | ESP32-C6 (never run on a board) |
|---|---|---|
| Sub-GHz | **works**, with a CC1101 | with a CC1101 |
| Bluetooth | untested | untested |
| 2.4 GHz | not possible | untested |
| Optional screen | **works** | untested |

So one ESP32-C6 is meant to serve all three kinds, or both boards can be used together. Then the ESP32-S3 takes the
sub-GHz and Bluetooth tags, and the ESP32-C6 takes the sub-GHz ones over if the ESP32-S3 is missing.

**Bluetooth** is off until you switch it on under Settings. Nothing of it runs before that. If the radio stops three times
right after it started, the server switches it off again, so that the other tags go on. An ESP32-S3 needs firmware 41
or newer. On a real one Bluetooth starts and keeps running, but no tag was there to try.

**An ESP32-C6** needs at least 4 MB flash and its own USB port. For a small one with a screen, the parts, wiring, case and
pictures are in **[case-c6](case-c6/README.md)**.

1. Save what is on the board first: `esptool --port PORT read_flash 0 ALL backup.bin`
2. Flash it: `esptool --chip esp32c6 --port PORT write_flash 0x0 firmware-bin/oepl_usb_radio_c6_untested.bin`
3. For sub-GHz tags, connect a CC1101 module. The pins are those of OpenEPaperLink's own ESP32-C6 firmware:

   | CC1101 module | ESP32-C6 |
   |---|---|
   | VCC | 3V3 (**never 5V**, it destroys the module) |
   | GND | GND |
   | SCK | GPIO 0 |
   | MOSI | GPIO 1 |
   | MISO | GPIO 7 |
   | CSN | GPIO 4 |
   | GDO0 | GPIO 5 |
   | GDO2 | GPIO 6 |

4. Plug it into the server. With `--port usb`, as `install.sh` sets it, it is found by itself. In a container, pass it
   through as a USB device of its own. With serial ports, add `--port2 PORT`.
5. Settings then shows "2.4 GHz and Bluetooth", with the 2.4 GHz channel (11, 15, 20, 25 or 26).

What to know:

- **The tag needs the right firmware.** As with OpenEPaperLink itself, 2.4 GHz tags have to be flashed with its firmware
  first, which often takes a programmer or a jig. Gicisky's Bluetooth tags are meant to work as sold.
- **On an ESP32-C6, 2.4 GHz and Bluetooth share one antenna.** Espressif does not officially support listening to both all
  the time. So Bluetooth only listens a tenth of the time there. If 2.4 GHz tags miss check-ins, switch Bluetooth off.
- **Not included:** tags with more than four colors, with segments or with a TFT screen of OpenEPaperLink's own, channel 27, and
  2.4 GHz tags that need another kind of radio. Over Bluetooth, only reboot and reset work as commands.
- An ordinary Bluetooth or 2.4 GHz dongle does not work in place of these boards.

## Case

![The case taken apart, with dimensions in millimeters](docs/case-exploded.jpg)

Assembled it is 134.5 × 33.8 × 38 mm, or 98 mm high with the mast.

`case/` has files for printing. Print `1-fit-test` first: board sizes differ between sellers, and these were
partly estimated from photos. No part needs supports.

- `2-base-no-feet`: has to be stuck down with foam tape, since it tips over easily with the mast on.
  `2-base` has feet, but can tip over too.
  Both have a slot in the bottom for the S3's lights. Tape over it or a surface under it hides them.
- `3-lid`: two colors, the second only in the first three layers.
- `4-mast`: holds an 82 mm wire antenna straight. Print it with a brim, and in plastic without metal or carbon.
- `5-light-diffuser`: optional, in clear or white PETG. Drop it into the bottom slot from inside, before the S3 goes in.

`case/source/` has the CAD source. The case has been printed and used, but not yet with the light slot or diffuser.

### Other versions

![The standard case, one with a screen and a compact one, side by side](docs/cases.jpg)

**With a screen:** printed and tried, it fits. `case-screen/` has the parts that differ. The base, mast and diffuser are
the ones from `case/`. The text on the screen in the picture is only an example.

- `1-screen-fit-test`: print it first, with the back plate. These screens differ a little between sellers.
- `2-lid-with-screen`: replaces `3-lid`. Two colors, the second only in the first three layers.
- `3-screen-back-plate`: clicks in behind the screen and holds it in the lid, so both come off together. The four pins
  stay free for their plugs.

Peel the film off the screen, lay it in the lid and click the plate in. Connect the four wires with the USB cable
unplugged, then close the case. `case-screen/source/` has the CAD source.

**For an ESP32-C6 Super Mini, with a screen:** in its own folder, with instructions: [case-c6](case-c6/README.md). Not printed yet.

**A desktop hub with a color touchscreen**, for the ESP32-S3: in its own folder, with parts, wiring, case and pictures:
**[hub](hub/README.md)**. Nobody has built one yet.
There is also a version for a WT32-SC01 Plus, a board with its own touchscreen: **[hub-sc01](hub-sc01/README.md)**. Its screen works, its radio has not been tried yet.

**The compact one** is only a design so far: not printed, and its files are not in this repository yet.

## Building the firmware

`scripts/build.ps1` compiles it on Windows with ESP-IDF 5.5.5, expected in `%USERPROFILE%\esp`. It never touches
a board. `-Link c6` makes the untested ESP32-C6 one, and `-Link sc01` the untested one for a WT32-SC01 Plus.

## Tests

In `host/`: `python -m unittest test_host` (protocol), `test_server` (the server with simulated tags and the
Home Assistant integration's library; needs `aiohttp` and `py-oepl`), `test_hub` (the touchscreen hub, simulated), `test_second_radio` (simulated 2.4 GHz and
Bluetooth tags, and updates of the radio), `test_update_qemu` and `test_firmware_qemu` (the compiled
firmware in Espressif's emulator).

## License and credits

Based on [OpenEPaperLink](https://github.com/OpenEPaperLink/OpenEPaperLink) (commit fa91c50), whose authors also credit
dmitry.gr and atc1441. The radio code in `firmware/` comes from its ESP32-C6 firmware and `host/www/` is its web page.
Both were changed: the firmware got a USB link, a wiring check and a tag list, and its 2.4 GHz part is only in the untested ESP32-C6 version. The Bluetooth part
follows its `ble_filter.cpp` and `ble_writer.cpp`. The original
web page got upright, clickable tag pictures, an "Add tag" button and a layout button, and hides settings that do not
apply. The modern layout (`modern.html`, `.css` and `.js`) is new.

This project is under OpenEPaperLink's license, [CC BY-NC-SA 4.0](LICENSE-OpenEPaperLink.txt): share it with credit,
under the same license, and **not for commercial use**. These parts have their own licenses instead:

| Part | Copyright | License |
|---|---|---|
| `firmware/main/cc1101_radio.c` and `.h` (changed) | panStamp, Tyler Sommer | [LGPL 3.0](licenses/LGPL-3.0.txt) or later, with the [GPL](licenses/GPL-3.0.txt) it refers to |
| `host/www/g5decoder.js` (unchanged) | BitBank Software, Inc. | [Business Source License 1.1](licenses/Group5-BSL-1.1.txt): no commercial products or services. [Apache 2.0](licenses/Apache-2.0.txt) from 2028-10-01 |
| `flasher/`, [ESP Web Tools](https://github.com/esphome/esp-web-tools) 10.5.2 (unchanged) | ESPHome | [Apache 2.0](flasher/LICENSE) |
| `host/www/fonts/Signika-SemiBold.ttf` (unchanged) | The Signika Project Authors | [SIL Open Font License 1.1](host/www/fonts/OFL.txt) |
| ESP-IDF, compiled into `firmware-bin/` | Espressif Systems and others | [Apache 2.0](licenses/Apache-2.0.txt) and others, [listed by Espressif](https://docs.espressif.com/projects/esp-idf/en/v5.5.5/esp32s3/COPYRIGHT.html) |

The files in `firmware-bin/` can be rebuilt from `firmware/` with `scripts/build.ps1`.
