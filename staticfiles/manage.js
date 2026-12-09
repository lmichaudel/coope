/*
 * Cash register (gestion:manage).
 * A tap on a product adds one unit (quantities are changed in the cart). Everything is charged to the
 * client's account; the barman can add ONE reload (free amount, paid in cash, Lydia…) to the same
 * transaction, so a client can buy "directly" by reloading what is missing. The order is posted to
 * gestion:order: user, paymentMethod (the account), order, menus, cotisations, reloads (JSON).
 */
(function ($) {
	"use strict";
	var config = window.COOPE_POS;
	var state = {
		userId: null,
		balance: null,
		isAdherent: true,
		products: [],     // {pk, name, amount, quantity}
		menus: [],        // {pk, name, amount, quantity}
		cotisations: [],  // {pk, name, amount, quantity}
		reload: 0         // amount reloaded with the order (paid with the selected reload method)
	};
	var sending = false;

	function euros(value) {
		return Number(value).toLocaleString("fr-FR", {minimumFractionDigits: 2, maximumFractionDigits: 2}) + " €";
	}
	function cents(value) {
		return Math.round(value * 100) / 100;
	}
	function url(name, pk) {
		return config.urls[name].replace(/0$/, String(pk));
	}
	function toast(message, kind) {
		window.coopeToast(message, kind);
	}

	// ------------------------------------------------------------------ cart model
	function listFor(kind) {
		return {product: state.products, menu: state.menus, cotisation: state.cotisations}[kind];
	}
	function addItem(kind, item, quantity) {
		var list = listFor(kind);
		var existing = list.find(function (line) { return line.pk === item.pk; });
		if (existing) {
			existing.quantity += quantity;
		} else {
			list.push($.extend({}, item, {quantity: quantity}));
		}
		render();
	}
	function lines() {
		var all = [];
		state.cotisations.forEach(function (l, i) { all.push({list: "cotisations", index: i, name: l.name, unit: l.amount, quantity: l.quantity}); });
		state.products.forEach(function (l, i) { all.push({list: "products", index: i, name: l.name, unit: l.amount, quantity: l.quantity}); });
		state.menus.forEach(function (l, i) { all.push({list: "menus", index: i, name: l.name, unit: l.amount, quantity: l.quantity, sub: "Menu"}); });
		return all;
	}
	function total() {
		return cents(lines().reduce(function (sum, l) { return sum + l.unit * l.quantity; }, 0));
	}
	function itemCount() {
		return lines().reduce(function (sum, l) { return sum + l.quantity; }, 0);
	}
	// what the client still has to reload for the order to go through (0 if the balance is enough)
	function missing() {
		if (state.balance === null) { return 0; }
		return Math.max(0, cents(total() - state.balance - state.reload));
	}
	function reloadMethod() {
		var $method = $("#reload-methods .is-active");
		return {pk: parseInt($method.data("payment"), 10), name: String($method.data("payment-name"))};
	}
	function clearCart() {
		state.products = [];
		state.menus = [];
		state.cotisations = [];
		setReload(0);
		showReload(false);
	}

	// ------------------------------------------------------------------ rendering
	function render() {
		var all = lines();
		var $lines = $("#cart-lines").empty();
		all.forEach(function (l) {
			var $li = $('<li class="cart__line"></li>');
			var $name = $('<div class="cart__line-name"></div>').text(l.name);
			$name.append($("<small></small>").text((l.sub ? l.sub + " · " : "") + euros(l.unit)));
			var $stepper = $('<div class="stepper"></div>')
				.append($('<button type="button" aria-label="Moins">−</button>').on("click", function () { setQuantity(l, l.quantity - 1); }))
				.append($('<input type="number" min="0" inputmode="numeric" aria-label="Quantité">').val(l.quantity).on("change", function () { setQuantity(l, parseInt(this.value, 10) || 0); }))
				.append($('<button type="button" aria-label="Plus">+</button>').on("click", function () { setQuantity(l, l.quantity + 1); }));
			var $total = $('<div class="cart__line-total"></div>').text(euros(l.unit * l.quantity));
			$lines.append($li.append($name, $stepper, $total));
		});
		var count = itemCount();
		var t = total();
		var lack = missing();
		$("#cart-empty").toggle(all.length === 0);
		$("#cart-count").text(count === 0 ? (state.reload ? "Rechargement seul" : "Panier vide") : count + " article" + (count > 1 ? "s" : ""));
		$("#cart-total").text(euros(t));
		$("#sum-total").text(euros(t));
		$("#sum-reload-row").prop("hidden", !state.reload);
		$("#sum-reload").text("+" + euros(state.reload) + " · " + reloadMethod().name);
		if (state.balance === null) {
			$("#sum-balance, #sum-after").text("—");
		} else {
			var after = cents(state.balance + state.reload - t);
			$("#sum-balance").text(euros(state.balance));
			$("#sum-after").text(euros(after)).css("color", after < 0 ? "var(--red)" : "");
		}
		$("#cart-missing").prop("hidden", lack === 0).find("b").text(euros(lack));
		$("#confirm").prop("disabled", sending || !state.userId || (!all.length && !state.reload) || lack > 0);
		// the bar button needs a client, but stays usable when the balance is short: it then opens the
		// detail to add a reload
		$("#cart-validate").prop("disabled", sending || !state.userId || (!all.length && !state.reload));
		// quantity badge and minus button on the items in the cart
		$(".pos-item__count, .pos-item__minus").remove();
		$(".pos-cell").removeClass("is-in-cart");
		[["product", state.products], ["menu", state.menus], ["cotisation", state.cotisations]].forEach(function (pair) {
			pair[1].forEach(function (l) {
				if (l.quantity > 0) {
					$('.pos-item[data-kind="' + pair[0] + '"][data-pk="' + l.pk + '"]').parent(".pos-cell").addClass("is-in-cart").append(
						$('<span class="pos-item__count"></span>').text(l.quantity),
						$('<button type="button" class="pos-item__minus">−</button>')
							.attr("aria-label", "Retirer : " + l.name)
							.attr("data-kind", pair[0]).attr("data-pk", l.pk)
					);
				}
			});
		});
	}
	function setQuantity(line, quantity) {
		quantity = Math.max(0, quantity);
		var list = state[line.list];
		if (quantity === 0) {
			list.splice(line.index, 1);
		} else {
			list[line.index].quantity = quantity;
		}
		render();
	}

	// ------------------------------------------------------------------ catalogue
	function itemFromButton($button) {
		return {
			pk: parseInt($button.data("pk"), 10),
			name: String($button.data("name")),
			amount: parseFloat($button.data("amount"))
		};
	}
	function bump(element) {
		var $cell = $(element).closest(".pos-cell");
		$cell.removeClass("is-bumped");
		void $cell[0].offsetWidth;
		$cell.addClass("is-bumped");
	}
	$(".pos-item").on("click", function () {
		var $button = $(this);
		bump(this);
		addItem($button.data("kind"), itemFromButton($button), 1);
	});

	$(".pos-grid").on("click", ".pos-item__minus", function () {
		bump(this);
		var kind = $(this).data("kind"), pk = parseInt($(this).data("pk"), 10);
		var list = kind + "s";
		var index = state[list].findIndex(function (line) { return line.pk === pk; });
		if (index >= 0) {
			setQuantity({list: list, index: index}, state[list][index].quantity - 1);
		}
	});

	// product picked in the search field. On iOS, the keyboard opened for the search scrolls the page
	// down: once the dropdown is closed (product picked or not), go back to where the page was.
	var scrollBeforeSearch = null;
	$("#id_product").on("select2:opening", function () {
		scrollBeforeSearch = window.scrollY;
	}).on("select2:close", function () {
		if (scrollBeforeSearch === null) { return; }
		var y = scrollBeforeSearch;
		scrollBeforeSearch = null;
		window.scrollTo(0, y);
		// iOS scrolls again while the keyboard goes away
		setTimeout(function () { window.scrollTo(0, y); }, 350);
	});
	$("#id_product").on("change", function () {
		var pk = parseInt($(this).val(), 10);
		if (!pk) { return; }
		var $select = $(this);
		$.get(url("product", pk), function (data) {
			addItem("product", {pk: data.pk, name: data.name, amount: data.amount}, 1);
			$select.val(null).trigger("change.select2");
		});
	});

	// ------------------------------------------------------------------ reload with the order
	function parseAmount(text) {
		return cents(Math.max(0, parseFloat(String(text).replace(",", ".")) || 0));
	}
	function setReload(value) {
		state.reload = cents(Math.max(0, value || 0));
		$("#reload-amount").val(state.reload ? state.reload.toFixed(2).replace(".", ",") : "");
		render();
	}
	$("#reload-amount").on("input", function () {
		state.reload = parseAmount(this.value);
		render();
	}).on("change", function () { setReload(parseAmount(this.value)); });
	// the reload is rare: folded behind a discreet link, folded again when cancelled
	function showReload(open) {
		$("#reload-box").prop("hidden", !open);
		$("#reload-open").prop("hidden", open);
		if (open) {
			setTimeout(function () { $("#reload-amount").trigger("focus"); }, 30);
		}
	}
	$("#reload-open, #reload-open-missing").on("click", function () { showReload(true); });
	$("#reload-clear").on("click", function () { setReload(0); showReload(false); });
	$("#reload-methods button").on("click", function () {
		$("#reload-methods button").removeClass("is-active").attr("aria-checked", "false");
		$(this).addClass("is-active").attr("aria-checked", "true");
		render();
	});

	// ------------------------------------------------------------------ client
	$("#id_client").on("change", function () {
		var pk = $(this).val();
		if (!pk) {
			state.userId = null;
			state.balance = null;
			$("#client-info").prop("hidden", true);
			$("#pos-cotisations").prop("hidden", true);
			render();
			return;
		}
		$.get(url("user", pk), function (data) {
			state.userId = pk;
			state.balance = data.balance;
			state.isAdherent = data.is_adherent;
			$("#balance").text(euros(data.balance)).toggleClass("is-negative", data.balance < 0);
			$("#client-status")
				.text(data.is_adherent ? "Adhérent" : "Non adhérent")
				.attr("class", "badge " + (data.is_adherent ? "badge-success" : "badge-warning"));
			$("#client-profile").attr("href", url("profile", pk));
			$("#client-info").prop("hidden", false);
			$("#pos-cotisations").prop("hidden", data.is_adherent);
			render();
		}).fail(function () {
			toast("Impossible de récupérer les informations du client.", "error");
		});
	});

	// ------------------------------------------------------------------ cart sheet (phones)
	function isPhone() {
		return !window.matchMedia("(min-width: 900px)").matches;
	}
	function openSheet(open) {
		$("#cart").toggleClass("is-open", open);
		$("#cart-toggle").attr("aria-expanded", open);
	}
	// a tap on the bar (outside « Valider ») or on the arrow shows / hides the detail
	$("#cart-bar").on("click", function (e) {
		if (!isPhone() || $(e.target).closest("#cart-validate").length) { return; }
		openSheet(!$("#cart").hasClass("is-open"));
	});
	$("#cart-clear").on("click", function () {
		if ((lines().length || state.reload) && window.confirm("Vider la commande en cours ?")) { clearCart(); }
	});

	// ------------------------------------------------------------------ confirmation
	function confirmOrder() {
		if (sending) { return; }
		if (!state.userId) {
			toast("Choisissez d'abord un client.", "error");
			openSheet(false);
			$("html, body").animate({scrollTop: 0}, 200);
			$("#id_client").select2("open");
			return;
		}
		if (!lines().length && !state.reload) {
			toast("La commande est vide.", "error");
			return;
		}
		if (missing() > 0) {
			toast("Solde insuffisant : il manque " + euros(missing()) + ". Ajoutez un rechargement.", "error");
			openSheet(true);
			showReload(true);
			return;
		}
		send();
	}
	$("#confirm, #cart-validate").on("click", confirmOrder);

	function setSending(value) {
		sending = value;
		render();
	}
	function send() {
		setSending(true);
		var reloads = state.reload ? [{value: state.reload, quantity: 1, payment_method: reloadMethod().pk}] : [];
		$.post(config.urls.order, {
			user: state.userId,
			paymentMethod: config.accountMethod,
			order: JSON.stringify(state.products),
			menus: JSON.stringify(state.menus),
			cotisations: JSON.stringify(state.cotisations),
			reloads: JSON.stringify(reloads),
			amount: total()
		}).done(function (data) {
			if (data === "fame") {
				window.location.href = "/wall-of-fame/" + state.userId;
				return;
			}
			if (/^Impossible/.test(data)) {
				// business error: keep the cart so that the barman can fix it
				toast(data, "error");
				setSending(false);
				return;
			}
			// ready for the next client, without reloading the page
			toast(data, "success");
			clearCart();
			openSheet(false);
			$("#id_client").val(null).trigger("change");
			setSending(false);
			$("html, body").animate({scrollTop: 0}, 200);
		}).fail(function () {
			toast("La transaction n'a pas pu être enregistrée. Contactez le trésorier ou le président.", "error");
			setSending(false);
		});
	}

	render();
})(jQuery);
