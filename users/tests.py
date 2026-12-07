from datetime import timedelta
from decimal import Decimal

from django.contrib.auth.models import User
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from gestion.tests import CoopeTestCase, give_perms
from preferences.models import GeneralPreferences
from users.models import CotisationHistory, School


class UsersTests(CoopeTestCase):

    def test_export_csv_requires_login(self):
        response = Client().post(reverse("users:exportCSV"), {"query_type": "all", "fields": ["username"]})
        self.assertNotEqual(response.status_code, 200)

    def test_export_csv_keeps_columns_aligned(self):
        response = self.c.post(reverse("users:exportCSV"), {"query_type": "all", "fields": ["username", "school", "email"]})
        lines = response.content.decode().strip().splitlines()
        self.assertTrue(all(len(line.split(",")) == 4 for line in lines))

    def test_member_can_change_own_password(self):
        c = Client()
        c.force_login(self.client_user)
        c.post(reverse("users:editPassword", args=[self.client_user.pk]), {"password": "client", "password1": "nouveau-mdp-42", "password2": "nouveau-mdp-42"})
        self.assertTrue(User.objects.get(pk=self.client_user.pk).check_password("nouveau-mdp-42"))
        # the member stays logged in
        self.assertEqual(c.get(reverse("users:profile", args=[self.client_user.pk])).status_code, 200)

    def test_several_accounts_without_email(self):
        School.objects.create(name="École")
        give_perms(self.barman, "auth.add_user")
        school = School.objects.get(name="École")
        for username in ("sansmail1", "sansmail2"):
            self.c.post(reverse("users:createUser"), {"username": username, "first_name": "A", "last_name": "B", "email": "", "school": school.pk})
        self.assertEqual(User.objects.filter(username__startswith="sansmail").count(), 2)

    def test_email_must_be_unique_case_insensitive(self):
        School.objects.create(name="École")
        give_perms(self.barman, "auth.add_user")
        self.client_user.email = "client@coope.test"
        self.client_user.save()
        school = School.objects.get(name="École")
        self.c.post(reverse("users:createUser"), {"username": "copie", "first_name": "A", "last_name": "B", "email": "CLIENT@coope.test", "school": school.pk})
        self.assertFalse(User.objects.filter(username="copie").exists())

    def test_cash_register_can_read_client_without_view_user(self):
        barman = User.objects.create_user("barman2", password="barman2")
        give_perms(barman, "gestion.add_consumptionhistory")
        c = Client()
        c.force_login(barman)
        data = c.get(reverse("users:getUser", args=[self.client_user.pk])).json()
        self.assertEqual(data["balance"], 50.0)

    def test_add_superuser_makes_staff(self):
        admin = User.objects.create_superuser("admin", password="admin")
        c = Client()
        c.force_login(admin)
        c.post(reverse("users:addSuperuser"), {"user": self.client_user.pk})
        user = User.objects.get(pk=self.client_user.pk)
        self.assertTrue(user.is_superuser and user.is_staff)

    def test_whitelist_after_expired_membership_starts_now(self):
        self.client_user.profile.cotisationEnd = timezone.now() - timedelta(days=100)
        self.client_user.save()
        give_perms(self.barman, "users.add_whitelisthistory")
        self.c.post(reverse("users:addWhiteListHistory", args=[self.client_user.pk]), {"duration": 10, "reason": "test"})
        self.assertTrue(self.profile().is_adherent)

    def test_cotisation_paid_in_cash_does_not_touch_the_account(self):
        give_perms(self.barman, "users.add_cotisationhistory", "users.delete_cotisationhistory")
        before = self.profile()
        self.c.post(reverse("users:addCotisationHistory", args=[self.client_user.pk]), {"cotisation": self.cotisation.pk, "paymentMethod": self.cash.pk})
        ch = CotisationHistory.objects.get()
        self.assertEqual((self.profile().debit, self.profile().balance), (before.debit, before.balance))
        self.c.post(reverse("users:deleteCotisationHistory", args=[ch.pk]))
        self.assertFalse(CotisationHistory.objects.exists())
        self.assertEqual((self.profile().debit, self.profile().balance), (before.debit, before.balance))
        self.assertFalse(hasattr(self.profile(), "direct_debit"))

    def test_login_redirects_to_next(self):
        response = Client().post(reverse("users:login") + "?next=/gestion/manage", {"username": "barman", "password": "barman"})
        self.assertEqual(response.url, "/gestion/manage")
        response = Client().post(reverse("users:login") + "?next=https://evil.example/", {"username": "barman", "password": "barman"})
        self.assertEqual(response.url, reverse("home"))

    def test_superuser_can_use_inactive_site(self):
        GeneralPreferences.objects.filter(pk=1).update(is_active=False)
        admin = User.objects.create_superuser("admin", password="admin")
        c = Client()
        c.force_login(admin)
        self.assertEqual(c.get(reverse("preferences:generalPreferences")).status_code, 200)
        self.assertEqual(self.c.get(reverse("gestion:manage")).url, reverse("preferences:inactive"))

    def test_delete_used_school_does_not_crash(self):
        school = School.objects.create(name="ENIM")
        self.client_user.profile.school = school
        self.client_user.save()
        give_perms(self.barman, "users.delete_school")
        response = self.c.post(reverse("users:deleteSchool", args=[school.pk]))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(School.objects.filter(pk=school.pk).exists())

    def test_profile_getattr_delegates_to_user(self):
        self.assertEqual(self.profile().username, "client")
        with self.assertRaises(AttributeError):
            self.profile().does_not_exist


