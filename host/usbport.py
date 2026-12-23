"""The S3's USB connection without a serial port, for containers that get only the raw USB device.

TrueNAS passes /dev/bus/usb/... into a container but not /dev/ttyACM0. Needs pyusb (python3-usb).
"""

from __future__ import annotations

import usb.core
import usb.util

VENDOR, PRODUCT = 0x303A, 0x1001  # the ESP32-S3's built-in USB serial port
EP_OUT, EP_IN = 0x01, 0x81
INTERFACES = (0, 1)  # control and data; the third one is JTAG and stays unused


class UsbPort:
    """What v2link.Radio needs from a port. DTR and RTS are never sent: they can reset the board."""

    in_waiting = 4096  # a read returns as soon as the S3 pauses

    def __init__(self, timeout_ms: int = 10):
        found = list(usb.core.find(find_all=True, idVendor=VENDOR, idProduct=PRODUCT))
        if len(found) != 1:
            raise OSError(f"expected one ESP32-S3 on USB, found {len(found)}")
        self.dev = found[0]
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

    def read(self, _n: int) -> bytes:
        try:
            return self.dev.read(EP_IN, 4096, self.timeout_ms).tobytes()
        except usb.core.USBTimeoutError:
            return b""

    def write(self, data: bytes) -> None:
        if self.dev.write(EP_OUT, data, 2000) != len(data):
            raise OSError("the S3 did not take all data")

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
