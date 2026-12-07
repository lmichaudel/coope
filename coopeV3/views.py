import os
import subprocess
from datetime import date
from functools import lru_cache

from django.shortcuts import redirect, render, get_object_or_404
from django.urls import reverse
from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.contrib.auth.models import User, Group

from preferences.models import PaymentMethod, Cotisation
from gestion.models import ConsumptionHistory, Category, Product, Menu
from users.models import School, Profile


from .acl import active_required, admin_required

def home(request):
    """
    Entry point: bar staff land on the cash register (:func:`~gestion.views.manage`), other members on
    their profile, anonymous visitors on the login page.
    """
    if request.user.is_authenticated:
        if request.user.has_perm('gestion.add_consumptionhistory'):
            return redirect(reverse('gestion:manage'))
        if request.user.has_perm('gestion.add_reload'):
            return redirect(reverse('gestion:reload'))
        return redirect(reverse('users:profile', kwargs={'pk': request.user.pk}))
    return redirect(reverse('users:login'))

def coope_runner(request):
    """
    Just an easter egg
    """
    return render(request, "coope-runner.html")


def _git(*args):
    """
    Run a git command in the project directory and return its output, or ``None`` if git or the repository is missing.
    """
    try:
        return subprocess.run(["git", "-C", str(settings.BASE_DIR), *args], capture_output=True, text=True, check=True, timeout=5).stdout
    except (OSError, subprocess.SubprocessError):
        return None


@lru_cache(maxsize=1)
def project_info():
    """
    Contributors (``[(name, commits)]``) and date of the last update of the project. Read from git when the
    repository is available (so it is always up to date), else from ``contributors.txt``
    (``manage.py gencontributors``). Computed once per process.
    """
    contributors, last_update = [], None
    output = _git("shortlog", "-sn", "HEAD")
    if output:
        for line in output.splitlines():
            count, name = line.strip().split("\t", 1)
            contributors.append((name, int(count)))
    else:
        try:
            with open(settings.BASE_DIR / "contributors.txt", "r") as f:
                for line in f:
                    if "(" in line:
                        contributors.append((line[:line.rfind("(")].strip(), int(line[line.rfind("(") + 1:line.rfind(")")])))
        except (OSError, ValueError):
            pass
    output = _git("log", "-1", "--format=%cs")
    if output:
        try:
            last_update = date.fromisoformat(output.strip())
        except ValueError:
            pass
    return contributors, last_update


def about(request):
    """
    A page about the project
    """
    contributors, last_update = project_info()
    with open(settings.BASE_DIR / "LICENSE", "r") as f:
        license = f.readlines()
    return render(request, "about.html", {"contributors": contributors, "last_update": last_update, "license": license})

@active_required
@login_required
@admin_required
def stats(request):
    users = User.objects.all()
    adherents = [x for x in users if x.profile.is_adherent]
    transactions = ConsumptionHistory.objects.all()
    categories = Category.objects.all()
    categories_shown = Category.objects.exclude(order=0)
    products = Product.objects.all()
    active_products = Product.objects.filter(is_active=True)
    sum_positive_balance = sum([x.profile.balance for x in users if x.profile.balance > 0])
    sum_balance = sum([x.profile.balance for x in users])
    schools = School.objects.all()
    groups = Group.objects.all()
    admins = User.objects.filter(is_staff=True)
    superusers = User.objects.filter(is_superuser=True)
    menus = Menu.objects.all()
    payment_methods = PaymentMethod.objects.all()
    cotisations = Cotisation.objects.all()
    return render(request, "stats.html", {
        "users": users,
        "adherents": adherents,
        "transactions": transactions,
        "categories": categories,
        "categories_shown": categories_shown,
        "products": products,
        "active_products": active_products,
        "sum_positive_balance": sum_positive_balance,
        "sum_balance": sum_balance,
        "schools": schools,
        "groups": groups,
        "admins": admins,
        "superusers": superusers,
        "menus": menus,
        "payment_methods": payment_methods,
        "cotisations": cotisations,
    })

def wall_of_fame(request, pk):
    user = get_object_or_404(User, pk=pk)
    other_famous = Profile.objects.filter(debit__gte=1000)
    return render(request, "wall_of_fame.html", {"user": user, "other_famous": other_famous})