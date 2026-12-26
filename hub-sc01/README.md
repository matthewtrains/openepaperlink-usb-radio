# The hub on a WT32-SC01 Plus

A smaller take on the [desktop hub](../hub/README.md): the WT32-SC01 Plus already has the ESP32-S3 and the 3.5 inch touchscreen
on one board, so only the CC1101 has to be connected. It has no light bar, buzzer or sensors.

> **Only the screen has been tried.** The pages and touch work on a real board, with made-up tags. The CC1101 has not been
> connected to one yet, so it has not talked to any tag. The pins come from
> [RIOT](https://guide.riot-os.org/boards/esp32s3-wt32-sc01-plus/) and
> [espboards.dev](https://www.espboards.dev/esp32/wt32-sc01-plus/), and those for the CC1101 were not measured. There is no case for it yet.

**[Try the screen in your browser](https://matthewtrains.github.io/openepaperlink-usb-radio/hub-sc01/screen-mockup.html)**, at its real
size and with made-up tags. **[See its settings](https://matthewtrains.github.io/openepaperlink-usb-radio/demo/?hub=sc01)** in the
web page's demo: Settings, Touchscreen.

## Is it the right board?

Look at the metal module on the back:

- **WT32-S3-WROVER:** this is the Plus, and the right one.
- **ESP32-WROVER-B:** this is the older WT32-SC01. Nothing here works with it. Sellers mix up the two.

## 1. Flash it

This replaces what is on the board, so save that first:

```
esptool --port PORT read_flash 0 ALL backup.bin
esptool --chip esp32s3 --port PORT write_flash 0x0 firmware-bin/oepl_usb_radio_sc01_untested.bin
```

The firmware for other ESP32-S3 boards does not work here, nor this one there. Later updates go over the cable, under Settings, Updates.

## 2. Try the screen, without the radio

In `host/`, with Python, `pip install pyserial pillow`, and the board on USB:

```
python try_screen.py --port PORT
```

It shows the real pages with made-up tags. No server is needed, and nothing is sent. If the picture is upside down, choose
Settings, Picture, Turned on the screen.

## 3. Connect the CC1101

Dupont wires do not fit: the plugs are small 1.25 mm ones. It takes a cable with an 8-pin plug for **I/O** and one with a 7-pin plug
for **DEBUG**, each with loose ends that are joined to Dupont wires. Compare the plug's shape before buying. Cables differ in
their colors and even in the order of the wires, so follow each wire from its pin, and check with a multimeter.

| CC1101 | WT32-SC01 Plus | Plug and pin |
|---|---|---|
| GND | GND | I/O 2 |
| CSN | GPIO 10 | I/O 3 |
| MOSI | GPIO 11 | I/O 4 |
| SCK | GPIO 12 | I/O 5 |
| MISO | GPIO 13 | I/O 6 |
| GDO0 | GPIO 14 | I/O 7 |
| GDO2 | GPIO 21 | I/O 8 |
| VCC | 3V3 | DEBUG 2 |

> **Pin 1 of both plugs is 5V, which destroys the CC1101.** Leave it free, and measure 3.3V on the wire for VCC before you connect
> the radio. The 3V3 pin is described as a reference and its limit is not known. A small 3.3V regulator, fed from the 5V pin, is the
> safer choice.

Unplug the USB cable for this, and connect the antenna before the board gets power again.

## 4. Use it

Plug it into the server like the normal one. It needs a server version that knows this board (newer than 1.9.0). Without the CC1101
the screen says "Radio error", which is right. [The hub's instructions](../hub/README.md#5-use-it) explain the pages.
