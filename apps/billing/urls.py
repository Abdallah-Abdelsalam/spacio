from django.urls import path
from . import views, subscription_views

app_name = "billing"

urlpatterns = [
    path("subscriptions/new/", subscription_views.subscription_create, name="subscription_create"),
    path("packages/", subscription_views.package_list, name="packages"),
    path("packages/new/", subscription_views.package_create, name="package_create"),
    path("packages/<int:pk>/edit/", subscription_views.package_edit, name="package_edit"),
    path("packages/<int:pk>/toggle/", subscription_views.package_toggle, name="package_toggle"),
    path("subscriptions/", subscription_views.subscription_list, name="subscriptions"),
    path("subscriptions/new/<int:customer_id>/", subscription_views.subscription_create_for_customer, name="subscription_create_for_customer"),
    path("subscriptions/<int:pk>/cancel/", subscription_views.subscription_cancel, name="subscription_cancel"),
    path("", views.invoice_list, name="list"),
    path("export/", views.export_invoices_csv, name="export"),
    path("<int:pk>/", views.invoice_detail, name="detail"),
    path("<int:pk>/pay/", views.invoice_mark_paid, name="mark_paid"),
    path("<int:pk>/payment/", views.invoice_record_payment, name="record_payment"),
]
