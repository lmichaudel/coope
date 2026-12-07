import json
import shutil
from datetime import datetime, timedelta
from decimal import Decimal

from django.contrib.auth.models import Permission, User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from gestion.models import (
    Category, Consumption, ConsumptionHistory, Menu, MenuHistory, Product, Reload,
)
from gestion.views import best_selling_products
from preferences.models import Cotisation, GeneralPreferences, PaymentMethod


def give_perms(user, *codes):
    for code in codes:
        app_label, codename = code.split(".")
        user.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))


class CoopeTestCase(TestCase):
    """
    Small catalog: one bottle, one soft, a draft beer (pinte/demi) and a menu.
    """

    def setUp(self):
        GeneralPreferences.objects.create(pk=1)
        self.account = PaymentMethod.objects.create(name="Compte", affect_balance=True, is_usable_in_reload=False)
        self.cash = PaymentMethod.objects.create(name="Espèces")
        self.lydia = PaymentMethod.objects.create(name="Lydia")
        self.cotisation = Cotisation.objects.create(amount=Decimal("5"), duration=365)
        cat = Category.objects.create(name="Bières", order=1)
        self.bottle = Product.objects.create(name="Duvel", amount=Decimal("2.50"), category=cat, volume=33, deg=Decimal("8.5"))
        self.soft = Product.objects.create(name="Coca", amount=Decimal("1.00"), category=cat, adherentRequired=False)
        self.pinte = Product.objects.create(name="Pinte Kwak", amount=Decimal("3.20"), category=cat, volume=50, deg=Decimal("8"))
        self.demi = Product.objects.create(name="Demi Kwak", amount=Decimal("1.60"), category=cat, volume=25, deg=Decimal("8"))
        self.menu = Menu.objects.create(name="Menu", amount=Decimal("3.00"), is_active=True)
        self.menu.articles.set([self.bottle, self.pinte])

        self.barman = User.objects.create_user("barman", password="barman")
        give_perms(self.barman, "gestion.add_consumptionhistory", "gestion.delete_consumptionhistory", "gestion.delete_menuhistory", "auth.view_user")
        self.client_user = User.objects.create_user("client", password="client")
        self.client_user.profile.credit = Decimal("50")
        self.client_user.profile.cotisationEnd = timezone.now() + timedelta(days=30)
        self.client_user.save()
        self.c = Client()
        self.c.force_login(self.barman)

    def order(self, user=None, pm=None, order=(), menus=(), cotisations=(), reloads=(), client=None):
        data = {
            "user": (user or self.client_user).pk,
            "paymentMethod": (pm or self.account).pk,
            "order": json.dumps([{"pk": p.pk, "quantity": q} for p, q in order]),
            "menus": json.dumps([{"pk": m.pk, "quantity": q} for m, q in menus]),
            "cotisations": json.dumps([{"pk": c.pk, "quantity": q} for c, q in cotisations]),
            "reloads": json.dumps(list(reloads)),
            "amount": "0",
        }
        return (client or self.c).post(reverse("gestion:order"), data).content.decode()

    def profile(self, user=None):
        return User.objects.get(pk=(user or self.client_user).pk).profile


