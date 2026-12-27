from django.urls import path
from . import views, admin_views, admin_recurring

app_name = "customers"

urlpatterns = [
    path("", views.customer_list, name="list"),
    path("new/", views.customer_create, name="create"),
    path("<int:pk>/", views.customer_detail, name="detail"),
    path("<int:pk>/edit/", views.customer_edit, name="edit"),
    path("<int:pk>/reset-code/", views.customer_reset_code, name="reset_code"),

    # Staff-side request management
    path("requests/", admin_views.request_list, name="requests"),
    path("requests/<int:pk>/approve/", admin_views.request_approve, name="request_approve"),
    path("requests/<int:pk>/reject/", admin_views.request_reject, name="request_reject"),
    path("recurring/new/", admin_recurring.admin_recurring_new, name="recurring_new_admin"),
    path("recurring/<int:pk>/approve-all/", admin_views.recurring_approve_all, name="recurring_approve_all"),
    path("recurring/<int:pk>/reject-all/", admin_views.recurring_reject_all, name="recurring_reject_all"),
]
