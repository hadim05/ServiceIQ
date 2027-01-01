from django.contrib import admin
from django.urls import path
from orders import views
from django.contrib.auth import views as auth_views

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", views.home, name="home"),
    path("products/add/", views.add_product, name="add_product"),
    path("products/<int:product_id>/edit/", views.edit_product, name="edit_product"),
    path("products/<int:product_id>/delete/", views.delete_product, name="delete_product"),
    path("orders/create/", views.create_order, name="create_order"), 
    path("orders/", views.order_dashboard, name="order_dashboard"),
    path("orders/<int:order_id>/update-status/", views.update_order_status, name="update_order_status"),
    path("kitchen/", views.kitchen_dashboard, name="kitchen_dashboard"),
    path("sales/", views.sales_dashboard, name="sales_dashboard"),
    path("api/", views.api_home, name="api_home"),
    path("api/orders/", views.api_orders, name="api_orders"),
    path("api/orders/<int:order_id>/", views.api_order_detail, name="api_order_detail"),
    path("api/orders/create/", views.api_create_order, name="api_create_order"),
    path("api/products/", views.api_products, name="api_products"),
    path("login-redirect/", views.login_redirect, name="login_redirect"),
    path(
    "login/",
    auth_views.LoginView.as_view(
        template_name="orders/login.html"
    ),
    name="login"
),
path(
    "logout/",
    auth_views.LogoutView.as_view(),
    name="logout"
),
path(
    "api/kitchen/",
    views.api_kitchen_orders,
    name="api_kitchen_orders"
),
]

