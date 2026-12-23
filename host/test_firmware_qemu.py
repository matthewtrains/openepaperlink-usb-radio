"""Runs the real compiled firmware (UART build) in Espressif's ESP32-S3 emulator and talks to it.

Build it first with scripts/build.ps1 -Link uart. There is no CC1101 in the emulator, so this covers
the link, the safety settings and the image storage, but nothing about radio reception or sending.
"""

import pathlib
import shutil
import socket
import subprocess
import tempfile
import time
import unittest

import tagimage
import v2link as v2

ESP = pathlib.Path.home() / "esp"
IMAGE = pathlib.Path(__file__).parent.parent / "firmware-bin" / "oepl_usb_radio_uart.bin"
MAC = v2.parse_mac("0011223344556677")


class SocketPort:
    in_waiting = 4096

    def __init__(self, number):
        end = time.monotonic() + 10
        while True:
            try:
                self.sock = socket.create_connection(("127.0.0.1", number), 1)
                break
            except OSError:
                if time.monotonic() > end:
                    raise
                time.sleep(0.1)
        self.sock.settimeout(0.01)

    def read(self, n):
        try:
            return self.sock.recv(n)
        except TimeoutError:
            return b""

    def write(self, data):
        self.sock.sendall(data)


class Firmware(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        qemu = next((ESP / "tools/tools/qemu-xtensa").rglob("qemu-system-xtensa.exe"))
        cls.dir = tempfile.mkdtemp()
        flash = pathlib.Path(cls.dir) / "flash.bin"
        flash.write_bytes(IMAGE.read_bytes().ljust(4 * 1024 * 1024, b"\xff"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            number = s.getsockname()[1]
        cls.proc = subprocess.Popen(
            [qemu, "-machine", "esp32s3", "-display", "none", "-monitor", "none",
             "-drive", f"file={flash.as_posix()},if=mtd,format=raw",
             "-serial", f"tcp:127.0.0.1:{number},server=on,wait=off"],
            stdout=subprocess.DEVNULL, stderr=subprocess.PIPE)
        cls.port = SocketPort(number)
        cls.radio = v2.Radio(cls.port, reply_timeout=0.5)
        cls.radio.connect(timeout=25)

    @classmethod
    def tearDownClass(cls):
        cls.port.sock.close()
        cls.proc.kill()
        cls.proc.communicate()
        shutil.rmtree(cls.dir, ignore_errors=True)

    def status(self):
        self.radio.request(v2.HEARTBEAT)
        return self.radio.status

    def test_reports_missing_module(self):
        self.assertEqual(self.radio.wiring, 0)
        self.assertFalse(self.radio.caps & v2.CAP_SUBGHZ)
        self.assertEqual(self.radio.fw_version, 0x25)

    def test_refuses_unknown_channel(self):
        for channel in (99, 106, 150, 206):
            with self.assertRaisesRegex(v2.LinkError, "invalid parameter"):
                self.radio.set_channel(channel)
        self.radio.set_channel(0)

    def test_stores_and_drops_an_image(self):
        kind, data = tagimage.encode(tagimage.test_image(1, "now"))
        ver = tagimage.version(data)
        before = self.status()
        self.radio.allow_only([MAC])
        self.radio.send_data(ver, data)
        self.radio.set_pending(MAC, ver, len(data), kind, 10)
        st = self.status()
        self.assertEqual((st.pending, st.cache_used_kb), (1, 12))  # 9472 bytes are three 4 KB blocks
        self.radio.cancel(MAC)
        st = self.status()
        self.assertEqual((st.pending, st.cache_used_kb), (0, 0))
        self.assertEqual((st.crc_errors, st.overflows), (before.crc_errors, before.overflows))

    def test_damaged_frame_is_survived(self):
        before = self.status().crc_errors
        self.port.write(b"\x05garbage\x00")
        self.assertEqual(self.status().crc_errors, before + 1)

    def test_never_transmits_by_itself(self):
        self.assertEqual(self.status().tx_frames, 0)

    def test_z_reconnects_after_a_program_stopped(self):
        time.sleep(5.5)  # the firmware leaves protocol v2 after 5 s without a word
        again = v2.Radio(self.port, reply_timeout=0.5)
        again.connect(timeout=15)
        self.assertEqual(again.fw_version, 0x25)


if __name__ == "__main__":
    unittest.main()
