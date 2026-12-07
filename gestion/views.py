from django.views.decorators.http import require_POST
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.urls import reverse
from django.http import HttpResponse, Http404
from django.contrib.auth.models import User, Group
from django.contrib.auth.decorators import login_required
from django.utils import timezone
from django.http import HttpResponseRedirect, QueryDict
from django.db import transaction
from django.conf import settings
from django.db.models import Q, Sum
from django.utils.http import url_has_allowed_host_and_scheme

from datetime import datetime, timedelta

from django_tex.views import render_to_pdf
from coopeV3.charts import pie_chart
from coopeV3.acl import active_required, acl_or, admin_required, AutocompleteAccessMixin, permission_required

import csv
import json
from dal import autocomplete
from decimal import Decimal, InvalidOperation
import os

from .forms import ReloadForm, ProductForm, MenuForm, GestionForm, SearchMenuForm, SearchProductForm, GenerateReleveForm, CategoryForm, SearchCategoryForm, GenerateInvoiceForm, SalesStatsForm
from .models import Product, Menu, ConsumptionHistory, Consumption, MenuHistory, Reload, Refund, Category
from users.models import School
from preferences.models import PaymentMethod, GeneralPreferences, Cotisation, DivideHistory
from users.models import CotisationHistory
from .stats import compute_sales_stats, StatsError

BEST_SELLERS_COUNT = 10


def best_selling_products(count=BEST_SELLERS_COUNT):
    """
    Active products shown in the cash register (category displayed) that sold the most units over the
    last 30 days, most sold first. Falls back to a longer period when the bar was closed (holidays).
    """
    now = timezone.now()
    for days in (30, 90, 365):
        ranking = (ConsumptionHistory.objects
                   .filter(date__gte=now - timedelta(days=days), product__is_active=True)
                   .exclude(product__category__order=0)
                   .values("product")
                   .annotate(sold=Sum("quantity"))
                   .order_by("-sold", "product")[:count])
        ids = [row["product"] for row in ranking]
        if len(ids) >= min(count, 4):
            break
    products = Product.objects.in_bulk(ids)
    return [products[pk] for pk in ids]


@active_required
@login_required
@permission_required('gestion.add_consumptionhistory')
def manage(request):
    """
    Displays the manage view (cash register).
    """
    gp, _ = GeneralPreferences.objects.get_or_create(pk=1)
    pay_buttons = PaymentMethod.objects.filter(is_active=True)
    gestion_form = GestionForm(request.POST or None)

    def product_item(product):
        return {
            "kind": "product", "pk": product.pk, "name": product.name, "amount": product.amount,
            "adherent": product.adherentRequired,
        }

    sections = []
    best_sellers = [product_item(p) for p in best_selling_products()]
    if best_sellers:
        sections.append({"id": "pos-best-sellers", "title": "Les plus vendus", "items": best_sellers})
    for category in Category.objects.exclude(order=0).order_by('order'):
        items = [product_item(p) for p in category.active_products.order_by("name")]
        if items:
            sections.append({"id": "pos-cat-%d" % category.pk, "title": category.name, "items": items})
    menu_items = []
    for menu in Menu.objects.filter(is_active=True).prefetch_related("articles"):
        articles = list(menu.articles.all())
        menu_items.append({
            "kind": "menu", "pk": menu.pk, "name": menu.name, "amount": menu.amount,
            "adherent": any(a.adherentRequired for a in articles),
            "detail": ", ".join(a.name for a in articles),
        })
    if menu_items:
        sections.append({"id": "pos-menus", "title": "Menus", "items": menu_items})
    cotisation_items = [{
        "kind": "cotisation", "pk": c.pk, "name": "Cotisation %d jours" % c.duration, "amount": c.amount,
        "adherent": False,
    } for c in Cotisation.objects.all()]
    return render(request, "gestion/manage.html", {
        "gestion_form": gestion_form,
        "forms_media": gestion_form.media,
        "sections": sections,
        "cotisation_items": cotisation_items,
        # everything is charged to the account; an optional reload (cash, Lydia…) is added to the same order
        "account_method": pay_buttons.filter(affect_balance=True).first(),
        "reload_methods": pay_buttons.filter(is_usable_in_reload=True, affect_balance=False),
        })

class OrderError(Exception):
    """
    Business error raised while processing an order. Its message is displayed to the coopeman.
    """


