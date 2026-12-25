# ESP32-C6 version, with a case and screen

![The closed case, with its screen on and the antenna mast up](images/case.jpg)

One small board that is meant to reach all three kinds of OpenEPaperLink tags: sub-GHz, 2.4 GHz and Bluetooth.
It connects to the same server as the ESP32-S3 one, over USB.

> **Nothing here has been built yet.** The firmware compiles but has never run on an ESP32-C6, and no 2.4 GHz or Bluetooth
> tag was there to try. The case has not been printed, and the board's size was taken from the seller's photo. The screen, the
> radio module and the mast sit as in the [ESP32-S3 case](../README.md#case), which was printed and works.
> For something proven, build that one. If you build this one, please report how it goes.

## Parts

- **ESP32-C6 Super Mini** with 4 MB flash and USB-C, such as [this pack of five on Amazon](https://www.amazon.com/dp/B0GD19KJ4B).
  Its pins come loose, so they have to be soldered on.
- **CC1101 module** for your region, the same as for the ESP32-S3: Ebyte E07-900M10S (868/915 MHz) on an 8-pin adapter board,
  [this one on eBay](https://www.ebay.com/itm/144715454017). Only needed for sub-GHz tags.
- **Screen**, optional: 0.96 inch OLED, 128 × 64, I2C, 4 pins (SSD1306).
- **Wires:** Dupont, 10 cm, socket on both ends. Eight for the radio. The screen needs two more and **two Y wires** (one
  socket to two), because this board has only one GND and one 3V3 pin. Without a screen, no Y wires are needed.
- An 82 mm wire antenna for 915 MHz, if the module came without one.

The links are not sponsored, and listings can change. Other ESP32-C6 boards can run the firmware, but do not fit this case.

## 1. Flash it

Before the case is closed, since the buttons are not reachable afterward:

```
esptool --chip esp32c6 --port PORT write_flash 0x0 firmware-bin/oepl_usb_radio_c6_untested.bin
```

If it is not found, hold BOOT, press RST once, let go of BOOT and try again. The screen needs firmware 43 or newer. Later versions
can be installed from the server's web page, under Settings, Updates.

## 2. Solder the pins

The long ends have to stick out of the **back**, the side without the USB port, and the solder goes on the side with the
parts. The board lies upside down in the case, with the pins up. Keep the solder tails short, 1.5 mm or less.

## 3. Connect it

Do this with the USB cable unplugged.

![The ESP32-C6 in the middle, connected with the radio module and the screen](images/wiring.png)

| CC1101 module | ESP32-C6 |
|---|---|
| VCC | 3V3, through a Y wire (**never 5V**, it destroys the module) |
| GND | GND, through a Y wire |
| SCK | 0 |
| MOSI | 1 |
| MISO | 7 |
| CSN | 4 |
| GDO0 | 5 |
| GDO2 | 6 |

| Screen | ESP32-C6 |
|---|---|
| VCC | 3V3, through the same Y wire |
| GND | GND, through the same Y wire |
| SCL | 20 |
| SDA | 19 |

The colors are only an example. Go by the names printed on your boards. Some screens have VCC and GND the other way round.

## 4. Print the case

![The case taken apart, with dimensions in millimeters](images/exploded.jpg)

Closed it is 104.1 × 33.8 × 38 mm, or 98 mm high with the mast. About 55 g of plastic, and no part should need supports.

**Print the two fit tests first.** They take a few minutes each, and show whether your board and screen fit.

![The two fit tests](images/fit-tests.jpg)

- `1-c6-fit-test`: the board goes in face down, USB port first, at an angle. A USB cable should plug in all the way.
- `2-screen-fit-test`: try it with the back plate, number 5.
- `3-base`: PETG or PLA. It tips over easily with the mast on, so stick it down with foam tape.
- `4-lid-with-screen`: two colors, the second only in the first three layers.
- `5-screen-back-plate`: clicks in behind the screen and holds it in the lid.
- `6-mast`: holds the antenna straight. Print it with a brim, and in plastic without metal or carbon.

`stl/` has the same parts as plain STL files, with the lid in one color. `source/` has the CAD source. If your board differs,
its length, width and thickness are at the top of `source/base.part`, and `c6_test.part` has the same three.

## 5. Put it together

![The open case with its wires, and the lid from below with the screen in it](images/inside.jpg)

1. Put the ESP32-C6 in face down, USB port into its opening first, then push the other end down.
2. Lay the radio module in face down, with its pins toward the middle. Feed the antenna wire up through the mast and stand the mast in its seat.
3. Peel the film off the screen, lay it in the lid and click the back plate in.
4. Push the wires on, and fold them into the space between the two boards.
5. Press the lid on until it clicks. The slots on its long sides are for lifting it off again.

## 6. Use it

Plug it into the server. `install.sh` sets the server up to find it by itself, and a container needs the USB device passed through.

- **Sub-GHz:** works by itself while no ESP32-S3 is connected. Its channel is the one the server was started with.
- **2.4 GHz and Bluetooth:** in Settings. Bluetooth is off at first.
- **Screen:** switch it on under Settings, Screen.

The limits of the 2.4 GHz and Bluetooth part are in the [main README](../README.md#24-ghz-and-bluetooth-tags-untested).
