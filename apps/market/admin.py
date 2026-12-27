from django.contrib import admin
from .models import Ingredient, MarketOrder, OrderLine, Product, ProductIngredient


class OrderLineInline(admin.TabularInline):
    model = OrderLine
    extra = 0
    readonly_fields = ("unit_price", "unit_cost")


@admin.register(Product)
class ProductAdmin(admin.ModelAdmin):
    list_display = ("name", "cost_price", "sell_price", "stock_qty", "is_active")
    list_filter = ("is_active",)
    search_fields = ("name",)


@admin.register(MarketOrder)
class MarketOrderAdmin(admin.ModelAdmin):
    list_display = ("reference", "customer", "status", "total_amount", "created_at", "resolved_at")
    list_filter = ("status",)
    inlines = [OrderLineInline]
    readonly_fields = ("reference", "total_amount", "total_cost")


@admin.register(Ingredient)
class IngredientAdmin(admin.ModelAdmin):
    list_display = ("name", "unit", "stock_quantity", "reorder_threshold", "is_active", "is_low")
    list_filter = ("unit", "is_active")
    search_fields = ("name",)


@admin.register(ProductIngredient)
class ProductIngredientAdmin(admin.ModelAdmin):
    list_display = ("product", "ingredient", "quantity_per_unit")
    list_filter = ("ingredient",)
