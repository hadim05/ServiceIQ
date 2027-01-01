from datetime import datetime, timedelta
from decimal import Decimal
from unittest.mock import patch
from django.contrib.auth import get_user_model
from django.contrib.auth.models import User, Group
from django.test import TestCase, Client
from django.utils import timezone
from .services import create_order_service, OrderCreationError
from django.urls import reverse
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier
from django.db import connections
from django.test import TransactionTestCase, skipUnlessDBFeature

from .models import Product, Order, OrderItem
class OrderTests(TestCase):

    def setUp(self):
        manager_group, _ = Group.objects.get_or_create(name="Manager")
        self.user = get_user_model().objects.create_user(username="test_manager")
        self.user.groups.add(manager_group)
        self.client.force_login(self.user)


    # TEST 1: New orders should start as pending
    def test_new_order_starts_pending(self):
        order = Order.objects.create()

        self.assertEqual(order.status, "pending")

    # TEST 2: Pending orders should advance to preparing
    def test_pending_order_moves_to_preparing(self):
        order = Order.objects.create(status="pending")

        response = self.client.post(
            f"/orders/{order.id}/update-status/"
        )

        order.refresh_from_db()

        self.assertEqual(order.status, "preparing")
        self.assertEqual(response.status_code, 302)

    # TEST 3: Completed orders cannot advance further
    def test_completed_order_cannot_advance(self):
        order = Order.objects.create(status="completed")

        response = self.client.post(
            f"/orders/{order.id}/update-status/"
        )

        order.refresh_from_db()

        self.assertEqual(order.status, "completed")
        self.assertEqual(response.status_code, 302)

    # TEST 4: Kitchen dashboard excludes completed orders
    def test_kitchen_dashboard_excludes_completed_orders(self):
        pending_order = Order.objects.create(status="pending")
        completed_order = Order.objects.create(status="completed")

        response = self.client.get("/kitchen/")

        self.assertEqual(response.status_code, 200)
        self.assertIn(pending_order, response.context["orders"])
        self.assertNotIn(completed_order, response.context["orders"])

    # TEST 5: Creating an order reduces stock
    def test_creating_order_reduces_product_stock(self):
        product = Product.objects.create(
            name="Beef Burger",
            price=Decimal("8.50"),
            stock=10
        )

        response = self.client.post(
            "/orders/create/",
            {
                f"quantity_{product.id}": "3"
            }
        )

        product.refresh_from_db()

        self.assertEqual(product.stock, 7)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(response.status_code, 302)

    # TEST 6: Reject orders with insufficient stock
    def test_order_rejected_when_stock_is_insufficient(self):
        product = Product.objects.create(
            name="Beef Burger",
            price=Decimal("8.50"),
            stock=5
        )

        response = self.client.post(
            "/orders/create/",
            {
                f"quantity_{product.id}": "10"
            }
        )

        product.refresh_from_db()

        self.assertEqual(product.stock, 5)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(response.status_code, 200)

    # TEST 7: Orders can contain multiple products
    def test_order_with_multiple_products(self):
        beef_burger = Product.objects.create(
            name="Beef Burger",
            price=Decimal("8.50"),
            stock=10
        )

        chicken_burger = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.50"),
            stock=8
        )

        response = self.client.post(
            "/orders/create/",
            {
                f"quantity_{beef_burger.id}": "2",
                f"quantity_{chicken_burger.id}": "3"
            }
        )

        beef_burger.refresh_from_db()
        chicken_burger.refresh_from_db()

        self.assertEqual(beef_burger.stock, 8)
        self.assertEqual(chicken_burger.stock, 5)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderItem.objects.count(), 2)
        self.assertEqual(response.status_code, 302)

    # TEST 8: Reject an entire multi-product order if stock is insufficient
    def test_multi_product_order_rejected_if_one_has_insufficient_stock(self):
        beef_burger = Product.objects.create(
            name="Beef Burger",
            price=Decimal("8.50"),
            stock=10
        )

        chicken_burger = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.50"),
            stock=3
        )

        response = self.client.post(
            "/orders/create/",
            {
                f"quantity_{beef_burger.id}": "2",
                f"quantity_{chicken_burger.id}": "5"
            }
        )

        beef_burger.refresh_from_db()
        chicken_burger.refresh_from_db()

        self.assertEqual(beef_burger.stock, 10)
        self.assertEqual(chicken_burger.stock, 3)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)
        self.assertEqual(response.status_code, 200)

    # TEST 9: OrderItems preserve original prices and quantities
    def test_order_item_preserves_quantity_and_original_price(self):
        product = Product.objects.create(
            name="Beef Burger",
            price=Decimal("8.50"),
            stock=10
        )

        self.client.post(
            "/orders/create/",
            {
                f"quantity_{product.id}": "2"
            }
        )

        order = Order.objects.get()
        item = order.items.get(product=product)

        self.assertEqual(item.quantity, 2)
        self.assertEqual(item.unit_price, Decimal("8.50"))
        self.assertEqual(item.total_price, Decimal("17.00"))

        product.price = Decimal("10.00")
        product.save()

        item.refresh_from_db()

        self.assertEqual(item.unit_price, Decimal("8.50"))
        self.assertEqual(item.total_price, Decimal("17.00"))

    # TEST 10: Order creation rolls back if saving an OrderItem fails
    def test_order_creation_rolls_back_on_failure(self):
        product = Product.objects.create(
            name="Test Burger",
            price=Decimal("8.50"),
            stock=10
        )

        with patch.object(
            OrderItem.objects,
            "create",
            side_effect=Exception("Simulated database failure")
        ):
            with self.assertRaises(Exception):
                self.client.post(
                    "/orders/create/",
                    {
                        f"quantity_{product.id}": "3"
                    }
                )

        product.refresh_from_db()

        self.assertEqual(product.stock, 10)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

    # TEST 11: Stock changes roll back after a saving failure
    def test_stock_rollback_after_save_failure(self):
        product = Product.objects.create(
            name="Test Burger",
            price=Decimal("8.50"),
            stock=10
        )

        original_save = Product.save

        def fail_after_stock_save(instance, *args, **kwargs):
            result = original_save(instance, *args, **kwargs)

            if kwargs.get("update_fields") == ["stock"]:
                raise Exception("Simulated failure after stock deduction")

            return result

        with patch.object(Product, "save", fail_after_stock_save):
            with self.assertRaises(Exception):
                self.client.post(
                    "/orders/create/",
                    {
                        f"quantity_{product.id}": "3"
                    }
                )

        product.refresh_from_db()

        self.assertEqual(product.stock, 10)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

