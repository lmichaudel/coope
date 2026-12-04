import json
import shutil
from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import Permission, User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from gestion.models import (
    Category, Consumption, ConsumptionHistory, Keg, KegHistory, Menu, MenuHistory, Product,
)
from preferences.models import Cotisation, GeneralPreferences, PaymentMethod, PriceProfile


def give_perms(user, *codes):
    for code in codes:
        app_label, codename = code.split(".")
        user.user_permissions.add(Permission.objects.get(content_type__app_label=app_label, codename=codename))


class CoopeTestCase(TestCase):
    """
    Small catalog: one bottle, one soft, one keg (pinte/demi/galopin) and a menu.
    """

    def setUp(self):
        GeneralPreferences.objects.create(pk=1)
        self.account = PaymentMethod.objects.create(name="Compte", affect_balance=True, is_usable_in_reload=False)
        self.cash = PaymentMethod.objects.create(name="Espèces")
        self.lydia = PaymentMethod.objects.create(name="Lydia")
        self.cotisation = Cotisation.objects.create(amount=Decimal("5"), duration=365)
        cat = Category.objects.create(name="Bières", order=1)
        self.bottle = Product.objects.create(name="Duvel", amount=Decimal("2.50"), category=cat, stock=10, volume=33, deg=Decimal("8.5"))
        self.soft = Product.objects.create(name="Coca", amount=Decimal("1.00"), category=cat, stock=10, adherentRequired=False)
        self.pinte = Product.objects.create(name="Pinte Kwak", amount=Decimal("3.20"), category=cat, use_stocks=False, volume=50, deg=Decimal("8"), draft_category=Product.DRAFT_PINTE)
        self.demi = Product.objects.create(name="Demi Kwak", amount=Decimal("1.60"), category=cat, use_stocks=False, volume=25, deg=Decimal("8"), draft_category=Product.DRAFT_DEMI)
        self.galopin = Product.objects.create(name="Galopin Kwak", amount=Decimal("0.80"), category=cat, use_stocks=False, volume=13, deg=Decimal("8"), draft_category=Product.DRAFT_GALOPIN)
        self.keg = Keg.objects.create(name="Fût Kwak", amount=Decimal("90"), pinte=self.pinte, demi=self.demi, galopin=self.galopin, is_active=True)
        self.keg_history = KegHistory.objects.create(keg=self.keg)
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
            "listPintes": "[]",
            "amount": "0",
        }
        return (client or self.c).post(reverse("gestion:order"), data).content.decode()

    def profile(self, user=None):
        return User.objects.get(pk=(user or self.client_user).pk).profile


class OrderTests(CoopeTestCase):

    def test_product_order(self):
        self.assertEqual(self.order(order=[(self.bottle, 2)]), "La commande a bien été effectuée")
        self.assertEqual(self.profile().balance, Decimal("45.00"))
        self.bottle.refresh_from_db()
        self.assertEqual(self.bottle.stock, 8)
        self.assertEqual(Consumption.objects.get(product=self.bottle).quantity, 2)

    def test_menu_is_charged_at_menu_price(self):
        self.assertEqual(self.order(order=[(self.soft, 1)], menus=[(self.menu, 2)]), "La commande a bien été effectuée")
        # 1 soft + 2 menus at 3.00 (not the price of the soft or of the articles)
        self.assertEqual(self.profile().balance, Decimal("43.00"))
        self.assertEqual(MenuHistory.objects.get().amount, Decimal("6.00"))
        self.keg_history.refresh_from_db()
        self.assertEqual(self.keg_history.quantitySold, Decimal("1.00"))
        self.assertEqual(self.keg_history.amountSold, Decimal("6.40"))
        self.assertEqual(Consumption.objects.get(product=self.pinte).quantity, 2)

    def test_menu_alone(self):
        self.assertEqual(self.order(menus=[(self.menu, 1)]), "La commande a bien été effectuée")
        self.assertEqual(self.profile().balance, Decimal("47.00"))

    def test_draft_updates_keg_history(self):
        self.order(order=[(self.pinte, 1), (self.demi, 1), (self.galopin, 2)])
        self.keg_history.refresh_from_db()
        self.assertEqual(self.keg_history.quantitySold, Decimal("1.00"))
        self.assertEqual(self.keg_history.amountSold, Decimal("6.40"))

    def test_negative_quantity_is_refused(self):
        self.assertIn("Quantité invalide", self.order(order=[(self.bottle, -3)]))
        self.assertEqual(self.profile().balance, Decimal("50"))

    def test_insufficient_balance_rolls_back(self):
        self.assertIn("Solde insuffisant", self.order(order=[(self.bottle, 3), (self.pinte, 20)]))
        self.assertEqual(self.profile().balance, Decimal("50"))
        self.bottle.refresh_from_db()
        self.assertEqual(self.bottle.stock, 10)
        self.assertFalse(ConsumptionHistory.objects.exists())

    def test_adherent_required(self):
        self.client_user.profile.cotisationEnd = None
        self.client_user.save()
        self.assertIn("N'est pas adhérent", self.order(order=[(self.bottle, 1)]))
        self.assertEqual(self.order(pm=self.cash, order=[(self.soft, 1)]), "La commande a bien été effectuée")

    def test_reload_only(self):
        self.assertEqual(self.order(pm=self.cash, reloads=[{"value": 10, "quantity": 1, "payment_method": self.cash.pk}]), "La commande a bien été effectuée")
        self.assertEqual(self.profile().balance, Decimal("60"))

    def test_inactive_payment_method(self):
        self.cash.is_active = False
        self.cash.save()
        self.assertIn("Moyen de paiement invalide", self.order(pm=self.cash, order=[(self.soft, 1)]))

    def test_csrf_is_enforced(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.barman)
        self.assertEqual(client.post(reverse("gestion:order"), {}).status_code, 403)


