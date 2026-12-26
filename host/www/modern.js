"use strict";
// The modern layout of the USB radio server. It uses the same addresses as OpenEPaperLink's own page.

const QUIET_S = 3600, SILENT_S = 86400;
const $ = s => document.querySelector(s);
const main = $("main");
const tags = new Map();
let sys = {}, info = {}, config = {}, activity = { events: [], checkins: [] };
let connected = false, loaded = false, offset = 0;

// --- small tools ---------------------------------------------------------------------------------

/** An element. Text always goes in as text, so a tag's name can never become HTML. */
function h(name, props = {}, ...children) {
	const e = document.createElement(name);
	for (const [k, v] of Object.entries(props)) {
		if (v === undefined || v === null || v === false) continue;
		if (typeof v === "function") e[k] = v;
		else if (k === "class") e.className = v;
		else e.setAttribute(k, v === true ? "" : v);
	}
	e.append(...children.flat(9).filter(c => c !== undefined && c !== null && c !== false));
	return e;
}

function load(key, fallback) {
	try { return JSON.parse(localStorage.getItem(key)) ?? fallback; } catch { return fallback; }
}
function keep(key, value) {
	try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* private window: only lasts until reload */ }
}

let toastTimer;
function toast(text) {
	const t = $("#toast");
	t.textContent = text;
	t.hidden = false;
	clearTimeout(toastTimer);
	toastTimer = setTimeout(() => { t.hidden = true; }, 5000);
}

function ask(title, text, action) {
	const d = $("#ask");
	d.querySelector("h2").textContent = title;
	d.querySelector("p").textContent = text;
	d.querySelector(".main").textContent = action;
	d.showModal();
	return new Promise(done => {
		for (const b of d.querySelectorAll("button")) b.onclick = () => { d.close(); done(b.value === "yes"); };
		d.onclose = () => done(false);  // the Escape key
	});
}

/** Sends a form; shows the server's reason when it refuses. -> whether it worked */
async function post(path, fields) {
	const body = new FormData();
	for (const [k, v] of Object.entries(fields)) body.append(k, v);
	try {
		const reply = await fetch(path, { method: "POST", body });
		const text = await reply.text();
		if (!reply.ok) toast(text || "The server refused this.");
		return reply.ok ? text || "OK" : "";
	} catch {
		toast("The server did not answer.");
		return "";
	}
}
async function getJson(path) {
	const reply = await fetch(path);
	if (!reply.ok) throw new Error(reply.status);
	return reply.json();
}

const now = () => Date.now() / 1000 + offset;
function span(s) {
	s = Math.max(0, s);
	if (s < 90) return "1 min";
	if (s < 5400) return Math.round(s / 60) + " min";
	if (s < 129600) return Math.round(s / 3600) + " h";
	return Math.round(s / 86400) + " days";
}
const ago = t => !t ? "Never" : now() - t < 60 ? "Just now" : span(now() - t) + " ago";
const plural = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;
const clock = t => {
	const d = new Date(t * 1000), time = d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
	return d.toDateString() === new Date().toDateString() ? time : d.toLocaleDateString([], { month: "short", day: "numeric" }) + ", " + time;
};

// --- what a tag is doing ---------------------------------------------------------------------------

const title = t => t.alias || t.mac;
const newest = t => t.hash.slice(0, 16);
const hasPicture = t => !/^0*$/.test(t.hash);
const unseen = t => !t.lastseen;
const quiet = t => !!t.lastseen && now() - t.lastseen > QUIET_S;
const silent = t => now() - t.lastseen > SILENT_S;  // also when never heard
const volts = t => t.batteryMv && t.batteryMv !== 1337 ? t.batteryMv : 0;
const lowBattery = t => volts(t) > 0 && volts(t) < (config.lowbatt || 2400);
const weak = t => !unseen(t) && !quiet(t) && t.RSSI < -85;
const newPicture = t => t.pending > 0 && hasPicture(t) && newest(t) !== t.shown;
const favorites = new Set(load("favorites", []));

/** The labels under a tag: a waiting update always shows, also on a tag that is out of reach */
function status(t) {
	const labels = [];
	if (t.pending) labels.push([newPicture(t) ? "New picture waiting" : "Update waiting", "new"]);
	if (quiet(t)) labels.push(["Not seen for " + span(now() - t.lastseen), "bad"]);
	else if (unseen(t)) labels.push(["Not seen yet", ""]);
	return (labels.length ? labels : [["Up to date", ""]]).map(([text, kind]) => h("small", { class: kind }, text));
}
const problems = t => [
	quiet(t) && ["has gone quiet", "Last seen " + ago(t.lastseen)],
	lowBattery(t) && ["has a low battery", (volts(t) / 1000).toFixed(2) + " V"],
	weak(t) && ["has a weak signal", t.RSSI + " dBm"],
	t.wakeupReason === 0xFE && ["restarted after a crash", "Reported at its last full check-in"],
	t.wakeupReason === 0xE0 && ["refused a firmware update", ""]].filter(Boolean);

const ratio = t => `aspect-ratio:${t.width} / ${t.height}`;
/** which: "now" is on the tag, "next" is waiting; without it, the best the server has */
function eink(t, which) {
	const kept = t.shown && which !== "next";
	const version = kept ? t.shown : newest(t);
	const style = which ? ratio(t) : "";  // in a list all tags get the same space
	if (config.preview === 0) return h("span", { class: "eink" }, "Pictures are off in Settings");
	if (!kept && which === "now" && hasPicture(t)) return h("span", { class: "eink" }, "Not known. This tag was last updated before the server kept a copy.");
	if (!kept && !hasPicture(t)) return h("span", { class: "eink" }, "No picture yet");
	return h("span", { class: "eink", style }, h("img", {
		src: `${kept ? "shown" : "picture"}/${t.mac}.png?${version}`, alt: "", width: t.width, height: t.height,
		onerror: e => e.target.replaceWith("The picture could not be loaded") }));
}

/** Counts on its own, see tick(): the tags would be drawn again every second otherwise */
const checkins = t => !unseen(t) && !quiet(t) && h("div", { class: "labels times" }, h("small", { "data-seen": t.mac }), h("small", { "data-next": t.mac }));
const seconds = s => s < 60 ? Math.max(0, Math.floor(s)) + " s" : span(s);
function tick() {
	const fill = (kind, text) => {
		for (const e of document.querySelectorAll(`[data-${kind}]`)) {
			const t = tags.get(e.dataset[kind]);
			if (t) e.textContent = text(t);
		}
	};
	fill("seen", t => `Seen ${seconds(now() - t.lastseen)} ago`);
	fill("next", t => t.nextcheckin > now() ? `Updates in ${seconds(t.nextcheckin - now() + 1)}` : "Updates any moment");
}
setInterval(tick, 1000);

/** A tag's card blinks once when it checks in, as on the classic page */
const blinks = new Set();
function blink() {
	const still = matchMedia("(prefers-reduced-motion: reduce)").matches;
	for (const mac of blinks) if (!still) document.querySelector(`[data-card="${mac}"]`)?.animate([{ opacity: 1 }, { opacity: 0.35 }, { opacity: 1 }], 900);
	blinks.clear();
}

function slot(t, line) {
	return h("div", { class: "slot" + (t.pending && !quiet(t) && !unseen(t) ? " due" : ""), "data-card": t.mac },
		h("div", {}, h("button", { type: "button", class: "tag", "data-key": "tag" + t.mac, "aria-label": "Open " + title(t),
			onclick: () => { location.hash = "tag/" + t.mac; }, oncontextmenu: e => openMenu(e, t.mac) }, eink(t))),
		h("div", {}, h("b", {}, (favorites.has(t.mac) ? "★ " : "") + title(t)), line ? h("small", {}, line) : [h("div", { class: "labels" }, status(t)), checkins(t)]));
}

const sorted = list => list.sort((a, b) => title(a).localeCompare(title(b), undefined, { numeric: true }));

// --- live parts: drawn again when something changed ------------------------------------------------

let parts = [];
function live(draw) {
	const box = h("div", { class: "live" });
	parts.push({ box, draw, html: null });
	return box;
}
function refresh() {
	header();
	decorate();
	const key = document.activeElement?.dataset?.key;
	for (const p of parts) {
		const fresh = h("div", {}, p.draw());
		if (fresh.innerHTML === p.html) continue;  // keeps pictures from flickering
		p.html = fresh.innerHTML;
		p.box.replaceChildren(...fresh.childNodes);
	}
	if (key && document.activeElement === document.body) document.querySelector(`[data-key="${key}"]`)?.focus();
	tick();
	blink();
}
let waiting = false;
function soon() {
	if (waiting) return;
	waiting = true;
	setTimeout(() => { waiting = false; refresh(); }, 300);
}

function header() {
	const o = $("#online");
	const online = connected && sys.apstate === 1;
	o.textContent = !connected ? "Server not reachable" : sys.apstate === undefined ? "Connecting" : online ? "Radio online" : "Radio offline";
	o.className = "pill " + (online ? "good" : connected && sys.apstate === undefined ? "" : "fault");
	const page = location.hash.slice(1).split("/")[0] || "home";
	for (const a of document.querySelectorAll("nav a")) {
		const here = a.hash === "#" + (page === "tag" ? "tags" : page);
		here ? a.setAttribute("aria-current", "page") : a.removeAttribute("aria-current");
	}
	document.title = $("#brand").textContent = config.alias || "OpenEPaperLink";
}

// --- holidays ----------------------------------------------------------------------------------------

let holidays = null;  // how each one looks, only loaded on such a day
const festive = () => config.holidays !== 0 && config["holiday_" + sys.holiday] !== 0 && holidays?.[sys.holiday] || null;
const MOST_LIGHTS = 60;
let dressed = null, lights = "";

