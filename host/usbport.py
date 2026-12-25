"""The radio's USB connection without a serial port, for containers that get only the raw USB device.

TrueNAS passes /dev/bus/usb/... into a container but not /dev/ttyACM0. Needs pyusb (python3-usb).

Every ESP32 with its own USB port looks the same from outside. So a radio is asked what it is, and that is kept until
it is plugged in again.
"""

from __future__ import annotations

import threading

import usb.core
import usb.util

VENDOR, PRODUCT = 0x303A, 0x1001  # the built-in USB serial port of an ESP32-S3 or C6
EP_OUT, EP_IN = 0x01, 0x81
INTERFACES = (0, 1)  # control and data; the third one is JTAG and stays unused

lock = threading.Lock()
kinds: dict[tuple[int, int], str] = {}  # what a device turned out to be, by its USB address
tried: dict[tuple[int, int], int] = {}
in_use: set[tuple[int, int]] = set()


def choose(there: list[tuple[int, int]], kind: str, ask_strangers: bool) -> tuple[int, int] | None:
    """The device to open for a radio of this kind: a known one, else the stranger that was asked the least."""
    for known in (kinds, tried):
        for gone in [key for key in known if key not in there]:
            del known[gone]
    free = [key for key in there if key not in in_use]
    known = [key for key in free if kinds.get(key) == kind]
    strangers = [key for key in free if key not in kinds] if ask_strangers else []
    if known or not strangers:
        return known[0] if known else None
    key = min(strangers, key=lambda k: tried.get(k, 0))
    tried[key] = tried.get(key, 0) + 1
    return key


class UsbPort:
    """What v2link.Radio needs from a port. DTR and RTS are never sent: they can reset the board."""

    in_waiting = 4096  # a read returns as soon as the radio pauses

    def __init__(self, kind: str = "subghz", ask_strangers: bool = True, timeout_ms: int = 10):
        with lock:
            found = {(d.bus, d.address): d for d in usb.core.find(find_all=True, idVendor=VENDOR, idProduct=PRODUCT)}
            self.key = choose(list(found), kind, ask_strangers)
            if self.key is None:
                raise OSError(f"no {'ESP32-S3' if kind == 'subghz' else 'ESP32-C6'} for it on USB")
            in_use.add(self.key)
        self.dev = found[self.key]
        self.timeout_ms = timeout_ms
        self.detached = []
        try:
            for number in INTERFACES:
                if self.dev.is_kernel_driver_active(number):
                    self.dev.detach_kernel_driver(number)
                    self.detached.append(number)
            for number in INTERFACES:
                usb.util.claim_interface(self.dev, number)
        except BaseException:
            self.close()
            raise

    def is_a(self, kind: str) -> None:
        kinds[self.key] = kind

    def read(self, _n: int) -> bytes:
        try:
            return self.dev.read(EP_IN, 4096, self.timeout_ms).tobytes()
        except usb.core.USBTimeoutError:
            return b""

    def write(self, data: bytes) -> None:
        if self.dev.write(EP_OUT, data, 2000) != len(data):
            raise OSError("the radio did not take all data")

    def close(self) -> None:
        for number in INTERFACES:
            try:
                usb.util.release_interface(self.dev, number)
            except usb.core.USBError:
                pass
        if self.detached:  # gives the serial port back to the system
            try:
                self.dev.attach_kernel_driver(self.detached[0])
            except usb.core.USBError:
                pass
        usb.util.dispose_resources(self.dev)
        in_use.discard(self.key)
