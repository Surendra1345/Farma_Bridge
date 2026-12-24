"""Race-condition tests. SQLite cannot show these, so they need a real PostgreSQL database.

Run in its own process (it is deliberately not named test_*.py), against a THROWAWAY database - tables are dropped:

    TEST_POSTGRES_URL=postgresql+psycopg2://postgres:pw@127.0.0.1:5432/farma_test \\
    PYTHONPATH=src/farma_bridge python -m unittest tests/postgres_concurrency.py
"""
import io
import os
import sys
import threading
import unittest
from datetime import datetime, timedelta
from unittest import mock

URL = os.getenv("TEST_POSTGRES_URL")
if not URL:
    raise unittest.SkipTest("TEST_POSTGRES_URL is not set")
os.environ.update(DATABASE_URL=URL, RATE_LIMIT_ENABLED="false", OTP_EMAIL_ENABLED="false",
                  JWT_SECRET="test-secret-test-secret-test-secret-123456")
sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..", "src", "farma_bridge")))

from fastapi.testclient import TestClient  # noqa: E402
from PIL import Image  # noqa: E402

import main  # noqa: E402
import model  # noqa: E402,F401
from config.database import Base, engine  # noqa: E402

SENT: dict[str, str] = {}
ROUNDS, TAPS = 5, 5


async def fake_send(to_email, otp, user_name="User"):
    SENT[to_email] = otp


def png() -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", (8, 8)).save(buf, "PNG")
    return buf.getvalue()


def future(days: int) -> str:
    return (datetime.utcnow() + timedelta(days=days)).isoformat()


def at_once(calls):
    """Start every call at the same instant and return the status codes."""
    results = [None] * len(calls)
    gate = threading.Barrier(len(calls))

    def run(i):
        gate.wait()
        results[i] = calls[i]().status_code

    threads = [threading.Thread(target=run, args=(i,)) for i in range(len(calls))]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    return results


class ConcurrencyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        Base.metadata.drop_all(engine)
        Base.metadata.create_all(engine)
        cls.patch = mock.patch("service.user_service.send_otp_email", fake_send)
        cls.patch.start()
        cls.c = TestClient(main.app, raise_server_exceptions=False)
        cls.n = 0
        cls.owner = cls.user("machine_owner", "farmer")
        cls.buyers = [cls.user("buyer") for _ in range(TAPS)]

    @classmethod
    def tearDownClass(cls):
        cls.patch.stop()

    @classmethod
    def user(cls, *roles):
        cls.n += 1
        email = f"race{cls.n}@example.com"
        cls.c.post("/users/register", json=dict(name="Racer", phone_number=f"95{cls.n:08d}", email=email, address="a", location="Guntur", roles=list(roles)))
        token = cls.c.post("/users/verify-otp", json=dict(email=email, otp=SENT[email])).json()["access_token"]
        return {"Authorization": f"Bearer {token}"}

    def crop(self):
        data = dict(crop_name="Rice", category="Grains", quantity=100, unit="kg", price_per_kg=2, location="Guntur")
        return self.c.post("/crop-listings", headers=self.owner, data=data, files={"post_cultivation_photo": ("a.png", png(), "image/png")}).json()["id"]

    def test_overlapping_bookings_cannot_both_be_confirmed(self):
        for _ in range(ROUNDS):
            machine = self.c.post("/machine-listings", headers=self.owner, data=dict(machine_type="Tractor", pricing_unit="Per Hour", price_per_unit=1, location="Guntur"),
                                  files={"machine_photo": ("m.png", png(), "image/png")}).json()["listing_id"]
            ids = [self.c.post("/bookings", headers=h, json=dict(booking_type="machine", reference_id=machine, start_date=future(2), end_date=future(3))).json()["booking_id"]
                   for h in self.buyers]
            codes = at_once([lambda i=i: self.c.patch(f"/bookings/{i}/status", headers=self.owner, json=dict(status="Confirmed")) for i in ids])
            self.assertEqual(codes.count(200), 1, codes)

    def test_double_tap_creates_one_order_one_deduction_one_review(self):
        buyer = self.buyers[0]
        me = self.c.get("/users/me", headers=self.owner).json()["id"]
        for _ in range(ROUNDS):
            listing = self.crop()
            codes = at_once([lambda: self.c.post("/orders", headers=buyer, json=dict(listing_id=listing, quantity_ordered=10))] * TAPS)
            self.assertEqual(codes.count(201), 1, codes)
            order = [o for o in self.c.get("/orders", headers=buyer).json() if o["listing_id"] == listing][0]["order_id"]
            at_once([lambda: self.c.patch(f"/orders/{order}/status", headers=self.owner, json=dict(status="Confirmed"))] * TAPS)
            self.assertEqual(self.c.get(f"/crop-listings/{listing}").json()["quantity_remaining"], 90)
            self.c.patch(f"/orders/{order}/status", headers=self.owner, json=dict(status="Completed"))
            codes = at_once([lambda: self.c.post("/reviews", headers=buyer, json=dict(reviewed_user_id=me, rating=5, context_type="order", context_id=order))] * TAPS)
            self.assertEqual(codes.count(201), 1, codes)


if __name__ == "__main__":
    unittest.main()
