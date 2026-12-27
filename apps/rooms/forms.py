from django import forms
from .models import Room


class RoomForm(forms.ModelForm):
    class Meta:
        model = Room
        fields = ["name", "description", "capacity", "is_active", "first_hour_price", "additional_hour_price"]
        widgets = {
            "name": forms.TextInput(attrs={"class": "form-control"}),
            "description": forms.Textarea(attrs={"class": "form-control", "rows": 3}),
            "capacity": forms.NumberInput(attrs={"class": "form-control"}),
            "first_hour_price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
            "additional_hour_price": forms.NumberInput(attrs={"class": "form-control", "step": "0.01"}),
        }

    def clean_first_hour_price(self):
        v = self.cleaned_data["first_hour_price"]
        if v < 0:
            raise forms.ValidationError("Price cannot be negative.")
        return v

    def clean_additional_hour_price(self):
        v = self.cleaned_data["additional_hour_price"]
        if v < 0:
            raise forms.ValidationError("Price cannot be negative.")
        return v