def alcohol_quantity(product, quantity):
    """
    Return the quantity of alcohol (as stored in :attr:`users.models.Profile.alcohol`) contained in ``quantity`` ``product``.
    """
    return Decimal(quantity * float(product.deg) * product.volume * 0.79 / 10 / 1000).quantize(Decimal("0.01"))


def charge(user, paymentMethod, amount):
    """
    Charge ``amount`` to ``user``'s account if ``paymentMethod`` affects the balance. A payment made with
    another method (cash…) is only recorded in the histories and does not touch the profile counters.
    """
    if paymentMethod.affect_balance:
        if user.profile.balance < amount:
            raise OrderError("Solde insuffisant")
        user.profile.debit += amount


def uncharge(user, paymentMethod, amount):
    """
    Reverse :func:`charge`.
    """
    if paymentMethod.affect_balance:
        user.profile.debit -= amount


def add_consumption(user, product, quantity):
    """
    Add ``quantity`` to the total :class:`~gestion.models.Consumption` of ``user`` for ``product``.
    """
    consumption, _ = Consumption.objects.get_or_create(customer=user, product=product)
    consumption.quantity += quantity
    consumption.save()


def remove_consumption(user, product, quantity):
    """
    Reverse :func:`add_consumption`.
    """
    consumption = Consumption.objects.filter(customer=user, product=product).first()
    if consumption:
        consumption.quantity = max(0, consumption.quantity - quantity)
        consumption.save()


def parse_quantity(value):
    """
    Return ``value`` as a non negative integer quantity.
    """
    try:
        quantity = int(value)
    except (TypeError, ValueError):
        raise OrderError("Quantité invalide")
    if quantity < 0:
        raise OrderError("Quantité invalide")
    return quantity


def get_line_object(model, line, key="pk"):
    """
    Return the ``model`` instance whose primary key is ``line[key]`` (a line of the posted order).
    """
    if not isinstance(line, dict):
        raise OrderError("Erreur du post.")
    try:
        pk = int(line[key])
    except (KeyError, TypeError, ValueError):
        raise OrderError("Erreur du post.")
    return get_object_or_404(model, pk=pk)


