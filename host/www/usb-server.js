// Additions of the USB radio server to OpenEPaperLink's own page
window.addEventListener("load", () => {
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
