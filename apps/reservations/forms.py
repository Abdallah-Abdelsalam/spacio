from django import forms
from .models import Reservation


class ReservationForm(forms.ModelForm):
    class Meta:
        model = Reservation
        fields = ["customer", "room", "reserved_for", "expected_duration_minutes", "notes"]
        widgets = {
            "customer": forms.Select(attrs={"class": "form-select"}),
            "room": forms.Select(attrs={"class": "form-select"}),
            "reserved_for": forms.DateTimeInput(attrs={"class": "form-control", "type": "datetime-local"}),
            "expected_duration_minutes": forms.NumberInput(attrs={"class": "form-control"}),
            "notes": forms.Textarea(attrs={"class": "form-control", "rows": 2}),
        }