@active_required
@login_required
@permission_required('gestion.add_consumptionhistory')
def order(request):
    """
    Processes the given order. The order is passed through POST.
    """
    try:
        with transaction.atomic():
            for key in ("user", "paymentMethod", "order", "menus", "cotisations", "reloads"):
                if key not in request.POST:
                    raise OrderError("Erreur du post.")
            user = User.objects.filter(pk=request.POST['user']).first() if request.POST['user'].isdecimal() else None
            if user is None:
                raise OrderError("Impossible de récupérer l'utilisateur")
            previous_debit = user.profile.debit
            paymentMethod = PaymentMethod.objects.filter(pk=request.POST['paymentMethod'], is_active=True).first() if request.POST['paymentMethod'].isdecimal() else None
            if paymentMethod is None:
                raise OrderError("Moyen de paiement invalide")
            try:
                order = json.loads(request.POST["order"])
                menus = json.loads(request.POST["menus"])
                cotisations = json.loads(request.POST['cotisations'])
                reloads = json.loads(request.POST['reloads'])
            except ValueError:
                raise OrderError("Erreur du post.")
            # Load and validate every line before touching anything
            if not all(isinstance(lines, list) for lines in (order, menus, cotisations, reloads)):
                raise OrderError("Erreur du post.")
            order = [(get_line_object(Product, o), parse_quantity(o.get("quantity"))) for o in order]
            menus = [(get_line_object(Menu, m), parse_quantity(m.get("quantity"))) for m in menus]
            cotisations = [(get_line_object(Cotisation, c), parse_quantity(c.get("quantity"))) for c in cotisations]
            if not all(isinstance(r, dict) for r in reloads):
                raise OrderError("Erreur du post.")
            order = [(p, q) for p, q in order if q > 0]
            menus = [(m, q) for m, q in menus if q > 0]
            cotisations = [(c, q) for c, q in cotisations if q > 0]
            if not order and not menus and not cotisations and not any(r.get("quantity") for r in reloads):
                raise OrderError("Pas de commande.")
            for reload in reloads:
                try:
                    reload_quantity = parse_quantity(reload["quantity"])
                    reload_amount = Decimal(str(reload["value"])) * reload_quantity
                except (KeyError, TypeError, InvalidOperation):
                    raise OrderError("Rechargement invalide")
                if reload_quantity == 0:
                    continue
                if not reload_amount.is_finite():
                    raise OrderError("Rechargement invalide")
                reload_amount = reload_amount.quantize(Decimal("0.01"))
                if reload_amount <= 0:
                    raise OrderError("Impossible d'effectuer un rechargement négatif")
                reload_payment_method = get_line_object(PaymentMethod, reload, "payment_method")
                # a reload paid with the account itself would create money out of nothing
                if not reload_payment_method.is_usable_in_reload or not reload_payment_method.is_active or reload_payment_method.affect_balance:
                    raise OrderError("Le moyen de paiement ne peut pas être utilisé pour les rechargements.")
                Reload.objects.create(customer=user, amount=reload_amount, PaymentMethod=reload_payment_method, coopeman=request.user)
                user.profile.credit += reload_amount
                user.save()
            if cotisations and not paymentMethod.is_usable_in_cotisation:
                raise OrderError("Le moyen de paiement ne peut pas être utilisé pour les cotisations.")
            for cotisation, quantity in cotisations:
                for _ in range(quantity):
                    charge(user, paymentMethod, cotisation.amount)
                    if user.profile.cotisationEnd and user.profile.cotisationEnd > timezone.now():
                        endDate = user.profile.cotisationEnd + timedelta(days=cotisation.duration)
                    else:
                        endDate = timezone.now() + timedelta(days=cotisation.duration)
                    CotisationHistory.objects.create(
                        user=user, coopeman=request.user, cotisation=cotisation, paymentMethod=paymentMethod,
                        amount=cotisation.amount, duration=cotisation.duration, amount_ptm=cotisation.amount_ptm,
                        endDate=endDate,
                    )
                    user.profile.cotisationEnd = endDate
                    user.save()
            adherentRequired = any(p.adherentRequired for p, _ in order) or any(m.adherent_required for m, _ in menus)
            if adherentRequired and not user.profile.is_adherent:
                raise OrderError("N'est pas adhérent et devrait l'être.")
            for product, quantity in order:
                amount = product.amount * quantity
                add_consumption(user, product, quantity)
                ConsumptionHistory.objects.create(customer=user, quantity=quantity, paymentMethod=paymentMethod, product=product, amount=amount, coopeman=request.user)
                user.profile.alcohol += alcohol_quantity(product, quantity)
                charge(user, paymentMethod, amount)
            for menu, quantity in menus:
                amount = menu.amount * quantity
                MenuHistory.objects.create(customer=user, quantity=quantity, paymentMethod=paymentMethod, menu=menu, amount=amount, coopeman=request.user)
                charge(user, paymentMethod, amount)
                for article in menu.articles.all():
                    add_consumption(user, article, quantity)
                    user.profile.alcohol += alcohol_quantity(article, quantity)
            user.save()
            if user.profile.debit >= 1000 and previous_debit < 1000:
                return HttpResponse("fame")
            return HttpResponse("La commande a bien été effectuée")
    except Http404:
        return HttpResponse("Impossible d'effectuer la transaction : élément introuvable")
    except OrderError as e:
        return HttpResponse("Impossible d'effectuer la transaction : " + str(e))

@active_required
@login_required
@permission_required('gestion.add_reload')
def reload(request):
    """
    Displays a :class:`Reload form <gestion.forms.reloadForm>` to credit an account without an order.
    """
    reload_form = ReloadForm(request.POST or None)
    if request.method == "POST" and reload_form.is_valid():
        reload_entry = reload_form.save(commit=False)
        reload_entry.coopeman = request.user
        reload_entry.save()
        user = reload_form.cleaned_data['customer']
        amount = reload_form.cleaned_data['amount']
        user.profile.credit += amount
        user.save()
        messages.success(request, "Le compte de " + user.username + " a été crédité de " + str(amount) + " €.")
        return redirect(reverse('gestion:reload'))
    return render(request, "form.html", {"form": reload_form, "form_title": "Recharger un compte", "form_p": "Créditer le compte d'un client sans passer de commande.", "form_button": "Recharger", "form_button_icon": "hand-holding-usd"})

@active_required
@login_required
@permission_required('gestion.delete_reload')
def reloads_list(request):
    """
    Displays the last :class:`reloads <gestion.models.Reload>`, each with a button to cancel it.
    """
    last_reloads = Reload.objects.select_related("customer", "PaymentMethod", "coopeman").order_by("-date")[:30]
    return render(request, "gestion/reloads_list.html", {"last_reloads": last_reloads})

