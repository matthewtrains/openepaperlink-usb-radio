"use strict";
// The drawings of the holidays, as SVG text: scenery, garlands, ornaments and the large picture. What moves is in effects.js.

const Decor = (() => {
	const f = n => Math.round(n * 10) / 10;
	/** Random, but the same each time */
	const dice = seed => () => { seed = seed * 16807 % 2147483647; return seed / 2147483647; };
	const times = (n, draw) => Array.from({ length: n }, (_, i) => draw(i)).join("");
	const at = (x, y, s, inner, turn = 0) => `<g transform="translate(${f(x)} ${f(y)}) scale(${f(s * 10) / 10})${turn ? ` rotate(${f(turn)})` : ""}">${inner}</g>`;
	const path = (d, fill, more = "") => `<path d="${d}" fill="${fill}" ${more}/>`;
	const line = (d, color, width = 2, more = "") => `<path d="${d}" fill="none" stroke="${color}" stroke-width="${width}" ${more.includes("linecap") ? "" : 'stroke-linecap="round" '}stroke-linejoin="round" ${more}/>`;
	const dot = (x, y, r, fill, more = "") => `<circle cx="${f(x)}" cy="${f(y)}" r="${f(r)}" fill="${fill}" ${more}/>`;
	const oval = (x, y, a, b, fill, more = "") => `<ellipse cx="${f(x)}" cy="${f(y)}" rx="${f(a)}" ry="${f(b)}" fill="${fill}" ${more}/>`;
	const box = (x, y, w, h, fill, more = "") => `<rect x="${f(x)}" y="${f(y)}" width="${f(w)}" height="${f(h)}" fill="${fill}" ${more}/>`;
	const star = (x, y, r, fill, more = "") => path("M" + Array.from({ length: 10 }, (_, i) => { const a = i * Math.PI / 5 - Math.PI / 2, q = i % 2 ? r * 0.42 : r; return f(x + q * Math.cos(a)) + " " + f(y + q * Math.sin(a)); }).join("L") + "z", fill, more);
	const url = (view, content) => `url("data:image/svg+xml,${encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="${view}"${/^0 0 80 /.test(view) ? ' preserveAspectRatio="none"' : ""}>${content}</svg>`)}")`;
	const HEART = "M0 10C-9 3-12-1-12-5.500A6 6 0 0 1 0-7a6 6 0 0 1 12 1.500C12-1 9 3 0 10z";
	const LEAF = "M0-12l2.500 5 4-1-1 5 5-1-2 4.500 2 1.500-7 4 .500 1.500L.700 16H-.700L-1 12.500-4 13l.500-1.500-7-4 2-1.500-2-4.500 5 1-1-5 4 1z";
	const CLOVER = "M0 0C-8-3-6-12 0-8c6-4 8 5 0 8zM0 0C-3 8-12 6-8 0c-4-6 5-8 8 0zM0 0c3-8 12-6 8 0 4 6-5 8-8 0zM-.700 0H.700C.700 5 2 9 4 12H1.500C0 8-.700 5-.700 0z";
	const EGG = "M0-12c5 0 9 9 9 14A9 9 0 0 1-9 2c0-5 4-14 9-14z";

	// --- things that stand in the scenery ---
	const pine = (color, snow) => path("M-3 0h6v-9h-6z", "#5b4030") + [0, 1, 2, 3].map(i => path(`M0 ${-62 + i * 5}L${10 + i * 6} ${-36 + i * 10}q-${5 + i * 3} 4-${10 + i * 6} 1q-${5 + i * 3} 3-${10 + i * 6}-1z`, color) + (snow ? path(`M0 ${-62 + i * 5}L${6 + i * 4} ${-46 + i * 10}q-4 4-6 0q-3 5-${i * 2 + 2} 0q-3 3-${i * 2 + 4} 0z`, snow, 'opacity=".85"') : "")).reverse().join("");
	const cottage = (wall, roof, light, snow) => box(-26, -28, 52, 28, wall) + path("M-34-26L0-54l34 28z", roof) + (snow ? path("M-36-26L0-56l36 30q-6 3-9-2-5 5-10-2-5 5-9-2-4 5-8 0-4 5-8 0-5 6-10 1-4 5-9 2-3 4-9 1z", snow) : "") + box(12, -58, 9, 18, roof) + (snow ? box(11, -61, 11, 5, snow, 'rx="2"') : "") + box(-5, -18, 10, 18, roof) + box(-20, -20, 10, 10, light, 'class="glow"') + box(11, -20, 10, 10, light, 'class="glow"') + line("M-15-20v10M-20-15h10M16-20v10M11-15h10", wall, 1.2);
	const round = (color, dark) => path("M-3 0C-1-12-3-20-4-26h8C3-20 1-12 3 0z", "#6b4a30") + dot(-9, -34, 13, dark) + dot(10, -34, 13, dark) + dot(0, -46, 16, color) + dot(-9, -38, 10, color) + dot(9, -39, 11, color);
	const bare = (color, seed) => {
		const roll = dice(seed);
		const grow = (x, y, a, long, wide) => {
			const X = x + Math.cos(a) * long, Y = y + Math.sin(a) * long;
			return line(`M${f(x)} ${f(y)}Q${f((x + X) / 2 + roll() * 6 - 3)} ${f((y + Y) / 2)} ${f(X)} ${f(Y)}`, color, f(wide)) + (wide > 1 ? grow(X, Y, a - 0.35 - roll() * 0.4, long * 0.72, wide * 0.6) + grow(X, Y, a + 0.3 + roll() * 0.45, long * 0.7, wide * 0.6) : "");
		};
		return grow(0, 2, -Math.PI / 2, 26, 6);
	};
	const flower = (color, stem) => line("M0 0Q2-8 0-15", stem, 1.6) + path("M0-3Q6-10 9-8Q6-2 0-1z", stem) + times(5, i => oval(0, -19, 2.8, 4.2, color, `transform="rotate(${i * 72} 0 -15)"`)) + dot(0, -15, 2.4, "#f6cf4a");
	const tulip = (color, stem) => line("M0 0V-14", stem, 1.8) + path("M0-2Q-7-8-6-14Q-1-8 0-2zM0-2Q7-8 6-14Q1-8 0-2z", stem) + path("M-5-23q2.500 3 5-1 2.500 4 5 1Q7-12 0-12T-5-23z", color);
	const pumpkin = (s = 1) => at(0, 0, s, oval(-7, -8, 7, 8, "#d9640f") + oval(7, -8, 7, 8, "#d9640f") + oval(0, -8, 7, 8.5, "#f08a24") + path("M-1.500-15q0-4 3-5l2 1q-2 1-2 4z", "#4d7a33") + path("M-7-10l3-3 1 3zM7-10l-3-3-1 3zM-7-6q7 6 14 0-2 1-3-.500l-2 1.500-2-1.500-2 1.500-2-1.500q-1 1.500-3 .500z", "#ffd75e", 'class="glow"'));
	const grave = color => path("M-10 0v-20a10 10 0 0 1 20 0V0z", color) + line("M0-23v11M-4-19h8", "#00000055", 2);
	const snowman = () => dot(0, -10, 12, "#fff", 'stroke="#b8c8d4"') + dot(0, -28, 9, "#fff", 'stroke="#b8c8d4"') + dot(0, -42, 7, "#fff", 'stroke="#b8c8d4"') + box(-7, -51, 14, 2.500, "#2b2b33") + box(-5, -61, 10, 11, "#2b2b33") + box(-5, -54, 10, 2.500, "#d5281f") + dot(-2.500, -43, 1, "#222") + dot(2.500, -43, 1, "#222") + path("M0-41l8 2-8 1z", "#f08a24") + path("M-8-37q8 5 16 0v3q-8 5-16 0zM4-34l3 11 4-1-3-11z", "#d5281f") + line("M-9-30L-22-38M9-30L21-40", "#5b4030", 2);
	const barn = () => box(-28, -30, 56, 30, "#a83226") + path("M-32-29L-20-46 0-54l20 8 12 17z", "#5d2a20") + box(-10, -22, 20, 22, "#7e2219") + line("M-10-22L10 0M10-22L-10 0M-10-22h20V0h-20z", "#f3e3cf", 1.800) + box(-6, -43, 12, 8, "#ffd36b", 'class="glow"');
	const hay = () => oval(0, -11, 14, 11, "#d9a441") + line("M0-11m-9 0a9 7 0 1 1 9 7a6 5 0 1 1 5-7a3 2.500 0 1 1-4-2", "#a87524", 1.600);
	const pot = () => path("M-17-16Q-24 0-10 0h20Q24 0 17-16z", "#2c2c33") + box(-19, -20, 38, 5, "#3e3e48", 'rx="2.500"') + times(9, i => dot(-13 + i * 3.300, -22 - (i % 3) * 2, 3.600, i % 2 ? "#f2b705" : "#ffd94a", 'stroke="#b98500" stroke-width=".600"'));

	// --- the lower edge of the window: hills or a city, far to near ---
	const W = 1600, H = 340;
	const heightAt = (x, base, swing, seed) => base + swing * Math.sin(x / 190 + seed) + swing * 0.45 * Math.sin(x / 83 + seed * 2.3);
	const hill = (base, swing, seed, color) => path(`M0 ${H}V${f(heightAt(0, base, swing, seed))}` + times(40, i => `L${(i + 1) * 40} ${f(heightAt((i + 1) * 40, base, swing, seed))}`) + `V${H}z`, color);
	const plant = (count, base, swing, seed, draw) => {
		const roll = dice(seed * 971 + 7);
		return times(count, i => { const x = (i + 0.15 + roll() * 0.7) * W / count; return at(x, heightAt(x, base, swing, seed) + 4, 1, draw(roll, i)); });
	};
	const land = (near, mid = "") => hill(150, 22, 1, "var(--land1)") + mid + hill(208, 18, 4, "var(--land2)") + near + hill(292, 10, 7, "var(--land3)");
	const one = (x, base, swing, seed, s, inner) => at(x, heightAt(x, base, swing, seed) + 5, s, inner);
	const moon = (x, y, r, color) => dot(x, y, r * 1.7, color, 'opacity=".12"') + dot(x, y, r * 1.3, color, 'opacity=".18"') + dot(x, y, r, color) + dot(x - r * 0.3, y - r * 0.2, r * 0.16, "#00000014") + dot(x + r * 0.35, y + r * 0.25, r * 0.22, "#00000014");
	const city = seed => {
		const roll = dice(seed), row = (color, low, high, wide, windows) => {
			let x = -10, all = "";
			while (x < W) {
				const w = wide * (0.7 + roll() * 0.8), top = H - low - roll() * (high - low), kind = roll();
				all += box(x, top, w, H - top, color) + (kind > 0.75 ? path(`M${f(x)} ${f(top)}L${f(x + w / 2)} ${f(top - 26)}L${f(x + w)} ${f(top)}z`, color) + line(`M${f(x + w / 2)} ${f(top - 26)}v-22`, color, 3) : kind > 0.5 ? box(x + w * 0.2, top - 12, w * 0.6, 13, color) : "");
				if (windows) for (let wy = top + 12; wy < H - 14; wy += 17) for (let wx = x + 8; wx < x + w - 9; wx += 13) if (roll() < 0.45) all += box(wx, wy, 5.500, 8, "#ffd36b", `opacity="${f(0.45 + roll() * 0.5)}"${roll() < 0.12 ? ' class="glow"' : ""}`);
				x += w + (roll() < 0.3 ? 8 : 0);
			}
			return all;
		};
		return row("var(--land1)", 110, 230, 64) + row("var(--land2)", 70, 165, 76, true) + row("var(--land3)", 26, 80, 96, true);
	};
	const SCENES = {
		christmas: () => land(plant(15, 208, 18, 4, (roll, i) => i % 5 === 2 ? "" : at(0, 0, 0.9 + roll() * 0.7, pine(i % 2 ? "#2f7a55" : "#246447", "#f5fafd"))) + one(270, 208, 18, 4, 1.35, cottage("#8a4b32", "#5a2d22", "#ffd36b", "#f8fcfe")) + one(1180, 208, 18, 4, 1.2, cottage("#6d5a86", "#43385c", "#ffd36b", "#f8fcfe")) + one(760, 208, 18, 4, 1.25, snowman()),
			plant(24, 150, 22, 1, roll => at(0, 0, 0.45 + roll() * 0.35, pine("#5d9a80", "#eaf3f8")))),
		halloween: () => land(plant(6, 208, 18, 4, (roll, i) => at(0, 0, 0.9 + roll() * 0.5, bare("var(--dead)", 40 + i * 13))) + plant(9, 208, 18, 4, roll => at(10, 0, 0.7 + roll() * 0.4, grave("#8b8399"))) + one(420, 208, 18, 4, 1.7, box(-26, -44, 52, 44, "#3a2850") + path("M-32-42L-14-70 4-42zM0-42l14-22 16 22z", "#23163a") + box(-8, -84, 16, 44, "#3a2850") + path("M-12-83L0-108l12 25z", "#23163a") + [[-20, -34], [12, -34], [-20, -18], [12, -18], [-3, -76], [-3, -58]].map(([x, y]) => path(`M${x} ${y + 10}v-6a4 4 0 0 1 8 0v6z`, "#ffc34a", 'class="glow"')).join("") + box(-5, -14, 10, 14, "#170d28")) + plant(8, 214, 18, 4, roll => pumpkin(0.9 + roll() * 0.9)),
			plant(14, 150, 22, 1, (roll, i) => at(0, 0, 0.5, bare("var(--land2)", 90 + i * 7)))),
		thanks: () => land(plant(13, 208, 18, 4, (roll, i) => i % 6 === 3 ? "" : at(0, 0, 0.9 + roll() * 0.7, round(...[["#d2691e", "#a94c12"], ["#e0a030", "#b87a1a"], ["#b23a1e", "#852713"]][i % 3]))) + one(560, 208, 18, 4, 1.45, barn()) + plant(6, 214, 18, 4, (roll, i) => i % 2 ? pumpkin(1.1) : at(0, 0, 1.1, hay())),
			plant(20, 150, 22, 1, (roll, i) => at(0, 0, 0.5 + roll() * 0.25, round(...[["#d99a4a", "#c08038"], ["#c9743a", "#ab5c28"]][i % 2])))),
		easter: () => land(plant(5, 208, 18, 4, roll => at(0, 0, 1 + roll() * 0.4, round("#f3a9c4", "#dd88a8"))) + plant(34, 212, 18, 4, (roll, i) => at(0, 0, 0.9 + roll() * 0.6, (i % 2 ? tulip : flower)(["#e8608f", "#f5c23c", "#8f7bd8", "#fff", "#f0874a"][i % 5], "#4f9a4a"))) + plant(9, 218, 18, 4, (roll, i) => at(0, -8, 0.9, ornament("easter", ["#e58fb5", "#6fb7e0", "#f0c94a", "#a58be0"][i % 4], true), roll() * 40 - 20)),
			plant(12, 150, 22, 1, (roll, i) => at(0, 0, 0.5 + roll() * 0.2, round("#9fcf8a", "#86ba72")))),
		patrick: () => land(plant(8, 208, 18, 4, roll => at(0, 0, 0.9 + roll() * 0.5, round("#4fa860", "#37884a"))) + one(330, 208, 18, 4, 1.7, pot()) + one(1150, 208, 18, 4, 1.2, cottage("#e9e3d0", "#7a5a34", "#ffd36b")) + plant(40, 212, 18, 4, roll => at(0, -8, 0.7 + roll() * 0.6, path(CLOVER, "#2f9a50"))),
			plant(14, 150, 22, 1, roll => at(0, 0, 0.5 + roll() * 0.2, round("#7cc07f", "#64aa69")))),
		valentine: () => land(plant(9, 208, 18, 4, (roll, i) => at(0, 0, 0.9 + roll() * 0.5, line("M0 2Q3-14 0-26", "#7a4a3a", 5) + at(0, -44, 2.2, path(HEART, i % 2 ? "#e0527f" : "#c62f5a") + path("M-7-6q1-4 5-3", "none", 'stroke="#ffffff88" stroke-width="1.500"')))) + one(700, 208, 18, 4, 1.3, cottage("#f6d9d2", "#a83a55", "#ffd36b")) + plant(26, 212, 18, 4, (roll, i) => at(0, 0, 0.9, tulip(["#d5281f", "#e8709a", "#fff"][i % 3], "#5c8f58"))),
			plant(16, 150, 22, 1, roll => at(0, -14, 0.9 + roll() * 0.5, path(HEART, "#ea8fa9")))),
		july: () => city(77),
		newyear: () => city(31) };
	/** Three times as wide as a normal window, for very wide ones: the outer thirds are mirrored, so that the hills meet */
	const scene = key => `<svg viewBox="0 0 ${3 * W} ${H}" preserveAspectRatio="xMidYMax slice" aria-hidden="true">${key === "halloween" ? moon(W + 1290, 78, 44, "#ffe9a8") : ""}<g transform="translate(${W} 0)"><g id="land">${SCENES[key]()}</g></g><use href="#land" transform="translate(${W} 0) scale(-1 1)"/><use href="#land" transform="translate(${3 * W} 0) scale(-1 1)"/></svg>`;

	// --- what hangs on the garland: 24 wide, around its middle ---
	const shaded = (d, color, details = "") => path(d, color, 'stroke="#0000004d" stroke-width=".700"') + details + path(d, "url(#shine)");
	const SHINE = '<defs><radialGradient id="shine" cx=".32" cy=".25" r=".95"><stop offset="0" stop-color="#fff" stop-opacity=".75"/><stop offset=".28" stop-color="#fff" stop-opacity=".12"/><stop offset=".62" stop-color="#000" stop-opacity=".03"/><stop offset="1" stop-color="#000" stop-opacity=".42"/></radialGradient></defs>';
	function ornament(key, c, bare = false) {
		const cap = box(-3, -15, 6, 4.500, "#d9b24a", 'rx="1"') + line("M0-15v-3", "#d9b24a", 1.200);
		return (bare ? "" : SHINE) + {
			christmas: () => cap + shaded("M0-11.500a11 11 0 1 1 0 22 11 11 0 0 1 0-22z", c, line("M-10.300-3.500q10 5 20.600 0M-10.300 2.500q10 5 20.600 0", "#ffffffb0", 1.300) + times(4, i => star(-6 + i * 4, 1.800 + (i % 3 ? 0.800 : 0), 1.500, "#fff"))),
			newyear: () => shaded("M0-13c6 0 9.500 5 9.500 10C9.500 4 4 8 0 9c-4-1-9.500-5-9.500-12 0-5 3.500-10 9.500-10z", c) + path("M-2 11.500L0 9l2 2.500z", c) + line("M0 11q3 3 0 6", "#d9b24a", 1.200),
			valentine: () => shaded(HEART, c, line("M-9-4q3 3 6 0t6 0 6 0", "#ffffff66", 1)),
			patrick: () => shaded(CLOVER, c, line("M0 0V-7M0 0L-7 2M0 0L7 2", "#ffffff66", 0.900)),
			easter: () => shaded(EGG, c, line("M-7.500-3l2.500 3L-2.500-3 0 0l2.500-3L5 0l2.500-3", "#ffffffe0", 1.600) + times(4, i => dot(-6 + i * 4, 4.500, 1.400, ["#fff6a8", "#fff"][i % 2])) + line("M-6 8.500q6 2 12 0", "#ffffffc0", 1.300)),
			july: () => star(0, 0, 13, c, 'stroke="#00000055" stroke-width=".700"') + star(0, 0, 8.500, "none", 'stroke="#ffffffb0" stroke-width="1.100"') + star(0, 0, 13, "url(#shine)"),
			halloween: () => path("M-1.500-8q-1-5 3-7l2 1.500q-2.500 2-2 5.500z", "#4d7a33") + shaded("M0-9c3-2 6-1 7 .500 4 0 5.500 4 5.500 8S10 10 6 10c-2 1.500-4 1-6 .500C-2 11-4 11.500-6 10c-4 0-6.500-6-6.500-10.500S-11-8.500-7-8.500C-6-10-3-11 0-9z", c, line("M-5.500-8Q-9 0-5 9M5.500-8Q9 0 5 9", "#00000040", 1) + path("M-7-1l3.500-4 1.500 4zM7-1L3.500-5 2-1zM-7.500 2Q0 9 7.500 2 6 3 5 2.500L3.500 4 1.500 3 0 4.500-1.500 3-3.500 4-5 2.500Q-6 3-7.500 2z", "#ffe27a")),
			thanks: () => shaded(LEAF, c, line("M0 13V-7M0 7L-7 3M0 7L7 3M0 1L-5-3M0 1L5-3", "#00000048", 0.900)) }[key]();
	}
	const hanging = (key, c) => url("-13 -19 26 38", ornament(key, c));

	// --- the garland, one piece for each ornament: 80 x 30 ---
	const curve = x => 5 + 15 * (1 - ((x - 40) / 40) ** 2);
	function garland(key) {
		const roll = dice(key.length * 97 + 11), along = (n, draw) => times(n, i => { const x = (i + 0.5) * 80 / n; return draw(x, curve(x), i); });
		const rope = (color, wide) => line("M0 5Q40 35 80 5", color, wide, 'stroke-linecap="butt"');
		const bow = (x, y, c, d) => path(`M${x} ${y}q-13-9-12 1t12-1q13-9 12 1t-12-1z`, c, `stroke="${d}" stroke-width=".700"`) + path(`M${x - 1} ${y}l-6 11 4-1 2 3 2-12zM${x + 1} ${y}l6 11-4-1-2 3-2-12z`, c, `stroke="${d}" stroke-width=".500"`) + dot(x, y, 2.300, d);
		return url("0 0 80 34", {
			christmas: () => rope("#1f5a3a", 5) + along(110, (x, y) => { const a = roll() * 7; return line(`M${f(x)} ${f(y)}l${f(Math.cos(a) * 7)} ${f(Math.sin(a) * 5.5)}`, ["#2c7a4d", "#1f5a3a", "#3b9562", "#17472e"][Math.floor(roll() * 4)], 1.300); }) + along(7, (x, y, i) => dot(x, y + (i % 2 ? 2 : -2), 1.900, ["#d5281f", "#ffd94a"][i % 2])) + bow(3, 7, "#d5281f", "#8e1610") + along(14, x => dot(x, curve(x) - 5, 1.600, "#fff", 'opacity=".9"')),
			thanks: () => rope("#6b4a2a", 2.500) + along(17, (x, y, i) => at(x, y + roll() * 4 - 2, 0.42 + roll() * 0.18, path(LEAF, ["#c4541c", "#d99a1c", "#9c2f1a", "#8a7a2a"][i % 4], 'stroke="#00000040"'), roll() * 360)) + along(6, (x, y, i) => dot(x, y + 2, 1.800, i % 2 ? "#b01f1f" : "#e0b04a")),
			patrick: () => rope("#2b7a45", 2.500) + along(18, (x, y, i) => at(x, y + roll() * 5 - 2.500, 0.42 + roll() * 0.15, path(CLOVER, ["#2f9a50", "#5fb84e", "#1f7a3c"][i % 3]), roll() * 90 - 45)) + bow(3, 7, "#f2b705", "#a87800"),
			easter: () => rope("#5fa858", 2.500) + along(20, (x, y) => oval(x, y + roll() * 5 - 2.500, 3.200, 1.500, "#6fb865", `transform="rotate(${f(roll() * 180)} ${f(x)} ${f(y)})"`)) + along(9, (x, y, i) => at(x, y, 0.75, times(5, k => oval(0, -3.500, 2.200, 3.200, ["#f29ac0", "#fff", "#ffd766", "#a9b8f0"][i % 4], `transform="rotate(${k * 72})"`)) + dot(0, 0, 1.700, "#f0a52a"))) + bow(3, 7, "#e58fb5", "#a94f78"),
			valentine: () => line("M0 5Q40 35 80 5", "#c62f5a", 5, 'stroke-linecap="butt"') + line("M0 4Q40 34 80 4", "#f58fae", 1.400) + along(9, (x, y, i) => at(x, y, 0.4, path(HEART, i % 2 ? "#fff" : "#ffc2d2", 'stroke="#a3174f"'))) + bow(3, 7, "#d5281f", "#8e1610"),
			halloween: () => rope("#c9c3d6", 1) + line("M0 5Q40 47 80 5M0 5Q40 24 80 5", "#c9c3d6", 0.800) + times(9, i => { const x = 5 + i * 8.750, u = (x / 40 - 1) ** 2; return line(`M${x} ${f(5 + 9.5 * (1 - u))}L${f(x)} ${f(5 + 21 * (1 - u))}`, "#c9c3d6", 0.700); }) + at(24, 23, 1, line("M-5-3L-1 0-5 3M5-3L1 0 5 3M-6 0h12M0-9v7", "#4b3d5e", 0.900) + dot(0, 0, 2.700, "#2a1d3c") + dot(-1, -0.500, 0.600, "#ff8a3c") + dot(1, -0.500, 0.600, "#ff8a3c")),
			july: () => rope("#c9ccd6", 1.500) + times(6, i => { const a = 1.500 + i * 13, b = a + 11.500, m = (a + b) / 2; return path(`M${a} ${f(curve(a))}L${b} ${f(curve(b))}L${m} ${f(curve(m) + 13)}z`, ["#d5281f", "#f4f6fa", "#2f5fc4"][i % 3], 'stroke="#00000038" stroke-width=".600"') + (i % 3 === 2 ? star(m, curve(m) + 4.500, 2.700, "#fff") : ""); }),
			newyear: () => rope("#b98a1a", 3) + along(90, (x, y) => { const a = roll() * 7; return line(`M${f(x)} ${f(y)}l${f(Math.cos(a) * 6)} ${f(Math.sin(a) * 5)}`, ["#f2c94a", "#fff2b8", "#b98a1a", "#e0aa2a"][Math.floor(roll() * 4)], 1.100); }) + along(5, (x, y, i) => star(x, y + (i % 2 ? 3 : -2), 3, "#fff", 'stroke="#b98a1a" stroke-width=".500"')) }[key]());
	}

	// --- on the corner of each tag: 84 x 54 ---
	function corner(key, colors) {
		const c = i => colors[i % colors.length], small = (x, y, s, color, turn) => at(x, y, s, ornament(key, color, true), turn);
		const holly = (x, y, turn) => at(x, y, 1, path("M0 0q3-6 7-4 1-5 6-3 3-4 7-1 5-1 8 4-4 4-8 3-3 5-7 2-5 4-7-1-4 3-6 0z", "#2c7a4d", 'stroke="#174a2e" stroke-width=".800"') + line("M2 0Q14-2 26-1", "#8fd0a5", 0.900), turn);
		const leafy = (x, y, turn, color) => at(x, y, 1, path("M0 0Q8-9 22-3 12 6 0 0z", color, 'stroke="#00000040" stroke-width=".700"') + line("M0 0Q10-3 20-3", "#ffffff66", 0.800), turn);
		return url("0 0 84 54", SHINE + ({
			christmas: holly(46, 24, 165) + holly(50, 24, 20) + holly(48, 26, 95) + dot(46, 23, 4.500, "#d5281f", 'stroke="#8e1610"') + dot(53, 25, 4.500, "#d5281f", 'stroke="#8e1610"') + dot(49, 30, 4.500, "#e8453c", 'stroke="#8e1610"') + dot(45, 21.500, 1.200, "#fff") + dot(52, 23.500, 1.200, "#fff"),
			halloween: line("M84 6L40 8M84 6L48 26M84 6L62 42M84 6L82 50", "#a79fb8", 1) + line("M70 7Q71 12 72 13T77 19 83 21M56 8Q60 15 64 18T74 27 83 34M44 8Q50 19 55 23T69 36 82 46", "#a79fb8", 1) + small(34, 26, 0.95, c(0), -10) + small(52, 34, 0.65, c(1), 12),
			july: small(30, 28, 0.75, "#eef1f5", -14) + small(48, 21, 1.15, "#d5281f", 8) + small(66, 32, 0.8, "#2f5fc4", 20) }[key]
			|| leafy(48, 26, 170, "#4f9a4a") + leafy(48, 26, 10, "#5fae58") + leafy(48, 28, 70, "#3f8a42") + small(33, 30, 0.75, c(1), -18) + small(63, 31, 0.7, c(2), 20) + small(48, 23, 1.1, c(0), 4)));
	}

	// --- the large picture next to the headline: 200 x 200 ---
	const MOVES = "<style>.t{animation:t 1.8s ease-in-out infinite}.u{animation:t 1.8s ease-in-out -.9s infinite}@keyframes t{50%{opacity:.35}}@media(prefers-reduced-motion:reduce){.t,.u{animation:none}}</style>";
	const gift = (x, y, w, h, c, r) => box(x, y, w, h, c, 'rx="2" stroke="#00000040"') + box(x + w / 2 - 3, y, 6, h, r) + box(x - 2, y - 1, w + 4, 8, c, 'rx="2" stroke="#00000040"') + box(x + w / 2 - 3, y - 1, 6, 8, r) + path(`M${x + w / 2} ${y - 1}q-15-14-14-2 4 5 14 2 15-14 14-2-4 5-14 2z`, r);
	const PICTURES = {
		christmas: () => {
			const tier = (y, w, c) => path(`M100 ${y - 44}Q${100 + w * 0.45} ${y - 14} ${100 + w} ${y}q-${w * 0.2} 9-${w * 0.4} 1-${w * 0.2} 10-${w * 0.4} 2-${w * 0.2} 8-${w * 0.4} 0-${w * 0.2} 8-${w * 0.4}-1-${w * 0.2} 7-${w * 0.4}-2Q${100 - w * 0.45} ${y - 14} 100 ${y - 44}z`, c, 'stroke="#123f28" stroke-width="1"');
			const swag = (y, w) => line(`M${100 - w} ${y - 6}Q100 ${y + 14} ${100 + w} ${y - 10}`, "#f2c94a", 2.600) + times(7, i => { const q = i / 3 - 1; return dot(100 + q * w, y + 4 - q * q * 11, 3.600, ["#ff5a4d", "#ffd94a", "#6db3ff", "#ff8fc0"][i % 4], `class="${i % 2 ? "t" : "u"}" stroke="#00000030"`); });
			return oval(100, 186, 74, 9, "#00000026") + box(90, 160, 20, 24, "#6b4226") + tier(166, 66, "#1c6b43") + tier(134, 54, "#23804f") + tier(104, 42, "#2b945d") + tier(76, 28, "#35a86b") + swag(150, 46) + swag(119, 36) + swag(90, 25) + star(100, 27, 26, "#ffd94a", 'opacity=".28" class="t"') + star(100, 27, 17, "#ffd23c", 'stroke="#c78f00"') + gift(34, 160, 36, 26, "#d5281f", "#ffd94a") + gift(126, 154, 40, 32, "#3f74d1", "#fff") + gift(72, 170, 26, 17, "#8a4fc9", "#ffd94a");
		},
		halloween: () => dot(100, 118, 88, "#ff9d2e", 'opacity=".14" class="t"') + oval(100, 186, 74, 9, "#00000040") + oval(48, 126, 38, 54, "#c9580c") + oval(152, 126, 38, 54, "#c9580c") + oval(70, 124, 38, 59, "#e57318") + oval(130, 124, 38, 59, "#e57318") + oval(100, 123, 34, 61, "#f58d2a") + line("M100 64v118M72 68q-14 54 0 112M128 68q14 54 0 112", "#a8480a", 2, 'opacity=".5"') + path("M54 118l24-26 12 28zM146 118l-24-26-12 28zM93 130l7-13 7 13z", "#ffe37a", 'class="t"') + path("M48 138q52 20 104 0-6 34-22 36l-6-10-10 13-14-12-14 12-10-13-6 10q-16-2-22-36z", "#ffe37a", 'class="t"') + path("M40 70q60-22 120 0-10 12-60 12T40 70z", "#2c1d42", 'stroke="#160c24"') + path("M64 66Q82 40 92 10q14-6 30 4-14 2-16 8 14 22 28 44-34 10-70 0z", "#3a2758", 'stroke="#160c24"') + path("M66 58q34 9 65 1l3 8q-34 9-71 0z", "#ee7b1a") + box(91, 56, 16, 13, "none", 'stroke="#ffd94a" stroke-width="3"'),
		newyear: () => times(12, i => { const a = i * Math.PI / 6 + 0.26; return line(`M${f(100 + 84 * Math.cos(a))} ${f(100 + 84 * Math.sin(a))}L${f(100 + 96 * Math.cos(a))} ${f(100 + 96 * Math.sin(a))}`, ["#5590ee", "#d94f9b", "#35b06a", "#f2b705"][i % 4], 5, `class="${i % 2 ? "t" : "u"}"`); }) + dot(100, 100, 76, "#b98a1a") + dot(100, 100, 72, "#f2c94a") + dot(100, 100, 62, "#1d1a3d") + dot(100, 100, 58, "#fffaf0") + times(60, i => { const a = i * Math.PI / 30, r = i % 5 ? 53 : 47; return line(`M${f(100 + r * Math.cos(a))} ${f(100 + r * Math.sin(a))}L${f(100 + 55 * Math.cos(a))} ${f(100 + 55 * Math.sin(a))}`, "#1d1a3d", i % 5 ? 1 : 3); }) + `<text x="100" y="72" font-family="Georgia,serif" font-size="17" font-weight="700" text-anchor="middle" fill="#1d1a3d">XII</text>` + path("M97 104L99 56l1-8 1 8 2 48z", "#1d1a3d") + path("M96 103L88 70l-1-9 6 7 9 34z", "#d94f9b") + dot(100, 102, 5.500, "#b98a1a") + path("M100 170l-34-13v26zM100 170l34-13v26z", "#d94f9b", 'stroke="#8f2a63"') + dot(100, 170, 7, "#f2c94a", 'stroke="#8f2a63"'),
		valentine: () => at(100, 104, 7.2, path(HEART, "#ff5b78", 'opacity=".22" class="t" transform="scale(1.120)"') + path(HEART, "#d3203f", 'stroke="#8c0f2a" stroke-width=".350"') + path("M-9.500-4.500q.500-4.500 5-4.700", "none", 'stroke="#ffffffb8" stroke-width="1.100" stroke-linecap="round"') + path("M9.800-2Q7 3.500 1 8", "none", 'stroke="#7d0c25" stroke-width=".800" opacity=".45"')) + line("M14 156L74 122M128 92l56-32", "#d9a33a", 6) + path("M190 56l-24 1 11 19z", "#f2c94a", 'stroke="#a87800"') + path("M8 160l3-15 15-9-3 13zM20 153l3-15 13-8-3 13z", "#fff", 'stroke="#d98aa0"') + at(36, 52, 1.7, path(HEART, "#f58fae"), -18) + at(166, 146, 1.9, path(HEART, "#e8709a"), 16) + at(152, 30, 1.1, path(HEART, "#ffb3c4", 'class="t"'), 12) + at(24, 96, 0.9, path(HEART, "#ffb3c4", 'class="u"'), -10),
		patrick: () => ["#e8453c", "#f28c28", "#f2c705", "#35b06a", "#5590ee", "#8a4fc9"].map((c, i) => line(`M${10 + i * 7} 150A${90 - i * 7} ${116 - i * 7} 0 0 1 100 ${34 + i * 7}Q134 ${36 + i * 6} 122 104`, c, 7.500, 'stroke-linecap="butt"')).join("") + oval(118, 187, 62, 8, "#00000030") + times(17, i => dot(72 + (i * 23) % 92, 108 - (i % 3) * 8 - (i % 2) * 3, 11, i % 2 ? "#ffd94a" : "#f2b705", 'stroke="#a87800" stroke-width="1.500"')) + path("M62 114Q42 184 88 186h60q46-2 26-72z", "#2b2b33", 'stroke="#121217" stroke-width="2"') + box(54, 104, 128, 15, "#43434f", 'rx="7" stroke="#121217" stroke-width="2"') + path("M74 128q-8 26 6 42", "none", 'stroke="#ffffff40" stroke-width="7" stroke-linecap="round"') + at(118, 150, 2.3, path(CLOVER, "#45b85f", 'stroke="#17602c" stroke-width=".700"')) + star(150, 84, 9, "#fff", 'class="t"') + star(88, 80, 6, "#fff", 'class="u"') + dot(38, 178, 10, "#f2b705", 'stroke="#a87800" stroke-width="1.500"') + dot(26, 184, 10, "#ffd94a", 'stroke="#a87800" stroke-width="1.500"'),
		easter: () => oval(100, 187, 74, 8, "#00000026") + line("M36 116C36 10 164 10 164 116", "#a9713a", 10) + line("M36 116C36 10 164 10 164 116", "#d9a566", 4, 'stroke-dasharray="7 7"') + at(66, 96, 2.5, ornament("easter", "#6fb7e0", true), -16) + at(134, 96, 2.5, ornament("easter", "#f0c94a", true), 16) + at(100, 88, 2.9, ornament("easter", "#e8709a", true)) + times(28, i => line(`M${32 + i * 5} 124l${(i * 7) % 11 - 5}-${12 + (i * 5) % 9}`, i % 2 ? "#5fb84e" : "#3f8a42", 3)) + path("M26 118h148l-16 62q-58 14-116 0z", "#c98d4e", 'stroke="#7d4f22" stroke-width="2"') + times(4, r => times(9, i => path(`M${34 + i * 15 + (r % 2 ? 6 : 0) + (r > 2 ? 1 : 0)} ${128 + r * 13}h11v7h-11z`, "#e6b878", 'opacity=".8"'))) + box(22, 112, 156, 12, "#b5793c", 'rx="6" stroke="#7d4f22" stroke-width="2"') + path("M100 132q-34-24-32 0t32 0q34-24 32 0t-32 0z", "#e8709a", 'stroke="#a94f78" stroke-width="1.500"') + path("M96 134l-15 32 11-4 5 8 5-34zM104 134l15 32-11-4-5 8-5-34z", "#f29ac0", 'stroke="#a94f78"') + dot(100, 132, 7, "#c9487a"),
		july: () => times(14, i => { const a = i * Math.PI / 7; return line(`M${f(100 + 66 * Math.cos(a))} ${f(82 + 66 * Math.sin(a))}L${f(100 + 92 * Math.cos(a))} ${f(82 + 80 * Math.sin(a))}`, ["#e8453c", "#7fa6f0", "#f2c94a"][i % 3], 4, `class="${i % 2 ? "t" : "u"}"`); }) + oval(100, 180, 78, 9, "#00000028") + path("M54 34q46-15 92 0l-7 122q-39 10-78 0z", "#f7f8fb", 'stroke="#7f8798" stroke-width="1.500"') + [58, 82, 106, 130].map((x, i) => path(`M${x} ${32 - (i % 3 ? 4 : 1)}h13l${(1 - i) * 1.5} 128h-11z`, "#d5281f")).join("") + path("M58 108q42 11 84 0l-3 42q-39 11-78 0z", "#2850a8", 'stroke="#173474" stroke-width="1.500"') + [[74, 134], [100, 138], [126, 134]].map(([x, y]) => star(x, y, 11, "#fff")).join("") + path("M18 152q14-12 42-6 40 9 80 0 28-6 42 6 8 12-24 20-58 12-116 0-32-8-24-20z", "#3566c9", 'stroke="#173474" stroke-width="2"') + line("M26 156q74 24 148 0", "#ffffff55", 3) + oval(100, 31, 46, 7, "#dfe3ec", 'stroke="#7f8798"'),
		thanks: () => {
			const fan = (n, r, w, l, colors) => times(n, i => { const a = -172 + i * 164 / (n - 1); return `<g transform="translate(100 118) rotate(${f(a + 90)})">` + path(`M0 0Q-${w}-${r * 0.6} 0-${r}Q${w}-${r * 0.6} 0 0z`, colors[i % colors.length], 'stroke="#5a2a12" stroke-width="1.200"') + oval(0, -r + 13, 4, 7, l) + "</g>"; });
			return oval(100, 187, 62, 8, "#00000030") + fan(13, 98, 22, "#ffe0a0", ["#9c2f1a", "#d9701c", "#e0a52a"]) + fan(9, 70, 18, "#fff0cc", ["#e0a52a", "#c4541c"]) + line("M86 170v15M86 185l-9 3M86 185l1 4M114 170v15M114 185l9 3M114 185l-1 4", "#e08a1e", 4) + oval(100, 140, 36, 37, "#7a4524", 'stroke="#46230f" stroke-width="2"') + oval(100, 149, 23, 25, "#a9683a") + path("M70 128q-14 18 2 36 9-14 6-34zM130 128q14 18-2 36-9-14-6-34z", "#5f331a") + path("M86 118Q84 84 100 82t14 36z", "#7a4524") + dot(100, 80, 21, "#8d5230", 'stroke="#46230f" stroke-width="2"') + dot(92, 76, 5.500, "#fff") + dot(108, 76, 5.500, "#fff") + dot(93, 77, 2.700, "#1b1b1b") + dot(107, 77, 2.700, "#1b1b1b") + path("M93 85h14l-7 12z", "#f2a32a", 'stroke="#a86a10"') + path("M103 92q9 5 5 15-7 2-6-8z", "#d5281f") + path("M68 62h64v7H68z", "#22202a", 'stroke="#0e0d12"') + path("M80 62l4-34h32l4 34z", "#2e2b38", 'stroke="#0e0d12"') + path("M81.500 53h37l1 9h-39z", "#e9e2d2") + box(93, 51, 14, 12, "none", 'stroke="#f2c94a" stroke-width="3.500"');
		} };
	const picture = key => "data:image/svg+xml," + encodeURIComponent(`<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 200 200" width="200" height="200">${MOVES}${SHINE}${PICTURES[key]()}</svg>`);

	// --- colors: the sky from top to bottom, the land from far to near, the bars; frame: the stripes around a tag ---
	const LOOKS = {
		christmas: { light: ["#d3e2ee", "#f2f7fa", "#bcd0de", "#dbe7ef", "#ffffff"], dark: ["#0b1626", "#1c3047", "#253c55", "#33506b", "#466581"], rail: "#153d2a", frame: ["#d5281f", "#fff"] },
		halloween: { light: ["#ddcfe9", "#fbe3c8", "#cdb9da", "#b9a1ca", "#a68cba"], dark: ["#120a1e", "#38204f", "#2b1a40", "#201232", "#160b24"], rail: "#25123a", frame: ["#ee7b1a", "#2a1840"] },
		newyear: { light: ["#dcdaf2", "#fdf0cf", "#c5c2e4", "#a7a3d1", "#8c88bd"], dark: ["#0c0a20", "#2b2358", "#231d49", "#18143a", "#0f0c29"], rail: "#1b1740", frame: ["#f2c94a", "#28215a"] },
		valentine: { light: ["#f9d9e2", "#fff1ec", "#f3c2cf", "#eeafc0", "#e79bb0"], dark: ["#260a16", "#54203a", "#5a2440", "#481a32", "#371226"], rail: "#5a1430", frame: ["#e0527f", "#fff"] },
		patrick: { light: ["#d3ecf3", "#eef8dc", "#b4dcae", "#98cd92", "#7fbd7a"], dark: ["#081a18", "#17402f", "#1c4d35", "#153f2a", "#0e2f1e"], rail: "#0e3f25", frame: ["#2f9a50", "#f7f0c8"] },
		easter: { light: ["#cfe8f7", "#fff3dc", "#c7e6b2", "#aedb97", "#94cb7e"], dark: ["#101a30", "#34355c", "#2b5238", "#22452d", "#193722"], rail: "#4a3d75", frame: ["#f5b3cd", "#bfe3f7", "#fff0a8"] },
		july: { light: ["#cfdff7", "#fbe9e6", "#b7c9ea", "#95add9", "#7893c8"], dark: ["#070d24", "#1c2c66", "#182656", "#111c44", "#0a1230"], rail: "#152557", frame: ["#d5281f", "#fff", "#2f5fc4"] },
		thanks: { light: ["#f3dcb4", "#fdf2dc", "#e8c48c", "#deb070", "#cf9a55"], dark: ["#1a0f08", "#4a2a12", "#543318", "#432610", "#311a0a"], rail: "#4a240f", frame: ["#c4541c", "#f0c66a", "#8a3418"] } };
	function look(key) {
		const l = LOOKS[key], all = way => { const [a, b, x, y, z] = l[way]; return `--sky1:${a};--sky2:${b};--land1:${x};--land2:${y};--land3:${z};`; };
		const stripes = l.frame.map((c, i) => `${c} ${i * 9}px ${(i + 1) * 9}px`).join(",");
		return `:root.holiday{${all("light")}--rail:${l.rail};--dead:#5a4a70;--frame:repeating-linear-gradient(45deg,${stripes})}:root.holiday.dark{${all("dark")}--rail:${l.rail};--dead:#0c0616}`;
	}

	return { scene, garland, hanging, corner, picture, look };
})();
