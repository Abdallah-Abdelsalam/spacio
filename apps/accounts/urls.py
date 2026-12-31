from django.urls import path
from django.contrib.auth import views as auth_views
from .forms import SpacioLoginForm
from . import worker_views
from .views import pending_counts_api

app_name = "accounts"

urlpatterns = [
    path("workers/", worker_views.worker_list, name="workers"),
    path("workers/export/", worker_views.worker_export_csv, name="worker_export_csv"),
    path("workers/new/", worker_views.worker_create, name="worker_create"),
    path("workers/<int:pk>/edit/", worker_views.worker_edit, name="worker_edit"),
    path("workers/<int:pk>/toggle/", worker_views.worker_toggle, name="worker_toggle"),
    path("login/", auth_views.LoginView.as_view(
        template_name="authentication/login.html",
        authentication_form=SpacioLoginForm,
    ), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("api/pending-counts/", pending_counts_api, name="pending_counts_api"),
]
