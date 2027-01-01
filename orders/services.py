from decimal import Decimal
from django.db import transaction

from .models import Product, Order, OrderItem


class OrderCreationError(Exception):

    def __init__(self, message, code, details=None):
        super().__init__(message)

        self.code = code
        self.details = details if details is not None else {}


def create_order_service(requested_products):
    if not requested_products:
        raise OrderCreationError(
            "Please select at least one product.",
            "empty_order"
        )

    with transaction.atomic():
        validated_products = []

        for product_id, quantity in sorted(
            requested_products.items()
        ):
            if type(quantity) is not int or quantity <= 0:
                raise OrderCreationError(
                    "Quantity must be a positive integer.",
                    "invalid_quantity"
                )

            try:
                product = Product.objects.select_for_update().get(
                    id=product_id
                )
            except Product.DoesNotExist:
                raise OrderCreationError(
                    "Product not found.",
                    "product_not_found"
                )

            if quantity > product.stock:
                raise OrderCreationError(
                    f"Not enough stock for {product.name}.",
                    "insufficient_stock",
                    {
                        "product_id": product.id,
                        "available_stock": product.stock
                    }
                )

            validated_products.append((product, quantity))

        order = Order.objects.create()
        total = Decimal("0.00")

        for product, quantity in validated_products:
            OrderItem.objects.create(
                order=order,
                product=product,
                quantity=quantity,
                unit_price=product.price
            )

            product.stock -= quantity
            product.save(update_fields=["stock"])

            total += product.price * quantity

    return order, total