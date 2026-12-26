"""Shows the hub's pages on its touchscreen with made-up tags, without a server and without a CC1101.

  python try_screen.py --port PORT

Nothing is sent to any tag. Close it with Ctrl+C. Needs pyserial and Pillow."""

import argparse
import io
import tempfile
import time

from PIL import Image, ImageDraw

import hub
import screen
import store as store_module
import tagimage
import v2link as v2

NAMES = [("Fridge", "36.4 °F", -52), ("Freezer", "0.2 °F", -67), ("Laundry", "18 min", -58), ("Front door", "", -84), ("Desk", "", -66),
         ("Garage", "", -73), ("Kitchen board", "", -49), ("Office door", "", -71)] + [(f"Shelf {i}", "", -55 - i) for i in range(1, 10)]


def picture(title: str, big: str) -> bytes:
    img = Image.new("RGB", (296, 128), "white")
    draw = ImageDraw.Draw(img)
    draw.rectangle((0, 0, 296, 30), fill="#c00000")
    draw.text((10, 15), title, "white", hub.font(22), anchor="lm")
    draw.text((148, 80), big, "black", hub.font(58), anchor="mm")
    data = io.BytesIO()
    img.save(data, "PNG")
    return data.getvalue()


def example(folder: str, clock=time.time) -> hub.Hub:
    """A hub with 17 made-up tags. One of them has gone quiet."""
    now = clock()
    store = store_module.Store(folder)
    for n, (name, big, rssi) in enumerate(NAMES):
        mac = store.add(f"44670900000000{n + 1:02X}", name, "Kitchen" if n < 3 else "")
        store.tags[mac].update(hw=tagimage.DEFAULT, seen=int(now - 20 - 7 * n - (7300 if name == "Front door" else 0)), rssi=rssi, battery_mv=2900 - n * 10)
        if big:
            store.set_picture(mac, picture(name, big))
            store.delivered(mac, store.pictures[mac].version)
            store.tags[mac]["sent_at"] = int(now - 100 * n)
    small = screen.Screen(store, clock)
    small.channel = "203"
    h = hub.Hub(store, small, clock)
    texts = [("Front door has not checked in for an hour", True), ("Freezer is showing its new picture", False), ("Freezer has a new picture waiting", False),
             ("The radio is online", False), ("Kitchen board checked in for the first time", False), ("Desk is back", False)]
    events = [{"time": now - 420 * i, "text": text, "bad": bad} for i, (text, bad) in enumerate(texts)][::-1]
    h.events = lambda: events
    return h


def show(radio: v2.Radio, h: hub.Hub, going=lambda: True) -> None:
    kind = radio.firmware()[0] if radio.caps & v2.CAP_UPDATE else ""
    h.restart()
    h.extras, h.without_radio = not kind.endswith("-sc01"), True
    told = ""
    while going():
        event = radio.poll()
        if event and event[0] == v2.HUB_TOUCH:
            h.touch(radio, event[1])
        h.step(radio)
        if h.found and h.found != told:
            told = h.found
            print("The touchscreen answers. Try it." if told == "yes" else "No touchscreen answers yet.", flush=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", required=True, help="serial port, or usb for direct USB (Linux)")
    args = parser.parse_args()
    from oepl_usb import open_port
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as folder:
        port = open_port(args.port)
        h = example(folder)
        try:
            radio = v2.Radio(port)
            radio.connect()
            print(f"Connected, firmware {radio.fw_version}.")
            if not radio.caps & v2.CAP_HUB:
                raise SystemExit("This firmware cannot use a touchscreen. It has to be version 44 or newer, for an ESP32-S3.")
            show(radio, h)
        except KeyboardInterrupt:
            print("Closed.")
        finally:
            port.close()
            h.store.history.close()


if __name__ == "__main__":
    main()
