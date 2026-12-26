"""OpenEPaperLink access point for the USB radio, with the original's web page and interface.

  python3 server.py --port usb --channel 203 --data /var/lib/oepl
"""

from __future__ import annotations

import argparse
import asyncio
import collections
import ipaddress
import json
import logging
import os
import pathlib
import re
import socket
import time
import uuid
import warnings
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web

import history
import hub
import oepl_usb
import screen
import tagimage
import updates
import v2link as v2
from radioservice import FLAGS, RadioService
from store import COMMANDS, CONTENT_IMAGE, Store, clean_mac, clean_name

WWW = pathlib.Path(__file__).with_name("www")
VERSION = "usb-1"
MAX_BODY = 25 * 1024 * 1024
# The integration wants every field; only alias, channel, lock, language and repo mean something here
CONFIG = {"channel": 0, "subghzchannel": 0, "subghzspeed": 0, "alias": "OpenEPaperLink", "led": 0, "tft": 0,
          "language": 0, "maxsleep": 10, "stopsleep": 0, "preview": 1, "nightlyreboot": 0, "lock": 0,
          "sleeptime1": 0, "sleeptime2": 0, "ble": 0, "discovery": 0, "showtimestamp": 0, "wifipower": 0,
          "repo": "OpenEPaperLink/OpenEPaperLink", "env": "usb-radio", "timezone": "UTC0",
          "lowbatt": 2400} | screen.DEFAULTS | hub.DEFAULTS
SETTABLE = {"language": int, "preview": int, "showtimestamp": int, "timezone": str, "repo": str, "lowbatt": int}
UPDATE_CHECK_S = 24 * 3600
CHANNELS_24 = (11, 15, 20, 25, 26)  # those that the tags look for; 27 is one too, but the C6 cannot use it
SETTLE_S, CONFIRM_S = 10, 90  # an updated version has this long to reach the radio
QUIET_S = 3600  # without a check-in for this long, a tag counts as gone quiet
log = logging.getLogger("web")


def host_allowed(header: str) -> bool:
    """Only names that mean this machine, so a website cannot reach it through its own domain."""
    name = urlsplit("//" + header).hostname or ""
    try:
        ipaddress.ip_address(name)
        return True
    except ValueError:
        pass
    first, _, rest = name.partition(".")
    return first in ("localhost", socket.gethostname().lower()) and rest in ("", "local", "lan", "home", "home.arpa")


@web.middleware
async def guard(request: web.Request, handler):
    if not host_allowed(request.host):
        return web.Response(status=403, text="unknown host name; use the server's IP address")
    # Browsers name the page a request comes from; other websites may not use this server
    origin = request.headers.get("Origin")
    if origin and urlsplit(origin).netloc != request.host:
        return web.Response(status=403, text="request from another website")
    try:
        return await handler(request)
    except KeyError:
        return web.Response(status=400, text="Error: mac not found")
    except (ValueError, OSError, SyntaxError, Warning) as err:  # Pillow uses several of these
        log.info("%s: %s", request.path, err)
        return web.Response(status=400, text=f"Error: {err}" if type(err) is ValueError else "Error: file not readable")


def newest_firmware(running: str) -> tuple[int, bytes]:
    """The firmware that came with this server for the same kind of board, such as "usb" for "41-usb"."""
    kind = running.partition("-")[2]
    try:
        image = (WWW / "firmware" / f"{kind}.bin").read_bytes() if kind in ("usb", "uart", "c6", "sc01") else b""
    except OSError:
        return 0, b""
    number, _, its_kind = image[48:80].split(b"\0")[0].decode("ascii", "replace").partition("-")
    return (int(number), image) if number.isdecimal() and its_kind == kind else (0, b"")


