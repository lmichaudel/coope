/* Coopé — shared UI behaviour: drawer, search, sub-navigation, toasts. */
(function () {
	"use strict";
	var body = document.body;
	var drawer = document.getElementById("drawer");
	var backdrop = document.querySelector(".drawer-backdrop");
	var appBar = document.getElementById("app-bar");

	function openDrawer() {
		drawer.classList.add("is-open");
		backdrop.classList.add("is-open");
		body.classList.add("no-scroll");
	}
	function closeDrawer() {
		drawer.classList.remove("is-open");
		backdrop.classList.remove("is-open");
		body.classList.remove("no-scroll");
	}
	document.querySelectorAll("[data-drawer-open]").forEach(function (el) { el.addEventListener("click", openDrawer); });
	document.querySelectorAll("[data-drawer-close]").forEach(function (el) { el.addEventListener("click", closeDrawer); });
	document.addEventListener("keydown", function (e) { if (e.key === "Escape") { closeDrawer(); } });

	// Search: on phones the search field replaces the brand in the app bar
	var searchInput = document.getElementById("app-search");
	document.querySelectorAll("[data-search-toggle]").forEach(function (el) {
		el.addEventListener("click", function () {
			if (!searchInput) { return; }
			appBar.classList.add("is-searching");
			window.scrollTo({top: 0});
			searchInput.focus();
		});
	});
	if (searchInput) {
		searchInput.addEventListener("blur", function () {
			if (!searchInput.value) { appBar.classList.remove("is-searching"); }
		});
	}

	// Active links (drawer + bottom navigation)
	var path = window.location.pathname;
	document.querySelectorAll(".drawer__link, .bottom-nav a").forEach(function (a) {
		if (a.getAttribute("href") === path) { a.classList.add("is-active"); }
	});

	// Page title: "<title of the page> · Coopé"
	var title = document.getElementById("page-title");
	if (title && title.textContent.trim()) {
		document.title = title.textContent.trim() + " · Coopé Technopôle Metz";
	}

	// Sub-navigation: hidden when empty or with a single entry, highlights the visible section
	var subnav = document.querySelector(".subnav");
	if (subnav) {
		var links = subnav.querySelectorAll("a");
		if (links.length < 2) {
			subnav.remove();
		} else if ("IntersectionObserver" in window) {
			var byId = {};
			links.forEach(function (a) {
				var id = (a.getAttribute("href") || "").replace(/^#/, "");
				if (id) { byId[id] = a; }
			});
			var observer = new IntersectionObserver(function (entries) {
				entries.forEach(function (entry) {
					if (entry.isIntersecting && byId[entry.target.id]) {
						links.forEach(function (a) { a.classList.remove("is-active"); });
						var link = byId[entry.target.id];
						link.classList.add("is-active");
						// scroll the tab bar only: scrollIntoView() also touches the page scroll and, on
						// phones, cuts the momentum each time a new section shows up (stutter)
						var left = link.offsetLeft - (subnav.clientWidth - link.offsetWidth) / 2;
						subnav.scrollTo({left: Math.max(0, left), behavior: "smooth"});
					}
				});
			}, {rootMargin: "-40% 0px -55% 0px"});
			Object.keys(byId).forEach(function (id) {
				var section = document.getElementById(id);
				if (section) { observer.observe(section); }
			});
		}
	}

	// Toasts
	window.coopeToast = function (message, kind) {
		var zone = document.getElementById("toast-zone");
		var toast = document.createElement("div");
		var icon = kind === "error" ? "exclamation-circle" : (kind === "success" ? "check-circle" : "info-circle");
		toast.className = "toast toast--" + (kind || "info");
		toast.innerHTML = '<i class="fa fa-' + icon + '"></i><span></span>';
		toast.querySelector("span").textContent = message;
		zone.appendChild(toast);
		setTimeout(function () { toast.remove(); }, kind === "error" ? 7000 : 4000);
		toast.addEventListener("click", function () { toast.remove(); });
	};
	// A toast kept across a page reload (used after an order)
	try {
		var pending = sessionStorage.getItem("coope-toast");
		if (pending) {
			sessionStorage.removeItem("coope-toast");
			pending = JSON.parse(pending);
			window.coopeToast(pending.message, pending.kind);
		}
	} catch (e) { /* storage unavailable */ }
	window.coopeToastAfterReload = function (message, kind) {
		try { sessionStorage.setItem("coope-toast", JSON.stringify({message: message, kind: kind})); } catch (e) { /* ignore */ }
	};
	// Select2 (django-autocomplete-light): focus the search field once the dropdown is shown.
	// Select2 4.0.13 focuses it before the dropdown is attached, then again in a setTimeout: on phones
	// (iOS in particular) a focus outside the tap does not open the keyboard. ``select2:open`` is
	// relayed after the dropdown is displayed and still runs inside the tap, so a native focus here
	// opens the keyboard.
	if (window.jQuery) {
		window.jQuery(document).on("select2:open", function (e) {
			var id = e.target.id;
			var field = document.querySelector(
				".select2-container--open .select2-search__field" + (id ? '[aria-controls="select2-' + id + '-results"]' : "")
			) || document.querySelector(".select2-container--open .select2-search__field");
			if (field) { field.focus(); }
		});
		// On touch screens Select2 opens on the synthesized ``mousedown``, whose default action then
		// focuses the tapped ``.select2-selection`` and steals the focus from the search field (no
		// keyboard). Open it ourselves on ``touchend`` instead, cancelling the synthesized mouse events:
		// the open (and the focus above) then happen synchronously inside the tap.
		var touch = null;
		document.addEventListener("touchstart", function (e) {
			var t = e.touches[0];
			touch = e.touches.length === 1 && e.target.closest(".select2-selection") ? {x: t.clientX, y: t.clientY} : null;
		}, {passive: true});
		document.addEventListener("touchend", function (e) {
			var selection = touch && e.target.closest(".select2-selection");
			var start = touch;
			touch = null;
			if (!selection) { return; }
			var t = e.changedTouches[0];
			if (Math.abs(t.clientX - start.x) > 10 || Math.abs(t.clientY - start.y) > 10) { return; }  // scroll
			if (e.target.closest(".select2-selection__clear, .select2-selection__choice__remove")) { return; }
			var container = selection.closest(".select2-container");
			var $select = window.jQuery(container).prev("select");
			if (!$select.length || !$select.data("select2") || $select.prop("disabled")) { return; }
			e.preventDefault();
			// The cancelled mousedown is what makes Select2 close the other open dropdowns.
			document.querySelectorAll(".select2-container--open").forEach(function (other) {
				var $other = window.jQuery(other).prev("select");
				if (other !== container && $other.data("select2")) { $other.select2("close"); }
			});
			$select.select2(container.classList.contains("select2-container--open") ? "close" : "open");
		}, {passive: false});
	}
})();