@require_POST
@active_required
@login_required
@permission_required('gestion.delete_reload')
def cancel_reload(request, pk):
    """
    Delete a :class:`gestion.models.Reload`.

    pk
        The primary key of the reload to delete.
    """
    reload_entry = get_object_or_404(Reload, pk=pk)
    if reload_entry.customer.profile.balance >= reload_entry.amount:
        reload_entry.customer.profile.credit -= reload_entry.amount
        reload_entry.customer.save()
        reload_entry.delete()
        messages.success(request, "Le rechargement a bien été annulé.")
    else:
        messages.error(request, "Impossible d'annuler le rechargement. Le solde deviendrait négatif.")
    next_url = request.POST.get("next") or request.META.get('HTTP_REFERER')
    if not next_url or not url_has_allowed_host_and_scheme(next_url, allowed_hosts={request.get_host()}, require_https=request.is_secure()):
        next_url = reverse('users:profile', kwargs={'pk': reload_entry.customer.pk})
    return HttpResponseRedirect(next_url)


@require_POST
@active_required
@login_required
@permission_required('gestion.delete_consumptionhistory')
def cancel_consumption(request, pk):
    """
    Delete a :class:`consumption history <gestion.models.ConsumptionHistory>`.

    pk
        The primary key of the consumption history to delete.
    """
    consumption = get_object_or_404(ConsumptionHistory, pk=pk)
    user = consumption.customer
    product = consumption.product
    with transaction.atomic():
        uncharge(user, consumption.paymentMethod, consumption.amount)
        user.profile.alcohol -= alcohol_quantity(product, consumption.quantity)
        user.save()
        remove_consumption(user, product, consumption.quantity)
        consumption.delete()
    messages.success(request, "La consommation a bien été annulée.")
    return redirect(reverse('users:profile', kwargs={'pk': user.pk}))

@require_POST
@active_required
@login_required
@permission_required('gestion.delete_menuhistory')
def cancel_menu(request, pk):
    """
    Delete a :class:`menu history <gestion.models.MenuHistory>`.

    pk
        The primary key of the menu history to delete.
    """
    menu_history = get_object_or_404(MenuHistory, pk=pk)
    user = menu_history.customer
    quantity = menu_history.quantity
    with transaction.atomic():
        uncharge(user, menu_history.paymentMethod, menu_history.amount)
        for article in menu_history.menu.articles.all():
            remove_consumption(user, article, quantity)
            user.profile.alcohol -= alcohol_quantity(article, quantity)
        user.save()
        menu_history.delete()
    messages.success(request, "Le menu a bien été annulé.")
    return redirect(reverse('users:profile', kwargs={'pk': user.pk}))

########## Products ##########

@active_required
@login_required
@acl_or('gestion.add_product', 'gestion.view_product', 'gestion.add_category', 'gestion.view_category', 'gestion.view_menu', 'gestion.add_menu')
def productsIndex(request):
    """
    Displays the products manage static page.
    """
    return render(request, "gestion/products_index.html")

@active_required
@login_required
@permission_required('gestion.add_product')
def addProduct(request):
    """
    Displays a :class:`gestion.forms.ProductForm` to add a product.
    """
    form = ProductForm(request.POST or None)
    if(form.is_valid()):
        product = form.save()
        messages.success(request, "Le produit a bien été ajouté.")
        return redirect(reverse('gestion:productProfile', kwargs={'pk':product.pk}))
    return render(request, "form.html", {"form": form, "form_title": "Nouveau produit", "form_button": "Créer le produit", "form_button_icon": "plus-square"})

@active_required
@login_required
@permission_required('gestion.change_product')
def editProduct(request, pk):
    """
    Displays a :class:`gestion.forms.ProductForm` to edit a product.

    pk
        The primary key of the the :class:`gestion.models.Product` to edit.
    """
    product = get_object_or_404(Product, pk=pk)
    form = ProductForm(request.POST or None, instance=product)
    if(form.is_valid()):
        form.save()
        messages.success(request, "Le produit a bien été modifié.")
        return redirect(reverse('gestion:productProfile', kwargs={'pk':product.pk}))
    return render(request, "form.html", {"form": form, "form_title": "Modifier le produit", "form_button": "Enregistrer", "form_button_icon": "pencil-alt"})

