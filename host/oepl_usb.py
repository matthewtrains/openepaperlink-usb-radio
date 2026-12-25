"""Test program for the ESP32-S3 USB radio. It never writes firmware to a board.

  python oepl_usb.py ports
  python oepl_usb.py check  --port COM5
  python oepl_usb.py listen --port COM5 --channel 203
  python oepl_usb.py send   --port COM5 --channel 203
"""

from __future__ import annotations

import argparse
import struct
import sys
import time

import v2link as v2

CHANNELS = [*range(100, 106), *range(200, 206)]


def log(text: str) -> None:
    print(f"{time.strftime('%H:%M:%S')}  {text}", flush=True)


def open_port(name: str, kind: str = "subghz", ask_strangers: bool = True):
    if name == "usb":
        import usbport

        return usbport.UsbPort(kind, ask_strangers)
    import serial

    port = serial.Serial()
    port.port = name
    port.baudrate = 115200
    port.timeout = 0.01
    port.write_timeout = 2
    # On an ESP32 these lines can reset the board or start its bootloader
    port.dtr = False
    port.rts = False
    port.open()
    return port


def wiring_report(radio: v2.Radio) -> bool:
    for bit, name in v2.WIRES:
        log(f"  {'OK     ' if radio.wiring & bit else 'MISSING'}  {name}")
    return radio.wiring == 0x0F and bool(radio.caps & v2.CAP_SUBGHZ)


def cmd_ports(_args) -> int:
    from serial.tools import list_ports

    found = sorted(list_ports.comports())
    for p in found:
        kind = "  <- ESP32 USB port" if p.vid == 0x303A else ""
        print(f"{p.device}: {p.description}{kind}")
    if not found:
        print("No serial ports found.")
    return 0


def cmd_check(radio: v2.Radio, _args) -> int:
    log("Wiring:")
    ok = wiring_report(radio)
    log("The radio module is ready." if ok else "Not ready: check the wires marked MISSING, with the power off.")
    return 0 if ok else 1


def cmd_listen(radio: v2.Radio, args) -> int:
    if not wiring_report(radio):
        return 1
    radio.allow_only([])  # nobody may be answered, so this never transmits
    radio.request(v2.HEARTBEAT)
    before = radio.status.rx_frames
    radio.set_channel(args.channel)
    log(f"Listening on channel {args.channel} for {args.minutes:g} min, without transmitting.")
    end = time.monotonic() + args.minutes * 60
    seen = 0
    while time.monotonic() < end:
        radio.poll()
        if radio.status.rx_frames - before != seen:
            seen = radio.status.rx_frames - before
            log(f"Heard {seen} frame(s)")
    log("PASS: the module receives tags." if seen else "Nothing heard. Tags may check in less often than this.")
    return 0 if seen else 1


def deliver(radio: v2.Radio, mac: bytes, dtype: int, data: bytes, minutes: float) -> bool:
    """Offers one image to the tag and waits until the tag confirms it."""
    import tagimage

    ver = tagimage.version(data)
    radio.send_data(ver, data)  # stored in the radio, so it can answer the tag by itself
    radio.set_pending(mac, ver, len(data), dtype, ttl_min=max(2, int(minutes) + 2))
    end = time.monotonic() + minutes * 60
    while time.monotonic() < end:
        event = radio.poll()
        if event is None:
            continue
        kind, payload = event
        if payload[:8] != mac:
            continue
        if kind == v2.CHECKIN:
            rssi = struct.unpack_from("<b", payload, 12)[0]
            offered = payload[27] != 0
            log(f"Tag checked in, signal {rssi} dBm" + ("; image offered" if offered else ""))
        elif kind == v2.DATA_NEEDED:
            _, wanted, offset, length, _ = struct.unpack("<8s8sIIH", payload[:26])
            if wanted == ver:
                radio.send_data(ver, data, offset, length)
        elif kind == v2.BLOCK_SERVED:
            # a tag may ask for a full block in two halves, so two lines per block are normal
            blocks = (len(data) + v2.BLOCK_SIZE - 1) // v2.BLOCK_SIZE
            log(f"Sent {payload[18]} packets of block {payload[16] + 1} of {blocks}")
        elif kind == v2.XFER_COMPLETE:
            if payload[8:16] == ver:
                return True
            log("Tag confirmed something else; still waiting")
        elif kind == v2.XFER_TIMEOUT:
            return False
    return False


