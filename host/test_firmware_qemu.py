"""Runs the real compiled firmware (UART build) in Espressif's ESP32-S3 emulator and talks to it.

Build it first with scripts/build.ps1 -Link uart, and -Link sc01-test for Sc01. There is no CC1101 in the emulator, so this covers
the link, the safety settings and the image storage, but nothing about radio reception or sending.
"""

import os
import pathlib
import random
import shutil
import socket
import struct
import subprocess
import tempfile
import time
import unittest

import tagimage
import screen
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
    IMAGE, WORK = IMAGE, "uart"

    @classmethod
    def setUpClass(cls):
        qemu = next((ESP / "tools/tools/qemu-xtensa").rglob("qemu-system-xtensa.exe"))
        cls.dir = tempfile.mkdtemp()
        flash = pathlib.Path(cls.dir) / "flash.bin"
        flash.write_bytes(cls.IMAGE.read_bytes().ljust(4 * 1024 * 1024, b"\xff"))
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            number = s.getsockname()[1]
        with socket.socket() as s:
            s.bind(("127.0.0.1", 0))
            cls.debugger = s.getsockname()[1]
        cls.proc = subprocess.Popen(
            [qemu, "-machine", "esp32s3", "-display", "none", "-monitor", "none",
             "-drive", f"file={flash.as_posix()},if=mtd,format=raw",
             "-gdb", f"tcp:127.0.0.1:{cls.debugger}", "-serial", f"tcp:127.0.0.1:{number},server=on,wait=off"],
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
        self.assertEqual(self.radio.fw_version, 44)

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

    def memory(self, *steps):
        """Reads (name, size) or writes (name, bytes) in the running firmware, as a debugger does."""
        nm = next((ESP / "tools/tools/xtensa-esp-elf").rglob("xtensa-esp32s3-elf-nm.exe"))
        elf = ESP / "work" / self.WORK / "build/oepl_usb_radio.elf"
        names = {p[2]: int(p[0], 16) for p in map(str.split, subprocess.check_output([nm, elf], text=True).splitlines()) if len(p) == 3}
        out = []
        with socket.create_connection(("127.0.0.1", self.debugger), 5) as s:
            def ask(text):
                s.sendall(f"${text}#{sum(text.encode()) & 255:02x}".encode())
                got = b""
                while b"#" not in got or len(got.split(b"#")[-1]) < 2:
                    got += s.recv(65536)
                s.sendall(b"+")
                return got[got.index(b"$") + 1:got.rindex(b"#")].decode()

            ask("?")
            for name, what in steps:
                if isinstance(what, bytes):
                    self.assertEqual(ask(f"M{names[name]:x},{len(what):x}:{what.hex()}"), "OK")
                else:
                    out.append(b"".join(bytes.fromhex(ask(f"m{names[name] + i:x},100")) for i in range(0, what, 256)))
            ask("D")
        return out

    def test_new_tags_setting(self):
        """The computer's choice arrives; a build option once kept every new tag out."""
        for flags in (0, v2.LEARNING, v2.LOCKED):
            self.radio.set_channel(0, flags)
            self.assertEqual(self.memory(("lockMode", 256))[0][0], flags >> 1)

    def test_y_screen(self):
        """What the screen would show, as the emulator has none."""
        radio = self.radio
        self.assertTrue(radio.caps & v2.CAP_SCREEN)
        self.assertEqual(radio.screen_address(), 0)

        def shown():
            time.sleep(0.6)
            self.status()
            return b"".join(radio.request(v2.SCREEN_READ, struct.pack("<H", i))[1] for i in range(0, 1024, 32))

        def moved(picture):
            """The four places the picture can be in, against burn-in."""
            grid = [[picture[y // 8 * 128 + x] >> y % 8 & 1 for x in range(128)] for y in range(64)]
            out = []
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    b = bytearray(1024)
                    for y in range(64):
                        for x in range(128):
                            if 0 <= x - dx < 128 and 0 <= y - dy < 64 and grid[y - dy][x - dx]:
                                b[y // 8 * 128 + x] |= 1 << y % 8
                    out.append(bytes(b))
            return out

        with self.assertRaisesRegex(v2.LinkError, "invalid parameter"):
            radio.request(v2.SCREEN_DATA, struct.pack("<H", 1020) + bytes(5))
        pictures = {"error": shown()}
        for layout in range(4):
            page = screen.Page(layout >= 2)
            page.head("LAYOUT", str(layout))
            page.center(30, "Test")
            mine = page.wire(layout)
            self.memory(("gSubGigWiring", b"\x0f"))
            radio.show_screen(mine, None, v2.SCREEN_ON | layout, 0x60)
            self.assertIn(shown(), moved(mine))
            self.memory(("gSubGigWiring", b"\0"))
            pictures[f"error{layout}"] = shown()
            self.assertNotIn(pictures[f"error{layout}"], moved(mine))
        self.assertIn(pictures["error0"], moved(pictures["error"]))
        self.memory(("gSubGigWiring", b"\x0f"))
        for layout in (0, 2):
            radio.show_screen(mine, None, v2.SCREEN_ON | layout, 0x60)
            time.sleep(21)  # the radio notices after 5 s, and waits 15 s more
            pictures[f"noserver{layout}"] = self.memory(("shown", 1024))[0]
            self.assertNotIn(pictures[f"noserver{layout}"], moved(mine))
            radio = self.__class__.radio = v2.Radio(self.port, reply_timeout=0.5)
            radio.connect(timeout=15)
        self.assertIn(shown(), moved(mine))  # back to the server's
        if os.environ.get("SCREEN_PICTURES"):
            for name, data in pictures.items():
                pathlib.Path(os.environ["SCREEN_PICTURES"], name + ".bin").write_bytes(data)

    def settled(self, areas):
        """The hub's state once it has drawn so many areas."""
        end = time.monotonic() + 5
        while (info := self.radio.hub_info()).areas != areas % 256:
            self.assertLess(time.monotonic(), end)
            time.sleep(0.02)
        return info

    def test_x_hub(self):
        """The color touchscreen. The emulator has none, so its areas are unpacked and counted, but go nowhere."""
        radio = self.radio
        self.assertTrue(radio.caps & v2.CAP_HUB)
        info = radio.hub_info()
        self.assertEqual((info.present, info.lux, info.temperature, info.areas), (False, None, None, 0))
        rows = b"".join(struct.pack(">H", (i * 7919) & 0xFFFF if i % 5 == 0 else 0x10C2) for i in range(480 * 16))
        radio.hub_draw(0, 304, 480, 16, rows)
        info = self.settled(1)
        self.assertEqual((info.crc, info.bad), (v2.crc16(rows), 0))
        noise = random.Random(1).randbytes(480 * 16 * 2)  # does not get smaller, so it goes in parts
        radio.hub_draw(0, 0, 480, 16, noise)
        info = self.settled(3)
        self.assertEqual((info.crc, info.bad), (v2.crc16(noise[480 * 8 * 2:]), 0))
        for x, y, w, h in ((0, 0, 0, 1), (1, 0, 480, 1), (0, 305, 480, 16), (0, 0, 480, 17), (65535, 0, 2, 1)):
            with self.assertRaisesRegex(v2.Refused, "invalid parameter"):
                radio.request(v2.HUB_DRAW, struct.pack("<HHHHH", x, y, w, h, 10))
        with self.assertRaisesRegex(v2.Refused, "invalid parameter"):
            radio.request(v2.HUB_DATA, struct.pack("<H", 8190) + bytes(3))
        radio.hub_draw(0, 0, 480, 16, rows, True)
        self.assertEqual(self.settled(4).crc, v2.crc16(rows))
        radio.request(v2.HUB_DATA, struct.pack("<H", 0) + b"garbage!")
        radio.request(v2.HUB_DRAW, struct.pack("<HHHHH", 0, 0, 8, 8, 8))
        self.assertEqual(self.settled(5).bad, 1)
        radio.hub_beep([(880, 60), (0, 30), (1320, 90)])
        radio.hub_beep([])
        with self.assertRaisesRegex(v2.Refused, "bad length"):
            radio.request(v2.HUB_BEEP, bytes(17 * 4))
        # now it finds a touchscreen for a while, whose controller then says nothing for 2 s
        radio.hub_set(v2.HUB_PULSE, 200, (0, 60, 0))
        epoch = radio.hub_info().epoch
        self.memory(("panelTried", b"\x01"), ("answering", b"\x01"))
        end = time.monotonic() + 8
        while (info := radio.hub_info()).epoch == epoch:
            self.assertLess(time.monotonic(), end, "the panel's start-up did not end")
            time.sleep(0.05)
        self.assertTrue(info.present)
        if self.WORK == "uart":
            self.assertNotEqual(self.memory(("lightEncoder", 4), ("oled", 1024))[0][:4], bytes(4))
        radio.hub_draw(0, 0, 480, 16, rows)
        self.assertEqual(self.settled(6).crc, v2.crc16(rows))
        while radio.hub_info().present:
            self.assertLess(time.monotonic(), end + 8)
            time.sleep(0.1)
        self.assertEqual(self.status().tx_frames, 0)

    def test_never_transmits_by_itself(self):
        self.assertEqual(self.status().tx_frames, 0)

    def test_z_reconnects_after_a_program_stopped(self):
        time.sleep(5.5)  # the firmware leaves protocol v2 after 5 s without a word
        again = v2.Radio(self.port, reply_timeout=0.5)
        again.connect(timeout=15)
        self.assertEqual(again.fw_version, 44)


@unittest.skipUnless((ESP / "work/sc01-test/build/oepl_usb_radio_sc01-test.bin").exists(), "build it with -Link sc01-test")
class Sc01(Firmware):
    """The one for a WT32-SC01 Plus. Its panel is not in the emulator either."""
    IMAGE, WORK = ESP / "work/sc01-test/build/oepl_usb_radio_sc01-test.bin", "sc01-test"

    def test_a_kind_of_board(self):
        self.assertEqual(self.radio.firmware(), ("44-sc01", False))

    def test_stats(self):
        """No more than a check that they make sense: the emulator's speed says nothing about real parts."""
        self.assertTrue(self.radio.caps & v2.CAP_HUB_STATS)
        before = self.radio.hub_stats()
        time.sleep(1)
        s = self.radio.hub_stats()
        self.assertGreater((s.us - before.us) % 2 ** 32, 300_000)
        self.assertLess(max(s.busy(before)), 90)
        self.assertTrue(0 < s.ram_lowest <= s.ram_free < s.ram < 512 * 1024, s)
        self.assertTrue(s.pictures_kb * 1024 < s.ram and s.main_stack > 500, s)

    def test_xx_screen_without_a_radio(self):  # after x, which counts from 0, and before y, which fakes a CC1101
        """With its CC1101 missing it shows an error, unless the computer says that it knows."""
        for flags, own in ((0, 1), (v2.HUB_NO_RADIO, 0)):
            self.radio.hub_set(flags, 200, (0, 0, 0))
            areas = self.radio.hub_info().areas
            self.memory(("panelTried", b"\x01"), ("answering", b"\x01"))
            time.sleep(0.7)
            self.radio.hub_draw(0, 0, 480, 16, bytes(480 * 16 * 2))
            self.settled(areas + 1)
            time.sleep(0.5)
            self.assertEqual(self.memory(("local", 1))[0][0], own)
            while self.radio.hub_info().present:
                time.sleep(0.1)


if __name__ == "__main__":
    unittest.main()
