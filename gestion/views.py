from django.views.decorators.http import require_POST
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.urls import reverse
from django.http import HttpResponse, Http404
from django.contrib.auth.models import User, Group
from django.contrib.auth.decorators import login_required, permission_required
from django.utils import timezone
from django.http import HttpResponseRedirect, QueryDict
from django.db import transaction
from django.conf import settings
from django.db.models import Q

from datetime import datetime, timedelta

from django_tex.views import render_to_pdf
from coopeV3.charts import pie_chart
from coopeV3.acl import active_required, acl_or, admin_required, AutocompleteAccessMixin
from coopeV3.utils import compute_price

import csv
import json
from dal import autocomplete
from decimal import Decimal, InvalidOperation
import os
from math import floor, ceil

from .forms import ReloadForm, RefundForm, ProductForm, CreateKegForm, EditKegForm, MenuForm, GestionForm, SearchMenuForm, SearchProductForm, SelectPositiveKegForm, SelectActiveKegForm, GenerateReleveForm, CategoryForm, SearchCategoryForm, GenerateInvoiceForm, ComputePriceForm, SalesStatsForm
from .models import Product, Menu, Keg, ConsumptionHistory, KegHistory, Consumption, MenuHistory, Reload, Refund, Category
from users.models import School
from preferences.models import PaymentMethod, GeneralPreferences, Cotisation, DivideHistory, PriceProfile
from users.models import CotisationHistory
from .stats import compute_sales_stats, StatsError

@active_required
@login_required
@acl_or('gestion.add_consumptionhistory', 'gestion.add_reload', 'gestion.add_refund')
def manage(request):
    """
    Displays the manage view (cash register).
    """
    gp, _ = GeneralPreferences.objects.get_or_create(pk=1)
    pay_buttons = PaymentMethod.objects.filter(is_active=True)
    gestion_form = GestionForm(request.POST or None)
    reload_form = ReloadForm(request.POST or None)
    refund_form = RefundForm(request.POST or None)

    def product_item(product, draft=False):
        return {
            "kind": "product", "pk": product.pk, "name": product.name, "amount": product.amount,
            "adherent": product.adherentRequired,
            "draft": draft,
        }

    sections = []
    draft_items = []
    for keg in Keg.objects.filter(is_active=True).select_related("pinte", "demi", "galopin"):
        for product in (keg.pinte, keg.demi, keg.galopin):
            if product:
                draft_items.append(product_item(product, draft=True))
    if draft_items:
        sections.append({"id": "pos-pression", "title": "Pressions", "items": draft_items})
    for category in Category.objects.exclude(order=0).order_by('order'):
        items = [product_item(p) for p in category.active_products.filter(draft_category=Product.DRAFT_NONE).order_by("name")]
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
        "reload_form": reload_form,
        "refund_form": refund_form,
        "forms_media": gestion_form.media + reload_form.media + refund_form.media,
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


DRAFT_KEG_FIELDS = {
    Product.DRAFT_PINTE: ("pinte", Decimal("0.5")),
    Product.DRAFT_DEMI: ("demi", Decimal("0.25")),
    Product.DRAFT_GALOPIN: ("galopin", Decimal("0.125")),
}
"""
For each draft category: the :class:`~gestion.models.Keg` field pointing to the product and the volume (in liters) of one unit.
"""


def alcohol_quantity(product, quantity):
    """
    Return the quantity of alcohol (as stored in :attr:`users.models.Profile.alcohol`) contained in ``quantity`` ``product``.
    """
    return Decimal(quantity * float(product.deg) * product.volume * 0.79 / 10 / 1000).quantize(Decimal("0.01"))


def add_to_keg_history(product, quantity, amount):
    """
    Add ``quantity`` units of the draft ``product`` (and ``amount`` euros) to the current
    :class:`~gestion.models.KegHistory` of its active :class:`~gestion.models.Keg`. Does nothing for non draft products.
    """
    if product.draft_category not in DRAFT_KEG_FIELDS:
        return
    field, liters = DRAFT_KEG_FIELDS[product.draft_category]
    keg = Keg.objects.filter(is_active=True, **{field: product}).first()
    kegHistory = KegHistory.objects.filter(keg=keg, isCurrentKegHistory=True).first() if keg else None
    if kegHistory is None:
        raise OrderError("Fût non actif (" + product.name + ")")
    kegHistory.quantitySold += liters * quantity
    kegHistory.amountSold += amount
    kegHistory.save()