class CancelTests(CoopeTestCase):

    def test_cancel_galopin_decreases_keg_history(self):
        self.order(order=[(self.galopin, 2)])
        ch = ConsumptionHistory.objects.get()
        self.c.post(reverse("gestion:cancelConsumption", args=[ch.pk]))
        self.keg_history.refresh_from_db()
        self.assertEqual(self.keg_history.quantitySold, Decimal("0"))
        self.assertEqual(self.keg_history.amountSold, Decimal("0"))
        self.assertEqual(self.profile().balance, Decimal("50"))
        self.assertEqual(self.profile().alcohol, Decimal("0"))

    def test_cancel_after_keg_closed_targets_the_right_history(self):
        self.order(order=[(self.pinte, 1)])
        ch = ConsumptionHistory.objects.get()
        # close and reopen the keg
        self.keg_history.refresh_from_db()
        self.assertEqual(self.keg_history.quantitySold, Decimal("0.50"))
        self.keg_history.isCurrentKegHistory = False
        self.keg_history.closingDate = timezone.now()
        self.keg_history.save()
        new_history = KegHistory.objects.create(keg=self.keg)
        self.c.post(reverse("gestion:cancelConsumption", args=[ch.pk]))
        self.keg_history.refresh_from_db()
        new_history.refresh_from_db()
        self.assertEqual(self.keg_history.quantitySold, Decimal("0"))
        self.assertEqual(new_history.quantitySold, Decimal("0"))

    def test_cancel_menu(self):
        self.order(menus=[(self.menu, 1)])
        mh = MenuHistory.objects.get()
        response = self.c.post(reverse("gestion:cancelMenu", args=[mh.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertFalse(MenuHistory.objects.exists())
        self.assertEqual(self.profile().balance, Decimal("50"))
        self.assertEqual(self.profile().alcohol, Decimal("0"))
        self.bottle.refresh_from_db()
        self.assertEqual(self.bottle.stock, 10)
        self.assertEqual(Consumption.objects.get(product=self.bottle).quantity, 0)
        self.keg_history.refresh_from_db()
        self.assertEqual(self.keg_history.quantitySold, Decimal("0"))


class KegAndProductTests(CoopeTestCase):

    def test_add_keg_creates_a_real_galopin(self):
        PriceProfile.objects.create(name="P", a=Decimal("0.2"), b=Decimal("0.4"), c=Decimal("1"), alpha=Decimal("5"), use_for_draft=True)
        admin = User.objects.create_superuser("admin", password="admin")
        c = Client()
        c.force_login(admin)
        c.post(reverse("gestion:addKeg"), {
            "name": "Fût Chouffe", "stockHold": 1, "amount": "90", "capacity": 30, "deg": "8",
            "category": Category.objects.first().pk, "create_galopin": "on",
        })
        keg = Keg.objects.get(name="Fût Chouffe")
        self.assertEqual(keg.galopin.draft_category, Product.DRAFT_GALOPIN)

    def test_get_product_counts_pints(self):
        data = self.c.get(reverse("gestion:getProduct", args=[self.pinte.pk])).json()
        self.assertEqual(data["nb_pintes"], 1)
        self.assertEqual(data["amount"], 3.2)

    def test_home_redirects_barman_to_manage(self):
        self.assertEqual(self.c.get(reverse("home")).url, reverse("gestion:manage"))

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

    def test_active_menus_are_displayed(self):
        response = self.c.get(reverse("gestion:manage"))
        self.assertContains(response, 'class="menu')


class PostOnlyTests(CoopeTestCase):
    """
    Destructive actions must not be triggered by a simple link (GET).
    """
    URLS = [
        ("gestion:cancelReload", 1), ("gestion:cancelConsumption", 1), ("gestion:cancelMenu", 1),
        ("gestion:switchActivate", 1), ("gestion:switchActivateMenu", 1), ("gestion:openDirectKeg", 1),
        ("gestion:closeDirectKeg", 1), ("gestion:release", 1), ("gestion:updateStock", 1),
        ("users:deleteGroup", 1), ("users:removeRight", 1, 1), ("users:removeUser", 1, 1),
        ("users:removeAdmin", 1), ("users:removeSuperuser", 1), ("users:deleteCotisationHistory", 1),
        ("users:switchActivateUser", 1), ("users:deleteSchool", 1),
        ("preferences:deleteCotisation", 1), ("preferences:deletePaymentMethod", 1),
        ("preferences:deletePriceProfile", 1), ("preferences:changeImprovementState", 1),
        ("preferences:deleteImprovement", 1),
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
        self.assertContains(response, 'method="post" action="%s"' % reverse("gestion:cancelConsumption", args=[ConsumptionHistory.objects.get().pk]))
