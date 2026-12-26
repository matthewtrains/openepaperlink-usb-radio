"use strict";
// Runs the server's real page (host/www) against a pretend server in this browser. Nothing leaves the page.
(() => {
const PAGE = "../host/www/", realFetch = window.fetch.bind(window);
const now = () => Math.floor(Date.now() / 1000), pick = list => list[Math.floor(Math.random() * list.length)];
const hex = () => Array.from({ length: 16 }, () => Math.floor(Math.random() * 16).toString(16)).join("");
const started = now();

// --- sample tags ----------------------------------------------------------------------------------

const TYPES = {  // the tag types the server supports: name, size, third color
	0x80: ['Chroma 7.4"', 640, 384, "red"], 0x82: ['Chroma29 2.9"', 296, 128, "red"], 0x83: ['Chroma42 4.2"', 400, 300, "red"],
	0x84: ['Chroma60 5.8"', 600, 448, "red"], 0x85: ['Chroma21 2.1"', 212, 104, "yellow"] };
const typed = hw => ({ hwType: hw, model: TYPES[hw][0], width: TYPES[hw][1], height: TYPES[hw][2], accent: TYPES[hw][3], supported: true });
function draw(title, big, small, accent, hw) {
	const c = document.createElement("canvas"), [, wide, high, third] = TYPES[hw], k = Math.min(wide / 296, high / 128), low = high / k;
	[c.width, c.height] = [wide, high];
	const p = c.getContext("2d");
	p.fillStyle = "#fff"; p.fillRect(0, 0, wide, high);
	p.scale(k, k);
	p.fillStyle = accent ? third : "#000"; p.fillRect(0, 0, wide / k, 34);
	p.textBaseline = "middle";
	p.fillStyle = accent && third === "yellow" ? "#000" : "#fff"; p.font = "700 21px Archivo, 'Segoe UI', sans-serif"; p.fillText(title, 10, 18, 276);
	p.fillStyle = "#000"; p.font = "700 44px Archivo, 'Segoe UI', sans-serif"; p.fillText(big, 10, 34 + (low - 34) * 0.38, 276);
	p.font = "500 17px Archivo, 'Segoe UI', sans-serif"; p.fillText(small, 10, low - 18, 276);
	return c.toDataURL("image/png");
}
const pictures = new Map();  // "shown" or "picture" + address -> the picture
const tags = new Map();
const SAMPLES = [  // name, room, title, large, small, signal, battery, seconds since last seen, type
	["Fridge", "Kitchen", "Fridge", "36.4 °F", "Door closed", -58, 2950, 20],
	["Freezer", "Kitchen", "Freezer", "0.2 °F", "Since 7:10 AM", -71, 2360, 35],
	["Menu", "Kitchen", "Tonight", "Tacos", "Tomorrow: soup", -62, 2900, 12, 0x83],
	["Spool 1", "Workshop", "PLA", "Red", "640 g left", -66, 3010, 41, 0x85],
	["Spool 2", "Workshop", "PETG", "Gray", "210 g left", -74, 2880, 8, 0x85],
	["Dryer", "Workshop", "Filament dryer", "18 %", "2 h 40 min to go", -69, 2760, 27],
	["Meeting room", "Office", "Meeting room", "Free", "Next: 2:00 PM", -80, 2820, 50, 0x80],
	["Trash day", "Hallway", "Pickup", "Friday", "Trash and recycling", -64, 2990, 30],
	["Garage", "Garage", "Garage", "Closed", "Checked 6:00 PM", -91, 2610, 9400],
	["New tag", "", "", "", "", 0, 0, 0]];
SAMPLES.forEach(([name, room, title, big, small, rssi, mv, age, hw = 0x82], i) => {
	const mac = "446709000000D0" + String(i + 1).padStart(2, "0"), version = title ? hex() : "0".repeat(16), t = now();
	tags.set(mac, { mac, hash: version + "0".repeat(16), lastseen: age && t - age, nextupdate: 3216153600, nextcheckin: age && t + 60, pending: 0, alias: name,
		contentMode: title ? 24 : 0, LQI: 0, RSSI: rssi, temperature: age ? 21 : 0, batteryMv: mv, ...typed(hw), ...(age ? {} : { model: "" }), wakeupReason: 0, capabilities: 0, modecfgjson: "", isexternal: false,
		apip: "0.0.0.0", rotate: 0, lut: 0, invert: 0, updatecount: age ? 12 + i : 0, updatelast: age && t - 600 - i * 700, ch: age ? 203 : 0, ver: age ? 0x17 : 0, imgtype: 0, imgcrc: -1, room, shown: title ? version : "" });
	if (title) for (const kind of ["shown", "picture"]) pictures.set(kind + mac, draw(title, big, small, i % 3 !== 1, hw));
	if (name === "Garage") newPicture(mac, draw("Garage", "Open", "Since 6:42 PM", true, hw));  // waits, as the tag is out of reach
});
function newPicture(mac, picture) {
	const t = tags.get(mac);
	pictures.set("picture" + mac, picture);
	Object.assign(t, { hash: hex() + "0".repeat(16), pending: 1, contentMode: 24 });
}

// --- what happens by itself -----------------------------------------------------------------------

const events = [], checkins = [];
const note = (text, bad = false) => events.push({ time: now(), text, bad });
note("The radio is online");
let page = null;
const tell = message => page?.onmessage?.({ data: JSON.stringify(message) });
const asked = new URLSearchParams(location.search);  // "?holiday=halloween" shows that one on any day, "?hub" and "?hub=sc01" the settings of a touchscreen
const today = () => asked.get("holiday") || (asked.has("christmas") || new Date().getMonth() === 11 && new Date().getDate() === 25 ? "christmas" : "");
const sys = () => ({ holiday: +config.holidays ? today() : "", currtime: now(), heap: 0, recordcount: tags.size, dbsize: 0, littlefsfree: 2 ** 30, apstate: 1, runstate: 2, rssi: 0, wifistatus: 3, wifissid: "", uptime: now() - started, lowbattcount: 0, timeoutcount: 0 });
function checkin(mac) {
	const t = tags.get(mac);
	if (!t) return;
	if (!t.lastseen) {
		Object.assign(t, { ...typed(0x82), batteryMv: 3000, temperature: 21, ch: 203, ver: 0x17, RSSI: -67 });
		note(`${t.alias || mac} checked in for the first time`);
	}
	Object.assign(t, { lastseen: now(), nextcheckin: now() + 60, RSSI: Math.max(-95, Math.min(-45, t.RSSI + Math.round(Math.random() * 4 - 2))) });
	checkins.push({ time: now(), text: `${t.alias || mac} checked in, ${t.RSSI} dBm`, bad: false });
	if (checkins.length > 100) checkins.shift();
	if (t.pending) {
		t.pending = 0;
		if (t.shown !== t.hash.slice(0, 16)) {
			t.shown = t.hash.slice(0, 16);
			pictures.set("shown" + mac, pictures.get("picture" + mac));
			t.updatecount++;
			t.updatelast = now();
			note(`${t.alias || mac} is showing its new picture`);
		}
	}
	tell({ tags: [t] });
}
const inReach = t => t.lastseen && now() - t.lastseen < 3600;
setInterval(() => { const near = [...tags.values()].filter(t => inReach(t) && !t.pending); if (near.length) checkin(pick(near).mac); }, 4000);
setInterval(() => tell({ sys: sys() }), 5000);
/** Something waits for this tag, which gets it at its next check-in, sooner here than in real life */
function wait(mac) {
	const t = tags.get(mac);
	t.pending = Math.max(1, t.pending);
	if (inReach(t)) setTimeout(() => checkin(mac), 7000);
	tell({ tags: [t] });
}

// --- answers --------------------------------------------------------------------------------------

const config = { alias: "OpenEPaperLink", language: 0, preview: 1, showtimestamp: 0, timezone: "UTC0", screen: 0, screen_layout: 0, screen_clock: 1, hub: 1, hub_flip: 0, hub_touch: 0, hub_light: 2, hub_auto: 1, hub_night: 1, hub_sound: 2, hub_lights: 1, hub_alerts: 1, hub_unit: 1, hub_offset: 0, screen_light: 1, screen_night: 1, screen_from: "22:00", screen_to: "07:00", screen_sending: 1, screen_waiting: 1, screen_checkin: 1, holidays: 1, repo: "", lowbatt: 2400, subghzchannel: 203, lock: 0, apstate: "1" };
const STEPS = { 1: 1, 7: 1, 30: 6, 365: 24 };
function history(mac, days) {
	const t = tags.get(mac), step = STEPS[days], hour = Math.floor(now() / 3600), start = (Math.floor(hour / step) - days * 24 / step + 1) * step;
	const report = { step: step * 3600, start: start * 3600, end: (Math.floor(hour / step) + 1) * step * 3600, points: [], radio: [], heard: 0, possible: 0, battery: { state: "unknown" } };
	if (!t.lastseen) return report;
	const seed = parseInt(mac.slice(-2), 16), noise = n => { const v = Math.sin(n * 12.9898 + seed * 78.233) * 43758.5453; return v - Math.floor(v); };
	const last = Math.floor(t.lastseen / 3600), falls = t.batteryMv < 2800 ? 6 : 0.4;  // mV a day
	for (let h = start; h <= hour; h += step) {
		const one = { t: h * 3600, n: 0, sum: 0, min: 0, max: -200, mv: null };
		let on = 0;
		for (let k = h; k < h + step && k <= hour; k++) {
			const back = hour - k;
			if (back > 90 * 24 || back > 47 && back < 53) continue;  // before it was installed, and once unplugged
			on += k === hour ? now() % 3600 : 3600;
			const missed = k > last || t.RSSI < -78 && noise(k) < 0.15;
			if (k < hour) { report.possible++; report.heard += !missed; }
			if (missed) continue;
			const signal = t.RSSI + Math.round(noise(k * 3) * 6 - 3) + (k % 24 > 12 ? 3 : 0), n = Math.max(1, Math.round((50 + noise(k * 7) * 25) * (k === hour ? now() % 3600 / 3600 : 1)));
			one.n += n; one.sum += signal * n;
			one.min = Math.min(one.min, signal - Math.round(2 + noise(k * 5) * 9)); one.max = Math.max(one.max, signal + Math.round(1 + noise(k * 11) * 5));
			one.mv = Math.round(t.batteryMv + back / 24 * falls + noise(k * 13) * 6);
		}
		if (on) report.radio.push([h * 3600, on]);
		if (one.n) report.points.push({ t: one.t, n: one.n, rssi: Math.round(one.sum / one.n * 10) / 10, min: one.min, max: one.max, mv: one.mv });
	}
	report.battery = t.batteryMv < config.lowbatt ? { state: "low" } : falls > 1 ? { state: "falling", days: Math.round((t.batteryMv - config.lowbatt) / falls) } : { state: "steady" };
	return report;
}

// a tag that nobody added: the radio hears it a while after the page opens
setTimeout(() => {
	const mac = "446709000000A0F1";
	if (tags.has(mac) || config.lock === 1) return;
	tags.set(mac, { ...tags.values().next().value, mac, ...typed(0x82), alias: "", room: "", hash: "0".repeat(32), shown: "", lastseen: now(), nextcheckin: now() + 60, pending: 0, contentMode: 0, RSSI: -61, batteryMv: 3000, updatecount: 0, updatelast: 0 });
	note(`New tag found: ${mac}`);
	tell({ tags: [tags.get(mac)] });
}, 15000);

// The update is part of the demo: it starts one version back
const NOTES = "- This is what an update looks like\n- It is tried out first, and undone when it does not work\n- Wait for the confetti";
let newest = "1.1.0";
const session = { get at() { return +sessionStorage.getItem("demo-updated") || 0; }, set at(v) { sessionStorage.setItem("demo-updated", v); } };
function updates() {
	const at = session.at, parts = newest.split(".").map(Number), old = parts[2] ? [parts[0], parts[1], parts[2] - 1] : parts[1] ? [parts[0], parts[1] - 1, 0] : [Math.max(0, parts[0] - 1), 0, 0];
	const version = at ? newest : old.join("."), unproven = !!at && Date.now() - at < 9000;
	return { version, latest: { version: newest, tag: "v" + newest, notes: NOTES, newer: !at }, busy: false, unproven, undone: "", note: at && !unproven ? `Updated to version ${version}.` : "", previous: at && !unproven ? old.join(".") : "" };
}

const clean = text => String(text || "").replace(/[<>"&]/g, "").trim().slice(0, 60);
const readFile = file => new Promise((done, failed) => { const r = new FileReader(); r.onload = () => done(r.result); r.onerror = failed; r.readAsDataURL(file); });
const COMMANDS = ["clear", "refresh", "reboot", "scan", "reset"];
async function answer(path, form) {
	const [name, mac] = path.split("?")[0].split("/"), field = k => form?.get(k), t = tags.get(mac || String(field("mac") || "").toUpperCase());
	switch (name) {
	case "get_db": return { tags: [...tags.values()] };
	case "get_ap_config": return config;
	case "sysinfo": return { alias: config.alias, radio_tx: 480 + (now() - started) * 2, radio_rx: 260 + now() - started, screen: "yes", hub: asked.has("hub") ? { found: true, extras: asked.get("hub") !== "sc01", temperature: asked.get("hub") === "sc01" ? null : 22.4, humidity: asked.get("hub") === "sc01" ? null : 41, lux: asked.get("hub") === "sc01" ? null : 180 } : { found: false }, radio_error: "", radio_reconnects: 0, currtime: now() };
	case "radio_firmware": return [{ key: "main", version: 44, newest: 44, by_hand: false, connected: true, updating: false, progress: null, note: "" }];
	case "activity": return { events, checkins };
	case "history": return history(mac, +new URLSearchParams(path.split("?")[1]).get("days") || 7);
	case "updates": case "update_check": return updates();
	case "update_install": await new Promise(r => setTimeout(r, 2500)); try { localStorage.removeItem("celebrated"); } catch { /* not kept */ } session.at = Date.now(); return "OK";
	case "update_undo": session.at = ""; return "OK";
	case "save_apcfg": for (const [k, v] of form) config[k] = k === "alias" ? clean(v) || config.alias : isNaN(v) || v === "" ? v : +v; return "Ok, saved";
	case "add_tag": {
		const id = String(field("mac") || "").toUpperCase().replace(/[^0-9A-F]/g, "");
		if (id.length !== 16) throw new Error("the address needs 16 characters, 0-9 and A-F");
		if (tags.has(id)) throw new Error("this tag is already on the list");
		tags.set(id, { ...tags.values().next().value, mac: id, ...typed(0x82), model: "", alias: clean(field("alias")), room: clean(field("room")), hash: "0".repeat(32), shown: "", lastseen: 0, nextcheckin: 0, pending: 0, contentMode: 0, RSSI: 0, batteryMv: 0, temperature: 0, updatecount: 0, updatelast: 0, ch: 0, ver: 0 });
		note(`${clean(field("alias")) || id} was added`);
		setTimeout(() => checkin(id), 8000);
		return "Tag added";
	}
	case "save_cfg": Object.assign(t, { alias: clean(field("alias")), rotate: +field("rotate") || 0, invert: +field("invert") || 0, lut: +field("lut") || 0 }, form.has("room") && { room: clean(field("room")) }); tell({ tags: [t] }); return "Ok, saved";
	case "imgupload": newPicture(t.mac, await readFile([...form.values()].find(v => v instanceof Blob))); note(`${t.alias || t.mac} has a new picture waiting`); wait(t.mac); return "Ok, saved";
	case "tag_cmd":
		if (field("cmd") === "del") { tags.delete(t.mac); note(`${t.alias || t.mac} was removed`); return "Ok, done"; }
		if (!COMMANDS.includes(field("cmd"))) throw new Error("not part of this demo");
		if (field("cmd") === "clear") { t.pending = 0; if (t.shown) { t.hash = t.shown + "0".repeat(16); pictures.set("picture" + t.mac, pictures.get("shown" + t.mac)); } tell({ tags: [t] }); }
		else wait(t.mac);
		return "Ok, done";
	}
	throw new Error("not part of this demo");
}

// --- in place of the server -----------------------------------------------------------------------

window.fetch = async (path, options = {}) => {
	if (path === "holidays.json") return realFetch(PAGE + path, options);
	if (typeof path !== "string" || /^[a-z]+:|^\/|^\.\./i.test(path)) return realFetch(path, options);
	try {
		const reply = await answer(path, options.body);
		return new Response(typeof reply === "string" ? reply : JSON.stringify(reply));
	} catch (err) {
		return new Response("Error: " + err.message, { status: 400 });
	}
};
window.WebSocket = class {
	constructor() { page = this; setTimeout(() => { this.onopen?.(); tell({ sys: sys() }); }, 50); }
	close() { this.onclose?.(); }
};
const set = HTMLImageElement.prototype.setAttribute;
HTMLImageElement.prototype.setAttribute = function (name, value) {
	const match = name === "src" && /^(shown|picture)\/([0-9A-F]{16})\.png/.exec(value);
	set.call(this, name, match ? pictures.get(match[1] + match[2]) || "" : value);
};
addEventListener("click", e => {  // the only file the page downloads
	const link = e.target.closest?.('a[href="backup_db"]');
	if (!link) return;
	const url = URL.createObjectURL(new Blob([JSON.stringify([...tags.values()].map(t => [t]))], { type: "application/json" }));
	link.href = url;
	setTimeout(() => { link.setAttribute("href", "backup_db"); URL.revokeObjectURL(url); }, 1000);
}, true);

(async () => {
	const text = path => realFetch(PAGE + path, { cache: "no-cache" }).then(r => { if (!r.ok) throw new Error(path); return r.text(); });
	const [html, version] = await Promise.all([text("modern.html"), text("../VERSION")]);
	newest = version.trim();
	const real = new DOMParser().parseFromString(html, "text/html");
	for (const link of real.querySelectorAll("link[rel=stylesheet], link[rel=preconnect]")) {
		const href = link.getAttribute("href");
		if (!/^https:/.test(href)) link.setAttribute("href", PAGE + href);
		document.head.append(link);
	}
	document.body.append(...[...real.body.children].filter(e => e.tagName !== "NOSCRIPT"));
	for (const { src } of [...real.querySelectorAll("script[src]")].map(s => ({ src: s.getAttribute("src") }))) {
		const script = document.createElement("script");
		script.async = false;  // in this order
		script.src = PAGE + src;
		document.body.append(script);
	}
})().catch(err => { document.querySelector("#demo span").textContent = "The demo could not be loaded: " + err.message; });
})();
