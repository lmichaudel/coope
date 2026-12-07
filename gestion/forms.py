from django import forms
from django.core.exceptions import ValidationError
from django.contrib.auth.models import User
from django.core.validators import MinValueValidator


from dal import autocomplete

from .models import Reload, Product, Menu, Category
from preferences.models import PaymentMethod

class ReloadForm(forms.ModelForm):
    """
    A form to create a :class:`~gestion.models.Reload`.
    """
    def __init__(self, *args, **kwargs):
        super(ReloadForm, self).__init__(*args, **kwargs)
        self.fields['PaymentMethod'].queryset = PaymentMethod.objects.filter(is_usable_in_reload=True, is_active=True, affect_balance=False)
        
    class Meta:
        model = Reload
        fields = ("customer", "amount", "PaymentMethod")
        widgets = {'customer': autocomplete.ModelSelect2(url='users:active-users-autocomplete', attrs={'data-minimum-input-length':2}), 'amount': forms.TextInput}

    def clean_amount(self):
        amount = self.cleaned_data["amount"]
        if amount is not None and amount <= 0:
            raise ValidationError("Le montant doit être strictement positif.")
        return amount


class ProductForm(forms.ModelForm):
    """
    A form to create and edit a :class:`~gestion.models.Product`.
    """
    class Meta:
        model = Product
        fields = "__all__"
        widgets = {'amount': forms.TextInput}

class MenuForm(forms.ModelForm):
    """
    A form to create and edit a :class:`~gestion.models.Menu`.
    """
    class Meta:
        model = Menu
        fields = "__all__"
        widgets = {'amount': forms.TextInput}

class SearchProductForm(forms.Form):
    """
    A form to search a :class:`~gestion.models.Product`.
    """
    product = forms.ModelChoiceField(queryset=Product.objects.all(), required=True, label="Produit", widget=autocomplete.ModelSelect2(url='gestion:products-autocomplete', attrs={'data-minimum-input-length':2}))

class SearchMenuForm(forms.Form):
    """
    A form to search a :class:`~gestion.models.Menu`.
    """
    menu = forms.ModelChoiceField(queryset=Menu.objects.all(), required=True, label="Menu", widget=autocomplete.ModelSelect2(url='gestion:menus-autocomplete', attrs={'data-minimum-input-length':2}))

class GestionForm(forms.Form):
    """
    A form for the :func:`~gestion.views.manage` view.
    """
    client = forms.ModelChoiceField(queryset=User.objects.filter(is_active=True), required=True, label="Client", widget=autocomplete.ModelSelect2(url='users:active-users-autocomplete', attrs={'data-minimum-input-length':2}))
    product = forms.ModelChoiceField(queryset=Product.objects.filter(is_active=True), required=True, label="Produit", widget=autocomplete.ModelSelect2(url='gestion:active-products-autocomplete', attrs={'data-minimum-input-length':2}))

class GenerateReleveForm(forms.Form):
    """
    A form to generate a releve.
    """
    begin = forms.DateTimeField(label="Date de début")
    end = forms.DateTimeField(label="Date de fin")

class CategoryForm(forms.ModelForm):
    """
    A form to create and edit a :class:`~gestion.models.Category`.
    """
    class Meta:
        model = Category
        fields = "__all__"

class SearchCategoryForm(forms.Form):
    """
    A form to search a :class:`~gestion.models.Category`.
    """
    category = forms.ModelChoiceField(queryset=Category.objects.all(), required=True, label="Catégorie", widget=autocomplete.ModelSelect2(url='gestion:categories-autocomplete', attrs={'data-minimum-input-length':2}))

class GenerateInvoiceForm(forms.Form):
    """
    A form to generate an invoice
    """
    invoice_date = forms.CharField(label="Date")
    invoice_number = forms.CharField(label="Numéro", help_text="Au format 19018, sans le préfixe FE")
    invoice_place = forms.CharField(label="Lieu")
    invoice_object = forms.CharField(label="Objet")
    invoice_description = forms.CharField(label="Description", required=False)
    client_name = forms.CharField(label="Nom du client")
    client_address_fisrt_line = forms.CharField(label="Première ligne d'adresse")
    client_address_second_line = forms.CharField(label="Deuxième ligne d'adresse")
    products = forms.CharField(widget=forms.Textarea, label="Produits", help_text="Un produit par ligne, au format nom;prix;quantité")

class SalesStatsForm(forms.Form):
    """
    Filters of the sales statistics page (:func:`~gestion.views.sales_stats`). Sent with GET.
    """
    GRANULARITY_CHOICES = (
        ("auto", "Automatique"),
        ("hour", "Par heure"),
        ("day", "Par jour"),
        ("week", "Par semaine"),
        ("month", "Par mois"),
    )
    begin = forms.DateField(label="Du", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    end = forms.DateField(label="Au (inclus)", widget=forms.DateInput(attrs={"type": "date"}, format="%Y-%m-%d"))
    granularity = forms.ChoiceField(choices=GRANULARITY_CHOICES, label="Regroupement", initial="auto")
    products = forms.ModelMultipleChoiceField(queryset=Product.objects.all(), required=False, label="Produits", widget=autocomplete.ModelSelect2Multiple(url='gestion:products-autocomplete', attrs={'data-placeholder': "Tous les produits"}))
    category = forms.ModelChoiceField(queryset=Category.objects.all(), required=False, label="Catégorie", empty_label="Toutes les catégories")
    payment_method = forms.ModelChoiceField(queryset=PaymentMethod.objects.all(), required=False, label="Moyen de paiement", empty_label="Tous les moyens de paiement")
    include_menus = forms.BooleanField(required=False, label="Compter les produits vendus dans des menus")

    def clean(self):
        cleaned_data = super().clean()
        begin, end = cleaned_data.get("begin"), cleaned_data.get("end")
        if begin and end and end < begin:
            raise ValidationError("La date de fin doit être après la date de début.")
        return cleaned_data