class OrderTests(CoopeTestCase):

    def test_product_order(self):
        self.assertEqual(self.order(order=[(self.bottle, 2)]), "La commande a bien été effectuée")
        self.assertEqual(self.profile().balance, Decimal("45.00"))
        self.assertEqual(Consumption.objects.get(product=self.bottle).quantity, 2)
        self.assertEqual(self.profile().alcohol, Decimal("0.04"))

    def test_menu_is_charged_at_menu_price(self):
        self.assertEqual(self.order(order=[(self.soft, 1)], menus=[(self.menu, 2)]), "La commande a bien été effectuée")
        # 1 soft + 2 menus at 3.00 (not the price of the soft or of the articles)
        self.assertEqual(self.profile().balance, Decimal("43.00"))
        self.assertEqual(MenuHistory.objects.get().amount, Decimal("6.00"))
        self.assertEqual(Consumption.objects.get(product=self.pinte).quantity, 2)

    def test_menu_alone(self):
        self.assertEqual(self.order(menus=[(self.menu, 1)]), "La commande a bien été effectuée")
        self.assertEqual(self.profile().balance, Decimal("47.00"))

    def test_draft_products_are_plain_products(self):
        self.assertEqual(self.order(order=[(self.pinte, 1), (self.demi, 2)]), "La commande a bien été effectuée")
        self.assertEqual(self.profile().balance, Decimal("43.60"))
        self.assertEqual(Consumption.objects.get(product=self.demi).quantity, 2)

    def test_negative_quantity_is_refused(self):
        self.assertIn("Quantité invalide", self.order(order=[(self.bottle, -3)]))
        self.assertEqual(self.profile().balance, Decimal("50"))

    def test_insufficient_balance_rolls_back(self):
        self.assertIn("Solde insuffisant", self.order(order=[(self.bottle, 3), (self.pinte, 20)]))
        self.assertEqual(self.profile().balance, Decimal("50"))
        self.assertFalse(ConsumptionHistory.objects.exists())
        self.assertFalse(Consumption.objects.exists())

    def test_adherent_required(self):
        self.client_user.profile.cotisationEnd = None
        self.client_user.save()
        self.assertIn("N'est pas adhérent", self.order(order=[(self.bottle, 1)]))
        self.assertEqual(self.order(pm=self.cash, order=[(self.soft, 1)]), "La commande a bien été effectuée")

    def test_reload_only(self):
        self.assertEqual(self.order(pm=self.cash, reloads=[{"value": 10, "quantity": 1, "payment_method": self.cash.pk}]), "La commande a bien été effectuée")
        self.assertEqual(self.profile().balance, Decimal("60"))

    def test_direct_purchase_with_reload_in_the_same_order(self):
        # balance 50 €: 30 Duvel (75 €) go through on the account if 25 € are reloaded in cash at the same time
        self.assertEqual(self.order(order=[(self.bottle, 30)]), "Impossible d'effectuer la transaction : Solde insuffisant")
        reload = [{"value": 25, "quantity": 1, "payment_method": self.cash.pk}]
        self.assertEqual(self.order(order=[(self.bottle, 30)], reloads=reload), "La commande a bien été effectuée")
        profile = self.profile()
        self.assertEqual(profile.balance, Decimal("0"))
        self.assertEqual(profile.debit, Decimal("75"))
        self.assertEqual(Reload.objects.get().PaymentMethod, self.cash)

    def test_inactive_payment_method(self):
        self.cash.is_active = False
        self.cash.save()
        self.assertIn("Moyen de paiement invalide", self.order(pm=self.cash, order=[(self.soft, 1)]))

    def test_malformed_payloads_are_refused(self):
        base = {"user": self.client_user.pk, "paymentMethod": self.account.pk, "order": "[]", "menus": "[]", "cotisations": "[]", "reloads": "[]"}
        for field, value in [("order", '{"a": 1}'), ("order", "3"), ("order", '[{"pk": "x", "quantity": 1}]'),
                             ("order", '[{"quantity": 1}]'), ("order", '[{"pk": %d}]' % self.bottle.pk), ("menus", '["x"]'),
                             ("reloads", '[{"value": NaN, "quantity": 1, "payment_method": %d}]' % self.cash.pk),
                             ("reloads", '[{"value": Infinity, "quantity": 1, "payment_method": %d}]' % self.cash.pk),
                             ("reloads", '[{"value": 5, "quantity": 1, "payment_method": "x"}]'), ("user", "²")]:
            with self.subTest(field=field, value=value):
                response = self.c.post(reverse("gestion:order"), dict(base, **{field: value}))
                self.assertEqual(response.status_code, 200)
                self.assertTrue(response.content.decode().startswith("Impossible"))
        self.assertEqual(self.profile().balance, Decimal("50"))

    def test_reload_paid_with_the_account_is_refused(self):
        self.account.is_usable_in_reload = True
        self.account.save()
        reload = [{"value": 100, "quantity": 1, "payment_method": self.account.pk}]
        self.assertIn("ne peut pas être utilisé", self.order(order=[(self.soft, 1)], reloads=reload))
        self.assertEqual(self.profile().balance, Decimal("50"))

    def test_reload_amount_is_rounded_to_the_cent(self):
        self.order(reloads=[{"value": "10.004", "quantity": 1, "payment_method": self.cash.pk}])
        self.assertEqual(Reload.objects.get().amount, Decimal("10.00"))
        self.assertEqual(self.profile().balance, Decimal("60.00"))

    def test_csrf_is_enforced(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.barman)
        self.assertEqual(client.post(reverse("gestion:order"), {}).status_code, 403)


