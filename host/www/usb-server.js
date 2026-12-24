// Additions of the USB radio server to OpenEPaperLink's own page
window.addEventListener("load", () => {
	const modern = document.createElement("button");
	modern.type = "button";
	modern.id = "layoutbutton";
	modern.textContent = "Modern layout";
	modern.onclick = () => {
		document.cookie = "layout=modern; path=/; max-age=31536000; samesite=lax";
		location.href = "/";
	};
	document.getElementById("theme-toggle").after(modern);

	// what only an ESP32 access point has
	for (const id of ["apcfgchid", "apcfgsubgigspeed", "apcfgble", "apcfgledbrightness", "apcfgtftbrightness", "apclatency",
		"apcpreventsleep", "apcnightlyreboot", "apclock", "apcwifipower", "apcnight1", "apcdiscovery"]) {
		document.getElementById(id)?.closest("p")?.style.setProperty("display", "none");
	}
	document.getElementById("updatebutton")?.closest("p")?.style.setProperty("display", "none");

	document.querySelector("a.wifibutton")?.closest("p")?.style.setProperty("display", "none");

	const add = document.createElement("button");
	add.type = "button";
	add.textContent = "Add tag";
	add.style.margin = "8px";
	add.onclick = async () => {
		const mac = prompt("MAC address of the tag (16 characters)");
		if (!mac) return;
		const alias = prompt("Name for the tag") || "";
		const r = await fetch("add_tag", { method: "POST", body: new URLSearchParams({ mac, alias }) });
		showMessage(await r.text(), !r.ok);
	};
	document.getElementById("taglist")?.before(add);
});

// Tag pictures: upright on the cards and the dashboard, and a click opens a large preview in the page
{
	const draw = drawCanvas;

	// The picture is stored the way the tag's display is wired, on its side for the small tags
	const drawUpright = (buffer, target, hwtype, mac) => {
		const stored = document.createElement("canvas");
		draw(buffer, stored, hwtype, mac);
		const turns = (tagTypes[hwtype].rotatebuffer || 0) % 4;
		[target.width, target.height] = turns % 2 ? [stored.height, stored.width] : [stored.width, stored.height];
		const ctx = target.getContext("2d");
		ctx.translate(target.width / 2, target.height / 2);
		ctx.rotate(turns * Math.PI / 2);
		ctx.drawImage(stored, -stored.width / 2, -stored.height / 2);
	};
	window.drawCanvas = (buffer, canvas, hwtype, mac) => {
		if (!canvas.classList.contains("tagimg")) return draw(buffer, canvas, hwtype, mac);
		if (!buffer.byteLength) canvas.style.display = "none";
		else drawUpright(buffer, canvas, hwtype, mac);
	};

	const dialog = document.createElement("dialog");
	dialog.id = "tagpreview";
	dialog.innerHTML = '<header><h3></h3><button type="button">Close</button></header><canvas></canvas><p></p>';
	document.body.append(dialog);
	dialog.querySelector("button").onclick = () => dialog.close();
	dialog.onclick = event => { if (event.target === dialog) dialog.close(); };

	let shownMac = "", shownHash = "";
	const show = async tag => {
		if (!dialog.open || tag.mac !== shownMac) return;
		dialog.querySelector("h3").textContent = tag.alias || tag.mac;
		const note = dialog.querySelector("p");
		const canvas = dialog.querySelector("canvas");
		if (/^0*$/.test(tag.hash)) {
			canvas.style.display = "none";
			note.textContent = "The server has no picture for this tag yet.";
			return;
		}
		note.textContent = tag.pending ? "Newest picture. An update is still waiting for the tag, so it may show an older one."
			: "This picture is on the tag.";
		if (tag.hash === shownHash) return;
		shownHash = tag.hash;
		try {
			const reply = await fetch(`current/${tag.mac}.raw?${tag.hash}`);
			if (!reply.ok) throw new Error(reply.status);
			const data = await reply.arrayBuffer();
			if (tag.mac !== shownMac || tag.hash !== shownHash) return;  // another one was opened meanwhile
			drawUpright(data, canvas, tag.hwType, tag.mac);
			canvas.style.display = "block";
		} catch {
			if (tag.mac !== shownMac || tag.hash !== shownHash) return;
			shownHash = "";
			canvas.style.display = "none";
			note.textContent = "The picture could not be loaded.";
		}
	};
	// main.js calls updateMessage for each entry of this list when a tag changes; this one stays in it
	previewWindows.push({ closed: false, get mac() { return shownMac; }, updateMessage: show });

	// also what "Tag preview" in the right-click menu calls
	window.openPreview = mac => {
		if (!tagDB[mac]) return;
		[shownMac, shownHash] = [mac, ""];
		dialog.querySelector("canvas").style.display = "none";
		if (!dialog.open) dialog.showModal();
		show(tagDB[mac]);
	};

	// before main.js opens the tag's settings, which a click anywhere else on the tag still does
	document.addEventListener("click", event => {
		if (!event.target.matches(".tagcard .tagimg, #dbThumbs canvas")) return;
		event.stopPropagation();
		document.getElementById("context-menu").style.display = "none";
		openPreview(event.target.closest("[data-mac]").dataset.mac);
	}, true);
}
