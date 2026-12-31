from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path, include
from django.views.generic import RedirectView
from apps.accounts.views import dashboard_view

from django.conf.urls.i18n import i18n_patterns  # noqa: F401

from django.views.i18n import set_language

urlpatterns = [
    path("i18n/setlang/", set_language, name="set_language"),
    path("admin/", admin.site.urls),
    path("", RedirectView.as_view(pattern_name="portal:login", permanent=False)),
    path("dashboard/", dashboard_view, name="dashboard"),
    path("accounts/", include("apps.accounts.urls", namespace="accounts")),
    path("portal/", include("apps.customers.portal_urls", namespace="portal")),
    path("rooms/", include("apps.rooms.urls", namespace="rooms")),
    path("customers/", include("apps.customers.urls", namespace="customers")),
    path("reservations/", include("apps.reservations.urls", namespace="reservations")),
    path("sessions/", include("apps.attendance.urls", namespace="attendance")),
    path("billing/", include("apps.billing.urls", namespace="billing")),
    path("market/", include("apps.market.urls", namespace="market")),
    path("portal/market/", include("apps.market.portal_urls", namespace="market_portal")),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