def remove_from_keg_history(product, quantity, amount, date):
    """
    Remove ``quantity`` units of the draft ``product`` (and ``amount`` euros) from the
    :class:`~gestion.models.KegHistory` that was open at ``date`` (when the sale was made).
    Does nothing for non draft products or if no keg history matches.
    """
    if product.draft_category not in DRAFT_KEG_FIELDS:
        return
    field, liters = DRAFT_KEG_FIELDS[product.draft_category]
    histories = KegHistory.objects.filter(keg__in=Keg.objects.filter(**{field: product}))
    kegHistory = (
        histories.filter(openingDate__lte=date).filter(Q(closingDate__isnull=True) | Q(closingDate__gte=date)).order_by('-openingDate').first()
        or histories.filter(isCurrentKegHistory=True).first()
        or histories.order_by('-openingDate').first()
    )
    if kegHistory is None:
        return
    kegHistory.quantitySold -= liters * quantity
    kegHistory.amountSold -= amount
    kegHistory.save()


def take_from_stock(product, quantity):
    """
    Decrease the stock of ``product`` if it uses stocks.
    """
    if product.use_stocks:
        if product.stock < quantity:
            raise OrderError("Le stock du produit " + product.name + " n'autorise pas l'opération")
        product.stock -= quantity
        product.save()