/** A light for each tag: it is lit while the radio hears the tag. */
function decorate() {
	if (sys.holiday && !sys.holiday.endsWith("_eve") && !holidays) {
		holidays = {};
		getJson("holidays.json").then(all => { holidays = all; refresh(); }).catch(() => {});
	}
	const day = loaded ? festive() : null, root = document.documentElement;
	if (day !== dressed) {
		dressed = day;
		root.classList.toggle("holiday", !!day);
		root.classList.toggle("christmas", !!day && sys.holiday === "christmas");
		if (day) {
			const key = sys.holiday, set = (name, value) => root.style.setProperty("--" + name, value);
			day.colors.forEach((color, i) => set("hang" + i, Decor.hanging(key, color)));
			set("dark", Decor.hanging(key, "#6d736e"));
			set("corner", Decor.corner(key, day.colors));
			set("garland", Decor.garland(key));
			$("#look").textContent = Decor.look(key);
			$("#scene").innerHTML = Decor.scene(key);
		} else $("#look").textContent = $("#scene").innerHTML = "";
	}
	let all = day ? sorted([...tags.values()]) : [];
	const dark = t => unseen(t) || quiet(t);
	if (all.length > MOST_LIGHTS) all = [...all.filter(dark), ...all.filter(t => !dark(t))].slice(0, MOST_LIGHTS);
	const online = connected && sys.apstate === 1;
	const fresh = h("div", {}, all.map((t, i) => {
		const name = title(t) + (!online ? ": the radio is offline" : dark(t) ? ": not heard lately" : ": heard"), color = i % day.colors.length;
		return h("a", { href: "#tag/" + t.mac, class: online && !dark(t) ? "lit" : "", title: name, "aria-label": name, "data-key": "light" + t.mac,
			style: `--n:${i % 4};--c:${day.colors[color]};--hang:var(--hang${color})` });
	}));
	if (fresh.innerHTML !== lights) {
		lights = fresh.innerHTML;
		const key = document.activeElement?.dataset?.key;
		$("#lights").replaceChildren(...fresh.childNodes);
		if (key?.startsWith("light")) document.querySelector(`[data-key="${key}"]`)?.focus();
	}
	spreadLights();
	if (day) move(day);
}

/** Rows with about as many lights each, not one full row and a few lights below it */
function spreadLights() {
	const box = $("#lights"), count = box.childElementCount;
	if (!count) return;
	const rows = Math.ceil(count / Math.max(1, Math.floor(box.clientWidth / 64)));
	box.style.setProperty("--row", Math.ceil(count / rows));
}
addEventListener("resize", spreadLights);

/** The large picture next to the headline */
function holidayPicture() {
	const day = festive();
	return day && h("img", { class: "festive", src: day.picture ||= Decor.picture(sys.holiday), alt: day.name });
}

function putShape(paint, path, x, y, size, turn, color) {
	paint.save();
	paint.translate(x, y);
	paint.rotate(turn);
	paint.scale(size, size);
	paint.translate(-12, -12);
	paint.fillStyle = color;
	paint.fill(path);
	paint.restore();
}

/** What moves all day is in effects.js. */
let moving = false;
function move(day) {
	if (moving || matchMedia("(prefers-reduced-motion: reduce)").matches) return;
	moving = true;
	startEffects(sys.holiday, day, () => festive() === day, () => { moving = false; soon(); }, toast);
}

/** For the confetti's canvas, around its own center */
function present(paint, size, color, ribbon) {
	paint.fillStyle = color;
	paint.fillRect(-size / 2, -size / 2, size, size);
	paint.fillStyle = paint.strokeStyle = ribbon;
	paint.fillRect(-size / 10, -size / 2, size / 5, size);
	paint.fillRect(-size / 2, -size / 10, size, size / 5);
	paint.lineWidth = size / 9;
	for (const side of [-1, 1]) {
		paint.beginPath();
		paint.ellipse(side * size / 5, -size * 0.62, size / 5, size / 8, side * 0.5, 0, 7);
		paint.stroke();
	}
}

// --- pages -----------------------------------------------------------------------------------------

const list = load("modernlist", {});
const view = { filter: "all", group: list.group || "room", sort: list.sort || "name", hide: list.hide === true, query: "" };
function showTags(filter) {
	view.filter = filter;
	view.query = "";
	location.hash = "tags";
}

const FILTERS = {
	all: ["All tags", () => true], look: ["Needs a look", t => problems(t).length > 0], waiting: ["Waiting", t => t.pending > 0],
	low: ["Low battery", lowBattery], quiet: ["Gone quiet", quiet], unseen: ["Not seen yet", unseen],
	favorites: ["Favorites", t => favorites.has(t.mac)] };
const CONTENT = { 0: "Not configured", 24: "External image", 25: "Home Assistant" };
const content = t => CONTENT[t.contentMode] || "Other";
const model = t => t.model || "Not known yet";
const GROUPS = {
	room: ["Room", t => t.room || "No room"], model: ["Model", model], content: ["Content", content],
	channel: ["Channel", t => t.ch ? "Channel " + t.ch : "Channel not known"], none: ["Nothing", () => "All tags"] };
const SORTS = {
	name: ["Name", () => 0], mac: ["Address", (a, b) => a.mac < b.mac ? -1 : 1], seen: ["Last seen", (a, b) => b.lastseen - a.lastseen],
	signal: ["Weakest signal", (a, b) => (unseen(a) ? 0 : a.RSSI) - (unseen(b) ? 0 : b.RSSI)] };

function logList(entries) {
	return h("div", { class: "list log" }, entries.map(e =>
		h("div", {}, h("time", {}, clock(e.time)), h("span", { class: e.bad && "bad" }, e.text))));
}
const facts = rows => h("dl", { class: "list" }, rows.map(([k, v]) => h("div", {}, h("dt", { class: "soft" }, k), h("dd", {}, v))));
const channelText = () => config.subghzchannel ? String(config.subghzchannel) : "Off";

function home() {
	return [live(updateBanner), homeContent()];
}
function homeContent() {
	return live(() => {
		if (!loaded) return h("p", { class: "big" }, "Loading the tags.");
		const all = sorted([...tags.values()]);
		if (!all.length) return h("section", {}, h("h1", { class: "headline" }, "No tags yet"),
			h("p", { class: "big soft" }, (config.lock === 1 ? "" : "Tags on the radio's channel show up here by themselves. ") + "You can also add one by its address, or restore a saved tag list in Settings."),
			h("div", { class: "row" }, h("a", { class: "button main", href: "#tags" }, "Add a tag")));
		const count = f => all.filter(f).length;
		const ok = count(t => !unseen(t) && !quiet(t) && !t.pending), wait = count(t => t.pending > 0), lost = count(quiet), never = count(unseen);
		const issues = all.map(t => [t, problems(t)]).filter(([, p]) => p.length).map(([t, p]) =>
			[title(t) + " " + p.map(([what]) => what).join(" and "), p.map(([, detail]) => detail).filter(Boolean).join(", "), "Open tag", () => { location.hash = "tag/" + t.mac; }]);
		if (sys.apstate === 5) issues.unshift(["The radio is offline", info.radio_error || "", "Open radio", () => { location.hash = "radio"; }]);
		if (never) issues.push([plural(never, "tag") + " not seen yet", "They show up at their first check-in", "Show them", () => showTags("unseen")]);
		const recent = all.filter(t => t.updatelast).sort((a, b) => b.updatelast - a.updatelast).slice(0, 3);
		const chart = (name, rows, pick) => h("div", {}, h("h3", {}, name), rows.map(r => {
			const n = count(t => pick(t) === r);
			return [h("p", {}, h("span", {}, r), h("b", {}, n)), h("div", { class: "meter" }, h("i", { style: `width:${Math.round(n / all.length * 100)}%` }))];
		}));
		const used = pick => [...new Set(all.map(pick))];
		const more = issues.length - 5;
		return [
			h("section", { class: "split" },
				h("div", { class: "head" }, h("div", {}, h("h1", { class: "headline" }, `${ok} of ${plural(all.length, "tag")} ${ok === 1 ? "is" : "are"} up to date`),
					h("p", { class: "big soft", style: "margin-top:14px" }, [wait && `${plural(wait, "tag has", "tags have")} an update waiting.`,
						lost && `${plural(lost, "tag has", "tags have")} gone quiet.`].filter(Boolean).join(" "))), holidayPicture()),
				h("div", {}, h("h2", {}, "Needs a look"), h("div", { class: "list" },
					issues.slice(0, 5).map(([what, detail, action, go], i) => h("div", {}, h("div", {}, h("b", {}, what), h("small", {}, detail)),
						h("button", { type: "button", onclick: go, "data-key": "issue" + i, "aria-label": action + ": " + what }, action))),
					more > 0 && h("div", {}, h("span", {}, `And ${more} more`), h("button", { type: "button", onclick: () => showTags("look") }, "Show all")),
					!issues.length && h("p", {}, "Nothing right now.")))),
			recent.length > 0 && h("section", {}, h("h2", {}, "Latest pictures"), h("div", { class: "shelf wide" }, recent.map(t => slot(t, ago(t.updatelast))))),
			h("section", {}, h("h2", {}, "All tags at a glance"),
				h("div", { class: "counts" }, [["All tags", all.length, "all"], ["Waiting", wait, "waiting"],
					["Updated last hour", count(t => t.updatelast > now() - 3600), "all"], ["Low battery", count(lowBattery), "low"], ["Gone quiet", lost, "quiet"]]
					.map(([name, n, f]) => h("button", { type: "button", "data-key": "count" + name, class: f === "waiting" && n > 0 && "some", onclick: () => showTags(f) }, h("b", {}, n), name))),
				h("div", { class: "fleet" },
					chart("Battery", ["Good", "Fair", "Low", "Not known"], t => !volts(t) ? "Not known" : lowBattery(t) ? "Low" : volts(t) > 2600 ? "Good" : "Fair"),
					chart("Signal", ["Strong", "Fair", "Weak", "Not seen lately"], t => unseen(t) || quiet(t) ? "Not seen lately" : t.RSSI >= -65 ? "Strong" : t.RSSI >= -80 ? "Fair" : "Weak"),
					chart("Content", used(content), content), chart("Tag types", used(model), model))),
			h("section", { class: "split" },
				h("div", {}, h("h2", {}, "Recent activity"), activity.events.length ? logList(activity.events.slice(-6).reverse()) : h("p", { class: "soft" }, "Nothing since the server started.")),
				h("div", {}, h("h2", {}, "System"), facts([["Server", config.alias || ""], ["Software", info.buildversion || ""], ["Channel", channelText()],
					["Running for", sys.uptime === undefined ? "" : span(sys.uptime)], ["Clock", clock(now())],
					["Tag list", sys.recordcount === undefined ? "" : `${plural(sys.recordcount, "tag")}, ${(sys.dbsize / 1024).toFixed(1)} kB`],
					["Free space", sys.littlefsfree ? (sys.littlefsfree / 1e9).toFixed(1) + " GB" : ""]])))];
	});
}

