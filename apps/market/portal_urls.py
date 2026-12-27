from django.urls import path
from . import portal_views

app_name = "market_portal"

urlpatterns = [
    path("", portal_views.shop, name="shop"),
    path("order/", portal_views.place_order_view, name="place_order"),
    path("orders/<int:pk>/cancel/", portal_views.cancel_order_view, name="cancel_order"),
]
