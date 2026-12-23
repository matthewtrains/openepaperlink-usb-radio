"""OpenEPaperLink access point for the USB radio, with the original's web page and interface.

  python3 server.py --port usb --channel 203 --data /var/lib/oepl
"""

from __future__ import annotations

import argparse
import asyncio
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

import oepl_usb
from radioservice import RadioService
from store import COMMANDS, CONTENT_IMAGE, Store, clean_mac, clean_name

WWW = pathlib.Path(__file__).with_name("www")
VERSION = "usb-1"
MAX_BODY = 25 * 1024 * 1024
# The integration wants every field; only alias, channel, language and repo mean something here
CONFIG = {"channel": 0, "subghzchannel": 0, "subghzspeed": 0, "alias": "OpenEPaperLink", "led": 0, "tft": 0,
          "language": 0, "maxsleep": 10, "stopsleep": 0, "preview": 1, "nightlyreboot": 0, "lock": 1,
          "sleeptime1": 0, "sleeptime2": 0, "ble": 0, "discovery": 0, "showtimestamp": 0, "wifipower": 0,
          "repo": "OpenEPaperLink/OpenEPaperLink", "env": "usb-radio", "timezone": "UTC0"}
SETTABLE = {"language": int, "preview": int, "showtimestamp": int, "timezone": str, "repo": str}
CHROMA29_TYPE = {
    "version": 3, "name": "Chroma29 2.9\"", "width": 296, "height": 128, "rotatebuffer": 1, "bpp": 2,
    "colortable": {"white": [255, 255, 255], "black": [0, 0, 0], "red": [255, 0, 0]},
    "shortlut": 0, "contentids": [24, 25], "usetemplate": 0}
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