function select(id, label, options, value, onchange) {
	const s = h("select", { id, onchange: onchange && (e => onchange(e.target.value)) }, options.map(([v, text]) => h("option", { value: v }, text)));
	s.value = value;
	return h("div", {}, h("label", { for: id }, label), s);
}
function input(id, label, value = "", props = {}) {
	const i = h("input", { id, autocomplete: "off", ...props });
	i.value = value;
	return h("div", {}, h("label", { for: id }, label), i);
}
const rooms = () => [...new Set([...tags.values()].map(t => t.room).filter(Boolean))].sort();
const roomList = () => h("datalist", { id: "rooms" }, rooms().map(r => h("option", { value: r })));

function tagsPage() {
	const choices = o => Object.entries(o).map(([k, [text]]) => [k, text]);
	const set = key => value => {
		view[key] = value;
		keep("modernlist", { group: view.group, sort: view.sort, hide: view.hide });
		refresh();
	};
	const form = h("form", { class: "fields", hidden: true, onsubmit: async e => {
		e.preventDefault();
		const mac = $("#newmac").value.trim().toUpperCase();
		if (!/^[0-9A-F]{16}$/.test(mac)) return toast("The address has 16 characters, using 0 to 9 and A to F.");
		if (tags.has(mac)) return toast("This tag is already in the list.");
		if (await post("add_tag", { mac, alias: $("#newname").value, room: $("#newroom").value })) {
			toast("Added. The tag shows up at its next check-in.");
			form.reset();
			form.hidden = true;
			await loadTags();
		}
	} }, input("newmac", "Address on the tag", "", { maxlength: 16, spellcheck: "false" }), input("newname", "Name", "", { maxlength: 60 }),
		input("newroom", "Room", "", { maxlength: 60, list: "rooms" }), h("div", { class: "row" }, h("button", { class: "main" }, "Add tag")), roomList());
	const search = input("search", "Search", view.query, { type: "search", placeholder: "Name, room or scanned address", oninput: e => { view.query = e.target.value; refresh(); },
		onkeydown: e => {
			// a barcode scanner types the address and presses Enter
			const mac = e.target.value.trim().toUpperCase().padStart(16, "0");
			if (e.key === "Enter" && tags.has(mac)) location.hash = "tag/" + mac;
		} });
	const hide = h("input", { type: "checkbox", onchange: e => set("hide")(e.target.checked) });
	hide.checked = view.hide;
	return [h("section", {},
		h("div", { class: "row between" }, h("h1", {}, "Tags"), h("button", { type: "button", class: "main", onclick: () => { form.hidden = !form.hidden; if (!form.hidden) $("#newmac").focus(); } }, "Add tag")),
		form,
		h("div", { class: "filters" }, search, select("filter", "Show", choices(FILTERS), view.filter, set("filter")),
			select("group", "Group by", choices(GROUPS), view.group, set("group")), select("sort", "Sort by", choices(SORTS), view.sort, set("sort"))),
		h("label", { class: "check" }, hide, "Hide tags not heard in the last day")),
	live(() => {
		if (!loaded) return h("p", { class: "big" }, "Loading the tags.");
		const q = view.query.trim().toLowerCase();
		const matches = sorted([...tags.values()].filter(t => FILTERS[view.filter][1](t) && `${t.alias} ${t.room} ${t.mac}`.toLowerCase().includes(q))).sort(SORTS[view.sort][1]);
		const found = matches.filter(t => !view.hide || !silent(t)), hidden = matches.length - found.length;
		const note = hidden > 0 && h("p", { class: "soft" }, `${plural(hidden, "tag is", "tags are")} hidden: not heard in the last day.`);
		if (!found.length) return note || h("p", { class: "big" }, tags.size ? "No tag matches. Clear the search or choose All tags." : "No tags yet. Add one with the button above.");
		const groups = new Map();
		for (const t of found) {
			const g = view.group === "room" && !rooms().length ? "All tags" : GROUPS[view.group][1](t);
			groups.set(g, [...groups.get(g) || [], t]);
		}
		const last = "No room";
		return [note, ...[...groups].sort(([a], [b]) => (a === last) - (b === last) || a.localeCompare(b, undefined, { numeric: true }))
			.map(([name, members]) => h("section", {}, h("h2", {}, name), h("div", { class: "shelf" }, members.map(t => slot(t)))))];
	})];
}

// --- one tag ---------------------------------------------------------------------------------------

function backup() {  // the classic page restores from the same copy
	keep("tagDB", Object.fromEntries(tags));
}
function favorite(mac) {
	favorites.has(mac) ? favorites.delete(mac) : favorites.add(mac);
	keep("favorites", [...favorites]);
	refresh();
}
async function command(mac, cmd, done) {
	if (await post("tag_cmd", { mac, cmd })) toast(done);
}
async function removeTag(mac) {
	const name = title(tags.get(mac));
	if (!await ask(`Remove ${name}?`, "The server forgets its name, room and picture. " + (config.lock === 1 ? "You can add it again by its address." : "If it still checks in here, it comes back as a new tag. To prevent that, set New tags in Settings to Do not add."), "Remove tag")) return;
	if (!await post("tag_cmd", { mac, cmd: "del" })) return;
	tags.delete(mac);
	toast(name + " was removed.");
	if (location.hash === "#tag/" + mac) location.hash = "tags";
	refresh();
}
const NEXT = " The tag does it at its next check-in.";
const ACTIONS = [
	["Refresh screen", mac => command(mac, "refresh", "Refresh waiting." + NEXT)],
	["Clear waiting update", mac => command(mac, "clear", "Cleared. The tag keeps its current picture.")],
	["Restart tag", mac => command(mac, "reboot", "Restart waiting." + NEXT)],
	["Find best channel", mac => command(mac, "scan", "Channel search waiting." + NEXT)]];