class SalesAnalyticsTests(TestCase):

    def setUp(self):
        manager_group, _ = Group.objects.get_or_create(name="Manager")
        self.user = get_user_model().objects.create_user(username="test_manager")
        self.user.groups.add(manager_group)
        self.client.force_login(self.user)


    def test_pending_orders_not_counted_as_completed(self):
        Order.objects.create(status="pending")
        Order.objects.create(status="completed")

        completed_orders = Order.objects.filter(status="completed")

        self.assertEqual(completed_orders.count(), 1)
    def test_sales_dashboard_excludes_pending_orders(self): 
        product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("10.00"),
            stock=20
        )
        completed_order = Order.objects.create( status="completed")
  
        OrderItem.objects.create(
         order=completed_order,
         product=product,
         quantity=2,
         unit_price=Decimal("10.00")
        )
        pending_order = Order.objects.create(status="pending" )

        OrderItem.objects.create(
         order=pending_order,
         product=product,
         quantity=1,
         unit_price=Decimal("10.00")
        )
        response = self.client.get("/sales/")

        self.assertEqual(response.status_code, 200)

        self.assertEqual(
         response.context["total_revenue"],
         Decimal("20.00")
        )

    def test_today_revenue(self):
        product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("10.00"),
            stock=20
        )

        # Order 1: Completed today (£20)
        completed_today = Order.objects.create(
            status="completed"
        )

        OrderItem.objects.create(
            order=completed_today,
            product=product,
            quantity=2,
            unit_price=Decimal("10.00")
        )

        # Order 2: Pending today (£10)
        pending_today = Order.objects.create(
            status="pending"
        )

        OrderItem.objects.create(
            order=pending_today,
            product=product,
            quantity=1,
            unit_price=Decimal("10.00")
        )

        # Order 3: Completed yesterday (£30)
        completed_yesterday = Order.objects.create(
            status="completed"
        )

        OrderItem.objects.create(
            order=completed_yesterday,
            product=product,
            quantity=3,
            unit_price=Decimal("10.00")
        )

        yesterday = timezone.localdate() - timedelta(days=1)

        Order.objects.filter(
            id=completed_yesterday.id
        ).update(
            created_at=timezone.make_aware(
                datetime.combine(yesterday, datetime.min.time())
            )
        )

        # Request the Sales Dashboard
        response = self.client.get("/sales/")

        # Check that the page works
        self.assertEqual(response.status_code, 200)

        # Only completed orders created today should count
        self.assertEqual(
            response.context["today_revenue"],
            Decimal("20.00")
        )
    
    def test_daily_sales_history_sorted_newest_first(self):
        product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("10.00"),
            stock=20
        )

        today = timezone.localdate()
        yesterday = today - timedelta(days=1)

        # Create today's completed order (£10)
        today_order = Order.objects.create(
            status="completed"
        )

        OrderItem.objects.create(
            order=today_order,
            product=product,
            quantity=1,
            unit_price=Decimal("10.00")
        )

        # Create yesterday's completed order (£30)
        yesterday_order = Order.objects.create(
            status="completed"
        )

        OrderItem.objects.create(
            order=yesterday_order,
            product=product,
            quantity=3,
            unit_price=Decimal("10.00")
        )

        # Change the second order's creation date to yesterday
        yesterday_datetime = timezone.make_aware(
            datetime.combine(
                yesterday,
                datetime.min.time()
            )
        )

        Order.objects.filter(
            id=yesterday_order.id
        ).update(created_at=yesterday_datetime)

        # Request our actual Sales Dashboard
        response = self.client.get("/sales/")

        self.assertEqual(response.status_code, 200)

        daily_sales = response.context["sorted_daily_sales"]

        # Verify newest date appears first
        self.assertEqual(daily_sales[0][0], today)
        self.assertEqual(daily_sales[1][0], yesterday)

        # Verify the revenue for each date
        self.assertEqual(daily_sales[0][1], Decimal("10.00"))
        self.assertEqual(daily_sales[1][1], Decimal("30.00"))

