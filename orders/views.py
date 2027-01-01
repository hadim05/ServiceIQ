import json

from django.shortcuts import render, redirect, get_object_or_404
from django.db import transaction
from django.utils import timezone
from django.http import JsonResponse
from django.views.decorators.http import require_GET, require_POST
from django.contrib.auth.decorators import login_required

from .models import Product, Order, OrderItem
from .forms import ProductForm
from .decorators import role_required, api_role_required
from django.http import HttpResponseForbidden
from .services import create_order_service, OrderCreationError
from django.db.models.deletion import ProtectedError
from django.urls import reverse


@role_required("Manager", "Cashier")
def home(request):
    products = Product.objects.all().order_by("name")

    total_products = products.count()

    in_stock = products.filter(
        stock__gt=0
    ).count()

    low_stock = products.filter(
        stock__gt=0,
        stock__lte=10
    ).count()

    out_of_stock = products.filter(
        stock=0
    ).count()

    context = {
        "products": products,
        "total_products": total_products,
        "in_stock": in_stock,
        "low_stock": low_stock,
        "out_of_stock": out_of_stock
    }

    return render(request, "orders/products.html", context)

@role_required("Manager")
def add_product(request):
    if request.method == "POST":
        form = ProductForm(request.POST)

        if form.is_valid():
            form.save()
            return redirect("home")

    else:
        form = ProductForm()

    return render(request, "orders/add_product.html", {
        "form": form
    })


@role_required("Manager")
def edit_product(request, product_id):
    product = get_object_or_404(Product, id=product_id)

    if request.method == "POST":
        form = ProductForm(request.POST, instance=product)

        if form.is_valid():
            form.save()
            return redirect("home")

    else:
        form = ProductForm(instance=product)

    return render(request, "orders/edit_product.html", {
        "form": form,
        "product": product
    })


@role_required("Manager")
def delete_product(request, product_id):
    product = get_object_or_404(Product, id=product_id)

    error = None

    if request.method == "POST":

        try:
            product.delete()

            return redirect("home")

        except ProtectedError:
            error = (
                "This product cannot be deleted because "
                "it is associated with existing orders."
            )

    context = {
        "product": product,
        "error": error
    }

    return render(
        request,
        "orders/delete_product.html",
        context
    )


@role_required("Manager", "Cashier")
def create_order(request):
    products = Product.objects.all().order_by("name")
    error = None

    if request.method == "POST":
        requested_products = {}

        for product in products:
            quantity_text = request.POST.get(
                f"quantity_{product.id}", "0"
            )

            try:
                quantity = int(quantity_text)
            except (ValueError, TypeError):
                error = "Please enter valid quantities."
                break

            if quantity < 0:
                error = "Quantities cannot be negative."
                break

            if quantity > 0:
                requested_products[product.id] = quantity

        if not error:
            try:
                create_order_service(requested_products)
                return redirect("home")

            except OrderCreationError as exc:
                error = str(exc)

    return render(
        request,
        "orders/create_order.html",
        {
            "products": products,
            "error": error
        }
    )

@role_required("Manager", "Cashier")
def order_dashboard(request):
    orders = Order.objects.prefetch_related(
        "items__product"
    ).order_by("-created_at")

    pending_count = orders.filter(
        status="pending"
    ).count()

    preparing_count = orders.filter(
        status="preparing"
    ).count()

    ready_count = orders.filter(
        status="ready"
    ).count()

    completed_count = orders.filter(
        status="completed"
    ).count()

    for order in orders:
        order.total = sum(
            item.total_price for item in order.items.all()
        )

    context = {
        "orders": orders,
        "pending_count": pending_count,
        "preparing_count": preparing_count,
        "ready_count": ready_count,
        "completed_count": completed_count
    }

    return render(
        request,
        "orders/order_dashboard.html",
        context
    )