@active_required
@login_required
@permission_required('gestion.view_product')
def productsList(request):
    """
    Display the list of :class:`products <gestion.models.Product>`.
    """
    products = Product.objects.all()
    return render(request, "gestion/products_list.html", {"products": products})

@active_required
@login_required
@permission_required('gestion.view_product')
def searchProduct(request):
    """
    Displays a :class:`gestion.forms.SearchProduct` to search a :class:`gestion.models.Product`.
    """
    form = SearchProductForm(request.POST or None)
    if(form.is_valid()):
        return redirect(reverse('gestion:productProfile', kwargs={'pk': form.cleaned_data['product'].pk }))
    return render(request, "form.html", {"form": form, "form_title": "Rechercher un produit", "form_button": "Afficher le produit", "form_button_icon": "search"})

@active_required
@login_required
@permission_required('gestion.view_product')
def productProfile(request, pk):
    """
    Displays the profile of a :class:`gestion.models.Product`.

    pk
        The primary key of the :class:`gestion.models.Product` to display profile.
    """
    product = get_object_or_404(Product, pk=pk)
    return render(request, "gestion/product_profile.html", {"product": product})

@active_required
@login_required
def getProduct(request, pk):
    """
    Get a :class:`gestion.models.Product` by pk and return it in JSON format.

    pk
        The primary key of the :class:`gestion.models.Product` to get infos.
    """
    product = get_object_or_404(Product, pk=pk)
    data = json.dumps({"pk": product.pk, "name": product.name, "amount": product.amount, "needQuantityButton": product.needQuantityButton}, default=float)
    return HttpResponse(data, content_type='application/json')

@require_POST
@active_required
@login_required
@permission_required('gestion.change_product')
def switch_activate(request, pk):
    """
    Switch the active status of the requested :class:`gestion.models.Product`.

    pk
        The primary key of the :class:`gestion.models.Product` to display profile.
    """
    product = get_object_or_404(Product, pk=pk)
    product.is_active = 1 - product.is_active
    product.save()
    messages.success(request, "La disponibilité du produit a été mise à jour.")
    return redirect(reverse('gestion:productProfile', kwargs={'pk': product.pk}))

class ProductsAutocomplete(AutocompleteAccessMixin, autocomplete.Select2QuerySetView):
    """
    Autocomplete view for all :class:`products <gestion.models.Product>`.
    """
    def get_queryset(self):
        qs = Product.objects.all()
        if self.q:
            qs = qs.filter(name__icontains=self.q)
        return qs

class ActiveProductsAutocomplete(AutocompleteAccessMixin, autocomplete.Select2QuerySetView):
    """
    Autocomplete view for active :class:`products <gestion.models.Product>`.
    """
    def get_queryset(self):
        qs = Product.objects.filter(is_active=True)
        if self.q:
            qs = qs.filter(name__icontains=self.q)
        return qs

########## Menus ##########

@active_required
@login_required
@permission_required('gestion.add_menu')
def addMenu(request):
    """
    Display a :class:`gestion.forms.MenuForm` to add a :class:`gestion.models.Menu`.
    """
    form = MenuForm(request.POST or None)
    extra_css = "#id_articles{height:200px;}"
    if(form.is_valid()):
        menu = form.save()
        messages.success(request, "Le menu " + menu.name + " a bien été ajouté.")
        return redirect(reverse('gestion:menusList'))
    return render(request, "form.html", {"form":form, "form_title": "Nouveau menu", "form_button": "Créer le menu", "form_button_icon": "plus-square", "extra_css": extra_css})

@active_required
@login_required
@permission_required('gestion.change_menu')
def edit_menu(request, pk):
    """
    Displays a :class:`gestion.forms.MenuForm` to edit a :class:`gestion.models.Menu`.

    pk
        The primary key of the :class:`gestion.models.Menu` to edit.
    """
    menu = get_object_or_404(Menu, pk=pk)
    form = MenuForm(request.POST or None, instance=menu)
    extra_css = "#id_articles{height:200px;}"
    if form.is_valid():
        form.save()
        messages.success(request, "Le menu a bien été modifié.")
        return redirect(reverse('gestion:menusList'))
    return render(request, "form.html", {"form": form, "form_title": "Modifier le menu", "form_button": "Enregistrer", "form_button_icon": "pencil-alt", "extra_css": extra_css})