class BoardFooterTests(CoopeTestCase):

    def test_footer_uses_inclusive_default_titles(self):
        GeneralPreferences.objects.filter(pk=1).update(president="Alex", treasurer="Sam")
        html = self.c.get(reverse("users:index")).content.decode()
        self.assertIn("<dt>Président·e</dt><dd>Alex</dd>", html)
        self.assertIn("<dt>Trésorier·ère</dt><dd>Sam</dd>", html)

    def test_board_titles_are_editable_and_empty_positions_hidden(self):
        GeneralPreferences.objects.filter(pk=1).update(
            phoenix_title="Vice-président·e", phoenixTM_responsible="Charlie", secretary_title="", secretary="")
        html = self.c.get(reverse("users:index")).content.decode()
        self.assertIn("<dt>Vice-président·e</dt><dd>Charlie</dd>", html)
        self.assertNotIn("<dt>Secrétaire</dt>", html)


class AccessDeniedTests(CoopeTestCase):

    def test_ranking_rows_are_not_links(self):
        c = Client()
        c.force_login(self.client_user)
        html = c.get(reverse("gestion:ranking")).content.decode()
        self.assertNotIn(reverse("users:profile", args=[self.barman.pk]), html)

    def test_member_without_permission_gets_403_not_login_page(self):
        # being sent to the login page while still logged in looked like being logged out
        c = Client()
        c.force_login(self.client_user)
        self.assertEqual(c.get(reverse("users:profile", args=[self.barman.pk])).status_code, 403)
        self.assertEqual(c.get(reverse("gestion:manage")).status_code, 403)
        self.assertEqual(c.get(reverse("users:superusersIndex")).status_code, 403)
        self.assertEqual(c.get(reverse("users:profile", args=[self.client_user.pk])).status_code, 200)

    def test_anonymous_still_redirected_to_login(self):
        response = Client().get(reverse("users:profile", args=[self.barman.pk]))
        self.assertRedirects(response, reverse("users:login") + "?next=" + reverse("users:profile", args=[self.barman.pk]), fetch_redirect_response=False)

    def test_login_page_has_footer(self):
        self.assertIn("site-footer", Client().get(reverse("users:login")).content.decode())
