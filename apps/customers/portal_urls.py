from django.urls import path
from . import portal_views

app_name = "portal"

urlpatterns = [
    path("login/", portal_views.portal_login, name="login"),
    path("register/", portal_views.portal_register, name="register"),
    path("logout/", portal_views.portal_logout, name="logout"),
    path("", portal_views.portal_home, name="home"),
    path("rooms/", portal_views.portal_rooms, name="rooms"),
    path("rooms/<int:room_id>/request/", portal_views.portal_request_room, name="request_room"),
    path("requests/<int:request_id>/cancel/", portal_views.portal_cancel_request, name="cancel_request"),
    path("checkout/invoice/<int:pk>/", portal_views.portal_checkout_invoice, name="checkout_invoice"),
    path("dismiss-code/", portal_views.portal_dismiss_code, name="dismiss_code"),
]