@active_required
@login_required
@permission_required('gestion.view_menu')
def searchMenu(request):
    """
    Displays a :class:`gestion.forms.SearchMenuForm` to search a :class:`gestion.models.Menu`.
    """
    form = SearchMenuForm(request.POST or None)
    if(form.is_valid()):
        menu = form.cleaned_data['menu']
        return redirect(reverse('gestion:editMenu', kwargs={'pk':menu.pk}))
    return render(request, "form.html", {"form": form, "form_title": "Rechercher un menu", "form_button": "Modifier le menu", "form_button_icon": "search"})

@active_required
@login_required
@permission_required('gestion.view_menu')
def menus_list(request):
    """
    Display the list of :class:`menus <gestion.models.Menu>`.
    """
    menus = Menu.objects.all()
    return render(request, "gestion/menus_list.html", {"menus": menus})

@require_POST
@active_required
@login_required
@permission_required('gestion.change_menu')
def switch_activate_menu(request, pk):
    """
    Switch active status of a :class:`gestion.models.Menu`.
    """
    menu = get_object_or_404(Menu, pk=pk)
    menu.is_active = 1 - menu.is_active
    menu.save()
    messages.success(request, "La disponibilité du menu a été mise à jour.")
    return redirect(reverse('gestion:menusList'))

@active_required
@login_required
@permission_required('gestion.view_menu')
def get_menu(request, pk):
    """
    Get a :class:`gestion.models.Menu` by pk and return it in JSON format.

    pk
        The primary key of the :class:`gestion.models.Menu`.
    """
    menu = get_object_or_404(Menu, pk=pk)
    data = json.dumps({"pk": menu.pk, "name": menu.name, "amount" : menu.amount, "needQuantityButton": False}, default=float)
    return HttpResponse(data, content_type='application/json')

class MenusAutocomplete(AutocompleteAccessMixin, autocomplete.Select2QuerySetView):
    """
    Autocomplete view for active :class:`menus <gestion.models.Menu>`.
    """
    permissions = ('gestion.view_menu',)
    def get_queryset(self):
        qs = Menu.objects.all()
        if self.q:
            qs = qs.filter(name__icontains=self.q)
        return qs

########## Ranking ##########

@active_required
@login_required
def ranking(request):
    """
    Displays the ranking page.
    """
    bestBuyers = User.objects.order_by('-profile__debit')[:25]
    bestDrinkers = User.objects.order_by('-profile__alcohol')[:25]
    form = SearchProductForm(request.POST or None)
    product_ranking = form.cleaned_data['product'].ranking if form.is_valid() else None
    return render(request, "gestion/ranking.html", {"bestBuyers": bestBuyers, "bestDrinkers": bestDrinkers, "product_ranking": product_ranking, "show_product_ranking": form.is_bound, "form": form})

@active_required
@login_required
@permission_required('users.can_generate_invoices')
def gen_invoice(request):
    """
    Displays a form to generate an invoice.
    """
    form = GenerateInvoiceForm(request.POST or None)
    if form.is_valid():
        products = [x.strip().split(";") for x in form.cleaned_data["products"].splitlines() if x.strip()]
        total = 0
        try:
            for product in products:
                sub_total = Decimal(product[1].strip().replace(",", ".")) * Decimal(product[2].strip().replace(",", "."))
                product.append(sub_total)
                total += sub_total
        except (IndexError, InvalidOperation):
            messages.error(request, "Les produits doivent être au format nom;prix;quantité, un par ligne.")
            return render(request, "form.html", {"form": form, "form_title": "Générer une facture", "form_button": "Générer le PDF", "form_button_icon": "file-pdf"})
        return render_to_pdf(
            request,
            'gestion/invoice.tex',
            {
                "invoice_date": form.cleaned_data["invoice_date"],
                "invoice_number": form.cleaned_data["invoice_number"],
                "invoice_place": form.cleaned_data["invoice_place"],
                "invoice_object": form.cleaned_data["invoice_object"],
                "invoice_description": form.cleaned_data["invoice_description"],
                "client_name": form.cleaned_data["client_name"],
                "client_address_first_line": form.cleaned_data["client_address_fisrt_line"],
                "client_address_second_line": form.cleaned_data["client_address_second_line"],
                "products" : products,
                "total": total,
                "path" : os.path.join(settings.BASE_DIR, "templates/coope.png"),
            }, 
            filename="FE" + form.cleaned_data["invoice_number"] + ".pdf")
    else:
        return render(request, "form.html", {"form": form, "form_title": "Générer une facture", "form_button": "Générer le PDF", "form_button_icon": "file-pdf"})