class OrdersAPITests(TestCase):

    def setUp(self):
        manager_group, _ = Group.objects.get_or_create(name="Manager")
        self.user = get_user_model().objects.create_user(username="test_manager")
        self.user.groups.add(manager_group)
        self.client.force_login(self.user)


    def test_orders_api_rejects_post(self):
        response = self.client.post("/api/orders/")

        self.assertEqual(response.status_code, 405)

    def test_orders_api_returns_orders(self):
        order = Order.objects.create(status="pending")

        response = self.client.get("/api/orders/")

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["id"], order.id)
        self.assertEqual(data[0]["status"], "pending")

    def test_api_returns_specific_order(self):

        order1 = Order.objects.create(status="pending")
        order2 = Order.objects.create(status="completed")

        response = self.client.get(f"/api/orders/{order2.id}/")

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(data["id"], order2.id)
        self.assertEqual(data["status"], "completed")

    def test_api_order_not_found(self):

        response = self.client.get("/api/orders/9999/")

        self.assertEqual(response.status_code, 404)

        data = response.json()

        self.assertEqual(data["error"], "Order not found")
    def test_api_creates_order(self):
        product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=10
        )

        response = self.client.post(
            "/api/orders/create/",
            data={
                "items": [
                    {
                        "product_id": product.id,
                        "quantity": 2
                    }
                ]
            },
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 201)

        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderItem.objects.count(), 1)

        product.refresh_from_db()

        self.assertEqual(product.stock, 8)
    def test_api_rejects_insufficient_stock(self):
        product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=5
        )

        response = self.client.post(
            "/api/orders/create/",
            data={
                "items": [
                    {
                        "product_id": product.id,
                        "quantity": 8
                    }
                ]
            },
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 400)

        data = response.json()

        self.assertEqual(data["error"], "Insufficient stock")
        self.assertEqual(data["available_stock"], 5)

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

        product.refresh_from_db()

        self.assertEqual(product.stock, 5)
    def test_api_rejects_invalid_quantities(self):
        product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=10
        )

        invalid_quantities = [-5, 0, "3", 2.5, True, None]

        for quantity in invalid_quantities:

            response = self.client.post(
                "/api/orders/create/",
                data={
                    "items": [
                        {
                            "product_id": product.id,
                            "quantity": quantity
                        }
                    ]
                },
                content_type="application/json"
            )

            self.assertEqual(response.status_code, 400)

            data = response.json()

            self.assertEqual(
                data["error"],
                "Quantity must be a positive integer"
            )

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

        product.refresh_from_db()

        self.assertEqual(product.stock, 10)
    def test_api_creates_multiple_product_order(self):
        burger = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=10
        )

        fries = Product.objects.create(
            name="Fries",
            price=Decimal("3.00"),
            stock=20
        )

        response = self.client.post(
            "/api/orders/create/",
            data={
                "items": [
                    {
                        "product_id": burger.id,
                        "quantity": 2
                    },
                    {
                        "product_id": fries.id,
                        "quantity": 3
                    }
                ]
            },
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 201)

        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderItem.objects.count(), 2)

        burger.refresh_from_db()
        fries.refresh_from_db()

        self.assertEqual(burger.stock, 8)
        self.assertEqual(fries.stock, 17)

        data = response.json()

        self.assertEqual(data["total"], "23.00")
    def test_api_rejects_multi_product_insufficient_stock(self):
        burger = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=10
        )

        fries = Product.objects.create(
            name="Fries",
            price=Decimal("3.00"),
            stock=2
        )

        response = self.client.post(
            "/api/orders/create/",
            data={
                "items": [
                    {
                        "product_id": burger.id,
                        "quantity": 3
                    },
                    {
                        "product_id": fries.id,
                        "quantity": 5
                    }
                ]
            },
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 400)

        data = response.json()

        self.assertEqual(data["error"], "Insufficient stock")
        self.assertEqual(data["product_id"], fries.id)

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

        burger.refresh_from_db()
        fries.refresh_from_db()

        self.assertEqual(burger.stock, 10)
        self.assertEqual(fries.stock, 2)
    def test_api_rejects_duplicate_products_exceeding_stock(self):
        burger = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=10
        )

        response = self.client.post(
            "/api/orders/create/",
            data={
                "items": [
                    {
                        "product_id": burger.id,
                        "quantity": 6
                    },
                    {
                        "product_id": burger.id,
                        "quantity": 5
                    }
                ]
            },
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 400)

        data = response.json()

        self.assertEqual(data["error"], "Insufficient stock")

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

        burger.refresh_from_db()

        self.assertEqual(burger.stock, 10)
    def test_api_returns_products(self):
        product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=10
        )

        response = self.client.get("/api/products/")

        self.assertEqual(response.status_code, 200)

        data = response.json()

        self.assertEqual(len(data), 1)
        self.assertEqual(data[0]["id"], product.id)
        self.assertEqual(data[0]["name"], "Chicken Burger")
        self.assertEqual(data[0]["price"], "7.00")
        self.assertEqual(data[0]["stock"], 10)