class Server:
    def __init__(self, store: Store, radio: RadioService | None, second: RadioService | None = None):
        self.store, self.radio, self.second = store, radio, second  # the second is for 2.4 GHz and Bluetooth
        self.started = time.time()
        self.updates = updates.Updates(store.folder)
        self.clients: set[web.WebSocketResponse] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.stop = asyncio.Event()
        self.tasks: set[asyncio.Task] = set()
        # what happened since the start, for the modern page; check-ins apart, as there are many more
        self.events = collections.deque(maxlen=300)
        self.checkins = collections.deque(maxlen=300)
        self.known = {tag["mac"]: tag for tag in store.records()}
        for r in self.radios():
            r.hub.events = lambda: self.events
        now = time.time()
        self.quiet = {m for m, t in self.known.items() if t["lastseen"] and now - t["lastseen"] > QUIET_S}

    # --- live updates --------------------------------------------------------------------------

    def notify(self, mac: str) -> None:
        """Called from any thread."""
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._send_tag, mac)

    def _send_tag(self, mac: str) -> None:
        if mac not in self.store.tags:
            return
        tag = self.store.record(mac)
        self._note_changes(tag)
        if self.clients:
            self._spawn(self.send({"tags": [tag]}))

    def note(self, text: str, bad: bool = False) -> None:
        self.events.append({"time": int(time.time()), "text": text, "bad": bad})

    def _note_changes(self, tag: dict) -> None:
        mac, name = tag["mac"], tag["alias"] or tag["mac"]
        old, self.known[mac] = self.known.get(mac), tag
        if old is None:
            self.note(f"New tag found: {name}" if tag["lastseen"] else f"{name} was added")
            return
        if tag["lastseen"] != old["lastseen"]:
            self.checkins.append({"time": tag["lastseen"], "text": f"{name} checked in, {tag['RSSI']} dBm", "bad": False})
            if not old["lastseen"]:
                self.note(f"{name} checked in for the first time")
            elif mac in self.quiet:
                self.note(f"{name} is back")
            self.quiet.discard(mac)
        if tag["hash"] != old["hash"]:
            self.note(f"{name} has a new picture waiting")
        if tag["updatecount"] != old["updatecount"]:
            self.note(f"{name} is showing its new picture")

    def _note_quiet(self) -> None:
        now = time.time()
        for mac, tag in self.known.items():
            if tag["lastseen"] and now - tag["lastseen"] > QUIET_S and mac not in self.quiet:
                self.quiet.add(mac)
                self.note(f"{tag['alias'] or mac} has not checked in for an hour", True)

    def _spawn(self, coroutine) -> None:
        task = asyncio.ensure_future(coroutine)
        self.tasks.add(task)
        task.add_done_callback(self.tasks.discard)

    async def send(self, message: dict) -> None:
        for ws in list(self.clients):
            try:
                await asyncio.wait_for(ws.send_json(message), 5)
            except (ConnectionError, RuntimeError, asyncio.TimeoutError):
                self.clients.discard(ws)

    def state(self) -> dict:
        """Of the main radio, or of the second one if there never was a main one."""
        if self.radio is None:
            return {}
        only = self.second and self.second.state["connected"] and self.radio.state["reconnects"] < 0
        return self.second.state if only else self.radio.state

    def online(self) -> bool:
        return self.state().get("connected", False)

    def ap_state(self) -> int:
        """The original's codes: 1 online, 5 failed, 7 without radio."""
        return 7 if self.radio is None else 1 if self.online() else 5

    def sys(self) -> dict:
        now = int(time.time())
        fs = os.statvfs(self.store.folder) if hasattr(os, "statvfs") else None
        tags = self.store.records()
        return {"currtime": now, "heap": 0, "recordcount": len(tags), "dbsize": len(json.dumps(tags)),
                "littlefsfree": fs.f_bavail * fs.f_frsize if fs else 1 << 30, "apstate": self.ap_state(), "runstate": 2,
                "rssi": 0, "wifistatus": 3, "wifissid": "", "uptime": int(now - self.started), "lowbattcount": 0,
                "holiday": screen.holiday(self.store.config, now),
                "timeoutcount": sum(1 for t in tags if t["lastseen"] and now - t["lastseen"] > 3600)}

    async def ticker(self) -> None:
        shown = online = second = None
        while True:
            self._note_quiet()
            if self.radio and self.online() != online:
                if online is not None or self.online():
                    online = self.online()
                    self.note("The radio is online" if online else "The radio went offline", not online)
            if self.second and self.second.state["connected"] != second:
                if second is not None or self.second.state["connected"]:
                    second = self.second.state["connected"]
                    self.note(f"The 2.4 GHz and Bluetooth radio {'is online' if second else 'went offline'}", not second)
            if self.clients:
                await self.send({"sys": self.sys()})
                error = self.state().get("error", "")
                if error != shown and error:
                    await self.send({"errMsg": error})
                shown = error
            await asyncio.sleep(5)

    async def websocket(self, request: web.Request) -> web.WebSocketResponse:
        ws = web.WebSocketResponse(heartbeat=30)
        await ws.prepare(request)
        self.clients.add(ws)
        try:
            await ws.send_json({"sys": self.sys()})
            async for message in ws:
                if message.type == WSMsgType.ERROR:
                    break
        finally:
            self.clients.discard(ws)
        return ws

    # --- reading -------------------------------------------------------------------------------

    async def get_db(self, request: web.Request) -> web.Response:
        if "mac" in request.query:
            mac = clean_mac(request.query["mac"])
            return web.json_response({"tags": [self.store.record(mac)] if mac in self.store.tags else []})
        return web.json_response({"tags": self.store.records()[max(0, int(request.query.get("pos", 0))):]})

    async def image(self, request: web.Request) -> web.Response:
        try:
            data = self.store.raw(request.match_info["mac"])
        except KeyError:
            return web.Response(status=404)
        return web.Response(body=data, content_type="application/octet-stream")

    async def picture(self, request: web.Request) -> web.StreamResponse:
        """The newest picture of a tag, or the one it is showing, as a PNG."""
        mac = request.match_info["mac"]
        path = (self.store.shown_path if request.match_info["which"] == "shown" else self.store.image_path)(mac)
        try:
            data = path.read_bytes()
        except FileNotFoundError:
            return web.Response(status=404)
        return web.Response(body=data, content_type="image/png", headers={"Cache-Control": "max-age=86400"})

    async def activity(self, _request) -> web.Response:
        return web.json_response({"events": list(self.events), "checkins": list(self.checkins)})

    async def tag_history(self, request: web.Request) -> web.Response:
        mac, days = request.match_info["mac"], int(request.query.get("days", 7))
        if days not in history.STEPS or mac not in self.store.tags:
            raise ValueError("no such history")
        return web.json_response(await asyncio.to_thread(
            self.store.history.report, mac, days, self.config()["lowbatt"]))

    async def tag_type(self, request: web.Request) -> web.Response:
        try:
            kind = tagimage.TYPES[int(request.match_info["type"], 16)]
        except (KeyError, ValueError):
            return web.Response(status=404)
        return web.json_response(kind.as_json())

    def screen_found(self) -> str:
        found = [r.screen.found for r in (self.radio, self.second) if r and r.screen.found]
        return "yes" if "yes" in found else found[0] if found else ""

    def hub_info(self) -> dict:
        """The hub's touchscreen and sensors, such as for a REST sensor in Home Assistant."""
        found = next((r.hub for r in self.radios() if r.hub.found == "yes"), None)
        if not found:
            return {"found": False, "extras": True, "temperature": None, "humidity": None, "lux": None}
        warm = found.temperature
        return {"found": True, "extras": found.extras, "temperature": None if warm is None else round(warm, 1), "humidity": found.humidity, "lux": found.lux}

    def config(self) -> dict:
        channel = self.radio.channel if self.radio else self.store.config.get("subghzchannel", 0)
        more = {"ble": self.store.config.get("ble", 0)} if self.radio else {}
        if self.second:
            more["channel"] = self.second.channel
        return CONFIG | self.store.config | {"subghzchannel": channel} | more

    async def get_config(self, _request) -> web.Response:
        flags = {"C6": "0", "H2": "0", "TLSR": "0", "savespace": "0", "hasFlasher": "0", "hasBLE": "0", "hasSubGhz": "1"}
        return web.json_response(flags | {"apstate": str(self.ap_state())} | self.config())

    async def sysinfo(self, _request) -> web.Response:
        state = self.state()
        second = self.second.state if self.second else {"connected": False, "reconnects": -1, "error": ""}
        return web.json_response({
            "alias": self.config()["alias"], "env": "usb-radio", "buildtime": "0", "buildversion": VERSION, "sha": "",
            "psramsize": 0, "flashsize": 0, "rollback": False, "ap_version": 0x25, "ap_type": 0, "ap_typename": "USB radio",
            "channel": 0, "radio_tx": state.get("tx", 0), "radio_rx": state.get("rx", 0), "heapsize": 0, "fssize": 0,
            "resetreason": "", "crashed": False, "currtime": int(time.time()), "has_sws_flasher": 0,
            "hasC6": 0, "hasH2": 0, "hasTslr": 0, "hasFlasher": 0,
            "screen": self.screen_found(), "hub": self.hub_info(),
            # untested on real tags; the page shows its settings once there has been one
            "radio2": {"found": second["reconnects"] >= 0, "connected": second["connected"], "error": second["error"],
                       "subghz": bool(self.second and self.second.caps & v2.CAP_SUBGHZ)},
            "bluetooth": {"found": any(r.has_bluetooth() for r in self.radios()),
                          "note": next((n for r in self.radios() for n in (r.bluetooth_note, r.ble.error) if n and (r.bluetooth or r.bluetooth_note)), "")},
            "radio_error": state.get("error", ""), "radio_reconnects": max(0, state.get("reconnects", 0))})

    async def wifi_config(self, _request) -> web.Response:
        """The integration identifies an access point by this MAC. There is no WiFi here."""
        node = uuid.getnode()
        mac = ":".join(f"{node >> s & 0xFF:02X}" for s in range(40, -1, -8))
        return web.json_response({k: "" for k in ("ssid", "pw", "ip", "mask", "gw", "dns")} | {"mac": mac})

    async def backup(self, _request) -> web.Response:
        return web.json_response([[r] for r in self.store.records()],
                                 headers={"Content-Disposition": 'attachment; filename="tagDB.json"'})

    # --- changing ------------------------------------------------------------------------------

    async def add_tag(self, request: web.Request) -> web.Response:
        form = await request.post()
        self.store.add(str(form.get("mac", "")), str(form.get("alias", "")), str(form.get("room", "")))
        return web.Response(text="Tag added")

    async def restore(self, request: web.Request) -> web.Response:
        file = (await request.post()).get("file")
        if not isinstance(file, web.FileField):
            raise ValueError("no file")
        added, skipped = self.store.import_tags(file.file.read())
        return web.Response(text=f"{added} tag(s) added or updated, {skipped} skipped")

    async def upload(self, request: web.Request) -> web.Response:
        form = await request.post()
        mac = clean_mac(str(form.get("mac", "")))
        file = next((v for v in form.values() if isinstance(v, web.FileField)), None)
        if file is None:
            raise ValueError("parameters incomplete")
        self.store.configure(mac, {k: v for k, v in form.items() if isinstance(v, str)})
        data = await asyncio.to_thread(file.file.read)
        await asyncio.to_thread(self.store.set_picture, mac, data, str(form.get("dither", "1")) != "0",
                                int(str(form.get("contentmode", CONTENT_IMAGE))))
        return web.Response(text="Ok, saved")

    async def save_tag(self, request: web.Request) -> web.Response:
        form = dict(await request.post())
        mode = int(form.get("contentmode", 0))
        self.store.configure(clean_mac(str(form.get("mac", ""))), form)
        if mode not in (0, 24, 25):
            return web.Response(status=400, text="This content type is not supported by this server yet")
        return web.Response(text="Ok, saved")

    async def tag_command(self, request: web.Request) -> web.Response:
        form = await request.post()
        mac, name = clean_mac(str(form.get("mac", ""))), str(form.get("cmd", ""))
        if name == "del":
            title = self.store.tags[mac]["name"] or mac
            self.store.remove(mac)
            self.known.pop(mac, None)
            self.quiet.discard(mac)
            self.note(f"{title} was removed")
        elif name in COMMANDS or name in ("clear", "refresh"):
            self.store.command(mac, name)
        else:
            return web.Response(status=400, text="This command is not supported by this server")
        return web.Response(text="Ok, done")

    async def unsupported(self, _request) -> web.Response:
        return web.Response(status=400, text="Not supported by this server")

    async def save_config(self, request: web.Request) -> web.Response:
        form = await request.post()
        values = {k: kind(str(form[k])) for k, kind in SETTABLE.items() if k in form}
        if "alias" in form:
            values["alias"] = clean_name(form["alias"]) or CONFIG["alias"]
        if "subghzchannel" in form:
            channel = int(str(form["subghzchannel"]))
            if channel and channel not in oepl_usb.CHANNELS:
                raise ValueError("no such channel")
            values["subghzchannel"] = channel
        if self.second and "channel" in form:
            values["channel"] = int(str(form["channel"]))
            if values["channel"] and values["channel"] not in CHANNELS_24:
                raise ValueError("no such channel")
        if self.radio and "ble" in form:
            values["ble"] = int(str(form["ble"]) == "1")
        values |= {k: screen.clean_setting(k, str(form[k])) for k in screen.DEFAULTS if k in form}
        values |= {k: hub.clean_setting(k, str(form[k])) for k in hub.DEFAULTS if k in form}
        if "lock" in form:
            values["lock"] = int(str(form["lock"]))
            if values["lock"] not in FLAGS:
                raise ValueError("no such setting for new tags")
        self.store.save_config(values)
        if "lock" in values:
            self.store.changed.set()
        if "subghzchannel" in values and self.radio:
            self.radio.set_channel(values["subghzchannel"])
        if "ble" in values:
            for radio in self.radios():
                if values["ble"] and not radio.bluetooth:
                    radio.bluetooth_note = ""
                radio.bluetooth = bool(values["ble"])
        if self.second and "channel" in values:
            self.second.set_channel(values["channel"])
        return web.Response(text="Ok, saved")

    async def reboot(self, _request) -> web.Response:
        """Ends the program; systemd starts it again."""
        await self.send({"errMsg": "REBOOTING"})
        self.loop.call_later(0.5, self.stop.set)
        return web.Response(text="OK Reboot")

    async def update_info(self, _request) -> web.Response:
        return web.json_response(self.updates.info())

    async def update_check(self, _request) -> web.Response:
        return web.json_response(await asyncio.to_thread(self.updates.check))

    async def update_install(self, request: web.Request) -> web.Response:
        version = str((await request.post())["version"])
        online = self.online()
        if any(radio.updating for radio in self.radios()):
            raise ValueError("the radio is being updated")
        await asyncio.to_thread(self.updates.install, version, online)
        self.loop.call_later(0.5, self.stop.set)
        return web.Response(text="OK, restarting")

    def radios(self) -> list[RadioService]:
        return [r for r in (self.radio, self.second) if r]

    async def radio_firmware(self, _request) -> web.Response:
        """What each radio runs and what this version of the server has for it."""
        out = []
        for key, radio in (("main", self.radio), ("second", self.second)):
            if radio is None or radio.state["reconnects"] < 0 and not radio.firmware_number:
                continue
            newest = newest_firmware(radio.firmware)[0] if radio.firmware else 0
            out.append({"key": key, "version": radio.firmware_number, "newest": newest, "by_hand": not radio.firmware,
                        "connected": radio.state["connected"], "updating": radio.updating, "progress": radio.progress,
                        "note": radio.update_note})
        return web.json_response(out)

    async def radio_update(self, request: web.Request) -> web.Response:
        radio = {"main": self.radio, "second": self.second}.get(str((await request.post())["key"]))
        if radio is None or not radio.firmware:
            raise ValueError("this radio cannot be updated from here")
        if self.updates.unproven or self.updates.busy.locked():
            raise ValueError("the server itself is being updated. Try again in two minutes")
        number, image = newest_firmware(radio.firmware)
        if number <= radio.firmware_number:
            raise ValueError("the radio has the newest version")
        radio.update(image)
        return web.Response(text="OK, updating")

    async def update_undo(self, _request) -> web.Response:
        self.updates.undo()
        self.loop.call_later(0.5, self.stop.set)
        return web.Response(text="OK, restarting")

    async def watch_updates(self) -> None:
        """Looks for a new version once a day. Installing it is up to the user."""
        await asyncio.sleep(20)
        while True:
            try:
                await asyncio.to_thread(self.updates.check)
            except (ValueError, OSError, AttributeError) as err:
                log.info("looking for updates: %s", err)
            await asyncio.sleep(UPDATE_CHECK_S)

    async def prove_update(self) -> None:
        """Right after an update: keeps the new version if it reaches the radio as the old one did."""
        if not self.updates.unproven:
            return
        end = time.monotonic() + CONFIRM_S
        await asyncio.sleep(SETTLE_S)
        while self.updates.versions.state.get("radio") and not self.online():
            if time.monotonic() > end:
                self.updates.undo("it did not reach the radio")
                self.stop.set()
                return
            await asyncio.sleep(1)
        self.updates.confirm()

    # --- running -------------------------------------------------------------------------------

    def app(self) -> web.Application:
        app = web.Application(middlewares=[guard], client_max_size=MAX_BODY)

        async def index(request):
            # each page has a button that sets this cookie and loads the other one
            page = "index.html" if request.cookies.get("layout") == "classic" else "modern.html"
            # a new version gives its files new addresses, or a browser may keep using the old ones
            body = re.sub(rb'(\.(?:js|css)\?)\d+"', rb"\g<1>" + self.updates.running.encode() + b'"', (WWW / page).read_bytes())
            return web.Response(body=body, content_type="text/html", charset="utf-8",
                                headers={"Cache-Control": "no-store"})

        app.add_routes([
            web.get("/", index), web.get("/ws", self.websocket), web.get("/get_db", self.get_db),
            web.get("/current/{mac:[0-9A-F]{16}}.raw", self.image), web.get("/tagtypes/{type}.json", self.tag_type),
            web.get("/{which:picture|shown}/{mac:[0-9A-F]{16}}.png", self.picture), web.get("/activity", self.activity),
            web.get("/history/{mac:[0-9A-F]{16}}", self.tag_history),
            web.get("/get_ap_config", self.get_config), web.get("/sysinfo", self.sysinfo),
            web.get("/get_wifi_config", self.wifi_config), web.get("/backup_db", self.backup),
            web.post("/add_tag", self.add_tag), web.post("/restore_db", self.restore),
            web.post("/imgupload", self.upload), web.post("/save_cfg", self.save_tag),
            web.post("/tag_cmd", self.tag_command), web.get("/led_flash", self.unsupported),
            web.post("/jsonupload", self.unsupported), web.post("/save_apcfg", self.save_config),
            web.post("/reboot", self.reboot), web.get("/updates", self.update_info),
            web.post("/update_check", self.update_check), web.post("/update_install", self.update_install),
            web.post("/update_undo", self.update_undo), web.get("/radio_firmware", self.radio_firmware),
            web.post("/radio_update", self.radio_update), web.static("/", WWW)])

        async def start(_app):
            self.loop = asyncio.get_running_loop()
            self.store.notify = self.notify
            self._spawn(self.ticker())
            self._spawn(self.prove_update())

        async def shutdown(_app):
            for ws in list(self.clients):
                await ws.close()

        async def cleanup(_app):
            for task in list(self.tasks):
                task.cancel()

        app.on_startup.append(start)
        app.on_shutdown.append(shutdown)
        app.on_cleanup.append(cleanup)
        return app