@active_required
@login_required
@admin_required
def gen_releve(request):
    """
    Displays a :class:`forms.gestion.GenerateReleveForm` to generate a releve.
    """
    form = GenerateReleveForm(request.POST or None)
    if form.is_valid():
        begin, end = form.cleaned_data['begin'], form.cleaned_data['end']
        consumptions = ConsumptionHistory.objects.filter(date__gte=begin, date__lte=end).order_by('-date')
        menus = MenuHistory.objects.filter(date__gte=begin, date__lte=end).order_by('-date')
        reloads = Reload.objects.filter(date__gte=begin, date__lte=end).order_by('-date')
        refunds = Refund.objects.filter(date__gte=begin, date__lte=end).order_by('-date')
        cotisations = CotisationHistory.objects.filter(paymentDate__gte=begin, paymentDate__lte=end).order_by('-paymentDate')
        totals = {"Espèces": 0, "Lydia": 0}
        for entries, get_pm in (
            (consumptions, lambda x: x.paymentMethod),
            (menus, lambda x: x.paymentMethod),
            (reloads, lambda x: x.PaymentMethod),
            (cotisations, lambda x: x.paymentMethod),
        ):
            for entry in entries:
                name = get_pm(entry).name
                if name in totals:
                    totals[name] += entry.amount
        # Refunds are given in cash
        for refund in refunds:
            totals["Espèces"] -= refund.amount
        value_especes, value_lydia = totals["Espèces"], totals["Lydia"]
        now = timezone.now()
        return render_to_pdf(request, 'gestion/releve.tex', {"consumptions": consumptions, "menus": menus, "reloads": reloads, "refunds": refunds, "cotisations": cotisations, "begin": begin, "end": end, "now": now, "value_especes": value_especes, "value_lydia": value_lydia}, filename="releve.pdf")
    else:
        return render(request, "form.html", {"form": form, "form_title": "Relevé de caisse", "form_p": "Toutes les opérations entre deux dates, au format PDF.", "form_button": "Générer le PDF", "form_button_icon": "file-pdf"})

@active_required
@login_required
@permission_required('preferences.can_divide')
def divide(request):
    """
    Divide all non-divided cotisation
    """
    if request.POST:
        non_divided_cotisations = CotisationHistory.objects.filter(divided=False)
        for cotisation_history in non_divided_cotisations:
            cotisation_history.divided = True
            cotisation_history.save()
        divide_history = DivideHistory(
            total_cotisations = non_divided_cotisations.count(),
            total_cotisations_amount = sum([x.amount or 0 for x in non_divided_cotisations]),
            total_ptm_amount = sum([x.amount_ptm or 0 for x in non_divided_cotisations]),
            coopeman = request.user
        )
        divide_history.save()
    non_divided_cotisations = CotisationHistory.objects.filter(divided=False)
    total_amount = sum([x.amount or 0 for x in non_divided_cotisations])
    total_amount_ptm = sum([x.amount_ptm or 0 for x in non_divided_cotisations])
    divide_histories = DivideHistory.objects.all().order_by('-date')
    return render(
        request, 
        "gestion/divide.html", 
        {
            "total_cotisations": non_divided_cotisations.count(),
            "total_amount": total_amount,
            "total_amount_ptm": total_amount_ptm,
            "divide_histories": divide_histories,
        }
    )

########## categories ##########

@active_required
@login_required
@permission_required('gestion.add_category')
def addCategory(request):
    """
    Displays a :class:`gestion.forms.CategoryForm` to add a category.
    """
    form = CategoryForm(request.POST or None)
    if(form.is_valid()):
        category = form.save()
        messages.success(request, "La catégorie a bien été ajoutée.")
        return redirect(reverse('gestion:categoryProfile', kwargs={'pk':category.pk}))
    return render(request, "form.html", {"form": form, "form_title": "Nouvelle catégorie", "form_button": "Créer la catégorie", "form_button_icon": "plus-square"})

@active_required
@login_required
@permission_required('gestion.change_category')
def editCategory(request, pk):
    """
    Displays a :class:`gestion.forms.CategoryForm` to edit a category.

    pk
        The primary key of the the :class:`gestion.models.Category` to edit.
    """
    category = get_object_or_404(Category, pk=pk)
    form = CategoryForm(request.POST or None, instance=category)
    if(form.is_valid()):
        form.save()
        messages.success(request, "La catégorie a bien été modifiée.")
        return redirect(reverse('gestion:categoryProfile', kwargs={'pk': category.pk}))
    return render(request, "form.html", {"form": form, "form_title": "Modifier la catégorie", "form_button": "Enregistrer", "form_button_icon": "pencil-alt"})

