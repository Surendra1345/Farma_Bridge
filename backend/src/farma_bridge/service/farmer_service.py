from datetime import datetime, timedelta
from fastapi import HTTPException, UploadFile
from sqlalchemy.orm import Session

from repositories.farmer_repo import FarmerRepository
from service.user_role_service import UserRoleService
from service.upload import UploadService
from model.farmer import Farmer
from model.order import Order
VALID_STATUSES = {"Available", "Partially Sold", "Sold"}


class FarmerService:
    def __init__(self, db: Session):
        self.repo = FarmerRepository(db)
        self.role_service = UserRoleService(db)
        self.upload_service = UploadService()

    def browse(self, **filters) -> list[Farmer]:
        """No role check — browsing is open to every logged-in user."""
        return self.repo.browse(**filters)

    def get(self, listing_id: int, increment_view: bool = True) -> Farmer:
        listing = self.repo.get_by_id(listing_id)
        if not listing:
            raise HTTPException(404, "Listing not found")
        if increment_view:
            listing.view_count += 1
            listing = self.repo.save(listing)
        return listing

    async def create_with_photos(
        self,
        user_id: int,
        crop_name: str,
        category: str,
        quantity: float,
        unit: str,
        price_per_kg: int,
        location: str,
        post_cultivation_photo: UploadFile,
        quality_grade: str | None = None,
        latitude: float | None = None,
        longitude: float | None = None,
        pre_cultivation_photo: UploadFile | None = None,
    ) -> Farmer:
        """
        Uploads photo(s) and creates the listing in one atomic step — no
        window where a photo exists without a known owner. `user_id` on the
        row identifies who uploaded the listing.
        """
        self.role_service.require_active(user_id, "farmer")

        post_photo_url = await self.upload_service.save_image(post_cultivation_photo)
        pre_photo_url = (
            await self.upload_service.save_image(pre_cultivation_photo)
            if pre_cultivation_photo
            else None
        )

        expiry_days = 5 if category and category.lower() == "perishable" else 30
        listing = Farmer(
            user_id=user_id,
            post_cultivation_photo=post_photo_url,
            pre_cultivation_photo=pre_photo_url,
            crop_name=crop_name,
            category=category,
            quantity=quantity,
            quantity_remaining=quantity,
            unit=unit,
            price_per_kg=price_per_kg,
            quality_grade=quality_grade,
            location=location,
            latitude=latitude,
            longitude=longitude,
            posted_at=datetime.utcnow(),
            expires_at=datetime.utcnow() + timedelta(days=expiry_days),
            status="Available",
        )
        return self.repo.create(listing)

    async def update_with_photos(
        self,
        listing_id: int,
        user_id: int,
        payload: dict,
        post_cultivation_photo: UploadFile | None = None,
        pre_cultivation_photo: UploadFile | None = None,
    ) -> Farmer:
        listing = self._get_owned(listing_id, user_id)
        changes = payload.copy()
        if "status" in changes and changes["status"] not in VALID_STATUSES:
            raise HTTPException(400, f"status must be one of {sorted(VALID_STATUSES)}")
        if changes.get("quantity") is not None:          # validate before writing any new photo to disk
            sold = round(listing.quantity - listing.quantity_remaining, 3)
            if changes["quantity"] < sold:
                raise HTTPException(400, f"Quantity can't be below the {sold:g} {listing.unit} already ordered")
            changes["quantity_remaining"] = round(changes["quantity"] - sold, 3)
            if changes["quantity_remaining"] <= 0:
                changes["status"] = "Sold"
        old_photos = []
        if post_cultivation_photo:
            old_photos.append(listing.post_cultivation_photo)
            changes["post_cultivation_photo"] = await self.upload_service.save_image(post_cultivation_photo)
        if pre_cultivation_photo:
            old_photos.append(listing.pre_cultivation_photo)
            changes["pre_cultivation_photo"] = await self.upload_service.save_image(pre_cultivation_photo)
        if changes.get("expires_at") is None:  # editing a listing renews it (the form doesn't send a date)
            changes.pop("expires_at", None)
            days = 5 if (changes.get("category") or listing.category or "").lower() == "perishable" else 30
            listing.expires_at = datetime.utcnow() + timedelta(days=days)
        for field, value in changes.items():
            setattr(listing, field, value)
        saved = self.repo.save(listing)
        for old in old_photos:
            self.upload_service.delete(old)
        return saved

    def update_availability(self, listing_id: int, user_id: int, status: str) -> Farmer:
        if status not in VALID_STATUSES:
            raise HTTPException(400, f"status must be one of {sorted(VALID_STATUSES)}")
        listing = self._get_owned(listing_id, user_id)
        if status != "Sold" and listing.quantity_remaining <= 0:
            raise HTTPException(400, "No stock is left. Edit the listing and raise the quantity first")
        listing.status = status
        return self.repo.save(listing)

    def delete(self, listing_id: int, user_id: int) -> None:
        listing = self._get_owned(listing_id, user_id)
        if self.repo.db.query(Order).filter(Order.listing_id == listing_id).count():
            # Orders keep a reference to the listing (history, reviews), so it can't be removed.
            raise HTTPException(400, "This listing has orders, so it can't be deleted. Mark it as Sold to hide it instead")
        photos = [listing.post_cultivation_photo, listing.pre_cultivation_photo]
        self.repo.delete(listing)
        for photo in photos:
            self.upload_service.delete(photo)

    def _get_owned(self, listing_id: int, user_id: int) -> Farmer:
        listing = self.repo.get_by_id(listing_id)
        if not listing:
            raise HTTPException(404, "Listing not found")
        if listing.user_id != user_id:
            raise HTTPException(403, "You can only modify your own listings")
        return listing