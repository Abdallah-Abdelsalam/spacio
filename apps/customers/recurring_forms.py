from datetime import date, timedelta, time

from django import forms
from django.utils.translation import gettext_lazy as _

from .requests_models import RecurringBooking


WEEKDAY_CHOICES = [
    ("0", _("Monday")),
    ("1", _("Tuesday")),
    ("2", _("Wednesday")),
    ("3", _("Thursday")),
    ("4", _("Friday")),
    ("5", _("Saturday")),
    ("6", _("Sunday")),
]


class RecurringBookingForm(forms.Form):
    time_of_day = forms.TimeField(
        label=_("Start time"),
        widget=forms.TimeInput(attrs={"type": "time", "class": "form-control"}),
        initial=time(9, 0),
    )
    duration_minutes = forms.ChoiceField(
        label=_("Duration"),
        choices=[(m, f"{m} min") for m in (30, 60, 90, 120, 180)],
        initial=60,
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    pattern = forms.ChoiceField(
        label=_("Repeat"),
        choices=[
            ("daily", _("Every day")),
            ("weekdays", _("Weekdays only (Sun–Thu)")),
            ("weekly", _("Specific weekdays")),
        ],
        initial="daily",
        widget=forms.Select(attrs={"class": "form-select"}),
    )
    weekdays = forms.MultipleChoiceField(
        label=_("Weekdays"),
        choices=WEEKDAY_CHOICES,
        required=False,
        widget=forms.CheckboxSelectMultiple(attrs={"class": "checkbox-list"}),
    )
    start_date = forms.DateField(
        label=_("First day"),
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    end_date = forms.DateField(
        label=_("Last day"),
        widget=forms.DateInput(attrs={"type": "date", "class": "form-control"}),
    )
    skip_fridays = forms.BooleanField(
        label=_("Skip Fridays"),
        required=False,
        initial=True,
    )
    skip_weekends = forms.BooleanField(
        label=_("Skip weekends"),
        required=False,
    )

    def clean(self):
        cleaned = super().clean()
        sd = cleaned.get("start_date")
        ed = cleaned.get("end_date")
        if sd and ed:
            if ed < sd:
                self.add_error("end_date", _("End date must be on or after start date."))
            elif (ed - sd).days > 400:
                self.add_error("end_date", _("Booking window cannot exceed 400 days."))
        pattern = cleaned.get("pattern")
        weekdays = cleaned.get("weekdays") or []
        if pattern == "weekly" and not weekdays:
            self.add_error("weekdays", _("Pick at least one weekday."))
        return cleaned
