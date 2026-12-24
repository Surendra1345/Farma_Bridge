"""Regression tests for edge cases found in an end-to-end audit: hostile input, money/stock consistency,
moderation and cleanup. Race conditions are covered separately in postgres_concurrency.py."""
import io
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from unittest import mock

_tmp = tempfile.mkdtemp()
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/edge.db"
os.environ["RATE_LIMIT_ENABLED"] = "false"
os.environ["JWT_SECRET"] = "test-secret-test-secret-test-secret-123456"
os.environ["ADMIN_EMAILS"] = ",".join(filter(None, [os.environ.get("ADMIN_EMAILS"), "edgeboss@example.com"]))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

import main  # noqa: E402

SENT: dict[str, str] = {}


async def fake_send(to_email, otp, user_name="User"):
    SENT[to_email] = otp


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8), (0, 120, 0)).save(buf, "PNG")
    return buf.getvalue()


def future(days: int) -> str:
    return (datetime.utcnow() + timedelta(days=days)).isoformat()


class EdgeCaseTests(unittest.TestCase):
    n = 0

    @classmethod
    def setUpClass(cls):
        cls.patch = mock.patch("service.user_service.send_otp_email", fake_send)
        cls.patch.start()
        cls.c = TestClient(main.app, raise_server_exceptions=False)

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()

    def user(self, *roles, email=None):
        EdgeCaseTests.n += 1
        email = email or f"edge{self.n}@example.com"
        body = dict(name="Edge Person", phone_number=f"96{self.n:08d}", email=email, address="a", location="Guntur", roles=list(roles))
        self.assertEqual(self.c.post("/users/register", json=body).status_code, 201)
        token = self.c.post("/users/verify-otp", json=dict(email=email, otp=SENT[email.lower()])).json()
        return {"Authorization": f"Bearer {token['access_token']}"}, token["user"]

    def crop(self, headers, **changes):
        data = dict(crop_name="Tomato", category="Vegetables", quantity=10, unit="kg", price_per_kg=20, location="Guntur")
        data.update(changes)
        return self.c.post("/crop-listings", headers=headers, data=data, files={"post_cultivation_photo": ("a.png", png(), "image/png")})

    def machine(self, headers):
        data = dict(machine_type="Drone", pricing_unit="Per Acre", price_per_unit=100, location="Guntur")
        return self.c.post("/machine-listings", headers=headers, data=data, files={"machine_photo": ("m.png", png(), "image/png")}).json()["listing_id"]

    def order(self, headers, listing, quantity):
        return self.c.post("/orders", headers=headers, json=dict(listing_id=listing, quantity_ordered=quantity))

    def status(self, headers, kind, ident, value):
        return self.c.patch(f"/{kind}/{ident}/status", headers=headers, json=dict(status=value))

    # ---- hostile input is rejected, never a 500
    def test_absurd_numbers_and_characters_are_client_errors(self):
        farmer, _ = self.user("farmer")
        buyer, _ = self.user("buyer")
        huge = 10**20
        for response in (
            self.c.get(f"/crop-listings/{huge}"),
            self.order(buyer, huge, 1),
            self.crop(farmer, latitude="nan"),
            self.crop(farmer, longitude="inf"),
            self.c.post("/payments", headers={**buyer, "Content-Type": "application/json"},
                        content=f'{{"amount":Infinity,"plan_type":"p","period_start":"{future(1)}","period_end":"{future(2)}"}}'),
            self.c.post("/orders", headers={**buyer, "Content-Type": "application/json"}, content='{"listing_id":1,"quantity_ordered":NaN}'),
        ):
            self.assertEqual(response.status_code, 422, response.text)

    def test_validation_errors_do_not_echo_the_input(self):
        r = self.c.post("/users/verify-otp", json=dict(email="a@b.com", otp="x" * 500))
        self.assertEqual(r.status_code, 422)
        self.assertNotIn("xxxxxxxx", r.text)

    def test_buyer_requirement_is_validated(self):
        buyer, _ = self.user("buyer")
        good = dict(crop_type="Rice", quantity_needed=10, unit="kg", delivery_location="Guntur", deadline=str(date.today() + timedelta(days=5)))
        for bad in (dict(quantity_needed=-5), dict(crop_type=""), dict(deadline="2001-01-01"), dict(budget_min=50, budget_max=10)):
            self.assertEqual(self.c.post("/buyer-requirements", headers=buyer, json={**good, **bad}).status_code, 422, bad)
        self.assertEqual(self.c.post("/buyer-requirements", headers=buyer, json=good).status_code, 201)

    # ---- one person, one account
    def test_email_capitalisation_does_not_create_a_second_account(self):
        self.user("buyer", email="Case.Test@Example.com")
        again = dict(name="Again", phone_number="9700000001", email="case.test@EXAMPLE.com", address="a", location="Guntur")
        self.assertEqual(self.c.post("/users/register", json=again).status_code, 400)
        with mock.patch("service.user_service.OTP_RESEND_COOLDOWN", timedelta(0)):
            self.assertEqual(self.c.post("/users/send-otp", json=dict(email="CASE.TEST@example.com")).status_code, 200)

    # ---- moderation actually removes a bad seller
    def test_suspended_sellers_vanish_and_cannot_be_ordered_or_booked(self):
        admin, _ = self.user(email="edgeboss@example.com")
        seller, info = self.user("farmer", "machine_owner")
        buyer, _ = self.user("buyer")
        listing = self.crop(seller, crop_name="Scam crop").json()["id"]
        machine = self.machine(seller)
        self.c.patch(f"/admin/users/{info['id']}/active", headers=admin, json=dict(active=False))
        self.assertNotIn(listing, [x["id"] for x in self.c.get("/crop-listings").json()])
        self.assertNotIn(machine, [x["listing_id"] for x in self.c.get("/machine-listings").json()])
        self.assertEqual(self.order(buyer, listing, 1).status_code, 404)
        r = self.c.post("/bookings", headers=buyer, json=dict(booking_type="machine", reference_id=machine, start_date=future(2), end_date=future(3), quantity=1))
        self.assertEqual(r.status_code, 404)

    # ---- stock arithmetic
    def test_selling_everything_in_fractions_leaves_no_phantom_stock(self):
        farmer, _ = self.user("farmer")
        buyer, _ = self.user("buyer")
        listing = self.crop(farmer, quantity=1).json()["id"]
        for quantity in (0.1, 0.1, 0.1, 0.7):
            order = self.order(buyer, listing, quantity).json()
            self.assertEqual(self.status(farmer, "orders", order["order_id"], "Confirmed").status_code, 200)
        after = self.c.get(f"/crop-listings/{listing}").json()
        self.assertEqual((after["quantity_remaining"], after["status"]), (0, "Sold"))
        r = self.c.patch(f"/crop-listings/{listing}/availability?status=Available", headers=farmer)
        self.assertEqual(r.status_code, 400)

    def test_dust_quantities_are_rejected(self):
        farmer, _ = self.user("farmer")
        buyer, _ = self.user("buyer")
        listing = self.crop(farmer).json()["id"]
        self.assertEqual(self.order(buyer, listing, 0.0001).status_code, 422)

    # ---- money and contact details stay consistent
    def test_a_deal_with_a_recorded_payment_cannot_be_cancelled_until_it_is_undone(self):
        farmer, _ = self.user("farmer")
        buyer, _ = self.user("buyer")
        listing = self.crop(farmer).json()["id"]
        order = self.order(buyer, listing, 1).json()["order_id"]
        self.status(farmer, "orders", order, "Confirmed")
        self.c.patch(f"/orders/{order}/payment", headers=buyer, json=dict(action="paid", method="UPI"))
        self.assertEqual(self.status(farmer, "orders", order, "Cancelled").status_code, 400)
        self.c.patch(f"/orders/{order}/payment", headers=buyer, json=dict(action="undo"))
        self.assertEqual(self.status(farmer, "orders", order, "Cancelled").status_code, 200)
        self.assertEqual(self.c.get(f"/crop-listings/{listing}").json()["quantity_remaining"], 10)

    def test_listing_with_an_open_booking_cannot_be_deleted(self):
        owner, _ = self.user("machine_owner")
        buyer, _ = self.user("buyer")
        machine = self.machine(owner)
        booking = self.c.post("/bookings", headers=buyer, json=dict(booking_type="machine", reference_id=machine, start_date=future(2), end_date=future(3), quantity=1)).json()
        self.assertEqual(self.c.delete(f"/machine-listings/{machine}", headers=owner).status_code, 400)
        self.status(owner, "bookings", booking["booking_id"], "Cancelled")
        self.assertEqual(self.c.delete(f"/machine-listings/{machine}", headers=owner).status_code, 204)

    def test_one_open_report_per_person(self):
        reporter, _ = self.user("buyer")
        _, target = self.user("farmer")
        body = dict(reported_user_id=target["id"], reason="Spam listing")
        self.assertEqual(self.c.post("/user-reports", headers=reporter, json=body).status_code, 201)
        self.assertEqual(self.c.post("/user-reports", headers=reporter, json=body).status_code, 400)


if __name__ == "__main__":
    unittest.main()
