from django import forms
from django.utils.translation import gettext_lazy as _

from .models import Customer


class CustomerForm(forms.ModelForm):
    class Meta:
        model = Customer
        fields = ["full_name", "phone", "email", "notes", "is_walk_in"]
        widgets = {
            "full_name": forms.TextInput(attrs={"class": "form-control", "required": True}),
            "phone": forms.TextInput(attrs={"class": "form-control", "required": True,
                                            "placeholder": "e.g. 01004128890"}),
            "email": forms.EmailInput(attrs={"class": "form-control"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
        }

    def clean_phone(self):
        phone = (self.cleaned_data.get("phone") or "").strip()
        if not phone:
            raise forms.ValidationError(_("Phone number is required."))
        # Unique across customers.
        qs = Customer.objects.filter(phone=phone)
        if self.instance.pk:
            qs = qs.exclude(pk=self.instance.pk)
        if qs.exists():
            raise forms.ValidationError(_("A customer with that phone number already exists."))
        return phone

    def save(self, commit=True):
        customer = super().save(commit=commit)
        if commit:
            # Always ensure a linked user. On create, a code is generated.
            generated = customer.ensure_user_account()
            self.generated_password = generated
        return customer