class PermissionTests(TestCase):

    def setUp(self):
        self.manager_group = Group.objects.create(
            name="Manager"
        )

        self.cashier_group = Group.objects.create(
            name="Cashier"
        )

        self.kitchen_group = Group.objects.create(
            name="Kitchen"
        )

        User = get_user_model()

        self.manager = User.objects.create_user(
            username="manager_test"
        )

        self.cashier = User.objects.create_user(
            username="cashier_test"
        )

        self.kitchen = User.objects.create_user(
            username="kitchen_test"
        )

        self.manager.groups.add(self.manager_group)
        self.cashier.groups.add(self.cashier_group)
        self.kitchen.groups.add(self.kitchen_group)

    def test_anonymous_user_cannot_access_sales(self):
        response = self.client.get("/sales/")

        self.assertEqual(response.status_code, 302)
        self.assertRedirects(
            response,
            "/login/?next=/sales/"
        )

    def test_anonymous_user_cannot_access_api(self):
        response = self.client.get("/api/products/")

        self.assertEqual(response.status_code, 401)
        self.assertEqual(
            response.json()["error"],
            "Authentication required"
        )
    def test_cashier_cannot_access_sales(self):
        self.client.force_login(self.cashier)

        response = self.client.get("/sales/")

        self.assertEqual(response.status_code, 403)

    def test_manager_can_access_sales(self):
        self.client.force_login(self.manager)

        response = self.client.get("/sales/")

        self.assertEqual(response.status_code, 200)

    def test_kitchen_cannot_access_api_products(self):
        self.client.force_login(self.kitchen)

        response = self.client.get("/api/products/")

        self.assertEqual(response.status_code, 403)
        self.assertEqual(
            response.json()["error"],
            "Access denied"
        )

    def test_cashier_can_access_api_products(self):
        self.client.force_login(self.cashier)

        response = self.client.get("/api/products/")

        self.assertEqual(response.status_code, 200)

    def test_cashier_cannot_delete_product(self):
        self.client.force_login(self.cashier)

        product = Product.objects.create(
            name="Test Burger",
            price=Decimal("7.00"),
            stock=10
        )

        response = self.client.post(
            f"/products/{product.id}/delete/"
        )

        self.assertEqual(response.status_code, 403)

        self.assertTrue(
            Product.objects.filter(id=product.id).exists()
        )

    def test_kitchen_cannot_create_api_order(self):
        self.client.force_login(self.kitchen)

        product = Product.objects.create(
            name="Test Burger",
            price=Decimal("7.00"),
            stock=10
        )

        response = self.client.post(
            "/api/orders/create/",
            data={
                "items": [
                    {
                        "product_id": product.id,
                        "quantity": 3
                    }
                ]
            },
            content_type="application/json"
        )

        self.assertEqual(response.status_code, 403)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

        product.refresh_from_db()

        self.assertEqual(product.stock, 10)

    def test_cashier_cannot_update_order_status(self):
        self.client.force_login(self.cashier)

        order = Order.objects.create(status="pending")

        response = self.client.post(
            f"/orders/{order.id}/update-status/"
        )

        self.assertEqual(response.status_code, 403)

        order.refresh_from_db()

        self.assertEqual(order.status, "pending")

    def test_superuser_can_access_sales(self):
        admin = get_user_model().objects.create_superuser(
            username="admin_test",
            password="test_password"
        )

        self.client.force_login(admin)

        response = self.client.get("/sales/")

        self.assertEqual(response.status_code, 200)

    def test_user_without_role_cannot_access_sales(self):
        user = get_user_model().objects.create_user(
            username="no_role_test"
        )

        self.client.force_login(user)

        response = self.client.get("/sales/")

        self.assertEqual(response.status_code, 403)

    def test_post_without_csrf_token_is_rejected(self):
        csrf_client = Client(enforce_csrf_checks=True)

        csrf_client.force_login(self.manager)

        order = Order.objects.create(status="pending")

        response = csrf_client.post(
            f"/orders/{order.id}/update-status/"
        )

        self.assertEqual(response.status_code, 403)

        order.refresh_from_db()

        self.assertEqual(order.status, "pending")