class Server:
    def __init__(self, store: Store, radio: RadioService | None):
        self.store, self.radio = store, radio
        self.started = time.time()
        self.clients: set[web.WebSocketResponse] = set()
        self.loop: asyncio.AbstractEventLoop | None = None
        self.stop = asyncio.Event()
        self.tasks: set[asyncio.Task] = set()

    # --- live updates --------------------------------------------------------------------------

    def notify(self, mac: str) -> None:
        """Called from any thread."""
        if self.loop and not self.loop.is_closed():
            self.loop.call_soon_threadsafe(self._send_tag, mac)

    def _send_tag(self, mac: str) -> None:
        if self.clients and mac in self.store.tags:
            self._spawn(self.send({"tags": [self.store.record(mac)]}))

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

    def ap_state(self) -> int:
        """The original's codes: 1 online, 5 failed, 7 without radio."""
        return 7 if self.radio is None else 1 if self.radio.state["connected"] else 5

    def sys(self) -> dict:
        now = int(time.time())
        fs = os.statvfs(self.store.folder) if hasattr(os, "statvfs") else None
        tags = self.store.records()
        return {"currtime": now, "heap": 0, "recordcount": len(tags), "dbsize": len(json.dumps(tags)),
                "littlefsfree": fs.f_bavail * fs.f_frsize if fs else 1 << 30, "apstate": self.ap_state(), "runstate": 2,
                "rssi": 0, "wifistatus": 3, "wifissid": "", "uptime": int(now - self.started), "lowbattcount": 0,
                "timeoutcount": sum(1 for t in tags if t["lastseen"] and now - t["lastseen"] > 3600)}

    async def ticker(self) -> None:
        shown = None
        while True:
            if self.clients:
                await self.send({"sys": self.sys()})
                error = self.radio.state["error"] if self.radio else ""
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

    async def tag_type(self, request: web.Request) -> web.Response:
        if request.match_info["type"].upper() != "82":
            return web.Response(status=404)
        return web.json_response(CHROMA29_TYPE)

    def config(self) -> dict:
        channel = self.radio.channel if self.radio else self.store.config.get("subghzchannel", 0)
        return CONFIG | self.store.config | {"subghzchannel": channel}

    async def get_config(self, _request) -> web.Response:
        flags = {"C6": "0", "H2": "0", "TLSR": "0", "savespace": "0", "hasFlasher": "0", "hasBLE": "0", "hasSubGhz": "1"}
        return web.json_response(flags | {"apstate": str(self.ap_state())} | self.config())

    async def sysinfo(self, _request) -> web.Response:
        state = self.radio.state if self.radio else {}
        return web.json_response({
            "alias": self.config()["alias"], "env": "usb-radio", "buildtime": "0", "buildversion": VERSION, "sha": "",
            "psramsize": 0, "flashsize": 0, "rollback": False, "ap_version": 0x25, "ap_type": 0, "ap_typename": "USB radio",
            "channel": 0, "radio_tx": state.get("tx", 0), "radio_rx": state.get("rx", 0), "heapsize": 0, "fssize": 0,
            "resetreason": "", "crashed": False, "currtime": int(time.time()), "has_sws_flasher": 0,
            "hasC6": 0, "hasH2": 0, "hasTslr": 0, "hasFlasher": 0,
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
        self.store.add(str(form.get("mac", "")), str(form.get("alias", "")))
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
            self.store.remove(mac)
        elif name in COMMANDS or name in ("clear", "refresh"):
            self.store.command(mac, name)
        else:
            return web.Response(status=400, text="This command is not supported by this server")
        return web.Response(text="Ok, done")

    async def unsupported(self, _request) -> web.Response:
        return web.Response(status=400, text="Not supported by this server or a Chroma29")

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
        self.store.save_config(values)
        if "subghzchannel" in values and self.radio:
            self.radio.set_channel(values["subghzchannel"])
        return web.Response(text="Ok, saved")

    async def reboot(self, _request) -> web.Response:
        """Ends the program; systemd starts it again."""
        await self.send({"errMsg": "REBOOTING"})
        self.loop.call_later(0.5, self.stop.set)
        return web.Response(text="OK Reboot")

    # --- running -------------------------------------------------------------------------------

    def app(self) -> web.Application:
        app = web.Application(middlewares=[guard], client_max_size=MAX_BODY)

        async def index(_request):
            return web.FileResponse(WWW / "index.html", headers={"Cache-Control": "no-cache"})

        app.add_routes([
            web.get("/", index), web.get("/ws", self.websocket), web.get("/get_db", self.get_db),
            web.get("/current/{mac:[0-9A-F]{16}}.raw", self.image), web.get("/tagtypes/{type}.json", self.tag_type),
            web.get("/get_ap_config", self.get_config), web.get("/sysinfo", self.sysinfo),
            web.get("/get_wifi_config", self.wifi_config), web.get("/backup_db", self.backup),
            web.post("/add_tag", self.add_tag), web.post("/restore_db", self.restore),
            web.post("/imgupload", self.upload), web.post("/save_cfg", self.save_tag),
            web.post("/tag_cmd", self.tag_command), web.get("/led_flash", self.unsupported),
            web.post("/jsonupload", self.unsupported), web.post("/save_apcfg", self.save_config),
            web.post("/reboot", self.reboot), web.static("/", WWW)])

        async def start(_app):
            self.loop = asyncio.get_running_loop()
            self.store.notify = self.notify
            self._spawn(self.ticker())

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
    radio = None if args.no_radio else RadioService(store, lambda: oepl_usb.open_port(args.port), channel)
    server = Server(store, radio)
    runner = web.AppRunner(server.app(), access_log=None)
    await runner.setup()
    await web.TCPSite(runner, args.listen, args.web_port).start()
    for sig in (signal.SIGTERM, signal.SIGINT):
        asyncio.get_running_loop().add_signal_handler(sig, server.stop.set)
    if radio:
        radio.start()
    log.info("web page on port %d", args.web_port)
    await server.stop.wait()
    if radio:
        await asyncio.to_thread(radio.stop)
    await runner.cleanup()
    store.save()


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--port", default="usb", help="usb, or a serial port")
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
    asyncio.run(run(args))


if __name__ == "__main__":
    main()