def put_back_in_stock(product, quantity):
    """
    Increase the stock of ``product`` if it uses stocks.
    """
    if product.use_stocks:
        product.stock += quantity
        product.save()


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
            user = User.objects.filter(pk=request.POST['user']).first() if request.POST['user'].isdigit() else None
            if user is None:
                raise OrderError("Impossible de récupérer l'utilisateur")
            previous_debit = user.profile.debit
            paymentMethod = PaymentMethod.objects.filter(pk=request.POST['paymentMethod'], is_active=True).first() if request.POST['paymentMethod'].isdigit() else None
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
            order = [(get_object_or_404(Product, pk=o["pk"]), parse_quantity(o["quantity"])) for o in order]
            menus = [(get_object_or_404(Menu, pk=m["pk"]), parse_quantity(m["quantity"])) for m in menus]
            cotisations = [(get_object_or_404(Cotisation, pk=c["pk"]), parse_quantity(c["quantity"])) for c in cotisations]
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
                if reload_amount <= 0:
                    raise OrderError("Impossible d'effectuer un rechargement négatif")
                reload_payment_method = get_object_or_404(PaymentMethod, pk=reload["payment_method"])
                if not reload_payment_method.is_usable_in_reload or not reload_payment_method.is_active:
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
                add_to_keg_history(product, quantity, amount)
                take_from_stock(product, quantity)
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
                    add_to_keg_history(article, quantity, article.amount * quantity)
                    take_from_stock(article, quantity)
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
    Displays a :class:`Reload form <gestion.forms.reloadForm>`.
    """
    reload_form = ReloadForm(request.POST or None)
    if reload_form.is_valid():
        reload_entry = reload_form.save(commit=False)
        reload_entry.coopeman = request.user
        reload_entry.save()
        user = reload_form.cleaned_data['customer']
        amount = reload_form.cleaned_data['amount']
        user.profile.credit += amount
        user.save()
        messages.success(request, "Le compte de " + user.username + " a été crédité de " + str(amount) + " €.")
    else:
        messages.error(request, "Le rechargement a échoué.")
    return redirect(reverse('gestion:manage'))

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
    return HttpResponseRedirect(request.META.get('HTTP_REFERER', '/'))


@active_required
@login_required
@permission_required('gestion.add_refund')
def refund(request):
    """
    Displays a :class:`Refund form <gestion.forms.RefundForm>`.
    """
    refund_form = RefundForm(request.POST or None)
    if refund_form.is_valid():
        user = refund_form.cleaned_data['customer']
        amount = refund_form.cleaned_data['amount']
        if amount <= user.profile.balance:
            refund_entry = refund_form.save(commit = False)
            refund_entry.coopeman = request.user
            refund_entry.save()
            user.profile.credit -= amount
            user.save()
            messages.success(request, "Le compte de " + user.username + " a été remboursé de " + str(amount) + " €.")
        else:
            messages.error(request, "Impossible de rembourser " + str(amount) + " € à " + user.username + " : son solde n'est que de " + str(user.profile.balance) + " €.")
    else:
        messages.error(request, "Le remboursement a échoué.")
    return redirect(reverse('gestion:manage'))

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
        put_back_in_stock(product, consumption.quantity)
        remove_from_keg_history(product, consumption.quantity, consumption.amount, consumption.date)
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
            put_back_in_stock(article, quantity)
            remove_from_keg_history(article, quantity, article.amount * quantity, menu_history.date)
            user.profile.alcohol -= alcohol_quantity(article, quantity)
        user.save()
        menu_history.delete()
    messages.success(request, "Le menu a bien été annulé.")
    return redirect(reverse('users:profile', kwargs={'pk': user.pk}))

########## Products ##########

@active_required
@login_required
@acl_or('gestion.add_product', 'gestion.view_product', 'gestion.add_keg', 'gestion.view_keg', 'gestion.change_keg', 'gestion.view_menu', 'gestion.add_menu')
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

@require_POST
@active_required
@login_required
@permission_required('gestion.change_product')
def update_stock(request, pk):
    product = get_object_or_404(Product, pk=pk)
    try:
        stock = int(request.POST.get("stock", ""))
    except ValueError:
        return HttpResponse("Stock invalide", status=400)
    if product.use_stocks:
        product.stock = stock
        product.save()
    return HttpResponse("Le stock a bien été mis à jour")

@active_required
@login_required
@permission_required('gestion.change_product')
def stocks(request):
    """
    View to update stocks of active products
    """
    categories = Category.objects.exclude(order=0).order_by("order")
    return render(request, "gestion/stocks.html", {"categories": categories})

########## Kegs ##########

@active_required
@login_required
@permission_required('gestion.add_keg')
def addKeg(request):
    """
    Displays a :class:`gestion.forms.CreateKegForm` to add a :class:`gestion.models.Keg`.
    """
    form = CreateKegForm(request.POST or None)
    if form.is_valid():
        try:
            price_profile = PriceProfile.objects.get(use_for_draft=True)
        except:
            messages.error(request, "Aucun profil de prix n'est défini pour les pressions.")
            return redirect(reverse('preferences:priceProfilesIndex'))
        keg = form.save(commit=False)
        pinte_price = compute_price(form.cleaned_data["amount"]/(2*form.cleaned_data["capacity"]), price_profile.a, price_profile.b, price_profile.c, price_profile.alpha)
        pinte_price = ceil(10*pinte_price)/10
        name = form.cleaned_data["name"][4:]
        create_galopin = form.cleaned_data["create_galopin"]
        pinte = Product(
            name = "Pinte " + name,
            amount = pinte_price,
            stock = 0,
            category = form.cleaned_data["category"],
            needQuantityButton = False,
            is_active = True,
            volume = 50,
            deg = form.cleaned_data["deg"],
            adherentRequired = True,
            showingMultiplier = 1,
            draft_category = Product.DRAFT_PINTE,
            use_stocks=False,
        )
        pinte.save()
        keg.pinte = pinte
        demi = Product(
            name = "Demi " + name,
            amount = ceil(5*pinte_price)/10,
            stock = 0,
            category = form.cleaned_data["category"],
            needQuantityButton = False,
            is_active = True,
            volume = 25,
            deg = form.cleaned_data["deg"],
            adherentRequired = True,
            showingMultiplier = 1,
            draft_category = Product.DRAFT_DEMI,
            use_stocks=False,
        )
        demi.save()
        keg.demi = demi
        if create_galopin:
            galopin = Product(
                name = "Galopin " + name,
                amount = ceil(2.5 * pinte_price)/10,
                stock = 0,
                category = form.cleaned_data["category"],
                needQuantityButton = False,
                is_active = True,
                volume = 13,
                deg = form.cleaned_data["deg"],
                adherentRequired = True,
                showingMultiplier = 1,
                draft_category = Product.DRAFT_GALOPIN,
                use_stocks=False,
            )
            galopin.save()
            keg.galopin = galopin
        keg = form.save()
        messages.success(request, "Le fût " + keg.name + " a bien été ajouté.")
        return redirect(reverse('gestion:kegsList'))
    return render(request, "form.html", {"form":form, "form_title": "Nouveau fût", "form_button": "Créer le fût", "form_button_icon": "plus-square"})

@active_required
@login_required
@permission_required('gestion.change_keg')
def editKeg(request, pk):
    """
    Displays a :class:`gestion.forms.EditKegForm` to edit a :class:`gestion.models.Keg`.

    pk
        The primary key of the :class:`gestion.models.Keg` to edit.
    """
    keg = get_object_or_404(Keg, pk=pk)
    form = EditKegForm(request.POST or None, instance=keg)
    if(form.is_valid()):
        try:
            price_profile = PriceProfile.objects.get(use_for_draft=True)
        except:
            messages.error(request, "Aucun profil de prix n'est défini pour les pressions.")
            return redirect(reverse('preferences:priceProfilesIndex'))
        keg = form.save()
        # Update produtcs
        name = form.cleaned_data["name"][4:]
        pinte_price = compute_price(keg.amount/(2*keg.capacity), price_profile.a, price_profile.b, price_profile.c, price_profile.alpha)
        pinte_price = ceil(10*pinte_price)/10
        keg.pinte.deg = keg.deg
        keg.pinte.amount = pinte_price
        keg.pinte.name = "Pinte " + name
        keg.pinte.save()
        keg.demi.deg = keg.deg
        keg.demi.amount = ceil(5*pinte_price)/10
        keg.demi.name = "Demi " + name
        keg.demi.save()
        if(keg.galopin):
            keg.galopin.deg = keg.deg
            keg.galopin.amount = ceil(2.5 * pinte_price)/10
            keg.galopin.name = "Galopin " + name
            keg.galopin.save()
        messages.success(request, "Le fût a bien été modifié.")
        return redirect(reverse('gestion:kegsList'))
    return render(request, "form.html", {"form": form, "form_title": "Modifier le fût", "form_button": "Enregistrer", "form_button_icon": "pencil-alt"})

@active_required
@login_required
@permission_required('gestion.open_keg')
def openKeg(request):
    """
    Displays a :class:`gestion.forms.SelectPositiveKegForm` to open a :class:`gestion.models.Keg`.
    """
    form = SelectPositiveKegForm(request.POST or None)
    if(form.is_valid()):
        keg = form.cleaned_data['keg']
        previousKegHistory = KegHistory.objects.filter(keg=keg).filter(isCurrentKegHistory=True)
        for pkh in previousKegHistory:
            pkh.isCurrentKegHistory = False
            pkh.closingDate = timezone.now()
            pkh.save()
        kegHistory = KegHistory(keg = keg)
        kegHistory.save()
        keg.stockHold -= 1
        keg.is_active = True
        keg.save()
        if keg.pinte:
            keg.pinte.is_active = True
            keg.pinte.save()
        if keg.demi:
            keg.demi.is_active = True
            keg.demi.save()
        if keg.galopin:
            keg.galopin.is_active = True
            keg.galopin.save()
        messages.success(request, "Le fût a bien été percuté.")
        return redirect(reverse('gestion:kegsList'))
    return render(request, "form.html", {"form": form, "form_title": "Percuter un fût", "form_button": "Percuter", "form_button_icon": "fill-drip"})

@require_POST
@active_required
@login_required
@permission_required('gestion.open_keg')
def openDirectKeg(request, pk):
    """
    Opens a class:`gestion.models.Keg`.

    pk
        The primary key of the class:`gestion.models.Keg` to open.
    """
    keg = get_object_or_404(Keg, pk=pk)
    if(keg.stockHold > 0):
        previousKegHistory = KegHistory.objects.filter(keg=keg).filter(isCurrentKegHistory=True)
        for pkh in previousKegHistory:
            pkh.isCurrentKegHistory = False
            pkh.closingDate = timezone.now()
            pkh.save()
        kegHistory = KegHistory(keg = keg)
        kegHistory.save()
        keg.stockHold -= 1
        keg.is_active = True
        keg.save()
        if keg.pinte:
            keg.pinte.is_active = True
            keg.pinte.save()
        if keg.demi:
            keg.demi.is_active = True
            keg.demi.save()
        if keg.galopin:
            keg.galopin.is_active = True
            keg.galopin.save()
        messages.success(request, "Le fût a bien été percuté.")
    else:
        messages.error(request, "Il n'y a plus de fût de ce type en réserve.")
    return redirect(reverse('gestion:kegsList'))

@active_required
@login_required
@permission_required('gestion.close_keg')
def closeKeg(request):
    """
    Displays a :class:`gestion.forms.SelectPositiveKegForm` to open a :class:`gestion.models.Keg`.
    """
    form = SelectActiveKegForm(request.POST or None)
    if(form.is_valid()):
        keg = form.cleaned_data['keg']
        kegHistory = get_object_or_404(KegHistory, keg=keg, isCurrentKegHistory=True)
        kegHistory.isCurrentKegHistory = False
        kegHistory.closingDate = timezone.now()
        kegHistory.save()
        keg.is_active = False
        keg.save()
        if keg.pinte:
            keg.pinte.is_active = False
            keg.pinte.save()
        if keg.demi:
            keg.demi.is_active = False
            keg.demi.save()
        if keg.galopin:
            keg.galopin.is_active = False
            keg.galopin.save()
        messages.success(request, "Le fût a bien été fermé.")
        return redirect(reverse('gestion:kegsList'))
    return render(request, "form.html", {"form": form, "form_title": "Fermer un fût", "form_button": "Fermer le fût", "form_button_icon": "fill"})

@require_POST
@active_required
@login_required
@permission_required('gestion.close_keg')
def closeDirectKeg(request, pk):
    """
    Closes a class:`gestion.models.Keg`.

    pk
        The primary key of the class:`gestion.models.Keg` to open.
    """
    keg = get_object_or_404(Keg, pk=pk)
    if keg.is_active:
        kegHistory = get_object_or_404(KegHistory, keg=keg, isCurrentKegHistory=True)
        kegHistory.isCurrentKegHistory = False
        kegHistory.closingDate = timezone.now()
        kegHistory.save()
        keg.is_active = False
        keg.save()
        if keg.pinte:
            keg.pinte.is_active = False
            keg.pinte.save()
        if keg.demi:
            keg.demi.is_active = False
            keg.demi.save()
        if keg.galopin:
            keg.galopin.is_active = False
            keg.galopin.save()
        messages.success(request, "Le fût a bien été fermé.")
    else:
        messages.error(request, "Ce fût n'est pas percuté.")
    return redirect(reverse('gestion:kegsList'))

@active_required
@login_required
@permission_required('gestion.view_keg')
def kegsList(request):
    """
    Display the list of :class:`kegs <gestion.models.Keg>`.
    """
    kegs_active = KegHistory.objects.filter(isCurrentKegHistory=True)
    ids_actives = kegs_active.values('keg__id')
    kegs_inactive = Keg.objects.exclude(id__in = ids_actives)
    return render(request, "gestion/kegs_list.html", {"kegs_active": kegs_active, "kegs_inactive": kegs_inactive})

@active_required
@login_required
@permission_required('gestion.view_keghistory')
def kegH(request, pk):
    """
    Display the :class:`history <gestion.models.KegHistory>` of requested :class:`gestion.models.Keg`.
    """
    keg = get_object_or_404(Keg, pk=pk)
    kegHistory = KegHistory.objects.filter(keg=keg).order_by('-openingDate')
    return render(request, "gestion/kegh.html", {"keg": keg, "kegHistory": kegHistory})

class KegActiveAutocomplete(AutocompleteAccessMixin, autocomplete.Select2QuerySetView):
    """
    Autocomplete view for active :class:`kegs <gestion.models.Keg>`.
    """
    permissions = ('gestion.close_keg', 'gestion.view_keg')
    def get_queryset(self):
        qs = Keg.objects.filter(is_active = True)
        if self.q:
            qs = qs.filter(name__icontains=self.q)
        return qs

class KegPositiveAutocomplete(AutocompleteAccessMixin, autocomplete.Select2QuerySetView):
    """
    Autocomplete view for :class:`kegs <gestion.models.Keg>` with positive stockHold.
    """
    permissions = ('gestion.open_keg', 'gestion.view_keg')
    def get_queryset(self):
        qs = Keg.objects.filter(stockHold__gt = 0)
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
    if(form.is_valid()):
        product_ranking = form.cleaned_data['product'].ranking
    else:
        product_ranking = None
    return render(request, "gestion/ranking.html", {"bestBuyers": bestBuyers, "bestDrinkers": bestDrinkers, "product_ranking": product_ranking, "form": form})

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
        totals = {"Espèces": 0, "Lydia": 0, "Chèque": 0}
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
        value_especes, value_lydia, value_cheque = totals["Espèces"], totals["Lydia"], totals["Chèque"]
        now = timezone.now()
        return render_to_pdf(request, 'gestion/releve.tex', {"consumptions": consumptions, "menus": menus, "reloads": reloads, "refunds": refunds, "cotisations": cotisations, "begin": begin, "end": end, "now": now, "value_especes": value_especes, "value_lydia": value_lydia, "value_cheque": value_cheque}, filename="releve.pdf")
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

########## Compute price ##########

@active_required
@login_required
def compute_price_view(request):
    form = ComputePriceForm(request.POST or None)
    if form.is_valid():
        price_profile = form.cleaned_data["price_profile"]
        price = compute_price(form.cleaned_data["price"], price_profile.a, price_profile.b, price_profile.c, price_profile.alpha)
        form_p = "Le prix est " + str(ceil(100*price)/100) + " € (arrondi au centième) ou " + str(ceil(10*price)/10) + " € (arrondi au dixième)."
    else:
        form_p = ""
    return render(request, "form.html", {"form": form, "form_title": "Calcul de prix", "form_button": "Calculer", "form_button_icon": "calculator", "form_p": form_p})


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
