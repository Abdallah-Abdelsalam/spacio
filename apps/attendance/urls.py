from django.urls import path
from . import views

app_name = "attendance"

urlpatterns = [
    path("", views.session_list, name="list"),
    path("active/", views.active_sessions, name="active"),
    path("check-in/", views.check_in_view, name="check_in"),
    path("<int:session_id>/check-out/", views.check_out_view, name="check_out"),
    path("<int:session_id>/estimate/", views.estimate_api, name="estimate"),
]
