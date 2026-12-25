"use strict";
// What moves on a holiday: drawn behind the page and, for snow, leaves and eggs, in front of it. Clicks still reach the page.

/** key and day: from holidays.json. Runs while `alive()` is true, then calls `done`. `say` shows a short message. */
function startEffects(key, day, alive, done, say) {
	const layer = name => {
		const canvas = document.createElement("canvas");
		canvas.className = name;
		canvas.setAttribute("aria-hidden", "true");
		document.body.append(canvas);
		return canvas;
	};
	const back = layer("falling"), front = layer("falling front"), behind = back.getContext("2d"), before = front.getContext("2d");
	const random = (from, to) => from + Math.random() * (to - from), pick = list => list[Math.floor(Math.random() * list.length)];
	const hang = new Path2D(day.hang), shape = new Path2D(day.fall), circle = new Path2D("M12 4a8 8 0 1 1 0 16 8 8 0 0 1 0-16z");
	const isDark = () => document.documentElement.classList.contains("dark");
	const colors = () => isDark() ? day.colors : day.colors.map(c => c === "#eef1f5" ? "#dd9d00" : c);  // white does not show on a light page
	let width = 0, height = 0, last = 0, clock = 0;
	const pointer = { x: -999, y: -999, vx: 0, vy: 0, at: 0 };
	const near = (x, y, reach) => {  // how strongly the pointer touches this place, 0 to 1
		const d = Math.hypot(x - pointer.x, y - pointer.y);
		return d < reach ? 1 - d / reach : 0;
	};

	function put(paint, path, x, y, size, turn, color, alpha = 1) {
		paint.globalAlpha = Math.max(0, alpha);
		paint.setTransform(size * Math.cos(turn), size * Math.sin(turn), -size * Math.sin(turn), size * Math.cos(turn), x, y);
		paint.translate(-12, -12);
		paint.fillStyle = color;
		paint.fill(path);
		paint.setTransform(1, 0, 0, 1, 0, 0);
	}

	// --- things that fly off and fade ---
	let sparks = [];
	const spark = s => { if (sparks.length < 900) sparks.push({ gravity: 300, drag: 0.6, size: 0.6, turn: Math.random() * 6, spin: random(-3, 3), life: 1.5, age: 0, path: hang, color: pick(colors()), ...s }); };
	function moveSparks(dt) {
		sparks = sparks.filter(s => (s.age += dt) < s.life && s.y < height + 40);
		for (const s of sparks) {
			const slow = Math.exp(-s.drag * dt);
			s.vx *= slow;
			s.vy = s.vy * slow + s.gravity * dt;
			s.x += s.vx * dt;
			s.y += s.vy * dt;
			s.turn += s.spin * dt;
			const alpha = Math.min(1, 2 * (1 - s.age / s.life)), paint = s.front ? before : behind;
			if (s.streak) {
				paint.globalAlpha = alpha;
				paint.strokeStyle = s.color;
				paint.lineWidth = 2.2;
				paint.beginPath();
				paint.moveTo(s.x, s.y);
				paint.lineTo(s.x - s.vx * 0.06, s.y - s.vy * 0.06);
				paint.stroke();
			} else put(paint, s.path, s.x, s.y, s.size, s.turn, s.color, alpha);
		}
	}
	const burst = (x, y, count, force, more = {}) => {
		for (let i = 0; i < count; i++) {
			const a = Math.random() * 7, v = force * Math.sqrt(Math.random());
			spark({ x, y, vx: Math.cos(a) * v, vy: Math.sin(a) * v - force * 0.4, ...more });
		}
	};

	// --- what drifts in the background, and gives way to the pointer ---
	const [count, small, more] = { snow: [80, 0.14, 0.2], tumble: [40, 0.35, 0.3], fly: [16, 0.9, 0.9] }[day.falling] || [key === "july" ? 14 : 30, 0.45, 0.5];
	const up = key === "valentine", flies = day.falling === "fly";
	const crowd = Math.max(1, Math.min(3, innerWidth * innerHeight / 2e6));  // more of them in a very large window
	const drifters = Array.from({ length: Math.round(count * crowd) }, (_, i) => ({ x: Math.random(), y: Math.random(), vx: 0, vy: 0, size: small + Math.random() * more,
		speed: random(14, 40), sway: Math.random() * 6, color: day.fall_colors[i % day.fall_colors.length] }));
	function moveDrifters(dt) {
		for (const d of drifters) {
			if (d.x <= 1 && d.y <= 1 && !d.placed) Object.assign(d, { x: d.x * width, y: d.y * height, placed: true });
			const toX = flies ? d.speed * 2 : 13 * Math.cos(clock / 1.4 + d.sway), toY = flies ? 30 * Math.cos(clock / 0.7 + d.sway) : up ? -d.speed : d.speed;
			const ease = Math.min(1, dt * 1.6), touch = near(d.x, d.y, flies ? 150 : 90);
			d.vx += (toX - d.vx) * ease;
			d.vy += (toY - d.vy) * ease;
			if (touch) {
				const away = Math.atan2(d.y - pointer.y, d.x - pointer.x), force = (flies ? 2600 : 700) * touch * dt;
				d.vx += Math.cos(away) * force;
				d.vy += Math.sin(away) * force;
				if (up && touch > 0.75) {  // hearts pop
					burst(d.x, d.y, 6, 130, { path: shape, size: 0.3, life: 0.8, gravity: 120 });
					d.y = height + 30;
					d.x = Math.random() * width;
				}
			}
			d.x += d.vx * dt;
			d.y += d.vy * dt;
			if (d.x > width + 40) d.x = -35;
			if (d.x < -40) d.x = width + 35;
			if (d.y > height + 40) d.y = -35;
			if (d.y < -40) d.y = height + 35;
			const turn = flies ? Math.max(-0.5, Math.min(0.5, d.vy / 300)) : day.falling === "snow" ? 0 : ["heart", "sway"].includes(day.falling) ? 0.4 * Math.sin(clock / 1.3 + d.sway) : d.sway + clock / 1.8;
			put(behind, shape, d.x, d.y, flies ? d.size * (1 + 0.09 * Math.sin(clock * 14 + d.sway)) : d.size, turn, d.color || (isDark() ? "#dfe9f0" : "#8fa3b3"), 0.75);
		}
	}

	// --- the edges that things can lie on ---
	let ledges = [];
	const EDGES = "main .tag, main button:not(.tag), main .button, main select, main input:not([type=checkbox], [type=file]), .banner";
	let looked = -1;
	function findLedges() {
		if (clock - looked < 0.4 && ledges.every(l => l.element.isConnected)) return;  // the page draws its parts again now and then
		looked = clock;
		const seen = new Map();
		ledges = [...document.querySelectorAll(EDGES)].filter(e => e.offsetParent).slice(0, 80).map(element => {
			const name = location.hash + (element.dataset.key || element.id || element.textContent.slice(0, 30)), n = seen.get(name) || 0;
			seen.set(name, n + 1);
			return { element, name: name + "/" + n };
		});
	}

	// --- shows in the sky: fireworks that write words, and drones that form pictures ---
	function skyShows() {
		const smooth = t => t <= 0 ? 0 : t >= 1 ? 1 : t * t * (3 - 2 * t), FONT = "800 40px Archivo, 'Arial Narrow', Arial, sans-serif", ROW = 35;
		const now = new Date(), year = String(now.getFullYear() + (now.getMonth() > 5 ? 1 : 0));
		let pale = false;  // the sky behind the show is light
		const seen = color => pale && color === "#ffffff" ? "#71809c" : color;  // white does not show on a light page
		const measure = document.createElement("canvas").getContext("2d");

		/** Beside the page where there is room, or else in front of it for a short time */
		let side = 1;
		function stage() {
			const room = (width - 1144) / 2;
			side = -side;
			if (room >= 300) return { x: side < 0 ? room / 2 : width - room / 2, y: height * 0.4, wide: Math.min(room - 60, 1000), high: Math.min(height * 0.5, 800), paint: behind, beside: true };
			return { x: width / 2, y: height * 0.55, wide: Math.min(width - 50, 620), high: Math.min(height * 0.42, 380), paint: before };
		}
		/** In front of the page it needs some night behind it. */
		function night(at, strength) {
			if (at.beside || strength <= 0) return;
			at.paint.globalAlpha = strength;
			at.paint.fillStyle = "rgb(9 11 32 / 0.86)";
			at.paint.fillRect(0, 0, width, height);
		}
		function light(paint, x, y, r, color, alpha) {
			paint.fillStyle = color;
			for (const [size, strength] of [[2.6, 0.2], [1, 1]]) {
				paint.globalAlpha = alpha * strength;
				paint.beginPath();
				paint.arc(x, y, r * size, 0, 7);
				paint.fill();
			}
		}
		/** At most n points, evenly spread over a drawing that is wide x high, around its middle */
		function points(draw, wide, high, scale, n) {
			const canvas = document.createElement("canvas"), w = canvas.width = Math.ceil(wide * scale), h = canvas.height = Math.ceil(high * scale), paint = canvas.getContext("2d", { willReadFrequently: true });
			paint.scale(scale, scale);
			paint.lineCap = paint.lineJoin = "round";
			draw(paint);
			const data = paint.getImageData(0, 0, w, h).data;
			let area = 0;
			for (let i = 3; i < data.length; i += 16) if (data[i] > 128) area += 4;
			for (let gap = Math.max(3, Math.sqrt(area / n) * 0.92); ; gap *= 1.04) {
				const all = [];
				for (let y = gap / 2, row = 0; y < h; y += gap, row++) for (let x = gap / (row % 2 ? 1 : 2); x < w; x += gap) {
					const i = (Math.floor(y) * w + Math.floor(x)) * 4;
					if (data[i + 3] > 128) all.push({ x: x - w / 2, y: y - h / 2, color: "#" + [0, 1, 2].map(c => data[i + c].toString(16).padStart(2, "0")).join(""), gap });
				}
				if (all.length <= n) return all;
			}
		}
		/** Each letter with its place, around the middle */
		function letters(lines) {
			measure.font = FONT;
			const wide = Math.max(...lines.map(l => measure.measureText(l).width)) + 4, high = lines.length * ROW;
			const all = lines.flatMap((line, row) => {
				let x = (wide - measure.measureText(line).width) / 2;
				return [...line].map(letter => { const at = { letter, x, y: row * ROW + 31, w: measure.measureText(letter).width }; x += at.w; return at; }).filter(l => l.letter !== " ");
			});
			return { wide, high, all };
		}

		// each letter is a rocket of its own
		function words(lines, at) {
			const { wide, high, all } = letters(lines), scale = Math.min(at.wide / wide, at.high / high), palette = day.colors.filter(c => c !== "#eef1f5");
			const each = Math.min(70, Math.floor(1000 / all.length)), HOLD = 4.2, END = 6;
			const shells = all.map((l, i) => {
				const color = palette[i % palette.length], x = at.x + (l.x + l.w / 2 - wide / 2) * scale, y = at.y + (l.y - 14 - high / 2) * scale;
				const dots = points(p => { p.font = FONT; p.fillText(l.letter, 2, 31); }, l.w + 4, ROW, scale, each).map(d => ({ ...d, x: d.x + random(-0.3, 0.3) * d.gap, y: d.y + random(-0.3, 0.3) * d.gap, color: Math.random() < 0.2 ? pale ? "#dd9d00" : "#ffe9a8" : color, late: Math.random() }));
				return { x, y: y + 0.5 * scale, dots, color, from: x + random(-70, 70), start: i * 0.16, up: random(1, 1.25) };
			});
			let t = 0;
			return dt => {
				t += dt;
				const paint = at.paint, last = shells.at(-1), end = last.start + last.up + END;
				night(at, Math.min(1, t * 1.5, (end - t) / 1.2));
				for (const s of shells) {
					const age = t - s.start - s.up;
					if (age < 0) {
						const go = (t - s.start) / s.up;
						if (go > 0) for (let i = 0; i < 6; i++) {
							const g = 1 - (1 - Math.max(0, go - i * 0.02)) ** 1.7;
							light(paint, s.from + (s.x - s.from) * g, height + (s.y - height) * g, 2.2 - i * 0.3, "#f2a93b", 1 - i / 6);
						}
						continue;
					}
					if (age > END) continue;
					if (age < 0.15) light(paint, s.x, s.y, 26 * (1 - age / 0.2), "#fff3cf", 0.8);
					for (const d of s.dots) {
						const out = 1 - Math.exp(-age * 5.5), fall = Math.max(0, age - HOLD + 0.8 - d.late * 0.8), fade = 1 - fall / 1.6;
						if (fade <= 0) continue;
						const wobble = (1 - out) * 26 * Math.sin(d.late * 40);
						light(paint, s.x + d.x * out + wobble, s.y + d.y * out + 55 * fall * fall, Math.max(1.3, d.gap * 0.27) * (0.6 + 0.4 * fade), d.color, fade * (age < 0.7 ? 1 : 0.72 + 0.28 * Math.sin(age * 13 + d.late * 60)));
					}
				}
				return t < end;
			};
		}

		// what the drones form: drawn on wide x high
		const text = (lines, colors) => { const { wide, high, all } = letters(lines); return { wide, high, draw: p => { p.font = FONT; all.forEach(l => { p.fillStyle = colors[lines.length > 1 ? Math.floor(l.y / ROW) % colors.length : all.indexOf(l) % colors.length]; p.fillText(l.letter, l.x, l.y); }); } }; };
		const stroke = (p, d, color, width) => { p.strokeStyle = color; p.lineWidth = width; p.stroke(new Path2D(d)); };
		const fill = (p, d, color) => { p.fillStyle = color; p.fill(new Path2D(d)); };
		const flag = { wide: 100, high: 62, wave: true, draw: p => {
			for (let i = 0; i < 9; i++) { p.fillStyle = i % 2 ? "#ffffff" : "#ff3b30"; p.fillRect(0, i * 6.9, 100, 6.9); }
			p.fillStyle = "#2f6bff";
			p.fillRect(0, 0, 44, 34.5);
			p.fillStyle = "#ffffff";
			for (let y = 0; y < 3; y++) for (let x = 0; x < 4; x++) p.fillRect(4 + x * 10.5, 4 + y * 10.5, 4.6, 4.6);
		} };
		const eagle = { wide: 130, high: 70, flap: true, draw: p => {
			fill(p, "M65 30Q46 6 2 4q3 8 11 11-4 2-6 1 4 8 13 9-3 2-6 1 6 8 16 8-2 2-5 2 10 8 28 6l6 8h12l6-8q18 2 28-6-3 0-5-2 10 0 16-8-3 1-6-1 9-1 13-9-2 1-6-1 8-3 11-11Q84 6 65 30z", "#c07a3a");
			fill(p, "M57 48h16l7 18-8-3-7 5-7-5-8 3z", "#ffffff");
			fill(p, "M57 27q0-13 9-13 9 1 9 11l-3 8H59z", "#ffffff");
			fill(p, "M73 19q10 0 8 10-3-4-8-3z", "#ffc83a");
		} };
		const star = { wide: 100, high: 96, draw: p => {
			const outline = r => "M" + Array.from({ length: 10 }, (_, i) => { const a = i * Math.PI / 5 - Math.PI / 2, q = i % 2 ? r * 0.4 : r; return (50 + q * Math.cos(a)) + " " + (52 + q * Math.sin(a)); }).join("L") + "z";
			stroke(p, outline(46), "#ff3b30", 5);
			stroke(p, outline(31), "#ffffff", 4.5);
			fill(p, outline(17), "#2f6bff");
		} };
		const cheers = { wide: 110, high: 100, draw: p => {
			for (const flip of [1, -1]) {
				p.save();
				p.translate(55 + flip * 5, 6);
				p.scale(flip, 1);
				p.rotate(-0.28);
				fill(p, "M9 26h22l-3 17q-8 9-16 0z", "#ffc83a");
				stroke(p, "M7 4L12 43q8 9 16 0L33 4M20 49V80M9 83H31", "#dfe8ff", 3.4);
				p.restore();
			}
			p.fillStyle = "#fff0a8";
			for (const [x, y] of [[55, 4], [45, 8], [65, 8], [38, 1], [72, 1]]) p.fillRect(x - 2, y - 2, 4, 4);
		} };
		const clockFace = { wide: 100, high: 100, draw: p => {
			stroke(p, "M50 4a46 46 0 1 0 .1 0z", "#ffc83a", 5);
			for (let i = 0; i < 12; i++) { const a = i * Math.PI / 6; p.fillStyle = "#ffffff"; p.fillRect(50 + 36 * Math.cos(a) - 2.4, 50 + 36 * Math.sin(a) - 2.4, 4.8, 4.8); }
			stroke(p, "M50 52V22", "#ff5fb0", 4.5);
			stroke(p, "M50 52L41 33", "#5aa0ff", 4.5);
		} };
		const count = (n, color) => ({ ...text([n], [color]), short: true });
		const PROGRAMS = {
			newyear: () => [clockFace, count("3", "#5aa0ff"), count("2", "#ff5fb0"), count("1", "#45d483"), text(["HAPPY", "NEW YEAR"], ["#ffc83a", "#ff5fb0"]), text([year], ["#ffc83a", "#5aa0ff", "#ff5fb0", "#45d483"]), cheers],
			july: () => [flag, eagle, text(["USA"], ["#ff3b30", "#ffffff", "#2f6bff"]), text(["HAPPY", "4TH OF", "JULY"], ["#ff3b30", "#ffffff", "#2f6bff"]), star] };
		const SHORT = { newyear: [[1, 2, 3, 4], [5, 6], [0, 5]], july: [[0, 1], [2, 4], [3, 0]] };
		let part = 0;
		function drones(at) {
			let program = PROGRAMS[key]();
			if (!at.beside) program = SHORT[key][part++ % 3].map(i => program[i]);
			const n = at.beside ? 420 : 260, MOVE = 2.4;
			const formations = program.map(f => {
				const scale = Math.min(at.wide / f.wide, at.high / f.high, f.short ? 9 : 99), dots = points(f.draw, f.wide, f.high, scale, n).sort((a, b) => a.x - b.x);
				return { ...f, dots, hold: f.short ? 0.75 : 4.6, move: f.short ? 1.3 : MOVE };
			});
			const across = Math.ceil(Math.sqrt(n * 3)), home = i => ({ x: ((i % across) / across - 0.5) * Math.min(at.wide, 420), y: height - at.y + 14 + Math.floor(i / across) * 8 });
			const all = Array.from({ length: n }, (_, i) => ({ ...home(i), late: Math.random(), on: 0, color: "#ffffff" })).sort((a, b) => a.x - b.x);
			formations.push({ dots: [], hold: 0, move: 3, down: true });
			let step = -1, t = 0, total = 0, form;
			const next = () => {
				form = formations[++step];
				t = 0;
				const many = form?.dots.length;
				all.sort((a, b) => a.x - b.x).forEach((d, i) => {
					// the ones that are not needed wait in the dark, spread evenly among the others
					const k = Math.floor(i * many / n), used = many && Math.floor((i + 1) * many / n) > k, to = form?.down ? home(i) : form?.dots[Math.min(k, many - 1)];
					if (to) Object.assign(d, { fromX: d.x, fromY: d.y, toX: to.x, toY: to.y, was: d.color, wasOn: d.on, will: used ? form.wave ? to.color : seen(to.color) : d.color, on: used ? 1 : 0, r: Math.max(1.4, Math.min(4.2, (to.gap || 6) * 0.27)) });
				});
			};
			next();
			const length = formations.reduce((sum, f) => sum + f.hold + f.move, 0);
			return dt => {
				t += dt;
				total += dt;
				if (t > form.move + form.hold) next();
				if (!form) return false;
				night(at, Math.min(1, total, (length - total) / 1.5));
				const still = smooth((t - form.move) / 0.8) * smooth((form.move + form.hold - t) / 0.5), turn = form.short ? 0 : 0.5 * Math.sin(t * 1.1) * still, c = Math.cos(turn), s = Math.sin(turn);
				for (const d of all) {
					const go = smooth((t - d.late * form.move * 0.3) / (form.move * 0.7));
					d.x = d.fromX + (d.toX - d.fromX) * go;
					d.y = d.fromY + (d.toY - d.fromY) * go;
					const bright = go < 0.5 ? d.wasOn * (1 - go * 1.3) : d.on * (go * 1.3 - 0.3);
					if (go > 0.5) d.color = d.will;
					if (bright < 0.03) continue;
					let y = d.y + 1.3 * Math.sin(clock * 1.7 + d.late * 9);
					if (form.wave) y += still * at.high * 0.022 * Math.sin(d.x / at.wide * 9 - clock * 3.4);
					if (form.flap) y += still * at.high * 0.1 * (Math.abs(d.x) / at.wide * 2) ** 1.4 * Math.sin(clock * 3.6);
					const near = 1 + d.x * s / (at.wide * 1.6);  // the picture turns, so one side comes closer
					light(at.paint, at.x + d.x * c * near, at.y + y * near, d.r * near, d.color, bright);
				}
				return true;
			};
		}

		let show = null, wait = 2.5, turns = 0, place = null;
		return {
			/** A show in front of the page ends when the page is used. */
			stop() { if (show && !place.beside) { show = null; wait = 90; } },
			/** Whether a rocket here would be in the way */
			taken: x => !!show && place.beside && Math.abs(x - place.x) < place.wide * 0.6,
			step(dt) {
				if (show) { if (!show(dt)) { show = null; wait = place.beside ? 5 : turns % 2 ? 8 : 90; } return; }
				if ((wait -= dt) > 0 || document.querySelector("dialog[open]") || document.activeElement?.matches("input, select, textarea")) return;
				place = stage();
				pale = place.beside && !isDark();
				show = turns++ % 2 ? drones(place) : words(key === "newyear" ? place.wide > 700 ? ["HAPPY", "NEW YEAR", year] : ["HAPPY", "NEW", "YEAR", year] : ["HAPPY", "4TH"], place);
			} };
	}

	// --- one effect for each holiday ---
	const effects = {
		fireworks() {
			let rockets = [], next = 0.5;
			const shows = skyShows();
			const launch = (x, y) => rockets.push({ x: x + random(-60, 60), y: height + 10, toX: x, toY: y, speed: random(480, 620), color: pick(colors()) });
			const explode = r => {
				const kind = Math.random(), n = kind < 0.3 ? 46 : 70, second = pick(colors());
				for (let i = 0; i < n; i++) {
					const a = i / n * Math.PI * 2, ring = kind < 0.3 ? 1 : Math.sqrt(Math.random()), v = random(230, 260) * ring;
					spark({ x: r.x, y: r.y, vx: Math.cos(a) * v, vy: Math.sin(a) * v, gravity: 85, drag: 1.3, life: random(1.2, 2), streak: true, color: i % 3 ? r.color : second });
				}
				if (kind > 0.75) burst(r.x, r.y, 10, 170, { gravity: 110, size: 0.55, life: 1.8, path: key === "july" ? hang : circle });
			};
			return {
				step(dt) {
					shows.step(dt);
					next -= dt;
					if (next < 0) {
						const now = new Date(), finale = key === "newyear" && !now.getHours() && now.getMinutes() < 5;
						next = finale ? random(0.15, 0.6) : Math.random() < 0.3 ? 0.35 : random(1.6, 4);
						const x = random(0.08, 0.92) * width;
						if (!shows.taken(x)) launch(x, random(0.1, 0.5) * height);
					}
					rockets = rockets.filter(r => {
						const dx = r.toX - r.x, dy = r.toY - r.y, far = Math.hypot(dx, dy), go = r.speed * dt;
						if (far <= go) return explode({ ...r, x: r.toX, y: r.toY });
						r.x += dx / far * go;
						r.y += dy / far * go;
						spark({ x: r.x, y: r.y, vx: random(-14, 14), vy: 60, life: 0.4, streak: true, color: "#f2a93b" });
						return true;
					});
				},
				press: shows.stop,
				click: launch };
		},

		snow() {
			document.documentElement.classList.add("piles");
			const STEP = 6, piles = new Map();
			const drop = (x, y, deep, vx, vy) => { for (let i = 0; i < Math.min(3, 1 + deep / 5); i++) spark({ x: x + random(-4, 4), y: y - random(0, deep), vx: vx + random(-25, 25), vy: vy + random(-30, 20), gravity: 620, drag: 0.3, life: 1.6, size: random(0.18, 0.42), path: circle, color: isDark() ? "#fff" : "#f7fbfe", front: true, edge: true }); };
			const clear = (pile, box, side) => {
				pile.forEach((deep, i) => { if (deep > 0.5) drop(box.left + i * STEP, box.top, deep, side * random(40, 160), 0); });
				pile.fill(0);
			};
			const pileOf = (name, wide, most) => {
				const length = Math.max(2, Math.ceil(wide / STEP) + 1);
				let pile = piles.get(name);
				if (!pile || Math.abs(pile.length - length) > 1) {
					pile = Array.from({ length }, (_, i) => (0.35 + 0.15 * Math.sin(i * 0.7) + 0.1 * Math.random()) * most);
					piles.set(name, pile);
				}
				return pile;
			};
			const lay = (pile, box, most, dt) => {
				for (let n = pile.length * dt * 0.3; n > 0; n--) {  // new snow
					if (n < 1 && Math.random() > n) break;
					const i = Math.floor(Math.random() * pile.length);
					pile[i] = Math.max(pile[i], Math.min(most * (0.7 + 0.2 * Math.sin(i * 0.31) + 0.12 * Math.sin(i * 0.83 + 2)), pile[i] + 1.1));  // in waves, not flat
				}
				const moved = pointer.at && clock - pointer.at < 0.12 && Math.hypot(pointer.vx, pointer.vy) > 40;
				for (let i = 0; i < pile.length; i++) {
					const x = box.left + i * STEP;
					if (moved && pile[i] > 0.5 && Math.abs(x - pointer.x) < 14 && pointer.y > box.top - pile[i] - 12 && pointer.y < box.top + 12) {  // swept off
						drop(x, box.top, pile[i], pointer.vx * 0.5, Math.min(0, pointer.vy * 0.3) - 40);
						pile[i] = 0;
					}
					const next = pile[i + 1];  // steep places settle
					if (next !== undefined && Math.abs(pile[i] - next) > 4) {
						const flow = (pile[i] - next) * Math.min(0.5, dt * 1.2);
						pile[i] -= flow;
						pile[i + 1] += flow;
					}
				}
				if (Math.random() < dt / 90 && pile.length < 90) clear(pile, box, pick([-1, 1]));  // sometimes it gets too heavy
				before.globalAlpha = 1;
				before.beginPath();
				before.moveTo(box.left - 3, box.top + 3);
				const at = i => box.top - pile[i] * Math.min(1, 0.35 + Math.min(i, pile.length - 1 - i) * 0.33);
				before.lineTo(box.left - 3, at(0));
				for (let i = 0; i < pile.length - 1; i++) before.quadraticCurveTo(box.left + i * STEP, at(i), box.left + (i + 0.5) * STEP, (at(i) + at(i + 1)) / 2);
				before.lineTo(box.right + 3, at(pile.length - 1));
				before.lineTo(box.right + 3, box.top + 3);
				before.closePath();
				before.fillStyle = isDark() ? "#f4f8fb" : "#fff";
				before.fill();
				before.strokeStyle = isDark() ? "#c9d6df" : "#8fa3b3";
				before.lineWidth = 1;
				if (pile.some(deep => deep > 0.8)) before.stroke();
			};
			const floor = () => ({ left: 0, right: width, top: height, bottom: height });
			return {
				step(dt) {
					findLedges();
					for (const { element, name } of ledges) {
						const box = element.getBoundingClientRect();
						if (box.width < 30 || box.bottom < 0 || box.top > height + 20) continue;
						const most = element.classList.contains("tag") ? 15 : element.matches("input, select") ? 4 : 8;  // a field has its name just above it
						lay(pileOf(name, box.width, most), box, most, dt);
					}
					lay(pileOf("floor", width, 22), floor(), 22, dt);
				},
				press(target) {  // a click shakes all of it off
					looked = -1;
					findLedges();
					for (const { element, name } of ledges) if (element.contains(target)) clear(pileOf(name, element.getBoundingClientRect().width, 15), element.getBoundingClientRect(), pointer.x < innerWidth / 2 ? 1 : -1);
				},
				click(x, y) { burst(x, y, 14, 190, { path: circle, size: 0.35, gravity: 420, life: 1.1, color: isDark() ? "#fff" : "#8fa3b3" }); },  // a snowball
				end() { document.documentElement.classList.remove("piles"); } };
		},

		bats() {
			return { step() {}, click(x, y) { for (let i = 0; i < 9; i++) spark({ x, y, vx: random(-260, 260), vy: random(-330, -90), gravity: -60, drag: 0.2, life: 2.2, size: random(0.7, 1.3), turn: 0, spin: 0, path: shape, color: pick(day.fall_colors) }); } };
		},

		leaves() {
			const pile = [], visitor = runner(26, 150, false);
			let next = 0;
			const add = (x, y, vy = 0) => pile.push({ x, y, vx: random(-20, 20), vy, size: random(0.7, 1.25), turn: Math.random() * 6, spin: random(-1.5, 1.5), color: pick(day.colors), rest: random(3, 26), age: 0 });
			for (let i = 0; i < 45; i++) add(Math.random() * innerWidth, innerHeight - random(0, 20));
			const kick = (leaf, vx, vy) => { leaf.vx += vx; leaf.vy += vy; leaf.spin = random(-7, 7); };
			return {
				step(dt) {
					next -= dt;
					if (next < 0) { add(Math.random() * width, -20); next = 1.4; if (pile.length > 90) pile.shift(); }
					const turkey = visitor.step(dt);
					for (const leaf of pile) {
						const ground = height - leaf.rest, touch = near(leaf.x, leaf.y, 60), speed = Math.hypot(pointer.vx, pointer.vy);
						if (touch && clock - pointer.at < 0.12 && speed > 40) kick(leaf, pointer.vx * dt * 7 * touch, (pointer.vy * 4 - speed * 3.5) * dt * touch);
						if (turkey && Math.abs(leaf.x - turkey) < 26 && leaf.y > height - 40 && Math.random() < 0.15) kick(leaf, random(-60, 160), random(-240, -90));
						const slow = Math.exp(-1.1 * dt);
						leaf.vx = leaf.vx * slow + 16 * Math.sin(clock + leaf.rest) * dt;
						leaf.vy = leaf.vy * slow + 95 * dt;
						leaf.x += leaf.vx * dt;
						leaf.y += leaf.vy * dt;
						leaf.turn += leaf.spin * dt;
						if (leaf.y >= ground) Object.assign(leaf, { y: ground, vy: 0, vx: leaf.vx * Math.exp(-6 * dt), spin: leaf.spin * Math.exp(-8 * dt) });
						leaf.x = Math.max(-10, Math.min(width + 10, leaf.x));
						put(before, hang, leaf.x, leaf.y, leaf.size, leaf.turn, leaf.color);
					}
					visitor.draw();
				},
				click(x, y) { for (let i = 0; i < 8; i++) { add(x, y); kick(pile.at(-1), random(-160, 160), random(-220, 0)); } while (pile.length > 110) pile.shift(); } };
		},

		eggs() {
			const visitor = runner(22, 95, true), TOTAL = 6;
			let eggs = Array.from({ length: TOTAL }, (_, i) => ({ color: day.colors[i % day.colors.length], place: Math.random(), name: "" })), found = 0, party = 0;
			const spot = egg => {
				const ledge = ledges.find(l => l.name === egg.name), box = ledge?.element.getBoundingClientRect();
				return box && { x: box.left + 18 + (box.width - 36) * egg.place, y: box.top - 5 };
			};
			return {
				step(dt) {
					findLedges();
					visitor.step(dt);
					for (const egg of eggs) {
						if (!ledges.some(l => l.name === egg.name)) {  // another page: it hides there
							const taken = eggs.map(e => e.name), free = ledges.filter(l => !taken.includes(l.name) && l.element.getBoundingClientRect().width > 60);
							egg.name = free.length ? pick(free).name : "";
						}
						const at = spot(egg);
						if (!at) continue;
						before.save();
						before.beginPath();
						before.rect(at.x - 20, at.y - 30, 40, 35);  // its lower part is behind the edge
						before.clip();
						put(before, hang, at.x, at.y, 1, 0.12 * Math.sin(clock * 2 + egg.place * 9), egg.color);
						before.restore();
					}
					if (party > 0) {
						party -= dt;
						if (Math.random() < dt * 24) spark({ x: Math.random() * width, y: -20, vx: 0, vy: 90, gravity: 160, life: 5, size: random(0.6, 1.2), front: true });
					} else if (!eggs.length) {
						found = 0;
						eggs = Array.from({ length: TOTAL }, (_, i) => ({ color: day.colors[i % day.colors.length], place: Math.random(), name: "" }));
					}
					visitor.draw();
				},
				/** -> true if the click was for an egg, and not for the page */
				take(x, y) {
					const egg = eggs.find(e => { const at = spot(e); return at && Math.abs(at.x - x) < 15 && y > at.y - 18 && y < at.y + 5; });
					if (!egg) return false;
					burst(x, y, 14, 210, { size: 0.4, path: shape, front: true });
					eggs.splice(eggs.indexOf(egg), 1);
					found++;
					if (eggs.length) say(`You found ${found} of ${TOTAL} eggs.`);
					else {
						say("You found all the eggs!");
						party = 6;
					}
					return true;
				} };
		},

		hearts() {
			let trail = 0;
			return {
				step(dt) {
					trail -= dt;
					if (trail < 0 && clock - pointer.at < 0.1 && Math.hypot(pointer.vx, pointer.vy) > 120) {
						trail = 0.07;
						spark({ x: pointer.x, y: pointer.y + 10, vx: random(-25, 25), vy: random(-60, -20), gravity: -40, size: random(0.25, 0.55), turn: random(-0.4, 0.4), spin: 0, life: 1.3 });
					}
				},
				click(x, y) { burst(x, y, 22, 300, { gravity: 200, size: random(0.4, 0.8), spin: 1, turn: 0 }); } };
		},

		gold() {
			const BANDS = ["#e8453c", "#f28c28", "#f2c705", "#35b06a", "#5590ee", "#8a4fc9"];
			const coins = (x, y, n) => { for (let i = 0; i < n; i++) spark({ x, y, vx: random(-190, 190), vy: random(-430, -160), gravity: 760, drag: 0.1, life: 2.2, size: random(0.45, 0.75), path: circle, color: pick(["#f2b705", "#d99a00", "#ffd94a"]) }); };
			let next = 3;
			return {
				step(dt) {
					const reach = Math.min(width * 0.62, height * 0.95), x = width - reach * 0.75, y = height + 30;  // the rainbow ends in the lower left
					BANDS.forEach((color, i) => {
						behind.globalAlpha = isDark() ? 0.22 : 0.3;
						behind.strokeStyle = color;
						behind.lineWidth = 15;
						behind.beginPath();
						behind.arc(x + reach * 0.35, y, reach - i * 15, Math.PI, Math.PI * (1 + Math.min(1, clock / 2.5)));
						behind.stroke();
					});
					next -= dt;
					if (next < 0) { coins(x + reach * 0.35 - reach + 40, height - 6, 14); next = random(5, 9); }
				},
				click: (x, y) => coins(x, y, 18) };
		} };

	/** Someone small who crosses the lower edge now and then */
	function runner(every, speed, hops) {
		const wide = day.mover[0].length, high = day.mover.length, picture = document.createElement("canvas"), paint = picture.getContext("2d"), SIZE = 3;
		[picture.width, picture.height] = [wide, high];
		const palette = key === "thanks" ? { "#": "#6b3f22", o: "#d1601f", "+": "#e2a22e", "-": "#1b1b1b" } : { "#": "#b8a08a", o: "#fff", "+": "#e58fb5", "-": "#1b1b1b" };
		day.mover.forEach((row, y) => [...row].forEach((pixel, x) => { if (palette[pixel]) { paint.fillStyle = palette[pixel]; paint.fillRect(x, y, 1, 1); } }));
		let wait = 4, x = null;
		return {
			/** -> where it is */
			step(dt) {
				if (x === null) {
					wait -= dt;
					if (wait < 0) x = -wide * SIZE;
				} else if ((x += speed * dt) > width + 10) {
					x = null;
					wait = every;
				}
				return x === null ? null : x + wide * SIZE / 2;
			},
			draw() {
				if (x === null) return;
				before.globalAlpha = 1;
				before.imageSmoothingEnabled = false;
				const lift = Math.abs(Math.sin(clock * (hops ? 5 : 11))) * (hops ? 26 : 5);
				before.drawImage(picture, Math.round(x), Math.round(height - high * SIZE - lift - 2), wide * SIZE, high * SIZE);
			} };
	}

	const effect = effects[{ july: "fireworks", newyear: "fireworks", christmas: "snow", halloween: "bats", thanks: "leaves", easter: "eggs", valentine: "hearts", patrick: "gold" }[key]]();

	// --- the pointer ---
	const stop = new AbortController(), listen = { signal: stop.signal, capture: true, passive: true };
	const follow = e => {
		const at = performance.now() / 1000, dt = Math.max(0.008, at - (pointer.time || 0));
		if (dt < 0.2) Object.assign(pointer, { vx: Math.max(-1500, Math.min(1500, (e.clientX - pointer.x) / dt)), vy: Math.max(-1500, Math.min(1500, (e.clientY - pointer.y) / dt)) });
		else pointer.vx = pointer.vy = 0;
		Object.assign(pointer, { x: e.clientX, y: e.clientY, at: clock, time: at });
	};
	addEventListener("pointermove", follow, listen);
	addEventListener("pointerdown", e => { follow(e); effect.press?.(e.target); }, listen);
	document.documentElement.addEventListener("pointerleave", () => { pointer.x = pointer.y = -999; }, { signal: stop.signal });
	for (const used of ["wheel", "keydown"]) addEventListener(used, () => { if (key === "july" || key === "newyear") effect.press(); }, listen);
	addEventListener("pointerup", e => { if (e.pointerType !== "mouse") pointer.x = pointer.y = -999; }, listen);
	addEventListener("click", e => {
		if (!e.detail) return;  // from the keyboard
		if (effect.take?.(e.clientX, e.clientY)) {
			e.preventDefault();
			e.stopPropagation();
		} else if (!e.target.closest?.("a, button, input, select, label, summary, dialog, #menu, canvas")) effect.click?.(e.clientX, e.clientY);
	}, { signal: stop.signal, capture: true });

	const frame = at => {
		if (!alive()) {
			stop.abort();
			effect.end?.();
			back.remove();
			front.remove();
			return done();
		}
		const dt = Math.min(0.05, last ? (at - last) / 1000 : 0.016);
		last = at;
		clock += dt;
		[width, height] = [document.documentElement.clientWidth, innerHeight];
		for (const canvas of [back, front]) if (canvas.width !== width || canvas.height !== height) [canvas.width, canvas.height] = [width, height];
		behind.clearRect(0, 0, width, height);
		before.clearRect(0, 0, width, height);
		moveDrifters(dt);
		effect.step(dt);
		moveSparks(dt);
		requestAnimationFrame(frame);
	};
	requestAnimationFrame(frame);
}