class OrderServiceTests(TestCase):

    def setUp(self):
        self.product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=10
        )

    def test_service_creates_order(self):
        requested_products = {
            self.product.id: 3
        }

        order, total = create_order_service(
            requested_products
        )

        self.product.refresh_from_db()

        self.assertEqual(order.status, "pending")
        self.assertEqual(total, Decimal("21.00"))
        self.assertEqual(self.product.stock, 7)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderItem.objects.count(), 1)

    def test_service_rejects_insufficient_stock(self):
        requested_products = {
            self.product.id: 15
        }

        with self.assertRaises(OrderCreationError) as context:
            create_order_service(requested_products)

        self.assertEqual(
            context.exception.code,
            "insufficient_stock"
        )

        self.assertEqual(
            context.exception.details["available_stock"],
            10
        )

        self.product.refresh_from_db()

        self.assertEqual(self.product.stock, 10)
        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)
    def test_service_rejects_empty_order(self):
        with self.assertRaises(OrderCreationError) as context:
            create_order_service({})

        self.assertEqual(
            context.exception.code,
            "empty_order"
        )

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

    def test_service_rejects_missing_product(self):
        requested_products = {9999: 2}

        with self.assertRaises(OrderCreationError) as context:
            create_order_service(requested_products)

        self.assertEqual(
            context.exception.code,
            "product_not_found"
        )

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

    def test_service_rejects_invalid_quantities(self):
        invalid_quantities = [-5, 0, "3", 2.5, True, None]

        for quantity in invalid_quantities:
            with self.subTest(quantity=quantity):
                with self.assertRaises(OrderCreationError) as context:
                    create_order_service({
                        self.product.id: quantity
                    })

                self.assertEqual(
                    context.exception.code,
                    "invalid_quantity"
                )

                self.assertEqual(Order.objects.count(), 0)
                self.assertEqual(OrderItem.objects.count(), 0)

                self.product.refresh_from_db()

                self.assertEqual(self.product.stock, 10)
    def test_service_rejects_partial_order(self):
        fries = Product.objects.create(
            name="Fries",
            price=Decimal("3.00"),
            stock=5
        )

        requested_products = {
            self.product.id: 3,
            fries.id: 8
        }

        with self.assertRaises(OrderCreationError) as context:
            create_order_service(requested_products)

        self.assertEqual(
            context.exception.code,
            "insufficient_stock"
        )

        self.assertEqual(
            context.exception.details["product_id"],
            fries.id
        )

        self.product.refresh_from_db()
        fries.refresh_from_db()

        self.assertEqual(self.product.stock, 10)
        self.assertEqual(fries.stock, 5)

        self.assertEqual(Order.objects.count(), 0)
        self.assertEqual(OrderItem.objects.count(), 0)