async def run(args) -> None:
    import signal

    store = Store(args.data)
    channel = store.config.get("subghzchannel", args.channel)
    radio = None if args.no_radio else RadioService(store, lambda: oepl_usb.open_port(args.port), channel,
                                                        bluetooth=bool(store.config.get("ble", 0)))
    second = None
    port2 = args.port2 or ("usb" if args.port == "usb" else "")
    if radio and port2:
        # on USB it leaves asking an unknown device what it is to the main radio, until that one is connected
        second = RadioService(store, lambda: oepl_usb.open_port(port2, tagimage.GHZ24, radio.state["connected"]),
                              store.config.get("channel", 25), kind=tagimage.GHZ24,
                              bluetooth=radio.bluetooth, main=radio)
    server = Server(store, radio, second)
    runner = web.AppRunner(server.app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, args.listen, args.web_port).start()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, server.stop.set)
    if radio:
        radio.start()
        if second:
            second.start()
    log.info("version %s, web page on port %d", server.updates.running, args.web_port)
    if radio:
        server._spawn(server.watch_updates())
    await server.stop.wait()
    if radio:
        await asyncio.to_thread(radio.stop)
        if second:
            await asyncio.to_thread(second.stop)
    await runner.cleanup()
    store.save()
    store.history.close()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", default="usb", help="usb, or a serial port")
    parser.add_argument("--port2", default="", help="an ESP32-C6 for 2.4 GHz and Bluetooth tags (untested): a serial "
                        "port. With --port usb it is found by itself")
    parser.add_argument("--channel", type=int, required=True, choices=oepl_usb.CHANNELS, metavar="100-105|200-205",
                        help="until another one is saved on the web page")
    parser.add_argument("--data", required=True, help="folder for the tag list and pictures")
    parser.add_argument("--listen", default="0.0.0.0")
    parser.add_argument("--web-port", type=int, default=80)
    parser.add_argument("--no-radio", action="store_true", help="web page only, for testing")
    parser.add_argument("--debug", action="store_true", help="log every check-in")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s: %(message)s")
    if args.debug:
        logging.getLogger("radio").setLevel(logging.DEBUG)
    updates.start_newest(args.data)
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
