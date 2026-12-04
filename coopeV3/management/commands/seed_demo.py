"""
Populate the database with fake data so the site can be tested locally.

    ./manage.py seed_demo            # on an empty database
    ./manage.py seed_demo --flush    # wipe the database first

Refuses to run when DEBUG is False (never run it on production data).
"""
import random
from datetime import timedelta
from decimal import Decimal

from django.conf import settings
from django.contrib.auth.models import Group, Permission, User
from django.core.management import call_command
from django.core.management.base import BaseCommand, CommandError
from django.db import transaction
from django.utils import timezone

from gestion.models import (
    Category, Consumption, ConsumptionHistory, Keg, KegHistory, Menu, MenuHistory,
    Pinte, Product, Refund, Reload,
)
from preferences.models import (
    Cotisation, GeneralPreferences, Improvement, PaymentMethod, PriceProfile,
)
from users.models import BanishmentHistory, CotisationHistory, School, WhiteListHistory

FIRST_NAMES = [
    "Camille", "Lucas", "Léa", "Hugo", "Manon", "Louis", "Chloé", "Gabriel", "Emma", "Arthur",
    "Inès", "Jules", "Sarah", "Nathan", "Jade", "Théo", "Lina", "Raphaël", "Zoé", "Maxime",
    "Clara", "Tom", "Alice", "Paul", "Juliette", "Antoine", "Margaux", "Victor", "Eva", "Adam",
]
LAST_NAMES = [
    "Martin", "Bernard", "Dubois", "Thomas", "Robert", "Richard", "Petit", "Durand", "Leroy",
    "Moreau", "Simon", "Laurent", "Lefebvre", "Michel", "Garcia", "David", "Bertrand", "Roux",
    "Vincent", "Fournier", "Morel", "Girard", "André", "Mercier", "Dupont", "Lambert", "Bonnet",
]

# Test accounts (local development only). Passwords are intentionally trivial.
DEMO_ACCOUNTS = [
    # username, password, first, last, role
    ("admin", "admin", "Ada", "Admin", "superuser"),
    ("bureau", "bureau", "Bérénice", "Bureau", "bureau"),
    ("barman", "barman", "Bob", "Barman", "barman"),
    ("membre", "membre", "Marie", "Membre", "member"),
    ("nonadherent", "nonadherent", "Nino", "Nonadhérent", "non_member"),
    ("banni", "banni", "Bruno", "Banni", "banned"),
]

BARMAN_PERMS = [
    "gestion.add_consumptionhistory", "gestion.add_reload", "gestion.add_refund",
    "gestion.delete_consumptionhistory", "gestion.delete_menuhistory", "gestion.delete_reload",
    "gestion.view_product", "gestion.view_keg", "gestion.view_menu", "gestion.view_category",
    "gestion.open_keg", "gestion.close_keg", "gestion.view_keghistory",
    "gestion.add_pinte", "gestion.change_pinte", "gestion.view_pinte",
    "auth.view_user", "auth.add_user",
    "users.add_cotisationhistory", "users.add_whitelisthistory",
    "preferences.view_cotisation",
]
BUREAU_EXTRA_PERMS = [
    "gestion.add_product", "gestion.change_product", "gestion.add_keg", "gestion.change_keg",
    "gestion.add_menu", "gestion.change_menu", "gestion.add_category", "gestion.change_category",
    "auth.change_user", "auth.view_group", "auth.add_group", "auth.change_group",
    "users.delete_cotisationhistory", "users.add_banishmenthistory", "users.can_generate_invoices",
    "preferences.change_generalpreferences", "preferences.add_cotisation",
    "preferences.change_cotisation", "preferences.view_paymentmethod",
    "preferences.add_paymentmethod", "preferences.change_paymentmethod",
    "preferences.view_priceprofile", "preferences.add_priceprofile",
    "preferences.change_priceprofile", "preferences.can_divide",
    "preferences.view_improvement", "preferences.change_improvement",
]


def perms(codes):
    result = []
    for code in codes:
        app_label, codename = code.split(".")
        result.append(Permission.objects.get(content_type__app_label=app_label, codename=codename))
    return result


