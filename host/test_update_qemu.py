"""Updates over the cable with the real compiled firmware (UART build) in Espressif's ESP32-S3 emulator.

Build it first with scripts/build.ps1 -Link uart."""

import hashlib
import pathlib
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

import v2link as v2
from test_firmware_qemu import ESP, IMAGE, Firmware, SocketPort

FOLDER = pathlib.Path(__file__).parent / "www" / "firmware"


def next_version(image: bytes) -> bytes:
    """The same program with a higher number, and checksums that fit."""
    old = image[48:50]
    new = b"%d" % (int(old) + 1)
    delta = old[0] ^ new[0] ^ old[1] ^ new[1]
    body = bytearray(image[:48] + new + image[50:-32])
    body[-1] ^= delta
    return bytes(body) + hashlib.sha256(body).digest()


class Update(unittest.TestCase):
    memory = Firmware.memory

    def setUp(self):
        self.dir = tempfile.mkdtemp()
        self.flash = pathlib.Path(self.dir) / "flash.bin"
        self.flash.write_bytes(IMAGE.read_bytes().ljust(4 * 1024 * 1024, b"\xff"))
        self.image = (FOLDER / "uart.bin").read_bytes()
        self.old = self.image[48:80].split(b"\0")[0].decode()
        self.new = f"{int(self.old[:2]) + 1}-uart"
        self.power_on()

    def tearDown(self):
        self.power_off()
        shutil.rmtree(self.dir, ignore_errors=True)

    def power_on(self):
        numbers = []
        for _ in range(2):
            with socket.socket() as s:
                s.bind(("127.0.0.1", 0))
                numbers.append(s.getsockname()[1])
        self.debugger = numbers[1]
        qemu = next((ESP / "tools/tools/qemu-xtensa").rglob("qemu-system-xtensa.exe"))
        self.proc = subprocess.Popen(
            [qemu, "-machine", "esp32s3", "-display", "none", "-monitor", "none",
             "-drive", f"file={self.flash.as_posix()},if=mtd,format=raw",
             "-gdb", f"tcp:127.0.0.1:{numbers[1]}", "-serial", f"tcp:127.0.0.1:{numbers[0]},server=on,wait=off"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.port = SocketPort(numbers[0])
        self.connect()

    def power_off(self):
        self.port.sock.close()
        self.proc.kill()
        self.proc.communicate()

    def connect(self):
        self.radio = v2.Radio(self.port, reply_timeout=0.5)
        self.radio.connect(timeout=25)

    def test_unusable_firmware_is_refused(self):
        damaged = bytearray(self.image)
        damaged[len(damaged) // 2] ^= 1
        for image in (bytes(damaged), (FOLDER / "usb.bin").read_bytes()):  # the second is for another board
            with self.assertRaises(v2.Refused):
                self.radio.send_firmware(image)
            self.assertEqual(self.radio.firmware(), (self.old, False))
        with self.assertRaises(v2.Refused):
            self.radio.request(v2.FW_BEGIN, (2 ** 31).to_bytes(4, "little"))
        self.power_off()
        self.power_on()
        self.assertEqual(self.radio.firmware(), (self.old, False))

    def test_goes_back_without_a_word(self):
        self.radio.send_firmware(next_version(self.image))
        self.connect()
        self.assertEqual(self.radio.firmware(), (self.new, True))
        with self.assertRaisesRegex(v2.Refused, "busy"):  # not another one before this one is proven
            self.radio.request(v2.FW_BEGIN, len(self.image).to_bytes(4, "little"))
        self.memory(("keepWithinMs", (1).to_bytes(4, "little")))
        time.sleep(1)
        self.connect()
        self.assertEqual(self.radio.firmware(), (self.old, False))

    def test_goes_back_after_a_power_cut(self):
        self.radio.send_firmware(next_version(self.image))
        self.connect()
        self.assertEqual(self.radio.firmware(), (self.new, True))
        self.power_off()
        self.power_on()
        self.assertEqual(self.radio.firmware(), (self.old, False))

    def test_stays_once_it_is_kept(self):
        self.radio.send_firmware(next_version(self.image))
        self.connect()
        self.radio.keep_firmware()
        self.assertEqual(self.radio.firmware(), (self.new, False))
        self.power_off()
        self.power_on()
        self.assertEqual(self.radio.firmware(), (self.new, False))


if __name__ == "__main__":
    unittest.main()