class ProductDeletionTests(TestCase):

    def setUp(self):
        manager_group, _ = Group.objects.get_or_create(
            name="Manager"
        )

        self.manager = User.objects.create_user(
            username="deletion_manager",
            password="testpassword123"
        )

        self.manager.groups.add(manager_group)

        self.client.force_login(self.manager)

        self.product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=10
        )

    def test_unused_product_can_be_deleted(self):

        response = self.client.post(
            reverse("delete_product", args=[self.product.id])
        )

        self.assertRedirects(response, reverse("home"))

        self.assertFalse(
            Product.objects.filter(id=self.product.id).exists()
        )

    def test_protected_product_cannot_be_deleted(self):

        order = Order.objects.create()

        order_item = OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=2,
            unit_price=self.product.price
        )

        response = self.client.post(
            reverse("delete_product", args=[self.product.id])
        )

        self.assertEqual(response.status_code, 200)

        self.assertContains(
            response,
            "This product cannot be deleted because "
            "it is associated with existing orders."
        )

        self.assertTrue(
            Product.objects.filter(id=self.product.id).exists()
        )

        self.assertTrue(
            Order.objects.filter(id=order.id).exists()
        )

        self.assertTrue(
            OrderItem.objects.filter(id=order_item.id).exists()
        )
class KitchenAPITests(TestCase):

    def setUp(self):

        kitchen_group, _ = Group.objects.get_or_create(
            name="Kitchen"
        )

        cashier_group, _ = Group.objects.get_or_create(
            name="Cashier"
        )

        self.kitchen = User.objects.create_user(
            username="api_kitchen"
        )

        self.cashier = User.objects.create_user(
            username="api_cashier"
        )

        self.kitchen.groups.add(kitchen_group)
        self.cashier.groups.add(cashier_group)

        self.product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=10
        )

        self.url = reverse("api_kitchen_orders")

    def test_kitchen_can_access_api(self):

        self.client.force_login(self.kitchen)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)

    def test_cashier_cannot_access_api(self):

        self.client.force_login(self.cashier)

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 403)

    def test_anonymous_user_cannot_access_api(self):

        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 401)

    def test_completed_orders_are_excluded(self):

        self.client.force_login(self.kitchen)

        pending = Order.objects.create(status="pending")

        Order.objects.create(status="completed")

        response = self.client.get(self.url)

        data = response.json()

        self.assertEqual(len(data["orders"]), 1)

        self.assertEqual(
            data["orders"][0]["id"],
            pending.id
        )

    def test_kitchen_statistics_are_correct(self):

        self.client.force_login(self.kitchen)

        Order.objects.create(status="pending")
        Order.objects.create(status="pending")
        Order.objects.create(status="preparing")
        Order.objects.create(status="ready")
        Order.objects.create(status="completed")

        response = self.client.get(self.url)

        data = response.json()

        self.assertEqual(data["pending_count"], 2)
        self.assertEqual(data["preparing_count"], 1)
        self.assertEqual(data["ready_count"], 1)

    def test_order_items_and_update_url(self):

        self.client.force_login(self.kitchen)

        order = Order.objects.create()

        OrderItem.objects.create(
            order=order,
            product=self.product,
            quantity=3,
            unit_price=self.product.price
        )

        response = self.client.get(self.url)

        data = response.json()

        order_data = data["orders"][0]

        self.assertEqual(
            order_data["items"],
            [
                {
                    "name": "Chicken Burger",
                    "quantity": 3
                }
            ]
        )

        self.assertEqual(
            order_data["update_url"],
            reverse("update_order_status", args=[order.id])
        )

    def test_api_rejects_post_requests(self):

        self.client.force_login(self.kitchen)

        response = self.client.post(self.url)

        self.assertEqual(response.status_code, 405)

class OrderConcurrencyTests(TransactionTestCase):

    def setUp(self):
        self.product = Product.objects.create(
            name="Chicken Burger",
            price=Decimal("7.00"),
            stock=5
        )
    def place_order(self, product_id, barrier):
        try:
            barrier.wait(timeout=10)

            create_order_service({product_id: 4})

            return "success"

        except OrderCreationError as exc:
            return exc.code

        finally:
            connections.close_all()
            
    @skipUnlessDBFeature("has_select_for_update")
    def test_concurrent_orders_prevent_overselling(self):
        barrier = Barrier(2)

        with ThreadPoolExecutor(max_workers=2) as executor:
            first = executor.submit(
                self.place_order, self.product.id, barrier
            )

            second = executor.submit(
                self.place_order, self.product.id, barrier
            )

            results = [
                first.result(timeout=20),
                second.result(timeout=20)
            ]

        self.assertCountEqual(
            results,
            ["success", "insufficient_stock"]
        )

        self.product.refresh_from_db()

        self.assertEqual(self.product.stock, 1)
        self.assertEqual(Order.objects.count(), 1)
        self.assertEqual(OrderItem.objects.count(), 1)
        self.assertEqual(OrderItem.objects.get().quantity, 4)