class Command(BaseCommand):
    help = "Populate the database with fake data for local testing (DEBUG only)."

    def add_arguments(self, parser):
        parser.add_argument("--flush", action="store_true", help="Wipe the database before seeding.")
        parser.add_argument("--users", type=int, default=40, help="Number of random members (default 40).")
        parser.add_argument("--seed", type=int, default=42, help="Random seed (default 42).")

    def handle(self, *args, **options):
        if not settings.DEBUG:
            raise CommandError("seed_demo ne tourne qu'avec DEBUG=True.")
        if options["flush"]:
            call_command("flush", interactive=False, verbosity=0)
        elif User.objects.exists():
            raise CommandError("La base n'est pas vide. Relancez avec --flush pour la réinitialiser.")

        random.seed(options["seed"])
        self.now = timezone.now()
        with transaction.atomic():
            self.seed_preferences()
            self.seed_payment_methods()
            self.seed_catalog()
            self.seed_users(options["users"])
            self.seed_history()
            self.seed_pintes()
            self.seed_improvements()

        self.stdout.write(self.style.SUCCESS("Base de démo prête. Comptes de test :"))
        for username, password, _, _, role in DEMO_ACCOUNTS:
            self.stdout.write("  {:<12} / {:<12} ({})".format(username, password, role))

    # ------------------------------------------------------------------ prefs

    def seed_preferences(self):
        GeneralPreferences.objects.update_or_create(pk=1, defaults=dict(
            is_active=True,
            active_message="Le site est en maintenance, revenez plus tard.",
            global_message="Bienvenue à la Coopé (version de démo) !\n"
                           "Ceci est une base de test, rien n'est réel.\n"
                           "L'abus d'alcool est dangereux pour la santé.",
            president="Ada Admin",
            treasurer="Bérénice Bureau",
            secretary="Bob Barman",
            phoenixTM_responsible="Phénix Responsable",
            use_pinte_monitoring=True,
            lost_pintes_allowed=3,
            floating_buttons=False,
            home_text="Environnement de démonstration local de CoopeV3.",
            automatic_logout_time=0,
        ))
        self.cotisation_year = Cotisation.objects.create(amount=Decimal("5.00"), duration=365, amount_ptm=Decimal("1.00"))
        self.cotisation_semester = Cotisation.objects.create(amount=Decimal("3.00"), duration=180, amount_ptm=Decimal("0.50"))
        PriceProfile.objects.create(name="Pressions", a=Decimal("0.20"), b=Decimal("0.40"), c=Decimal("1.00"), alpha=Decimal("5.00"), use_for_draft=True)
        PriceProfile.objects.create(name="Bouteilles", a=Decimal("0.25"), b=Decimal("0.50"), c=Decimal("1.00"), alpha=Decimal("3.00"))
        self.schools = [School.objects.create(name=n) for n in ["CentraleSupélec", "Georgia Tech Lorraine", "ENIM", "Arts et Métiers", "Autre"]]

    def seed_payment_methods(self):
        # "Espèces", "Lydia" and "Chèque" names are required by gestion.views.gen_releve
        self.pm_account = PaymentMethod.objects.create(name="Compte", icon="wallet", affect_balance=True, is_usable_in_reload=False)
        self.pm_cash = PaymentMethod.objects.create(name="Espèces", icon="euro-sign")
        self.pm_lydia = PaymentMethod.objects.create(name="Lydia", icon="mobile-alt")
        self.pm_cheque = PaymentMethod.objects.create(name="Chèque", icon="money-check", is_usable_in_reload=True)
        self.pm_card = PaymentMethod.objects.create(name="CB", icon="credit-card", is_usable_in_cotisation=False)

    # ---------------------------------------------------------------- catalog

    def product(self, name, amount, category, **kw):
        defaults = dict(stock=random.randint(10, 80), volume=0, deg=Decimal("0"), adherentRequired=True)
        defaults.update(kw)
        return Product.objects.create(name=name, amount=Decimal(amount), category=category, **defaults)

    def seed_catalog(self):
        draft = Category.objects.create(name="Pressions", order=1)
        bottles = Category.objects.create(name="Bouteilles", order=2)
        softs = Category.objects.create(name="Softs", order=3)
        food = Category.objects.create(name="Bouffe", order=4)
        Category.objects.create(name="Hors bar", order=0)

        self.bottles = [
            self.product("Chimay Bleue", "2.80", bottles, volume=33, deg=Decimal("9.0")),
            self.product("Duvel", "2.50", bottles, volume=33, deg=Decimal("8.5")),
            self.product("Karmeliet", "2.60", bottles, volume=33, deg=Decimal("8.4")),
            self.product("Orval", "3.00", bottles, volume=33, deg=Decimal("6.2"), stock=2),
        ]
        self.softs = [
            self.product("Coca", "1.00", softs, volume=33, adherentRequired=False),
            self.product("Ice Tea", "1.00", softs, volume=33, adherentRequired=False),
            self.product("Eau", "0.50", softs, volume=50, adherentRequired=False, use_stocks=False),
        ]
        self.food = [
            self.product("Croque-monsieur", "1.50", food, adherentRequired=False, needQuantityButton=True),
            self.product("Chips", "0.80", food, adherentRequired=False, needQuantityButton=True),
            self.product("Bonbons", "0.10", food, adherentRequired=False, needQuantityButton=True, showingMultiplier=10),
        ]

        self.kegs = []
        for name, price, deg, active, galopin in [
            ("Kwak", "95.00", "8.4", True, True),
            ("Grimbergen", "80.00", "6.7", True, False),
            ("Cuvée des Trolls", "100.00", "7.0", False, False),
        ]:
            pinte = self.product("Pinte " + name, "3.20", draft, volume=50, deg=Decimal(deg), use_stocks=False,
                                 draft_category=Product.DRAFT_PINTE, is_active=active)
            demi = self.product("Demi " + name, "1.60", draft, volume=25, deg=Decimal(deg), use_stocks=False,
                                draft_category=Product.DRAFT_DEMI, is_active=active)
            gal = None
            if galopin:
                gal = self.product("Galopin " + name, "0.80", draft, volume=13, deg=Decimal(deg), use_stocks=False,
                                   draft_category=Product.DRAFT_GALOPIN, is_active=active)
            keg = Keg.objects.create(name="Fût " + name, stockHold=random.randint(1, 3), amount=Decimal(price),
                                     capacity=30, pinte=pinte, demi=demi, galopin=gal, is_active=active, deg=Decimal(deg))
            if active:
                # a closed previous keg, and the current one
                KegHistory.objects.create(keg=keg, quantitySold=Decimal("29.50"), amountSold=Decimal("188.80"),
                                          closingDate=self.now - timedelta(days=10), isCurrentKegHistory=False)
                KegHistory.objects.create(keg=keg)
                self.kegs.append(keg)

        menu = Menu.objects.create(name="Menu Croque + Soft", amount=Decimal("2.20"), is_active=True)
        menu.articles.set([self.food[0], self.softs[0]])
        self.menus = [menu]

    # ------------------------------------------------------------------ users

    def add_cotisation(self, user, cotisation, coopeman, start):
        end = start + timedelta(days=cotisation.duration)
        ch = CotisationHistory.objects.create(
            user=user, amount=cotisation.amount, duration=cotisation.duration, endDate=end,
            paymentMethod=self.pm_cash, cotisation=cotisation, coopeman=coopeman, amount_ptm=cotisation.amount_ptm,
        )
        CotisationHistory.objects.filter(pk=ch.pk).update(paymentDate=start)
        user.profile.cotisationEnd = end
        user.profile.direct_debit += cotisation.amount
        user.save()

    def seed_users(self, nb_random):
        barman_group = Group.objects.create(name="Barmen")
        barman_group.permissions.set(perms(BARMAN_PERMS))
        bureau_group = Group.objects.create(name="Bureau")
        bureau_group.permissions.set(perms(BARMAN_PERMS + BUREAU_EXTRA_PERMS))

        self.accounts = {}
        for username, password, first, last, role in DEMO_ACCOUNTS:
            user = User.objects.create_user(username, username + "@coope.test", password, first_name=first, last_name=last)
            if role == "superuser":
                user.is_staff = user.is_superuser = True
            elif role == "bureau":
                user.is_staff = True
                user.groups.add(bureau_group)
            elif role == "barman":
                user.groups.add(barman_group)
            user.profile.school = random.choice(self.schools)
            user.save()
            self.accounts[username] = user

        admin = self.accounts["admin"]
        for username in ["admin", "bureau", "barman", "membre", "banni"]:
            self.add_cotisation(self.accounts[username], self.cotisation_year, admin, self.now - timedelta(days=30))
        BanishmentHistory.objects.create(user=self.accounts["banni"], end_date=self.now + timedelta(days=30),
                                         coopeman=admin, reason="Démo : a renversé une pinte sur le serveur")

        self.members = [self.accounts[u] for u in ["admin", "bureau", "barman", "membre"]]
        used = set()
        for _ in range(nb_random):
            first, last = random.choice(FIRST_NAMES), random.choice(LAST_NAMES)
            base = (first[0] + last).lower().replace("é", "e").replace("è", "e")
            username, i = base, 1
            while username in used:
                i += 1
                username = base + str(i)
            used.add(username)
            user = User.objects.create_user(username, username + "@coope.test", "password", first_name=first, last_name=last)
            user.profile.school = random.choice(self.schools)
            user.save()
            roll = random.random()
            if roll < 0.75:
                start = self.now - timedelta(days=random.randint(0, 300))
                self.add_cotisation(user, random.choice([self.cotisation_year, self.cotisation_semester]), admin, start)
            elif roll < 0.85:
                WhiteListHistory.objects.create(user=user, endDate=self.now + timedelta(days=15), duration=15,
                                                coopeman=admin, reason="Démo : accès gracieux")
                user.profile.cotisationEnd = self.now + timedelta(days=15)
                user.save()
            self.members.append(user)

    # ---------------------------------------------------------------- history

    def at(self, days_ago):
        return self.now - timedelta(days=days_ago, hours=random.randint(0, 5), minutes=random.randint(0, 59))

    def reload(self, user, amount, pm, coopeman, date):
        r = Reload.objects.create(customer=user, amount=amount, PaymentMethod=pm, coopeman=coopeman)
        Reload.objects.filter(pk=r.pk).update(date=date)
        user.profile.credit += amount
        user.save()

    def consume(self, user, product, quantity, pm, coopeman, date):
        """Same bookkeeping as gestion.views.order for a single product."""
        amount = product.amount * quantity
        if pm.affect_balance and user.profile.balance < amount:
            return
        ch = ConsumptionHistory.objects.create(customer=user, quantity=quantity, paymentMethod=pm, product=product,
                                               amount=amount, coopeman=coopeman)
        ConsumptionHistory.objects.filter(pk=ch.pk).update(date=date)
        consumption, _ = Consumption.objects.get_or_create(customer=user, product=product)
        consumption.quantity += quantity
        consumption.save()
        if product.use_stocks:
            product.stock = max(0, product.stock - quantity)
            product.save()
        liters = {Product.DRAFT_PINTE: "0.5", Product.DRAFT_DEMI: "0.25", Product.DRAFT_GALOPIN: "0.125"}.get(product.draft_category)
        if liters:
            kh = KegHistory.objects.get(isCurrentKegHistory=True, keg__in=Keg.objects.filter(
                **{{Product.DRAFT_PINTE: "pinte", Product.DRAFT_DEMI: "demi", Product.DRAFT_GALOPIN: "galopin"}[product.draft_category]: product}))
            kh.quantitySold += Decimal(liters) * quantity
            kh.amountSold += amount
            kh.save()
        user.profile.alcohol += Decimal(quantity * float(product.deg) * product.volume * 0.79 / 10 / 1000)
        if pm.affect_balance:
            user.profile.debit += amount
        else:
            user.profile.direct_debit += amount
        user.save()

    def seed_history(self):
        barman, admin = self.accounts["barman"], self.accounts["admin"]
        sellable = self.bottles + self.softs + self.food
        for keg in self.kegs:
            sellable += [p for p in (keg.pinte, keg.demi, keg.galopin) if p]
        for user in self.members:
            for _ in range(random.randint(1, 4)):
                self.reload(user, Decimal(random.choice([5, 10, 10, 20, 50])), random.choice([self.pm_cash, self.pm_lydia, self.pm_cheque]),
                            random.choice([barman, admin]), self.at(random.randint(1, 120)))
            for _ in range(random.randint(0, 25)):
                product = random.choice(sellable)
                if product.adherentRequired and not user.profile.is_adherent:
                    continue
                pm = self.pm_account if random.random() < 0.8 else self.pm_cash
                self.consume(user, product, random.randint(1, 2), pm, barman, self.at(random.randint(0, 100)))
        # one big drinker for the wall of fame / ranking
        star = self.accounts["membre"]
        self.reload(star, Decimal("1500"), self.pm_lydia, admin, self.at(200))
        for _ in range(80):
            self.consume(star, random.choice(self.bottles + [self.kegs[0].pinte]), 5, self.pm_account, barman, self.at(random.randint(0, 180)))
        mh = MenuHistory.objects.create(customer=star, quantity=1, paymentMethod=self.pm_cash, menu=self.menus[0],
                                        amount=self.menus[0].amount, coopeman=barman)
        star.profile.direct_debit += mh.amount
        star.save()
        Refund.objects.create(customer=star, amount=Decimal("5"), coopeman=admin)
        star.profile.credit -= Decimal("5")
        star.save()
        # restock after the fake history (Orval stays low to test the stock error)
        for product in Product.objects.filter(use_stocks=True):
            product.stock = 2 if product.name == "Orval" else random.randint(20, 60)
            product.save()

    def seed_pintes(self):
        for i in range(30):
            owner = random.choice(self.members) if i < 6 else None
            Pinte.objects.create(current_owner=owner, previous_owner=owner)

    def seed_improvements(self):
        Improvement.objects.create(title="Le bouton annuler ne marche pas", mode=Improvement.BUG,
                                   description="Démo : rapport de bug.", coopeman=self.accounts["barman"])
        Improvement.objects.create(title="Mode sombre", mode=Improvement.NEWFEATURE,
                                   description="Démo : nouvelle fonctionnalité.", coopeman=self.accounts["membre"], seen=True)
