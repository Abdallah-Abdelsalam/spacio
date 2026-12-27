from django import forms
from django.contrib.auth.forms import AuthenticationForm


class SpacioLoginForm(AuthenticationForm):
    """Staff login form (username + password)."""
    username = forms.CharField(
        label="Username",
        widget=forms.TextInput(attrs={"class": "form-control", "autofocus": True}),
    )
    password = forms.CharField(
        label="Password",
        widget=forms.PasswordInput(attrs={"class": "form-control"}),
    )


class CustomerLoginForm(AuthenticationForm):
    """Customer login form (phone number + 6-digit code)."""
    username = forms.CharField(
        label="Phone number",
        widget=forms.TextInput(attrs={
            "class": "form-control",
            "autofocus": True,
            "placeholder": "e.g. 01004128890",
            "autocomplete": "tel",
        }),
    )
    password = forms.CharField(
        label="Login code",
        widget=forms.PasswordInput(attrs={
            "class": "form-control",
            "placeholder": "6-digit code",
            "autocomplete": "one-time-code",
        }),
    )
