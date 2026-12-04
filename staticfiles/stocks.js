/* Stocks page: inline stock update (POST gestion:updateStock). */
$(function () {
	$(".stock-form").each(function () {
		var $form = $(this);
		var $input = $form.find("input");
		var $save = $form.find("button[type=submit]");
		function refresh() {
			var changed = String($input.val()) !== String($input.data("initial"));
			$save.toggleClass("btn-primary", changed);
		}
		$form.find("[data-step]").on("click", function () {
			$input.val(Math.max(0, (parseInt($input.val(), 10) || 0) + parseInt($(this).data("step"), 10)));
			refresh();
		});
		$input.on("input", refresh);
		$form.on("submit", function (e) {
			e.preventDefault();
			var value = parseInt($input.val(), 10);
			if (!Number.isInteger(value) || value < 0) {
				window.coopeToast("Le stock doit être un nombre entier positif.", "error");
				return;
			}
			$.post("/gestion/updateStock/" + $form.data("pk"), {stock: value}).done(function () {
				$input.data("initial", value);
				refresh();
				window.coopeToast("Stock mis à jour.", "success");
			}).fail(function () {
				window.coopeToast("Impossible de mettre à jour le stock.", "error");
			});
		});
	});
});
