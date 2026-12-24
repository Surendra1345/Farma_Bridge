from sqlalchemy.orm import Session
from model.user import User
from model.storage_listing import StorageListing


class StorageListingRepository:
    def __init__(self, db: Session):
        self.db = db

    def browse(
        self,
        storage_type: str | None = None,
        availability_indicator: str | None = None,
        max_price: int | None = None,
        limit: int = 100,
        offset: int = 0,
    ) -> list[StorageListing]:
        q = self.db.query(StorageListing).join(User, User.id == StorageListing.owner_id).filter(User.is_active.is_(True))
        if storage_type:
            q = q.filter(StorageListing.storage_type == storage_type)
        if availability_indicator:
            q = q.filter(StorageListing.availability_indicator == availability_indicator)
        if max_price is not None:
            q = q.filter(StorageListing.price <= max_price)
        return q.order_by(StorageListing.listing_id.desc()).offset(offset).limit(limit).all()

    def get_by_id(self, listing_id: int) -> StorageListing | None:
        return self.db.query(StorageListing).filter(StorageListing.listing_id == listing_id).first()

    def get_by_id_for_update(self, listing_id: int) -> StorageListing | None:
        """Lock the row until commit, so two requests can't both pass the same availability check."""
        return self.db.query(StorageListing).filter(StorageListing.listing_id == listing_id).populate_existing().with_for_update().first()

    def create(self, listing: StorageListing) -> StorageListing:
        self.db.add(listing)
        self.db.commit()
        self.db.refresh(listing)
        return listing

    def save(self, listing: StorageListing) -> StorageListing:
        self.db.commit()
        self.db.refresh(listing)
        return listing

    def delete(self, listing: StorageListing) -> None:
        self.db.delete(listing)
        self.db.commit()