@active_required
@login_required
@permission_required('gestion.view_category')
def categoriesList(request):
    """
    Display the list of :class:`categories <gestion.models.Category>`.
    """
    categories = Category.objects.all().order_by('order')
    return render(request, "gestion/categories_list.html", {"categories": categories})

@active_required
@login_required
@permission_required('gestion.view_category')
def searchCategory(request):
    """
    Displays a :class:`gestion.forms.SearchCategory` to search a :class:`gestion.models.Category`.
    """
    form = SearchCategoryForm(request.POST or None)
    if(form.is_valid()):
        return redirect(reverse('gestion:categoryProfile', kwargs={'pk': form.cleaned_data['category'].pk }))
    return render(request, "form.html", {"form": form, "form_title": "Rechercher une catégorie", "form_button": "Afficher la catégorie", "form_button_icon": "search"})

@active_required
@login_required
@permission_required('gestion.view_category')
def categoryProfile(request, pk):
    """
    Displays the profile of a :class:`gestion.models.Category`.

    pk
        The primary key of the :class:`gestion.models.Category` to display profile.
    """
    category = get_object_or_404(Category, pk=pk)
    return render(request, "gestion/category_profile.html", {"category": category})

class CategoriesAutocomplete(AutocompleteAccessMixin, autocomplete.Select2QuerySetView):
    """
    Autocomplete view for active :class:`categories <gestion.models.Category>`.
    """
    permissions = ('gestion.view_category',)
    def get_queryset(self):
        qs = Category.objects.all()
        if self.q:
            qs = qs.filter(name__icontains=self.q)
        return qs

@active_required
@login_required
@permission_required('gestion.view_consumptionhistory')
def sales_stats(request):
    """
    Displays how many products were sold over a period (pie chart + tables), with filters. ``?export=csv`` downloads
    the quantity of each product per time bucket.
    """
    today = timezone.localdate()
    data = request.GET if "begin" in request.GET else {"begin": today, "end": today, "granularity": "auto", "include_menus": True}
    form = SalesStatsForm(data)
    stats, error = None, None
    if form.is_valid():
        try:
            stats = compute_sales_stats(
                form.cleaned_data["begin"], form.cleaned_data["end"], form.cleaned_data["granularity"],
                products=form.cleaned_data["products"] or None, category=form.cleaned_data["category"],
                payment_method=form.cleaned_data["payment_method"], include_menus=form.cleaned_data["include_menus"],
            )
        except StatsError as e:
            error = str(e)
    if stats is not None and request.GET.get("export") == "csv":
        response = HttpResponse(content_type="text/csv; charset=utf-8")
        response["Content-Disposition"] = 'attachment; filename="ventes_{}_{}.csv"'.format(form.cleaned_data["begin"], form.cleaned_data["end"])
        response.write("\ufeff")  # BOM so that Excel reads UTF-8
        writer = csv.writer(response, delimiter=";")
        writer.writerow(["Période"] + [row["product"].name for row in stats["rows"]] + ["Total"])
        for i, (start, _) in enumerate(stats["buckets"]):
            writer.writerow([start.strftime("%Y-%m-%d %H:%M")] + [row["series"][i] for row in stats["rows"]] + [stats["totals"]["series"][i]])
        return response
    pie, periods = None, None
    if stats is not None and stats["rows"]:
        pie = pie_chart((row["product"].pk, row["product"].name, row["total"]) for row in stats["rows"])
        periods = [{"label": label, "total": total} for (_, label), total in zip(stats["buckets"], stats["totals"]["series"])]
    export_query = request.GET.copy() if "begin" in request.GET else QueryDict(mutable=True)
    if "begin" not in request.GET:
        export_query.update({"begin": today.isoformat(), "end": today.isoformat(), "granularity": "auto", "include_menus": "on"})
    export_query["export"] = "csv"
    return render(request, "gestion/sales_stats.html", {
        "form": form,
        "stats": stats,
        "error": error,
        "pie": pie,
        "periods": periods,
        "export_query": export_query.urlencode(),
        "today": today,
    })
