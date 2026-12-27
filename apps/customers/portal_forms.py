from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Customer


class CustomerRegistrationForm(forms.Form):
    full_name = forms.CharField(
        label=_("Full name"),
        max_length=120,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "e.g. Jane Farouk",
            "autocomplete": "name",
        }),
    )
    phone = forms.CharField(
        label=_("Phone number"),
        max_length=30,
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "placeholder": "e.g. 01004128890",
            "autocomplete": "tel",
            "required": True,
        }),
        help_text=_("You'll log in with this phone number."),
    )
    email = forms.EmailField(
        label=_("Email (optional)"),
        required=False,
        widget=forms.EmailInput(attrs={
            "class": "form-control",
            "autocomplete": "email",
        }),
    )

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if not phone:
            raise forms.ValidationError(_("Phone number is required."))
        if Customer.objects.filter(phone=phone).exists():
            raise forms.ValidationError(
                _("This phone number is already registered. Try logging in instead.")
            )
        return phone
