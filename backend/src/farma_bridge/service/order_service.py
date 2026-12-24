from datetime import datetime
from fastapi import HTTPException
from sqlalchemy.orm import Session

from model.order import Order
from repositories.farmer_repo import FarmerRepository
from repositories.order_repo import OrderRepository
from repositories.user_repo import UserRepository
from schemas.order import OrderCreate
from service.notify import notify_user
from service.payment_tracking import PaymentAction, apply_payment_action
from service.user_role_service import UserRoleService

VALID_ORDER_STATUSES = {"Pending", "Confirmed", "Completed", "Cancelled"}
VALID_TRANSITIONS = {
    "Pending": {"Confirmed", "Cancelled"},
    "Confirmed": {"Completed", "Cancelled"},
    "Completed": set(),
    "Cancelled": set(),
}


class OrderService:
    def __init__(self, db: Session):
        self.db = db
        self.repo = OrderRepository(db)
        self.farmer_repo = FarmerRepository(db)
        self.user_repo = UserRepository(db)
        self.role_service = UserRoleService(db)

    def browse(self, **filters) -> list[Order]:
        return self.repo.browse(**filters)

    def get(self, order_id: int) -> Order:
        order = self.repo.get_by_id(order_id)
        if not order:
            raise HTTPException(404, "Order not found")
        return order

    def create(self, buyer_id: int, payload: OrderCreate) -> Order:
        self.role_service.require_active(buyer_id, "buyer")

        # Locked: a double tap (or two devices) can't both pass the duplicate-order check below.
        listing = self.farmer_repo.get_by_id_for_update(payload.listing_id)
        if not listing or not self._is_active(listing.user_id):
            raise HTTPException(404, "Crop listing not found")
        if listing.status == "Sold":
            raise HTTPException(400, "This listing is already sold out")
        if payload.quantity_ordered > listing.quantity_remaining:
            raise HTTPException(400, "Requested quantity exceeds available stock")
        if buyer_id == listing.user_id:
            raise HTTPException(400, "You cannot order your own listing")
        if listing.expires_at and listing.expires_at < datetime.utcnow():
            raise HTTPException(400, "This listing has expired")
        if self.repo.browse(buyer_id=buyer_id, listing_id=payload.listing_id, status="Pending"):
            raise HTTPException(400, "You already have a pending order for this listing. Cancel it first or wait for the farmer's reply")

        quantity = round(payload.quantity_ordered, 3)
        total_price = round(quantity * listing.price_per_kg, 2)
        order = Order(
            listing_id=payload.listing_id,
            buyer_id=buyer_id,
            farmer_id=listing.user_id,
            quantity_ordered=quantity,
            total_price=total_price,
            status="Pending",
            ordered_at=datetime.utcnow(),
            created_at=datetime.utcnow(),
        )
        order = self.repo.create(order)
        notify_user(self.db, listing.user_id, "New order", f"You have a new order for {payload.quantity_ordered:g} {listing.unit} of {listing.crop_name} (Rs {total_price:g}).")
        return order

    def _is_active(self, user_id: int) -> bool:
        user = self.user_repo.get_by_id(user_id)
        return bool(user and user.is_active)

    def set_payment(self, order_id: int, user_id: int, payload: PaymentAction) -> Order:
        order = self.repo.get_by_id_for_update(order_id)
        if not order:
            raise HTTPException(404, "Order not found")
        apply_payment_action(order, order.buyer_id, order.farmer_id, user_id, order.status, payload)
        order = self.repo.save(order)
        other = order.farmer_id if user_id == order.buyer_id else order.buyer_id
        notify_user(self.db, other, "Payment update", f"Order #{order.order_id} payment is now: {order.payment_status}.")
        return order

    def update_status(self, order_id: int, user_id: int, status: str) -> Order:
        if status not in VALID_ORDER_STATUSES:
            raise HTTPException(400, f"status must be one of {sorted(VALID_ORDER_STATUSES)}")

        order = self.repo.get_by_id_for_update(order_id)
        if not order:
            raise HTTPException(404, "Order not found")
        if user_id not in (order.buyer_id, order.farmer_id):
            raise HTTPException(403, "Only the buyer or farmer can update this order")

        if status == "Confirmed" and user_id != order.farmer_id:
            raise HTTPException(403, "Only the farmer can confirm an order")
        if status not in VALID_TRANSITIONS[order.status]:
            raise HTTPException(
                400,
                f"Cannot change an order from '{order.status}' to '{status}'",
            )

        if status == "Cancelled" and order.payment_status != "Unpaid":
            # Cancelling hides phone numbers: never strand someone whose money has (supposedly) moved.
            raise HTTPException(400, "A payment is recorded on this order. Undo the payment record first, then cancel")

        # Stock and order status are committed together by the single save at the end.
        if status == "Confirmed":
            listing = self.farmer_repo.get_by_id_for_update(order.listing_id)
            if not listing:
                raise HTTPException(404, "Crop listing not found")
            if order.quantity_ordered > listing.quantity_remaining:
                raise HTTPException(400, "Insufficient stock to confirm this order")

            listing.quantity_remaining = round(listing.quantity_remaining - order.quantity_ordered, 3)
            if listing.quantity_remaining <= 0:
                listing.status = "Sold"
                listing.quantity_remaining = 0
            elif listing.quantity_remaining < listing.quantity:
                listing.status = "Partially Sold"

        if status == "Cancelled" and order.status == "Confirmed":
            listing = self.farmer_repo.get_by_id_for_update(order.listing_id)
            if not listing:
                raise HTTPException(404, "Crop listing not found")
            listing.quantity_remaining = min(
                listing.quantity, round(listing.quantity_remaining + order.quantity_ordered, 3)
            )
            listing.status = (
                "Available"
                if listing.quantity_remaining == listing.quantity
                else "Partially Sold"
            )

        if status == "Completed":
            order.completed_at = datetime.utcnow()

        order.status = status
        order.updated_at = datetime.utcnow()
        order = self.repo.save(order)
        other = order.buyer_id if user_id == order.farmer_id else order.farmer_id
        notify_user(self.db, other, f"Order {status.lower()}", f"Order #{order.order_id} is now {status}.")
        return order