function openMenu(event, mac) {
	event.preventDefault();
	const menu = $("#menu");
	const item = (name, go) => h("button", { type: "button", role: "menuitem", class: name === "Remove tag" && "bad", onclick: () => { closeMenu(); go(mac); } }, name);
	menu.replaceChildren(item("Open or edit", () => { location.hash = "tag/" + mac; }), ...ACTIONS.map(a => item(...a)),
		item(favorites.has(mac) ? "Remove from favorites" : "Add to favorites", favorite), item("Remove tag", removeTag));
	menu.hidden = false;
	const box = event.target.getBoundingClientRect();  // from the keyboard there is no pointer position
	const [x, y] = event.clientX || event.clientY ? [event.clientX, event.clientY] : [box.left + 20, box.top + 20];
	menu.style.left = scrollX + Math.max(8, Math.min(x, document.documentElement.clientWidth - menu.offsetWidth - 8)) + "px";
	menu.style.top = scrollY + Math.max(8, Math.min(y, innerHeight - menu.offsetHeight - 8)) + "px";
	menu.firstChild.focus();
}
function closeMenu() { $("#menu").hidden = true; }
document.addEventListener("click", e => { if (!e.target.closest("#menu")) closeMenu(); });
document.addEventListener("keydown", e => {
	const items = [...$("#menu").children], at = items.indexOf(document.activeElement);
	if ($("#menu").hidden) return;
	if (e.key === "Escape") closeMenu();
	if (at >= 0 && (e.key === "ArrowDown" || e.key === "ArrowUp")) {
		e.preventDefault();
		items[(at + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus();
	}
});

function composer(mac) {
	const t = tags.get(mac), W = t.width, H = t.height, k = Math.min(W / 296, H / 128);  // sizes below are for 296 x 128
	const accent = { yellow: "#ff0", red: "#f00" }[t.accent] || "#000";
	const canvas = h("canvas", { width: W, height: H, "aria-label": "Preview of the picture to send" });
	const c = canvas.getContext("2d");
	const ink = h("canvas", { width: W, height: H }), pen = ink.getContext("2d");
	let photo = null, drawn = false, color = "", from = null;
	const text = id => $("#" + id)?.value.trim() || "";
	const write = (words, x, y, size, weight, fill) => {
		do c.font = `${weight} ${size}px Archivo, Arial, sans-serif`; while (c.measureText(words).width > W - 2 * x && (size -= k) > 8);
		c.fillStyle = fill;
		c.fillText(words, x, y);
	};
	const draw = () => {
		c.fillStyle = "#fff";
		c.fillRect(0, 0, W, H);
		if (photo) {
			const fit = Math.min(W / photo.width, H / photo.height), w = photo.width * fit, high = photo.height * fit;
			c.drawImage(photo, (W - w) / 2, (H - high) / 2, w, high);
		}
		c.textBaseline = "middle";
		if (text("phead")) {
			c.fillStyle = accent;
			c.fillRect(0, 0, W, 36 * k);
			write(text("phead"), 10 * k, 19 * k, 24 * k, 700, accent === "#ff0" ? "#000" : "#fff");
		}
		write(text("pvalue"), 10 * k, 36 * k + (H - 36 * k) * 0.36, 50 * k, 700, "#000");
		write(text("psub"), 10 * k, H - 17 * k, 18 * k, 600, "#000");
		c.drawImage(ink, 0, 0);
	};
	const clear = () => {
		photo = null;
		drawn = false;
		pen.clearRect(0, 0, W, H);
		file.value = "";
		for (const id of ["phead", "pvalue", "psub"]) $("#" + id).value = "";
		draw();
	};
	const at = e => {
		const r = canvas.getBoundingClientRect();
		return [(e.clientX - r.left) * W / r.width, (e.clientY - r.top) * H / r.height];
	};
	canvas.onpointerdown = e => {
		if (!color) return;
		canvas.setPointerCapture(e.pointerId);
		from = at(e);
		canvas.onpointermove(e);
	};
	canvas.onpointermove = e => {
		if (!from) return;
		const to = at(e);
		pen.strokeStyle = color;
		pen.lineWidth = (color === "#fff" ? 12 : 4) * k;
		pen.lineCap = "round";
		pen.beginPath();
		pen.moveTo(...from);
		pen.lineTo(to[0] + 0.01, to[1]);
		pen.stroke();
		from = to;
		drawn = true;
		draw();
	};
	canvas.onpointerup = canvas.onpointercancel = () => { from = null; };
	const file = h("input", { type: "file", accept: "image/*", hidden: true, onchange: async () => {
		if (!file.files[0]) return;
		try {
			photo = await createImageBitmap(file.files[0]);
			draw();
		} catch { toast("This file could not be read as a picture."); }
	} });
	const send = async e => {
		e.preventDefault();
		if (!photo && !drawn && !["phead", "pvalue", "psub"].some(text)) return toast("Type something, choose a picture or draw first.");
		draw();
		const blob = await new Promise(done => canvas.toBlob(done, "image/png"));
		const body = { mac, dither: photo ? 1 : 0, file: blob };
		if (await post("imgupload", body)) {
			toast("Sent to the server. The tag gets it at its next check-in.");
			await loadTags();
			side = "next";
			refresh();
		}
	};
	const field = (id, label, max) => input(id, label, "", { maxlength: max, oninput: draw });
	setTimeout(draw);
	document.fonts?.load("700 24px Archivo").then(() => canvas.isConnected && draw()).catch(() => {});
	return h("form", { onsubmit: send, "aria-label": "Send a picture" },
		h("div", { class: "fields" }, field("phead", "Title", 40), field("pvalue", "Large text", 30), field("psub", "Small text", 60)),
		h("div", { class: "shell composer" }, h("div", { class: "eink", style: ratio(t) }, canvas)),
		h("div", { class: "row", style: "margin-top:12px;align-items:end" }, h("button", { class: "main" }, "Send to tag"),
			h("button", { type: "button", onclick: () => file.click() }, "Choose a picture"), file,
			h("div", { style: "width:150px" }, h("label", { for: "pen", style: "font-size:14px" }, "Draw with"), (() => {
				const s = h("select", { id: "pen", onchange: () => { color = s.value; canvas.classList.toggle("pen", !!color); } },
					[["", "Nothing"], ["#000", "Black"], accent !== "#000" && [accent, t.accent === "yellow" ? "Yellow" : "Red"], ["#fff", "White"]].filter(Boolean).map(([v, t]) => h("option", { value: v }, t)));
				return s;
			})()), h("button", { type: "button", onclick: clear }, "Start over")));
}

// --- health history --------------------------------------------------------------------------------

const RANGES = [[1, "24 hours"], [7, "7 days"], [30, "30 days"], [365, "1 year"]];
function shape(name, props = {}, text) {
	const e = document.createElementNS("http://www.w3.org/2000/svg", name);
	for (const [k, v] of Object.entries(props)) e.setAttribute(k, v);
	if (text !== undefined) e.textContent = text;
	return e;
}
const volt = mv => (mv / 1000).toFixed(2) + " V";
function batteryText(b, low) {
	const days = b.days;
	return { low: `It is below the low mark of ${volt(low)}.`, steady: "It is holding steady.",
		learning: `The forecast needs about ${plural(days, "more day")} of readings.`,
		falling: days > 730 ? "It should last more than 2 years." : `At this pace it is low in about ${days < 60 ? plural(days, "day") : plural(Math.round(days / 30), "month")}. This is a rough estimate.` }[b.state] || "The tag has not reported it yet.";
}

function healthHistory(mac) {
	let days = load("historydays", 7), data = null, text = "", at = -1;
	if (!RANGES.some(([d]) => d === days)) days = 7;
	const readout = h("p", { class: "readout", "aria-live": "polite" }), body = h("div", { class: "history" }), rows = h("div", { class: "scroll" });
	const buttons = h("div", { class: "row", role: "group", "aria-label": "Time shown" }, RANGES.map(([d, name]) => h("button", { type: "button", onclick: () => { days = d; keep("historydays", d); at = -1; get(); } }, name)));
	const section = h("section", {}, h("div", { class: "row between" }, h("h2", {}, "Health history"), buttons), body, readout,
		h("details", {}, h("summary", {}, "Show as a table"), rows));
	const when = t => {
		const d = new Date(t * 1000), day = d.toLocaleDateString([], { month: "short", day: "numeric" });
		return data.step >= 86400 ? day : day + ", " + d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" });
	};
	const per = () => data.step === 3600 ? "per hour" : data.step === 86400 ? "per day" : "per 6 hours";
	const slots = () => {
		const known = new Map(data.points.map(p => [p.t, p])), on = new Map(data.radio), out = [];
		const began = data.radio.length ? data.radio[0][0] : Infinity, first = data.points.length ? data.points[0].t : Infinity;
		for (let t = data.start; t < data.end; t += data.step) {
			const length = Math.min(data.step, now() - t), up = (on.get(t) || 0) / Math.max(1, length), p = known.get(t);
			const settled = t > began && length === data.step;
			out.push({ t, p, off: settled && up < 0.5, missed: settled && up >= 0.9 && !p?.n && t > first });
		}
		return out;
	};
	const describe = s => {
		const parts = [when(s.t)];
		if (s.p) parts.push(`signal ${s.p.rssi} dBm (${s.p.min} to ${s.p.max})`, s.p.mv ? "battery " + volt(s.p.mv) : "no battery reading", plural(s.p.n, "check-in"));
		else parts.push(s.off ? "the radio was off" : s.missed ? "not heard, although the radio was on" : "nothing recorded");
		return parts.join(" · ");
	};
	const draw = () => {
		for (const [i, b] of [...buttons.children].entries()) {
			b.classList.toggle("main", RANGES[i][0] === days);
			b.setAttribute("aria-pressed", String(RANGES[i][0] === days));
		}
		if (!data) return;
		if (!data.points.length) {
			body.replaceChildren(h("p", { class: "soft" }, "Nothing recorded for this time yet. It fills in as the tag checks in."));
			readout.textContent = "";
			rows.replaceChildren();
			return;
		}
		const list = slots(), low = config.lowbatt || 2400, left = 46, wide = Math.max(260, body.clientWidth), W = wide - left - 12, high = 96;
		const x = i => left + (i + 0.5) * W / list.length, band = W / list.length;
		const mvs = data.points.map(p => p.mv).filter(Boolean), last = data.points[data.points.length - 1], lastMv = mvs[mvs.length - 1];
		const lines = [];
		const chart = (name, note, bottom, top, ticks, unit, paint) => {
			const y = v => 8 + (top - v) * (high - 8) / (top - bottom);
			const svg = shape("svg", { width: wide, height: high + 8, role: "img", "aria-label": `${name}. ${note}` });
			list.forEach((s, i) => s.off && svg.append(shape("rect", { x: x(i) - band / 2, y: 8, width: band + 0.5, height: high - 8, class: "off" })));
			for (const v of ticks) svg.append(shape("line", { x1: left, x2: left + W, y1: y(v), y2: y(v), class: "grid" }), shape("text", { x: left - 7, y: y(v) + 4, "text-anchor": "end" }, unit(v)));
			paint(svg, y);
			const cross = shape("line", { y1: 8, y2: high, class: "cross", visibility: "hidden" });
			svg.append(cross);
			lines.push(cross);
			return h("figure", {}, h("figcaption", {}, h("b", {}, name), h("span", { class: "soft" }, note)), svg);
		};
		const curve = (svg, y, value) => {
			const runs = [];
			list.forEach((s, i) => {
				const v = s.p && value(s.p);
				if (v === null || v === undefined) return;
				const run = runs[runs.length - 1];
				run && run[run.length - 1][2] === i - 1 ? run.push([x(i), y(v), i]) : runs.push([[x(i), y(v), i]]);
			});
			for (const run of runs) run.length > 1 ? svg.append(shape("polyline", { points: run.map(p => p[0].toFixed(1) + "," + p[1].toFixed(1)).join(" "), class: "curve" }))
				: svg.append(shape("circle", { cx: run[0][0], cy: run[0][1], r: 2.5, class: "dot" }));
			const end = runs[runs.length - 1]?.slice(-1)[0];
			if (end) svg.append(shape("circle", { cx: end[0], cy: end[1], r: 4, class: "dot end" }));
		};
		const strongest = Math.max(...data.points.map(p => p.max)) > -40 ? -20 : -40;
		const signal = chart("Signal", `Latest average: ${Math.round(last.rssi)} dBm. The pale band runs from weakest to strongest.`, -100, strongest, strongest === -20 ? [-100, -60, -20] : [-100, -80, -60, -40], v => v, (svg, y) => {
			const clip = v => Math.max(-100, Math.min(strongest, v));
			list.forEach((s, i) => s.p && svg.append(shape("rect", { x: x(i) - band / 2, y: y(clip(s.p.max)), width: band + 0.2, height: Math.max(1, y(clip(s.p.min)) - y(clip(s.p.max))), class: "band" })));
			curve(svg, y, p => clip(p.rssi));
		});
		const lowest = Math.floor(Math.min(low - 50, ...mvs) / 100) * 100, highest = Math.max(lowest + 200, Math.ceil((Math.max(low, ...mvs) + 20) / 100) * 100);
		const battery = chart("Battery", (lastMv ? `Latest: ${volt(lastMv)}. ` : "") + batteryText(data.battery, low), lowest, highest, [lowest, (lowest + highest) / 2, highest], volt, (svg, y) => {
			svg.append(shape("line", { x1: left, x2: left + W, y1: y(low), y2: y(low), class: "limit" }), shape("text", { x: left + 4, y: y(low) - 4 }, "Low: " + volt(low)));
			curve(svg, y, p => p.mv);
		});
		const most = Math.max(4, ...data.points.map(p => p.n)), unit = 10 ** Math.floor(Math.log10(most)), top = [1, 2, 4, 6, 8, 10].map(k => k * unit).find(v => v >= most);
		const checkins = chart("Check-ins " + per(), data.possible ? `Heard in ${data.heard} of the ${plural(data.possible, "full hour")} the radio was on.` : "The first full hour is not over yet.", 0, top, [0, top / 2, top], v => v.toLocaleString(), (svg, y) => {
			const thick = Math.max(1, Math.min(24, band - 2));
			list.forEach((s, i) => {
				if (s.p?.n) svg.append(shape("path", { d: (() => {
					const r = Math.min(3, thick / 2, high - y(s.p.n)), l = x(i) - thick / 2, t = y(s.p.n);
					return `M${l},${high}V${t + r}Q${l},${t} ${l + r},${t}H${l + thick - r}Q${l + thick},${t} ${l + thick},${t + r}V${high}Z`;
				})(), class: "bar" }));
				else if (s.missed) svg.append(shape("rect", { x: x(i) - thick / 2, y: high - 5, width: thick, height: 5, class: "miss" }));
			});
		});
		const axis = shape("svg", { width: wide, height: 18, "aria-hidden": "true" });
		let free = left;
		list.forEach((s, i) => {
			const d = new Date(s.t * 1000), hour = d.getHours(), span = data.step / 3600;
			const label = days === 1 ? hour % 6 === 0 && d.toLocaleTimeString([], { hour: "numeric" }) : days === 7 ? hour === 0 && d.toLocaleDateString([], { weekday: "short", day: "numeric" })
				: days === 30 ? hour < span && d.getDate() % 5 === 1 && d.toLocaleDateString([], { month: "short", day: "numeric" }) : d.getDate() === 1 && d.toLocaleDateString([], { month: "short" });
			if (!label || x(i) < free || x(i) > wide - 30) return;
			axis.append(shape("text", { x: x(i), y: 13, "text-anchor": "middle" }, label));
			free = x(i) + 58;
		});
		const plots = h("div", { class: "plots", tabindex: "0", role: "application", "aria-label": "Charts. Use the left and right arrow keys to read the values." }, signal, battery, checkins, axis);
		const legend = [list.some(s => s.off) && h("span", {}, h("i", { class: "key off" }), "Radio off"), list.some(s => s.missed) && h("span", {}, h("i", { class: "key miss" }), "Radio on, tag not heard")].filter(Boolean);
		const point = i => {
			at = i;
			for (const c of lines) {
				c.setAttribute("visibility", i < 0 ? "hidden" : "visible");
				if (i >= 0) for (const k of ["x1", "x2"]) c.setAttribute(k, x(i));
			}
			readout.textContent = i < 0 ? "Point at the charts to read the values." : describe(list[i]);
		};
		plots.onpointermove = plots.onpointerdown = e => point(Math.max(0, Math.min(list.length - 1, Math.floor((e.clientX - plots.getBoundingClientRect().left - left) / band))));
		plots.onpointerleave = e => { if (e.pointerType === "mouse") point(-1); };
		plots.onkeydown = e => {
			const step = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
			if (!step) return;
			e.preventDefault();
			point(at < 0 ? list.length - 1 : Math.max(0, Math.min(list.length - 1, at + step)));
		};
		const focused = body.contains(document.activeElement);
		body.replaceChildren(plots, ...(legend.length ? [h("p", { class: "legend soft" }, legend)] : []));
		if (focused) plots.focus({ preventScroll: true });
		point(Math.min(at, list.length - 1));
		rows.replaceChildren(h("table", {}, h("thead", {}, h("tr", {}, ["From", "Signal", "Weakest", "Strongest", "Battery", "Check-ins"].map(c => h("th", { scope: "col" }, c)))),
			h("tbody", {}, list.filter(s => s.p || s.off || s.missed).reverse().map(s => h("tr", {}, h("td", {}, when(s.t)),
				s.p ? [s.p.rssi + " dBm", s.p.min + " dBm", s.p.max + " dBm", s.p.mv ? volt(s.p.mv) : "", s.p.n].map(v => h("td", {}, v)) : h("td", { colspan: 5 }, s.off ? "Radio off" : "Not heard"))))));
	};
	const get = async () => {
		const wanted = days;
		draw();
		body.classList.add("loading");
		try {
			const fresh = await getJson(`history/${mac}?days=${wanted}`);
			if (wanted !== days) return;
			const same = JSON.stringify(fresh);
			data = fresh;
			if (same !== text) draw();
			text = same;
		} catch {
			if (!data) body.replaceChildren(h("p", { class: "soft" }, "The history could not be loaded."));
		}
		body.classList.remove("loading");
	};
	let width = 0;
	new ResizeObserver(() => { if (body.clientWidth !== width) { width = body.clientWidth; draw(); } }).observe(section);
	const timer = setInterval(() => section.isConnected ? get() : clearInterval(timer), 60000);
	get();
	return section;
}

let side = "now";
function tagPage(mac) {
	const t = tags.get(mac);
	if (!t) return h("section", {}, h("p", { class: "big" }, loaded ? "This tag is not in the list." : "Loading the tag."), loaded && h("p", {}, h("a", { href: "#tags" }, "Back to tags")));
	side = newPicture(t) && !t.shown ? "next" : "now";
	const turns = [["0", "No"], ["1", "90 degrees"], ["2", "180 degrees"], ["3", "270 degrees"]];
	const edit = h("form", { class: "fields", onsubmit: async e => {
		e.preventDefault();
		const values = { mac, contentmode: 0, alias: $("#ename").value, room: $("#eroom").value, rotate: $("#erotate").value, invert: $("#einvert").value, lut: $("#elut").value };
		if (!await post("save_cfg", values)) return;
		toast("Saved.");
		await loadTags();
		backup();
	} }, input("ename", "Name", t.alias, { maxlength: 60 }), input("eroom", "Room", t.room, { maxlength: 60, list: "rooms" }),
		select("erotate", "Rotate picture", turns, String(t.rotate)), select("einvert", "Invert colors", [["0", "Off"], ["1", "On"]], String(t.invert)),
		select("elut", "Screen refresh (LUT)", [["0", "Auto"]], "0"), h("p", { class: "soft" }, "Rotate and invert apply from the next picture on."),
		h("div", { class: "row" }, h("button", { class: "main" }, "Save changes")), roomList());
	const get = () => tags.get(mac);
	return [live(() => h("div", { class: "row" }, h("a", { class: "button", href: "#tags" }, "Back to tags"),
		h("button", { type: "button", "data-key": "fav", "aria-pressed": String(favorites.has(mac)), onclick: () => favorite(mac) }, favorites.has(mac) ? "★ Favorite" : "☆ Add to favorites"))),
	h("section", { class: "tagpage" },
		h("div", {}, live(() => {
			const t = get();
			if (!t) return h("p", { class: "big" }, "This tag was removed.");
			const waits = newPicture(t);
			if (!waits) side = "now";
			const tab = (name, text, off) => h("button", { type: "button", "data-key": "side" + name, class: side === name && "main", "aria-pressed": String(side === name), disabled: off, onclick: () => { side = name; refresh(); } }, text);
			return [h("div", { class: "shell" }, eink(t, side)), h("div", { class: "row", style: "margin-top:12px" },
				tab("now", "On the tag now"), tab("next", waits ? "Waiting to be sent" : "Nothing waiting", !waits))];
		}), h("h2", {}, "Edit this tag"), edit, h("h2", {}, "Send a picture"), composer(mac)),
		h("div", {}, live(() => {
			const t = get();
			if (!t) return null;
			return [h("h1", {}, title(t)), h("p", { class: "soft" }, t.room || "No room"), facts([["Status", h("div", { class: "labels" }, status(t))], ["Last seen", ago(t.lastseen)],
				["Picture updated", ago(t.updatelast)], ["Pictures received", t.updatecount], ["Signal", unseen(t) ? "Not known" : t.RSSI + " dBm"], ["Battery", volts(t) ? (volts(t) / 1000).toFixed(2) + " V" : "Not known"],
				["Temperature", unseen(t) ? "Not known" : `${t.temperature} °C (${Math.round(t.temperature * 1.8 + 32)} °F)`],
				["Content", content(t)], ["Channel", t.ch || "Not known"], ["Model", t.model ? t.supported ? `${t.model}, ${t.width} × ${t.height}` : `${t.model}, not supported` : "Not known until it reports its type"], ["Tag firmware", t.ver ? t.ver.toString(16).toUpperCase().padStart(4, "0") : "Not known"], ["Address", t.mac]])];
		}), h("div", { class: "row", style: "margin-top:20px" }, ACTIONS.map(([name, go]) => h("button", { type: "button", onclick: () => go(mac) }, name)),
			h("button", { type: "button", onclick: async () => {
				if (await ask("Reset this tag's own settings?", "The tag goes back to its firmware's default settings. Its name and picture on the server stay.", "Reset")) command(mac, "reset", "Reset waiting." + NEXT);
			} }, "Reset tag settings"), h("button", { type: "button", class: "bad", onclick: () => removeTag(mac) }, "Remove tag")))), healthHistory(mac)];
}

// --- radio, activity, settings -----------------------------------------------------------------------

function radio() {
	return [h("h1", {}, "Radio"), live(() => {
		const heard = [...tags.values()].filter(t => !unseen(t) && !quiet(t)).sort((a, b) => b.RSSI - a.RSSI);
		const online = sys.apstate === 1;
		return h("section", { class: "split" },
			h("div", {}, h("h2", {}, "USB radio"), facts([["Status", h("span", { class: "pill " + (online ? "good" : "fault") }, online ? "Online" : sys.apstate === 7 ? "Switched off for testing" : "Offline")],
				["Channel", channelText()], ["Connection", "USB cable"], ["Tags heard in the last hour", `${heard.length} of ${tags.size}`],
				["Reconnected", info.radio_reconnects === undefined ? "" : plural(info.radio_reconnects, "time")],
				["Messages received", info.radio_rx ?? ""], ["Messages sent", info.radio_tx ?? ""]]),
				!online && info.radio_error && h("p", { class: "bad", style: "margin-top:12px" }, info.radio_error),
				h("p", { style: "margin-top:14px" }, h("a", { class: "button", href: "#settings" }, "Change the channel"))),
			h("div", {}, h("h2", {}, "How well it hears each tag"), h("div", { style: "margin-top:10px;padding-top:8px;border-top:2px solid var(--ink)" },
				heard.map(t => h("div", { class: "signal" }, h("a", { href: "#tag/" + t.mac, "data-key": "sig" + t.mac }, title(t)),
					h("div", { class: "meter" + (t.RSSI < -80 ? " bad" : "") }, h("i", { style: `width:${Math.max(4, Math.min(100, (t.RSSI + 100) * 1.7))}%` })), h("b", {}, t.RSSI + " dBm"))),
				h("p", { class: "soft" }, heard.length ? "A longer bar is a stronger signal." : "No tag has checked in during the last hour."))));
	})];
}

let everything = false;
function activityPage() {
	return [h("section", {}, live(() => {
		const entries = (everything ? [...activity.events, ...activity.checkins] : [...activity.events]).sort((a, b) => b.time - a.time);
		return [h("div", { class: "row between" }, h("h1", {}, "Activity"), h("button", { type: "button", "data-key": "every", class: everything && "main", "aria-pressed": String(everything),
			onclick: () => { everything = !everything; refresh(); } }, "Show check-ins")),
			entries.length ? logList(entries) : h("p", { class: "big", style: "margin-top:16px" }, "Nothing yet. New messages show up here."),
			h("p", { class: "soft", style: "margin-top:14px" }, "The list starts again when the server restarts.")];
	}))];
}

const MHZ = { 100: "864.000", 101: "865.006", 102: "866.014", 103: "867.020", 104: "868.027", 105: "869.034", 200: "903.000", 201: "907.027", 202: "911.054", 203: "915.083", 204: "919.110", 205: "923.138" };
const LANGUAGES = [[0, "English"], [1, "Nederlands"], [2, "Deutsch"], [4, "Français"], [3, "Norsk"], [5, "Čeština"], [6, "Slovenčina"], [7, "Polski"], [8, "Español"], [9, "Svenska"], [10, "Dansk"], [11, "Eesti"]];
const ZONES = [["UTC0", "UTC"], ["EST5EDT,M3.2.0,M11.1.0", "Eastern Time"], ["CST6CDT,M3.2.0,M11.1.0", "Central Time"], ["MST7MDT,M3.2.0,M11.1.0", "Mountain Time"], ["MST7", "Arizona, no DST"],
	["PST8PDT,M3.2.0,M11.1.0", "Pacific Time"], ["AKST9AKDT,M3.2.0,M11.1.0", "Alaska Time"], ["HAW10", "Hawaii Time"], ["GMT+0BST-1,M3.5.0/01:00:00,M10.5.0/02:00:00", "London"],
	["GMT+0IST-1,M3.5.0/01:00:00,M10.5.0/02:00:00", "Dublin"], ["WET-0WEST-1,M3.5.0/01:00:00,M10.5.0/02:00:00", "Lisbon"], ["CET-1CEST-2,M3.5.0/02:00:00,M10.5.0/03:00:00", "Central European Time"],
	["EET-2EEST-3,M3.5.0/03:00:00,M10.5.0/04:00:00", "Athens, Helsinki"], ["EET-2EEST,M3.5.0/3,M10.5.0/4", "Kyiv"], ["IST-2IDT,M3.4.4/26,M10.5.0", "Jerusalem"], ["SGT-8", "Singapore"], ["WIB-7", "Jakarta"],
	["JST-9", "Tokyo"], ["ULAT-8", "Ulaanbaatar"], ["WST-8", "Perth"], ["EST-10", "Brisbane"], ["CST-9:30", "Darwin"], ["ACST-9:30ACDT,M10.1.0,M4.1.0/3", "Adelaide"],
	["AEST-10AEDT,M10.1.0,M4.1.0/3", "Melbourne, Sydney, Hobart"], ["NZST-12NZDT,M9.5.0,M4.1.0/3", "New Zealand"], ["BRT3", "Sao Paulo"], ["UTC+3", "Argentina"], ["CST+6", "Central America"]];

// the zone of this browser, found by its hours from UTC in winter and summer
function ownZone() {
	const [a, b] = [0, 6].map(m => new Date(new Date().getFullYear(), m, 1).getTimezoneOffset());
	return ZONES.map(([z]) => z).find(z => {
		const [, hours, minutes, dst] = z.match(/^[A-Z]+([+-]?\d+)(?::(\d+))?([A-Z]*)/);
		return Math.sign(+hours || 1) * (Math.abs(hours) * 60 + +(minutes || 0)) === Math.max(a, b) && !!dst === (a !== b);
	});
}

const HOLIDAYS = [["newyear", "New Year"], ["valentine", "Valentine's Day"], ["patrick", "St. Patrick's Day"], ["easter", "Easter"], ["july", "Fourth of July"], ["halloween", "Halloween"], ["thanks", "Thanksgiving"], ["christmas", "Christmas"]];

let update = null;  // what the server says about its version
const loadUpdate = async () => {
	update = await getJson("updates").catch(() => null);
	refresh();
	if (!update) return;
	const link = $("#version");
	link.textContent = "Version " + update.version;
	link.hidden = false;
	if (!update.unproven && update.note === `Updated to version ${update.version}.` && load("celebrated", "") !== update.version) {
		keep("celebrated", update.version);
		toast(update.note);
		for (let i = 0; i < 28 && sys.apstate === undefined; i++) await new Promise(r => setTimeout(r, 250));  // it says which day it is
		if (sys.holiday && !holidays) await new Promise(r => setTimeout(r, 1000));
		confetti();
	}
};

/** A successful update is worth a party, once in each browser. */
function confetti() {
	if (matchMedia("(prefers-reduced-motion: reduce)").matches) return;
	const canvas = h("canvas", { class: "confetti", "aria-hidden": "true" }), paint = canvas.getContext("2d");
	const wide = canvas.width = innerWidth, high = canvas.height = innerHeight;
	document.body.append(canvas);
	const colors = ["#ffc933", "#e8453c", "#5590ee", "#5fd38a", "#f0f1ee"];
	const day = festive(), gifts = sys.holiday === "christmas", path = day && new Path2D(day.hang);
	const bits = day ? Array.from({ length: 36 }, (_, i) => ({ x: Math.random() * wide, y: -40 - Math.random() * high * 0.9, vx: 0, vy: 0.35 * high,
		size: 20 + Math.random() * 18, turn: Math.random() * 6, color: (gifts ? ["#d5281f", "#17693a", "#ffc933", "#5590ee"] : day.colors)[i % (gifts ? 4 : day.colors.length)], ribbon: ["#ffc933", "#f0f1ee", "#d5281f", "#f0f1ee"][i % 4] }))
		: Array.from({ length: 160 }, (_, i) => ({ x: i % 2 ? 0 : wide, y: high * 0.75, vx: (i % 2 ? 1 : -1) * (0.15 + Math.random() * 0.75) * Math.min(wide, 1100), vy: -(0.6 + Math.random() * 0.9) * high,
		size: 6 + Math.random() * 7, turn: Math.random() * 6, spin: (Math.random() - 0.5) * 14, color: colors[i % colors.length] }));
	const start = performance.now(), LASTS = 4;
	const frame = at => {
		const t = Math.max(0, (at - start) / 1000);
		paint.clearRect(0, 0, wide, high);
		if (t > LASTS) return canvas.remove();
		paint.globalAlpha = Math.min(1, LASTS - t);
		for (const b of bits) {
			const slow = (1 - Math.exp(-1.4 * t)) / 1.4;  // the air slows them down
			paint.save();
			paint.translate(b.x + b.vx * slow, b.y + b.vy * slow + 0.16 * high * t * t);
			paint.rotate(day ? 0.35 * Math.sin(b.turn + 2 * t) : b.turn + b.spin * t);
			paint.fillStyle = b.color;
			if (day && gifts) present(paint, b.size, b.color, b.ribbon);
			else if (day) putShape(paint, path, 0, 0, b.size / 17, 0, b.color);
			else paint.fillRect(-b.size / 2, -b.size / 4, b.size, b.size / 2 * Math.abs(Math.cos(b.turn + 5 * t)) + 1);
			paint.restore();
		}
		requestAnimationFrame(frame);
	};
	requestAnimationFrame(frame);
	setTimeout(() => canvas.remove(), (LASTS + 2) * 1000);  // also when the tab is in the background
}

/** Waits until the server is back after a change of version, then loads the page that belongs to it. */
async function awaitVersion(old) {
	for (let i = 0; i < 60; i++) {
		await new Promise(r => setTimeout(r, 2000));
		const now = await getJson("updates").catch(() => null);
		if (now && now.version !== old) return location.reload();
	}
	toast("The version did not change. Look in the server's log.");
	loadUpdate();
}
function updateBanner() {
	const v = update?.latest?.newer && update.latest.version;
	if (!v || v === update.undone || load("updatelater", "") === v) return "";
	return h("div", { class: "banner", role: "status" }, h("p", {}, h("b", {}, `Version ${v} is available. `), `You have ${update.version}.`),
		h("div", { class: "row" }, h("a", { class: "button main", href: "#settings/updates" }, "See what is new"),
			h("button", { type: "button", onclick: () => { keep("updatelater", v); refresh(); } }, "Not now")));
}
function updateSection() {
	let working = "";
	const box = h("div", { id: "updates", style: "margin-top:10px;border-top:2px solid var(--ink)" });
	const run = async (text, job) => {
		working = text;
		draw();
		await job();
		working = "";
		draw();
	};
	const check = () => run("Looking for a new version.", async () => {
		const reply = await post("update_check", {});
		if (reply) update = JSON.parse(reply);
	});
	const install = async () => {
		const old = update.version, v = update.latest.version;
		if (!await ask(`Update to version ${v}?`, "The new version is downloaded and tried out first. Then the server restarts, which takes a few seconds. Tags and pictures stay.", "Update")) return;
		run(`Installing version ${v}. This can take a minute.`, async () => { if (await post("update_install", { version: v })) await awaitVersion(old); });
	};
	const undo = async () => {
		const old = update.version;
		if (!await ask(`Go back to version ${update.previous}?`, "The server restarts, which takes a few seconds. Tags and pictures stay.", "Go back")) return;
		run("Going back.", async () => { if (await post("update_undo", {})) await awaitVersion(old); });
	};
	const line = (name, help, ...controls) => h("div", { class: "setting" }, h("div", {}, name, h("small", {}, help)), controls);
	const draw = () => {
		if (!update) return box.replaceChildren(h("p", { class: "soft" }, "Loading."));
		const l = update.latest, off = !!working || update.busy || undefined;
		const state = working || (update.unproven ? "This version is new here and is being checked." : l ? l.newer ? `Version ${l.version} is available.` : "This is the newest version." : "Checked once a day. Nothing is installed without you.");
		box.replaceChildren(...[
			line("Version " + update.version, h("span", { "aria-live": "polite" }, state), h("button", { type: "button", disabled: off, onclick: check }, "Check now")),
			update.note && h("p", { class: "soft" }, update.note),
			l && (l.newer || l.version === update.version) && h("div", { class: "setting" }, h("div", {}, "What is new in " + l.version, h("small", { class: "notes" }, l.notes || "The release has no description.")),
				l.newer && h("button", { type: "button", class: "main", disabled: off || update.unproven || undefined, onclick: install }, "Update now")),
			update.previous && line("Go back to version " + update.previous, "If something does not work as before", h("button", { type: "button", disabled: off, onclick: undo }, "Go back")),
		].filter(Boolean));
	};
	const reload = async () => {
		await loadUpdate();
		if (!working) draw();
		if (update?.unproven && box.isConnected) setTimeout(reload, 4000);
	};
	draw();
	const radio = radioFirmware();
	reload().then(async () => {
		if (!update || update.latest) return;  // a server that just started has not looked yet
		await fetch("update_check", { method: "POST" }).catch(() => null);
		reload();
	});
	return [h("h2", {}, "Updates"), box, radio];
}

// The firmware of the ESP32s. The server has the newest one with it, so nothing is downloaded here
function radioFirmware() {
	const box = h("div", { class: "ruled", hidden: true });
	let timer;
	const install = async r => {
		if (!await ask(`Update the ${names[r.key]}?`, "This takes about a minute, and tags are not answered meanwhile. The radio keeps its old firmware and goes back to it if the new one does not work. Leave it plugged in.", "Update")) return;
		await post("radio_update", { key: r.key });
		load();
	};
	const names = { main: "radio", second: "2.4 GHz radio" };
	const load = async () => {
		clearTimeout(timer);
		const list = await getJson("radio_firmware").catch(() => null);
		if (list) {
			box.hidden = !list.length;
			box.replaceChildren(...list.map(r => {
				const name = names[r.key][0].toUpperCase() + names[r.key].slice(1);
				const state = r.updating ? r.progress === null ? "Restarting with the new firmware and checking it." : `Sending the new firmware: ${Math.round(r.progress * 100)}%. Leave it plugged in.`
					: r.note || (r.by_hand ? "This firmware cannot be updated from here. Install the newest one once with a computer, then it can."
						: r.newest > r.version ? `Version ${r.newest} is available.` : "This is the newest version.");
				return h("div", { class: "setting" }, h("div", {}, `${name}: firmware ${r.version}`, h("small", { "aria-live": "polite" }, state)),
					r.newest > r.version && h("button", { type: "button", class: "main", disabled: r.updating || !r.connected || undefined, onclick: () => install(r) }, "Update radio"));
			}));
		}
		if (box.isConnected) timer = setTimeout(load, list?.some(r => r.updating) ? 1000 : 15000);
	};
	setTimeout(load);  // once it is on the page
	return box;
}

function settings() {
	if (!config.alias) return h("p", { class: "big" }, "Loading the settings.");
	const fields = {};
	const row = (key, label, help, options) => {
		const value = String(config[key]);
		if (Array.isArray(options) && !options.some(([v]) => String(v) === value)) options = [[value, value], ...options];
		const control = options === "time" ? h("input", { id: "s" + key, type: "time", required: true }) : options ? h("select", { id: "s" + key }, options.map(([v, text]) => h("option", { value: v }, text))) : h("input", { id: "s" + key, maxlength: 60, autocomplete: "off" });
		control.value = value;
		fields[key] = control;
		return h("div", { class: "setting" }, h("label", { for: "s" + key }, label, help && h("small", {}, help)), h("div", { class: "control" }, control));
	};
	const save = async e => {
		e.preventDefault();
		const changed = Object.fromEntries(Object.entries(fields).filter(([k, f]) => f.value !== String(config[k])).map(([k, f]) => [k, f.value]));
		if (!Object.keys(changed).length) return toast("Nothing was changed.");
		if ("subghzchannel" in changed && !await ask("Change the radio channel?", "Every tag loses the radio until it searches for it again, which can take an hour or more.", "Change it")) {
			fields.subghzchannel.value = config.subghzchannel;
			return;
		}
		if (!await post("save_apcfg", changed)) return;
		await loadConfig();
		toast("Saved.");
		refresh();
	};
	const manage = (name, help, action, go, bad) => h("div", { class: "setting" }, h("div", {}, name, h("small", {}, help)),
		typeof go === "string" ? h("a", { class: "button", href: go, download: "tagDB.json" }, action) : h("button", { type: "button", class: bad && "bad", onclick: go }, action));
	const restore = async blob => {
		const reply = await post("restore_db", { file: blob });
		if (reply) {
			toast(reply);
			await loadTags();
		}
	};
	const file = h("input", { type: "file", accept: ".json,application/json", hidden: true, onchange: async () => {
		if (file.files[0]) await restore(file.files[0]);
		file.value = "";
	} });
	const purge = async () => {
		const gone = sorted([...tags.values()].filter(quiet));
		if (!gone.length) return toast("No tag has gone quiet.");
		if (!await ask(`Remove ${plural(gone.length, "tag")}?`, "These have not checked in for an hour: " + gone.map(title).join(", ") + ". Their names and pictures are deleted from the server.", "Remove them")) return;
		let n = 0;
		for (const t of gone) if (await post("tag_cmd", { mac: t.mac, cmd: "del" })) n++;
		await loadTags();
		toast(plural(n, "tag") + " removed.");
	};
	const yes = [[1, "On"], [0, "Off"]];
	const holidayRows = () => {
		const all = row("holidays", "Holiday extras", "This page and the radio's screen dress up for a day", yes);
		const each = h("div", { class: "row holidays" }, HOLIDAYS.map(([key, name]) => {
			const box = fields["holiday_" + key] = h("input", { type: "checkbox" });
			box.checked = config["holiday_" + key] !== 0;
			Object.defineProperty(box, "value", { get: () => box.checked ? "1" : "0" });
			return h("label", { class: "check" }, box, name);
		}));
		const update = () => { each.hidden = fields.holidays.value === "0"; };
		fields.holidays.onchange = update;
		update();
		return [all, each];
	};
	// its other settings only take up room while the screen is on
	const screenSection = () => {
		const missing = { no: "The radio finds no screen. Check its four wires.", "old firmware": "The radio's firmware is too old for a screen." };
		const toggle = fields.screen = h("input", { id: "sscreen", type: "checkbox", role: "switch", class: "switch" });
		toggle.checked = config.screen === 1;
		Object.defineProperty(toggle, "value", { get: () => toggle.checked ? "1" : "0" });  // as the other fields have it
		const head = h("div", { class: "setting" }, h("label", { for: "sscreen" }, "Use the screen", h("small", {}, "The small display on the radio, if you added one")), toggle);
		const state = h("p", { class: "bad", role: "status" });
		const times = [row("screen_from", "Night starts", "", "time"), row("screen_to", "Night ends", "In the time zone above", "time")];
		const more = h("div", {}, state,
			row("screen_layout", "Layout", "Vertical has its top at the antenna", [[0, "Horizontal"], [1, "Horizontal, upside down"], [2, "Vertical"], [3, "Vertical, upside down"]]),
			row("screen_clock", "Time format", "", [[1, "12-hour, 5:04 PM"], [0, "24-hour, 17:04"]]),
			row("screen_light", "Brightness", "", [[0, "Low"], [1, "Medium"], [2, "High"]]),
			row("screen_night", "At night", "", [[1, "Dim"], [2, "Turn off"], [0, "Same as by day"]]), times,
			row("screen_sending", "Show pictures being sent", "Name and progress while a tag gets a picture", yes),
			row("screen_waiting", "Show waiting tags", "A few seconds every minute, if any are waiting", yes),
			row("screen_checkin", "Show the last check-in", "A few seconds every minute", yes));
		const update = () => {
			more.hidden = fields.screen.value !== "1";
			for (const t of times) t.hidden = fields.screen_night.value === "0";
		};
		fields.screen_night.onchange = update;
		fields.screen.onchange = () => {
			update();
			if (!more.hidden && fields.timezone.value === "UTC0") fields.timezone.value = ownZone() || "UTC0";  // nobody chose one yet
		};
		update();
		getJson("sysinfo").then(i => { state.textContent = missing[i.screen] || ""; state.hidden = !state.textContent; }).catch(() => {});
		return [h("h2", {}, "Screen"), h("div", { class: "ruled" }, head, more)];
	};
	// only there while the radio has a color touchscreen
	const hubSection = () => {
		const toggle = fields.hub = h("input", { id: "shub", type: "checkbox", role: "switch", class: "switch" });
		toggle.checked = config.hub !== 0;
		Object.defineProperty(toggle, "value", { get: () => toggle.checked ? "1" : "0" });
		const warm = h("div", { hidden: true },
			row("hub_unit", "Temperature in", "", [[1, "Fahrenheit"], [0, "Celsius"]]),
			row("hub_offset", "Temperature correction", "The case warms the sensor a little", Array.from({ length: 21 }, (_, i) => [i, i ? `-${(i / 2).toFixed(1)} °C, -${(i * 0.9).toFixed(1)} °F` : "None"])));
		const auto = row("hub_auto", "Follow the light in the room", "", yes);
		const more = h("div", {},
			row("hub_light", "Brightness", "", [[0, "Low"], [1, "Medium"], [2, "High"]]), auto,
			row("hub_night", "At night", "Uses the times of the small screen, 10 PM to 7 AM if you never set them. A touch wakes it", [[1, "Dim"], [2, "Turn off"], [0, "Same as by day"]]),
			row("hub_alerts", "Alerts", "When a tag goes quiet or its battery gets low", yes),
			row("hub_sound", "Sound", "Never at night, unless night is the same as day", [[2, "Alerts and touches"], [1, "Alerts"], [0, "Off"]]),
			row("hub_lights", "Light bar", "Green is fine, orange needs a look, red is an alert, blue is sending", yes), warm,
			row("hub_flip", "Turn the picture", "If it is upside down", [[0, "No"], [1, "Upside down"]]),
			row("hub_touch", "Mirror the touches", "If it reacts in the wrong place", [[0, "No"], [1, "Left and right"], [2, "Top and bottom"], [3, "Both"]]));
		const update = () => { more.hidden = !toggle.checked; };
		toggle.onchange = update;
		update();
		const box = h("div", { hidden: true }, h("h2", {}, "Touchscreen"),
			h("div", { class: "ruled" }, h("div", { class: "setting" }, h("label", { for: "shub" }, "Use the touchscreen", h("small", {}, "The color screen of the hub")), toggle), more));
		getJson("sysinfo").then(({ hub }) => {
			box.hidden = !hub?.found;
			warm.hidden = hub?.temperature == null;
			auto.hidden = hub?.lux == null;
			if (hub?.found && fields.timezone.value === "UTC0") fields.timezone.value = ownZone() || "UTC0";  // for its clock
		}).catch(() => {});
		return box;
	};
	// only there once a radio that can do either has been connected
	const secondRadio = () => {
		let channel;
		const state = h("p", { role: "status" });
		const box = h("div", { hidden: true }, h("h2", {}, "2.4 GHz and Bluetooth (untested)"),
			h("p", { class: "soft" }, "This part has never been tried with real tags. If you use it, please report how it goes."),
			h("div", { class: "ruled" }, state,
				channel = row("channel", "2.4 GHz channel", "Tags search for it by themselves", [[0, "Off"], ...[11, 15, 20, 25, 26].map(c => [c, c])]),
				row("ble", "Bluetooth tags", "Off unless you need it. If the radio cannot cope, it is switched off by itself", yes)));
		getJson("sysinfo").then(i => {
			const c6 = i.radio2?.found;
			box.hidden = !c6 && !i.bluetooth?.found && !i.bluetooth?.note;
			channel.hidden = !c6;
			const bad = i.bluetooth?.note || (c6 && !i.radio2.connected ? i.radio2.error : "");
			state.className = bad ? "bad" : "soft";
			state.textContent = bad || (c6 ? "The ESP32-C6 is online" + (i.radio2.subghz ? ", with a sub-GHz module." : ".") : "");
			state.hidden = !state.textContent;
		}).catch(() => {});
		return box;
	};
	return h("section", { class: "settings" }, h("h1", {}, "Settings"),
		h("form", { onsubmit: save }, h("div", { class: "list", style: "margin-top:20px" },
			row("alias", "Server name"),
			row("subghzchannel", "Radio channel", "Use only channels allowed in your country", [[0, "Off"], ...Object.entries(MHZ).map(([c, f]) => [c, `${c}: ${f} MHz (${c < 200 ? "Europe" : "US"})`])]),
			row("lock", "New tags", "Which tags join the list by themselves when the radio hears them", [[0, "Add all"], [2, "Add when starting up"], [1, "Do not add"]]),
			row("preview", "Tag pictures", "Show what each tag displays on these pages", [[1, "Show"], [0, "Hide"]]),
			row("lowbatt", "Low battery warning", "Lists a tag under Needs a look below this", [2200, 2300, 2400, 2500, 2600].map(v => [v, (v / 1000).toFixed(1) + " V"])),
			row("timezone", "Time zone", "For the clock on the screen, and kept for programs such as Home Assistant", ZONES),
			holidayRows(),
			h("details", {}, h("summary", {}, "Settings this server only stores"),
				h("p", { class: "soft" }, "They are kept for programs that read them, such as Home Assistant. They change nothing on your tags, because the pictures come from elsewhere."),
				row("language", "Content language", "", LANGUAGES), row("showtimestamp", "Time on pictures", "", yes))),
			secondRadio(), hubSection(), screenSection(),
			h("div", { style: "margin-top:16px" }, h("button", { class: "main" }, "Save settings"))),
		h("h2", {}, "Tag list and server"),
		h("div", { class: "ruled" },
			manage("Save the tag list", "Downloads tagDB.json with all names, rooms and addresses", "Download", "backup_db"),
			manage("Restore from a file", "Adds the tags from a saved tagDB.json", "Choose file", () => file.click()), file,
			manage("Restore from this browser", "Uses the copy this browser made when you last edited a tag", "Restore", async () => {
				const saved = load("tagDB", null);
				if (!saved || !Object.keys(saved).length) return toast("This browser has no saved copy.");
				if (await ask("Restore the saved tag list?", `It holds ${plural(Object.keys(saved).length, "tag")}. Names in it replace the current ones.`, "Restore"))
					await restore(new Blob([JSON.stringify(Object.values(saved).map(t => [t]))], { type: "application/json" }));
			}),
			manage("Remove inactive tags", "Deletes the tags that have gone quiet. Tags not seen yet stay.", "Remove", purge, true),
			manage("Restart the server", "Takes a few seconds. Tags and pictures stay.", "Restart", async () => {
				if (await ask("Restart the server?", "The page reconnects by itself.", "Restart") && await post("reboot", {})) toast("Restarting.");
			})),
		updateSection(),
		h("details", { style: "margin-top:26px" }, h("summary", {}, "What only an ESP32 access point has"),
			h("p", { class: "soft" }, "The USB radio has no such parts, so this server has no setting for them: data rate, status light, tag sleep and quiet hours, nightly restart, Wi-Fi setup and power, access point discovery, firmware updates, the tag flasher and the file browser. New tags are always locked out until you add them.")),
		h("p", { style: "margin-top:26px" }, h("a", { href: "https://github.com/OpenEPaperLink/OpenEPaperLink", rel: "noreferrer" }, "OpenEPaperLink on GitHub"), " and ", h("a", { href: "https://github.com/OpenEPaperLink/OpenEPaperLink/wiki", rel: "noreferrer" }, "the wiki")));
}

// --- getting around -------------------------------------------------------------------------------

let shown = "";
function route(force) {
	const hash = location.hash.slice(1) || "home";
	if (hash === shown && force !== true) return;
	const moved = hash !== shown;
	shown = hash;
	closeMenu();
	parts = [];
	const [page, mac] = hash.split("/");
	const draw = { home, tags: tagsPage, tag: () => tagPage(mac), radio, activity: activityPage, settings }[page] || home;
	main.replaceChildren(...[draw()].flat(9).filter(Boolean));
	refresh();
	if (moved) scrollTo(0, 0);
	if (hash === "settings/updates") $("#updates")?.previousElementSibling.scrollIntoView();
	if (page === "home" || !update) loadUpdate();
	if (page === "home" || page === "activity" || page === "radio") loadExtras();
}
addEventListener("hashchange", route);

$("#layout").onclick = () => {
	document.cookie = "layout=classic; path=/; max-age=31536000; samesite=lax";
	location.href = "/";
};

// the classic page keeps its choice in the same place, as plain text
const prefers = matchMedia("(prefers-color-scheme: dark)");
function theme(choice) {
	let saved = choice;
	try { choice ? localStorage.setItem("theme", choice) : saved = localStorage.getItem("theme"); } catch { /* not kept */ }
	const dark = saved ? saved === "dark" : prefers.matches;
	document.documentElement.classList.toggle("dark", dark);
	$("#theme").textContent = dark ? "Light" : "Dark";
	$("#theme").setAttribute("aria-label", dark ? "Use light colors" : "Use dark colors");
}
$("#theme").onclick = () => theme(document.documentElement.classList.contains("dark") ? "light" : "dark");
prefers.onchange = () => theme();
theme();

// --- the server -----------------------------------------------------------------------------------

async function loadTags() {
	const first = !loaded;
	const all = (await getJson("get_db")).tags;
	tags.clear();
	for (const t of all) tags.set(t.mac, t);
	loaded = true;
	first && shown.startsWith("tag/") ? route(true) : refresh();
}
async function loadConfig() {
	const first = !config.alias;
	config = await getJson("get_ap_config");
	if (first && shown.startsWith("settings")) route(true);
}
let extras = 0;
async function loadExtras() {
	extras = Date.now();
	try {
		[activity, info] = await Promise.all([getJson("activity"), getJson("sysinfo")]);
		refresh();
	} catch { /* the header says that the server is gone */ }
}

function connect() {
	const ws = new WebSocket((location.protocol === "https:" ? "wss://" : "ws://") + location.host + "/ws");
	ws.onopen = async () => {
		connected = true;
		try {
			await Promise.all([loadTags(), loadConfig(), loadExtras()]);
			refresh();
		} catch { ws.close(); }
	};
	ws.onmessage = event => {
		const message = JSON.parse(event.data);
		for (const t of message.tags || []) {
			if (loaded && t.lastseen && !tags.has(t.mac)) toast("New tag found: " + title(t));
			if (t.lastseen > tags.get(t.mac)?.lastseen) blinks.add(t.mac);
			tags.set(t.mac, t);
		}
		if (message.sys) {
			sys = message.sys;
			offset = sys.currtime - Date.now() / 1000;
			if (loaded && sys.recordcount !== tags.size) loadTags().catch(() => {});  // changed in another window
		}
		if (message.errMsg) toast(message.errMsg === "REBOOTING" ? "The server is restarting." : message.errMsg);
		if (/^(home|activity|radio)$/.test(shown) && Date.now() - extras > 4000) loadExtras();
		soon();
	};
	ws.onclose = () => {
		connected = false;
		soon();
		setTimeout(connect, 3000);
	};
}

setInterval(() => { if (shown === "home") loadUpdate(); }, 3600000);
route();
connect();
