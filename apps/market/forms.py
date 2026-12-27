from decimal import Decimal

from django import forms
from django.forms import inlineformset_factory
from django.utils.translation import gettext_lazy as _

from .models import Ingredient, Product, ProductIngredient


class ProductForm(forms.ModelForm):
    class Meta:
        model = Product
        fields = ["name", "description", "image", "cost_price", "sell_price", "stock_qty", "is_active"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
            "cost_price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "sell_price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "stock_qty": forms.NumberInput(attrs={"class": "form-control"}),
        }

    def clean(self):
        cleaned = super().clean()
        cost = cleaned.get("cost_price")
        sell = cleaned.get("sell_price")
        if cost is not None and sell is not None and sell < cost:
            raise forms.ValidationError(_("Sell price should be ≥ cost price."))
        return cleaned


class ProductIngredientForm(forms.ModelForm):
    class Meta:
        model = ProductIngredient
        fields = ["ingredient", "quantity_per_unit"]
        widgets = {
            "ingredient": forms.Select(attrs={"class": "form-select"}),
            "quantity_per_unit": forms.NumberInput(attrs={
                "class": "form-control",
                "step": "0.01",
                "min": "0",
                "placeholder": "0.00",
            }),
        }

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["ingredient"].queryset = Ingredient.objects.filter(is_active=True).order_by("name")

    def clean_quantity_per_unit(self):
        q = self.cleaned_data.get("quantity_per_unit")
        if q is not None and q <= 0:
            raise forms.ValidationError(_("Quantity must be greater than zero."))
        return q


ProductIngredientFormSet = inlineformset_factory(
    Product,
    ProductIngredient,
    form=ProductIngredientForm,
    extra=3,
    can_delete=True,
    min_num=0,
    validate_min=False,
)