@role_required("Manager", "Kitchen")
def update_order_status(request, order_id):
    if request.method != "POST":
        return redirect("order_dashboard")

    with transaction.atomic():
        order = get_object_or_404(
            Order.objects.select_for_update(),
            id=order_id
        )

        next_status = {
            "pending": "preparing",
            "preparing": "ready",
            "ready": "completed"
        }

        if order.status in next_status:
            order.status = next_status[order.status]
            order.save(update_fields=["status"])

    if request.POST.get("source") == "kitchen":
        return redirect("kitchen_dashboard")

    return redirect("order_dashboard")


@role_required("Manager", "Kitchen")
def kitchen_dashboard(request):
    orders = Order.objects.exclude(
        status="completed"
    ).prefetch_related(
        "items__product"
    ).order_by("created_at")

    pending_count = orders.filter(
        status="pending"
    ).count()

    preparing_count = orders.filter(
        status="preparing"
    ).count()

    ready_count = orders.filter(
        status="ready"
    ).count()

    for order in orders:
        order.total = sum(
            item.total_price for item in order.items.all()
        )

    context = {
        "orders": orders,
        "pending_count": pending_count,
        "preparing_count": preparing_count,
        "ready_count": ready_count
    }

    return render(
        request,
        "orders/kitchen_dashboard.html",
        context
    )


@role_required("Manager")
def sales_dashboard(request):
    completed_orders = Order.objects.filter(
        status="completed"
    ).prefetch_related("items__product")

    today = timezone.localdate()

    today_orders = completed_orders.filter(
        created_at__date=today
    )

    today_revenue = sum(
        item.total_price
        for order in today_orders
        for item in order.items.all()
    )

    total_completed_orders = completed_orders.count()

    total_revenue = sum(
        item.total_price
        for order in completed_orders
        for item in order.items.all()
    )

    if total_completed_orders > 0:
        average_order_value = (
            total_revenue / total_completed_orders
        )
    else:
        average_order_value = 0

    product_sales = {}
    daily_sales = {}

    for order in completed_orders:

        sale_date = timezone.localtime(
            order.created_at
        ).date()

        order_total = sum(
            item.total_price
            for item in order.items.all()
        )

        daily_sales[sale_date] = (
            daily_sales.get(sale_date, 0) + order_total
        )

        for item in order.items.all():

            product_name = item.product.name

            product_sales[product_name] = (
                product_sales.get(product_name, 0)
                + item.quantity
            )

    sorted_products = sorted(
        product_sales.items(),
        key=lambda item: item[1],
        reverse=True
    )

    sorted_daily_sales = sorted(
        daily_sales.items(),
        key=lambda item: item[0],
        reverse=True
    )

    # Prepare revenue chart data

    chart_sales = sorted(
        sorted_daily_sales,
        key=lambda item: item[0]
    )

    revenue_chart = {
        "labels": [
            date.strftime("%d %b")
            for date, revenue in chart_sales
        ],
        "values": [
            float(revenue)
            for date, revenue in chart_sales
        ]
    }

    # Prepare best-selling products chart data

    products_chart = {
        "labels": [
            name
            for name, quantity in sorted_products[:5]
        ],
        "values": [
            quantity
            for name, quantity in sorted_products[:5]
        ]
    }

    # Pass data to the template

    context = {
        "total_revenue": total_revenue,
        "total_completed_orders": total_completed_orders,
        "average_order_value": average_order_value,
        "sorted_products": sorted_products,
        "today_revenue": today_revenue,
        "sorted_daily_sales": sorted_daily_sales,
        "revenue_chart": revenue_chart,
        "products_chart": products_chart
    }

    return render(
        request,
        "orders/sales_dashboard.html",
        context
    )


@api_role_required("Manager", "Cashier", "Kitchen")
def api_home(request):
    data = {
        "message": "Welcome to the ServiceIQ API"
    }

    return JsonResponse(data)


@api_role_required("Manager", "Cashier", "Kitchen")
@require_GET
def api_orders(request):
    orders = Order.objects.all()

    data = []

    for order in orders:
        data.append({
            "id": order.id,
            "status": order.status
        })

    return JsonResponse(data, safe=False)