def cmd_send(radio: v2.Radio, args) -> int:
    import tagimage

    if not wiring_report(radio):
        return 1
    mac, kind = args.mac, tagimage.TYPES[args.type]
    done = 0
    try:
        radio.allow_only([mac])
        radio.set_channel(args.channel)
        log(f"Channel {args.channel}. Only tag {v2.format_mac(mac)} will be answered.")
        for number in range(1, args.repeat + 1):
            if args.image:
                img = tagimage.load_image(args.image, kind)
            else:
                img = tagimage.test_image(number, time.strftime("%Y-%m-%d %H:%M:%S"), args.title, kind)
            dtype, data = tagimage.encode(img, kind)
            log(f"Image {number} of {args.repeat} ready; waiting for the tag (up to {args.minutes:g} min)")
            if not deliver(radio, mac, dtype, data, args.minutes):
                log("FAIL: the tag did not take the image in time.")
                break
            done += 1
            log(f"Image {number}: the tag confirmed the whole image. Look at the tag: is it showing?")
    finally:
        try:
            radio.cancel(mac)
            radio.allow_only([])
            radio.set_channel(0)
            log("Radio switched off.")
        except (v2.LinkError, OSError):
            log("Could not switch the radio off; unplug it. It answers no tags after a restart.")
    log(f"{done} of {args.repeat} images delivered.")
    return 0 if done == args.repeat else 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("ports", help="list serial ports").set_defaults(func=cmd_ports)
    check = sub.add_parser("check", help="test USB and the wiring; the radio stays off")
    check.set_defaults(func=cmd_check)
    listen = sub.add_parser("listen", help="receive only")
    listen.set_defaults(func=cmd_listen)
    send = sub.add_parser("send", help="send images to one tag")
    send.set_defaults(func=cmd_send)
    for p in (check, listen, send):
        p.add_argument("--port", required=True, help="serial port, or usb for direct USB (Linux)")
    for p in (listen, send):
        p.add_argument("--channel", type=int, required=True, choices=CHANNELS, metavar="100-105|200-205")
        p.add_argument("--minutes", type=float, default=30, help="how long to wait (default 30)")
    send.add_argument("--mac", help="the tag's MAC; asked for when left out")
    send.add_argument("--image", help="a picture instead of the test image")
    send.add_argument("--type", type=lambda t: int(t, 16), default=0x82, choices=range(0x80, 0x86), metavar="80-85",
                      help="tag type: 80 and 81 are 7.4\", 82 is 2.9\" (default), 83 is 4.2\", 84 is 5.8\", 85 is 2.1\"")
    send.add_argument("--repeat", type=int, default=1)
    send.add_argument("--title", default="USB radio test", help="text in the colored bar of the test image")
    args = parser.parse_args()
    if args.command == "ports":
        return cmd_ports(args)
    if args.command == "send":
        if args.image and args.repeat != 1:
            parser.error("--repeat only works with the test image: a tag ignores a picture it already has")
        try:
            args.mac = v2.parse_mac(args.mac or input("MAC of the test tag: "))
        except ValueError as err:
            parser.error(str(err))
    try:
        port = open_port(args.port)
        try:
            radio = v2.Radio(port)
            radio.connect()
            log(f"Connected over {args.port} (radio firmware {radio.fw_version:04X})")
            return args.func(radio, args)
        finally:
            port.close()
    except KeyboardInterrupt:
        log("Stopped.")
    except (v2.LinkError, OSError) as err:
        log(f"FAIL: {err}")
    return 1


if __name__ == "__main__":
    sys.exit(main())