class CancelTests(CoopeTestCase):

    def test_cancel_consumption(self):
        self.order(order=[(self.pinte, 2)])
        ch = ConsumptionHistory.objects.get()
        self.c.post(reverse("gestion:cancelConsumption", args=[ch.pk]))
        self.assertFalse(ConsumptionHistory.objects.exists())
        self.assertEqual(Consumption.objects.get(product=self.pinte).quantity, 0)
        self.assertEqual(self.profile().balance, Decimal("50"))
        self.assertEqual(self.profile().alcohol, Decimal("0"))

    def test_cancel_menu(self):
        self.order(menus=[(self.menu, 1)])
        mh = MenuHistory.objects.get()
        response = self.c.post(reverse("gestion:cancelMenu", args=[mh.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(MenuHistory.objects.exists())
        self.assertEqual(self.profile().balance, Decimal("50"))
        self.assertEqual(self.profile().alcohol, Decimal("0"))
        self.assertEqual(Consumption.objects.get(product=self.bottle).quantity, 0)


class ProductTests(CoopeTestCase):

    def test_kegs_and_stocks_are_gone(self):
        from django.urls import NoReverseMatch
        for name in ("kegsList", "addKeg", "openKeg", "closeKeg", "stocks", "updateStock"):
            with self.subTest(name=name), self.assertRaises(NoReverseMatch):
                reverse("gestion:" + name)

    def test_product_ranking(self):
        other = User.objects.create_user("other", password="other")
        Consumption.objects.create(customer=self.client_user, product=self.bottle, quantity=3)
        Consumption.objects.create(customer=other, product=self.bottle, quantity=5)
        Consumption.objects.create(customer=self.barman, product=self.bottle, quantity=0)
        self.assertEqual(self.bottle.ranking, [(other, 5), (self.client_user, 3)])

    def test_ranking_with_unsold_product_shows_the_product_tab(self):
        response = self.c.post(reverse("gestion:ranking"), {"product": self.soft.pk})
        self.assertEqual(response.context["product_ranking"], [])
        self.assertContains(response, '<section class="card" data-panel="produit">')

    def test_admin_search_on_consumptions(self):
        admin = User.objects.create_superuser("admin", password="admin")
        c = Client()
        c.force_login(admin)
        for model in ("consumption", "menuhistory"):
            with self.subTest(model=model):
                self.assertEqual(c.get("/admin/gestion/%s/" % model, {"q": "client"}).status_code, 200)

    def test_get_product(self):
        data = self.c.get(reverse("gestion:getProduct", args=[self.pinte.pk])).json()
        self.assertEqual((data["name"], data["amount"]), (self.pinte.name, 3.2))
        self.assertNotIn("nb_pintes", data)

    def test_home_redirects_barman_to_manage(self):
        self.assertEqual(self.c.get(reverse("home")).url, reverse("gestion:manage"))

    def test_home_redirects_member_to_profile(self):
        c = Client()
        c.force_login(self.client_user)
        self.assertEqual(c.get(reverse("home")).url, reverse("users:profile", args=[self.client_user.pk]))

    def test_home_redirects_anonymous_to_login(self):
        self.assertEqual(Client().get(reverse("home")).url, reverse("users:login"))

    def test_autocomplete_requires_login(self):
        self.assertEqual(Client().get(reverse("users:active-users-autocomplete")).status_code, 403)
        self.assertEqual(self.c.get(reverse("users:active-users-autocomplete")).status_code, 200)

    def test_releve_handles_missing_payment_methods_and_menus(self):
        if not shutil.which("lualatex"):
            self.skipTest("lualatex non installé")
        self.lydia.delete()
        self.order(menus=[(self.menu, 1)])
        admin = User.objects.create_superuser("admin", password="admin")
        c = Client()
        c.force_login(admin)
        response = c.post(reverse("gestion:gen_releve"), {"begin": "2000-01-01 00:00", "end": "2100-01-01 00:00"})
        self.assertEqual(response["Content-Type"], "application/pdf")


class ManagePageTests(CoopeTestCase):

    def test_draft_products_are_shown_in_their_category(self):
        response = self.c.get(reverse("gestion:manage"))
        self.assertContains(response, 'data-kind="product" data-pk="%d"' % self.pinte.pk)
        self.assertNotContains(response, "Pressions")

    def test_active_menus_are_displayed(self):
        response = self.c.get(reverse("gestion:manage"))
        self.assertContains(response, 'data-kind="menu" data-pk="%d"' % self.menu.pk)

    def test_single_confirm_button_charged_to_the_account(self):
        response = self.c.get(reverse("gestion:manage"))
        self.assertContains(response, 'id="confirm"')
        self.assertContains(response, "accountMethod: %d," % self.account.pk)
        self.assertNotContains(response, "pay_button")
        reload_methods = list(response.context["reload_methods"])
        self.assertIn(self.cash, reload_methods)
        self.assertNotIn(self.account, reload_methods)

    def test_reload_pages_are_in_the_drawer_not_in_the_cash_register(self):
        give_perms(self.barman, "gestion.add_reload", "gestion.delete_reload")
        response = self.c.get(reverse("gestion:manage"))
        self.assertNotContains(response, "data-pos-tab")
        self.assertNotContains(response, "pos-cats")
        self.assertNotContains(response, "Rembourser")
        self.assertContains(response, 'class="drawer__link" href="%s"' % reverse("gestion:reload"))
        self.assertContains(response, 'class="drawer__link" href="%s"' % reverse("gestion:reloadsList"))
        self.assertEqual(self.c.get(reverse("gestion:reload")).status_code, 200)
        self.assertEqual(self.c.get(reverse("gestion:reloadsList")).status_code, 200)

    def test_reload_pages_require_their_permission(self):
        self.assertEqual(self.c.get(reverse("gestion:reload")).status_code, 403)
        self.assertEqual(self.c.get(reverse("gestion:reloadsList")).status_code, 403)

    def test_reload_and_cancel_pages(self):
        give_perms(self.barman, "gestion.add_reload", "gestion.delete_reload")
        response = self.c.post(reverse("gestion:reload"), {"customer": self.client_user.pk, "amount": "20", "PaymentMethod": self.cash.pk})
        self.assertEqual(response.url, reverse("gestion:reload"))
        self.assertEqual(self.profile().balance, Decimal("70"))
        reload = Reload.objects.get()
        self.assertContains(self.c.get(reverse("gestion:reloadsList")), reverse("gestion:cancelReload", args=[reload.pk]))
        response = self.c.post(reverse("gestion:cancelReload", args=[reload.pk]), {"next": reverse("gestion:reloadsList")})
        self.assertEqual(response.url, reverse("gestion:reloadsList"))
        self.assertFalse(Reload.objects.exists())
        self.assertEqual(self.profile().balance, Decimal("50"))

    def test_zero_reload_is_refused(self):
        give_perms(self.barman, "gestion.add_reload")
        self.c.post(reverse("gestion:reload"), {"customer": self.client_user.pk, "amount": "0", "PaymentMethod": self.cash.pk})
        self.assertFalse(Reload.objects.exists())

    def test_cancel_reload_ignores_external_next(self):
        give_perms(self.barman, "gestion.delete_reload")
        reload = Reload.objects.create(customer=self.client_user, amount=Decimal("5"), PaymentMethod=self.cash, coopeman=self.barman)
        response = self.c.post(reverse("gestion:cancelReload", args=[reload.pk]), {"next": "https://evil.example/"})
        self.assertEqual(response.url, reverse("users:profile", args=[self.client_user.pk]))

    def test_removed_features(self):
        from django.urls import NoReverseMatch
        for name in ("gestion:refund", "gestion:compute-price", "preferences:priceProfilesIndex",
                     "preferences:addImprovement", "preferences:improvementsIndex"):
            with self.subTest(name=name), self.assertRaises(NoReverseMatch):
                reverse(name)

    def test_about_page_is_up_to_date_and_in_the_name_of_the_coope(self):
        response = Client().get(reverse("about"))
        self.assertContains(response, "Coopé Technopôle Metz")
        self.assertContains(response, "github.com/lmichaudel/coope")
        self.assertNotContains(response, "github.com/nanoy42")
        if response.context["last_update"] is not None:  # git available
            self.assertTrue(response.context["contributors"])
        self.assertContains(response, '<meta name="author" content="Coopé Technopôle Metz">')

    def test_quotes_are_gone(self):
        from preferences.forms import GeneralPreferencesForm
        self.assertNotIn("global_message", GeneralPreferencesForm().fields)
        c = Client()
        c.force_login(self.client_user)
        self.assertNotContains(c.get(reverse("users:profile", args=[self.client_user.pk])), "fa-quote-left")

    def test_footer(self):
        c = Client()
        c.force_login(self.client_user)
        response = c.get(reverse("users:profile", args=[self.client_user.pk]))
        self.assertContains(response, "© 2026 Coopé Technopôle Metz")
        self.assertNotContains(response, "facebook")


class PieChartTests(TestCase):

    def test_merges_small_slices_and_keeps_colors_by_key(self):
        from coopeV3.charts import PIE_COLORS, PIE_OTHERS_COLOR, pie_chart
        items = [(pk, "P%d" % pk, 100 - pk) for pk in range(1, 11)] + [(42, "Zéro", 0)]
        pie = pie_chart(items)
        self.assertEqual(pie["total"], sum(100 - pk for pk in range(1, 11)))
        self.assertEqual(len(pie["slices"]), len(PIE_COLORS) + 1)
        self.assertEqual(pie["slices"][-1]["label"], "Autres (3 produits)")
        self.assertEqual(pie["slices"][-1]["color"], PIE_OTHERS_COLOR)
        self.assertEqual(pie["slices"][0]["color"], PIE_COLORS[1 % len(PIE_COLORS)])
        # a product keeps its color when the others are filtered out
        self.assertEqual(pie_chart([(1, "P1", 5)])["slices"][0]["color"], pie["slices"][0]["color"])
        self.assertIsNone(pie_chart([(1, "P1", 0)]))


class PostOnlyTests(CoopeTestCase):
    """
    Destructive actions must not be triggered by a simple link (GET).
    """
    URLS = [
        ("gestion:cancelReload", 1), ("gestion:cancelConsumption", 1), ("gestion:cancelMenu", 1),
        ("gestion:switchActivate", 1), ("gestion:switchActivateMenu", 1),
        ("users:deleteGroup", 1), ("users:removeRight", 1, 1), ("users:removeUser", 1, 1),
        ("users:removeAdmin", 1), ("users:removeSuperuser", 1), ("users:deleteCotisationHistory", 1),
        ("users:switchActivateUser", 1), ("users:deleteSchool", 1),
        ("preferences:deleteCotisation", 1), ("preferences:deletePaymentMethod", 1),
    ]

    def test_get_is_refused(self):
        admin = User.objects.create_superuser("admin", password="admin")
        c = Client()
        c.force_login(admin)
        for name, *args in self.URLS:
            with self.subTest(name=name):
                self.assertEqual(c.get(reverse(name, args=args)).status_code, 405)

    def test_switch_activate_product_with_post(self):
        give_perms(self.barman, "gestion.change_product")
        self.c.post(reverse("gestion:switchActivate", args=[self.bottle.pk]))
        self.bottle.refresh_from_db()
        self.assertFalse(self.bottle.is_active)

    def test_post_requires_csrf_token(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.barman)
        self.order(order=[(self.bottle, 1)])
        ch = ConsumptionHistory.objects.get()
        self.assertEqual(client.post(reverse("gestion:cancelConsumption", args=[ch.pk])).status_code, 403)
        self.assertTrue(ConsumptionHistory.objects.exists())

    def test_profile_renders_post_forms(self):
        self.order(order=[(self.bottle, 1)])
        response = self.c.get(reverse("users:profile", args=[self.client_user.pk]))
        self.assertEqual(response.context["consumptions_pie"]["slices"][0]["label"], self.bottle.name)
        self.assertContains(response, 'method="post" action="%s"' % reverse("gestion:cancelConsumption", args=[ConsumptionHistory.objects.get().pk]))

    def test_deactivating_an_account_asks_for_confirmation(self):
        give_perms(self.barman, "auth.change_user")
        response = self.c.get(reverse("users:profile", args=[self.client_user.pk]))
        self.assertContains(response, "return confirm('Désactiver le compte de client ?")
        self.assertContains(response, 'class="profile-balance"')


class SalesStatsTests(CoopeTestCase):

    def setUp(self):
        super().setUp()
        give_perms(self.barman, "gestion.view_consumptionhistory")
        self.url = reverse("gestion:salesStats")

    def sell_at(self, product, quantity, when, pm=None):
        ch = ConsumptionHistory.objects.create(customer=self.client_user, quantity=quantity, paymentMethod=pm or self.account,
                                               product=product, amount=product.amount * quantity, coopeman=self.barman)
        ConsumptionHistory.objects.filter(pk=ch.pk).update(date=when)

    def local(self, *args):
        return timezone.make_aware(datetime(*args))

    def test_requires_permission(self):
        other = User.objects.create_user("other", password="other")
        c = Client()
        c.force_login(other)
        self.assertEqual(c.get(self.url).status_code, 403)

    def test_today_by_default_counts_products_and_menus(self):
        self.order(order=[(self.soft, 3)])
        self.order(order=[(self.bottle, 1)], menus=[(self.menu, 2)])
        response = self.c.get(self.url)
        self.assertEqual(response.status_code, 200)
        stats = response.context["stats"]
        self.assertEqual(stats["granularity"], "hour")
        self.assertEqual(len(stats["buckets"]), 24)
        rows = {r["product"].name: r for r in stats["rows"]}
        self.assertEqual(rows["Coca"]["total"], 3)
        self.assertEqual((rows["Duvel"]["direct"], rows["Duvel"]["in_menus"], rows["Duvel"]["total"]), (1, 2, 3))
        self.assertEqual(rows["Pinte Kwak"]["in_menus"], 2)
        self.assertEqual(stats["totals"]["total"], 8)
        self.assertEqual(stats["totals"]["amount"], Decimal("5.50"))
        self.assertEqual(sum(stats["totals"]["series"]), 8)
        pie = response.context["pie"]
        self.assertEqual(pie["total"], 8)
        self.assertEqual({s["label"]: s["value"] for s in pie["slices"]}, {"Coca": 3, "Duvel": 3, "Pinte Kwak": 2})
        self.assertEqual(sum(p["total"] for p in response.context["periods"]), 8)
        self.assertContains(response, 'id="sales-pie"')

    def test_filters_dates_days_and_local_time(self):
        # 23:30 local on the 3rd is 22:30 UTC: it must count for the 3rd, not the 4th
        self.sell_at(self.soft, 2, self.local(2026, 12, 3, 23, 30))
        self.sell_at(self.soft, 5, self.local(2026, 12, 4, 0, 30))
        self.sell_at(self.soft, 7, self.local(2026, 12, 6, 12, 0))
        response = self.c.get(self.url, {"begin": "2026-12-03", "end": "2026-12-05", "granularity": "day"})
        stats = response.context["stats"]
        self.assertEqual([label for _, label in stats["buckets"]], ["jeu. 03/12", "ven. 04/12", "sam. 05/12"])
        self.assertEqual(stats["rows"][0]["series"], [2, 5, 0])

    def test_product_category_and_payment_filters(self):
        today = timezone.localtime().replace(hour=10, minute=0)
        self.sell_at(self.soft, 1, today, pm=self.cash)
        self.sell_at(self.bottle, 4, today)
        params = {"begin": today.date().isoformat(), "end": today.date().isoformat(), "granularity": "auto"}
        stats = self.c.get(self.url, dict(params, products=[self.soft.pk])).context["stats"]
        self.assertEqual([r["product"] for r in stats["rows"]], [self.soft])
        stats = self.c.get(self.url, dict(params, payment_method=self.account.pk)).context["stats"]
        self.assertEqual([r["product"] for r in stats["rows"]], [self.bottle])
        other = Category.objects.create(name="Catégorie vide", order=2)
        stats = self.c.get(self.url, dict(params, category=other.pk)).context["stats"]
        self.assertEqual(stats["rows"], [])

    def test_zero_quantity_lines_are_ignored(self):
        # the 2019 order view stored lines of quantity 0: they must not show up as a product sold 0 times
        now = timezone.localtime().replace(hour=10, minute=0)
        self.sell_at(self.soft, 0, now)
        self.sell_at(self.bottle, 1, now)
        today = now.date().isoformat()
        stats = self.c.get(self.url, {"begin": today, "end": today, "granularity": "day"}).context["stats"]
        self.assertEqual([r["product"] for r in stats["rows"]], [self.bottle])

    def test_menus_excluded_when_unchecked(self):
        self.order(menus=[(self.menu, 1)])
        today = timezone.localdate().isoformat()
        stats = self.c.get(self.url, {"begin": today, "end": today, "granularity": "day"}).context["stats"]
        self.assertEqual(stats["rows"], [])

    def test_week_and_month_buckets(self):
        self.sell_at(self.soft, 1, self.local(2026, 1, 31, 12, 0))
        self.sell_at(self.soft, 2, self.local(2026, 2, 1, 12, 0))
        stats = self.c.get(self.url, {"begin": "2026-01-01", "end": "2026-02-28", "granularity": "month"}).context["stats"]
        self.assertEqual(stats["rows"][0]["series"], [1, 2])
        stats = self.c.get(self.url, {"begin": "2026-01-28", "end": "2026-02-03", "granularity": "week"}).context["stats"]
        self.assertEqual(stats["rows"][0]["series"], [3, 0])

    def test_invalid_ranges(self):
        response = self.c.get(self.url, {"begin": "2026-12-05", "end": "2026-12-01", "granularity": "day"})
        self.assertIsNone(response.context["stats"])
        response = self.c.get(self.url, {"begin": "2020-01-01", "end": "2026-12-01", "granularity": "hour"})
        self.assertIsNone(response.context["stats"])
        self.assertIn("regroupement plus large", response.context["error"])

    def test_csv_export(self):
        self.order(order=[(self.soft, 3)])
        today = timezone.localdate().isoformat()
        response = self.c.get(self.url, {"begin": today, "end": today, "granularity": "day", "export": "csv"})
        self.assertEqual(response["Content-Type"], "text/csv; charset=utf-8")
        lines = response.content.decode("utf-8-sig").strip().splitlines()
        self.assertEqual(lines[0], "Période;Coca;Total")
        self.assertTrue(lines[1].endswith(";3;3"))


class BestSellersTests(CoopeTestCase):

    def sell(self, product, quantity, days_ago=1):
        ch = ConsumptionHistory.objects.create(customer=self.client_user, coopeman=self.barman, paymentMethod=self.account,
                                               product=product, quantity=quantity, amount=product.amount * quantity)
        ConsumptionHistory.objects.filter(pk=ch.pk).update(date=timezone.now() - timedelta(days=days_ago))

    def test_most_sold_first_over_the_last_month(self):
        self.sell(self.soft, 2)
        self.sell(self.bottle, 5)
        self.sell(self.pinte, 3)
        self.sell(self.demi, 1)
        self.sell(self.soft, 50, days_ago=60)  # older sales do not count when the month has enough
        self.assertEqual(best_selling_products(), [self.bottle, self.pinte, self.soft, self.demi])

    def test_inactive_and_hidden_products_are_excluded(self):
        hidden = Category.objects.create(name="Cachée", order=0)
        secret = Product.objects.create(name="Secret", amount=Decimal("1"), category=hidden)
        for product in (self.bottle, self.soft, self.pinte, self.demi, secret):
            self.sell(product, 10 if product == secret else 1)
        self.demi.is_active = False
        self.demi.save()
        result = best_selling_products()
        self.assertNotIn(secret, result)
        self.assertNotIn(self.demi, result)

    def test_falls_back_to_a_longer_period_after_holidays(self):
        self.sell(self.bottle, 1, days_ago=50)
        self.sell(self.soft, 2, days_ago=50)
        self.sell(self.pinte, 3, days_ago=50)
        self.sell(self.demi, 4, days_ago=50)
        self.assertEqual(best_selling_products(), [self.demi, self.pinte, self.soft, self.bottle])

    def test_section_is_first_in_the_cash_register(self):
        self.sell(self.pinte, 3)
        html = self.c.get(reverse("gestion:manage")).content.decode()
        self.assertIn("Les plus vendus", html)
        self.assertLess(html.index('id="pos-best-sellers"'), html.index("<h3>Bières</h3>"))

    def test_no_section_without_sales(self):
        self.assertNotContains(self.c.get(reverse("gestion:manage")), "pos-best-sellers")

    def test_cotisations_come_right_after_best_sellers(self):
        self.sell(self.pinte, 3)
        html = self.c.get(reverse("gestion:manage")).content.decode()
        self.assertLess(html.index('id="pos-best-sellers"'), html.index('id="pos-cotisations"'))
        self.assertLess(html.index('id="pos-cotisations"'), html.index("<h3>Bières</h3>"))

    def test_cotisations_first_without_sales(self):
        html = self.c.get(reverse("gestion:manage")).content.decode()
        self.assertEqual(html.count('id="pos-cotisations"'), 1)
        self.assertLess(html.index('id="pos-cotisations"'), html.index("<h3>Bières</h3>"))

    def test_cart_bar_has_validate_button_and_detail_toggle(self):
        response = self.c.get(reverse("gestion:manage"))
        self.assertContains(response, 'id="cart-validate"')
        self.assertContains(response, 'id="cart-toggle"')
        self.assertNotContains(response, "> Commande<")