@api_role_required("Manager", "Cashier", "Kitchen")
def api_order_detail(request, order_id):
    try:
        order = Order.objects.get(id=order_id)

    except Order.DoesNotExist:
        return JsonResponse(
            {"error": "Order not found"},
            status=404
        )

    data = {
        "id": order.id,
        "status": order.status
    }

    return JsonResponse(data)


@api_role_required("Manager", "Cashier")
@require_POST
def api_create_order(request):
    try:
        data = json.loads(request.body)
    except (json.JSONDecodeError, UnicodeDecodeError):
        return JsonResponse(
            {"error": "Invalid JSON"},
            status=400
        )

    if not isinstance(data, dict):
        return JsonResponse(
            {"error": "Expected a JSON object"},
            status=400
        )

    items = data.get("items")

    if not isinstance(items, list) or not items:
        return JsonResponse(
            {"error": "Items must be a non-empty list"},
            status=400
        )

    requested_products = {}

    for item in items:
        if not isinstance(item, dict):
            return JsonResponse(
                {"error": "Each item must be an object"},
                status=400
            )

        product_id = item.get("product_id")
        quantity = item.get("quantity")

        if type(product_id) is not int or product_id <= 0:
            return JsonResponse(
                {"error": "Product ID must be a positive integer"},
                status=400
            )

        if type(quantity) is not int or quantity <= 0:
            return JsonResponse(
                {"error": "Quantity must be a positive integer"},
                status=400
            )

        requested_products[product_id] = (
            requested_products.get(product_id, 0) + quantity
        )

    try:
        order, total = create_order_service(
            requested_products
        )

    except OrderCreationError as exc:
        if exc.code == "product_not_found":
            return JsonResponse(
                {"error": "Product not found"},
                status=404
            )

        if exc.code == "insufficient_stock":
            return JsonResponse(
                {
                    "error": "Insufficient stock",
                    "product_id": exc.details["product_id"],
                    "available_stock": exc.details["available_stock"]
                },
                status=400
            )

        return JsonResponse(
            {"error": str(exc)},
            status=400
        )

    return JsonResponse(
        {
            "message": "Order created successfully",
            "order_id": order.id,
            "status": order.status,
            "total": total
        },
        status=201
    )

@api_role_required("Manager", "Cashier")
@require_GET
def api_products(request):
    products = Product.objects.all()

    data = []

    for product in products:
        data.append({
            "id": product.id,
            "name": product.name,
            "price": product.price,
            "stock": product.stock
        })

    return JsonResponse(data, safe=False)
    
@login_required
def login_redirect(request):

    if request.user.is_superuser:
        return redirect("sales_dashboard")

    if request.user.groups.filter(name="Manager").exists():
        return redirect("sales_dashboard")

    if request.user.groups.filter(name="Cashier").exists():
        return redirect("order_dashboard")

    if request.user.groups.filter(name="Kitchen").exists():
        return redirect("kitchen_dashboard")

    return HttpResponseForbidden(
        "No role assigned. Please contact your manager."
    )

@api_role_required("Manager", "Kitchen")
@require_GET
def api_kitchen_orders(request):

    orders = Order.objects.exclude(
        status="completed"
    ).prefetch_related(
        "items__product"
    ).order_by("created_at")

    orders_data = []

    for order in orders:

        items_data = []

        for item in order.items.all():

            items_data.append({
                "name": item.product.name,
                "quantity": item.quantity
            })

        orders_data.append({
            "id": order.id,

            "update_url": reverse(
                "update_order_status",
                args=[order.id]
            ),

            "status": order.status,

            "status_display": order.get_status_display(),

            "created_at": timezone.localtime(
                order.created_at
            ).strftime("%d %b %Y, %H:%M"),

            "items": items_data
        })

    return JsonResponse({
        "orders": orders_data,

        "pending_count": orders.filter(
            status="pending"
        ).count(),

        "preparing_count": orders.filter(
            status="preparing"
        ).count(),

        "ready_count": orders.filter(
            status="ready"
        ).count()
    })