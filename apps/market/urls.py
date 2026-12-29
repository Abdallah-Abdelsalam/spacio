from django.urls import path
from . import views, ingredient_views

app_name = "market"

urlpatterns = [
    path("ingredients/", ingredient_views.ingredient_list, name="ingredients"),
    path("ingredients/new/", ingredient_views.ingredient_create, name="ingredient_create"),
    path("ingredients/<int:pk>/edit/", ingredient_views.ingredient_edit, name="ingredient_edit"),
    path("ingredients/<int:pk>/restock/", ingredient_views.ingredient_restock, name="ingredient_restock"),
    # Staff
    path("products/", views.product_list, name="products"),
    path("products/new/", views.product_create, name="product_create"),
    path("products/<int:pk>/edit/", views.product_edit, name="product_edit"),
    path("products/<int:pk>/delete/", views.product_delete, name="product_delete"),
    path("orders/", views.order_queue, name="orders"),
    path("orders/<int:pk>/fulfill/", views.order_fulfill, name="order_fulfill"),
    path("orders/<int:pk>/reject/", views.order_reject, name="order_reject"),
    path("orders/new/", views.staff_place_order, name="staff_place_order"),
]
