# The hub on a WT32-SC01 Plus

A smaller take on the [desktop hub](../hub/README.md): the WT32-SC01 Plus already has the ESP32-S3 and the 3.5 inch touchscreen
on one board, so only the CC1101 has to be connected. It has no light bar, buzzer or sensors.

![The hub in its case, a render](images/case.jpg)

> **Only the screen has been tried.** The pages and touch work on a real board, with made-up tags. The CC1101 has not been
> connected to one yet, so it has not talked to any tag. The pins come from
> [RIOT](https://guide.riot-os.org/boards/esp32s3-wt32-sc01-plus/) and
> [espboards.dev](https://www.espboards.dev/esp32/wt32-sc01-plus/), and those for the CC1101 were not measured. The case below is
> only drawn: nobody has printed it.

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

## 4. Print the case

It is 98 × 66 × 44 mm and leans back 15° on its stand.

> **Print the fit test first.** The display's outside, 92 × 60 mm, comes from its sellers. The places of the screw posts and of the
> USB-C port were read off a photo of a sister board, so they can be off by a bit.

| File | What | Filament, about |
|---|---|---|
| [1-display-fit-test.3mf](1-display-fit-test.3mf) | The front of the case, to try the display in | 19 g |
| [2-case.3mf](2-case.3mf) | The case, in one piece | 64 g |
| [3-stand.3mf](3-stand.3mf) | The stand | 28 g |
| [4-antenna-mast.3mf](4-antenna-mast.3mf) | Holds the antenna wire upright | 6 g |
| [5-radio-holding-tab.3mf](5-radio-holding-tab.3mf) | Holds the CC1101 down | 1 g |

The files lie the way they are meant to be printed, and are meant to need no supports. PETG is a good choice for the case.
STL files are in [stl](stl), and the design itself in [source](source).

You also need four **M2 × 8 mm** screws for the display and three **M3 × 6 mm** screws, two for the stand and one for the holding tab.

![The fit test, a render](images/fit-test.jpg)

**Try the fit test:**

1. The display drops in from the front and sits level with the rim.
2. All four holes line up with the posts behind the display.
3. Your USB-C cable goes through the opening on the left and all the way into the port. The opening is 16 × 11 mm. A bigger plug
   needs a slimmer cable.

If something is off, open an issue with how far and in which direction, or change it in [source](source).

## 5. Put it together

![The parts, a render](images/exploded.jpg)

Unplug the USB cable first.

1. Screw the stand to the bottom of the case with two M3 screws. Its narrow end points to the back.
2. Lay the CC1101 in face down, pins toward you and antenna end up, and screw the holding tab over its edge with one M3 screw.
3. Lead the antenna wire out through the hole in the top and slide the mast over it. Push the mast in with its two ears in the
   slots, then turn it to lock.
4. Connect the wires to the CC1101 and to the two plugs along the bottom of the display. Check pin 1 once more: it stays free.
5. Fold the wires into the free space and put the display in from the front, with its USB-C port on the left. If it does not
   go in easily, a wire is in the way.
6. Hold the display and put the four M2 screws in from the back. **Stop as soon as they are snug:** they go into the display itself,
   and too much force can break it.
7. Plug in the USB-C cable on the left. If the picture is upside down, choose Settings, Picture, Turned.

![Inside the case, a render](images/inside.jpg)
![The back, a render](images/back.jpg)

The board's microSD slot is not needed, and cannot be reached with the case closed.

## 6. Use it

Plug it into the server like the normal one. It needs a server version that knows this board (newer than 1.9.0). Without the CC1101
the screen says "Radio error", which is right. [The hub's instructions](../hub/README.md#5-use-it) explain the pages.

**Settings, Debug** on the screen shows how busy the two processor cores are over the last two minutes, and how much memory is in use.
