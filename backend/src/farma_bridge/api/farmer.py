from datetime import datetime
from fastapi import APIRouter, Depends, Query, UploadFile, File, Form
from sqlalchemy.orm import Session
from config.database import get_db
from config.security import CurrentUser, OptionalUser
from service.contact import attach_owner_contact
from service.farmer_service import FarmerService
from schemas.farmer import FarmerResponse

router = APIRouter(prefix="/crop-listings", tags=["crop_listings"])


@router.get("", response_model=list[FarmerResponse])
def browse_crop_listings(
    db: Session = Depends(get_db),
    crop_name: str | None = Query(None),
    category: str | None = Query(None),
    min_price: int | None = Query(None),
    max_price: int | None = Query(None),
    status: str | None = Query(None),
    include_expired: bool = Query(False, description="Owners use this to find and renew expired listings"),
    limit: int = Query(100, ge=1, le=200),
    offset: int = Query(0, ge=0),
    viewer: OptionalUser = None,
):
    listings = FarmerService(db).browse(
        crop_name=crop_name, category=category, min_price=min_price, max_price=max_price, status=status,
        include_expired=include_expired, limit=limit, offset=offset,
    )
    return attach_owner_contact(db, listings, "user_id", viewer)


@router.get("/{listing_id}", response_model=FarmerResponse)
def get_crop_listing(listing_id: int, viewer: OptionalUser = None, db: Session = Depends(get_db)):
    return attach_owner_contact(db, [FarmerService(db).get(listing_id)], "user_id", viewer)[0]


@router.post("", response_model=FarmerResponse, status_code=201)
async def create_crop_listing(
    current: CurrentUser,
    crop_name: str = Form(..., min_length=2, max_length=100),
    category: str = Form(..., min_length=2, max_length=50),
    quantity: float = Form(..., gt=0, le=10_000_000),
    unit: str = Form(..., min_length=1, max_length=20),
    price_per_kg: int = Form(..., gt=0, le=1_000_000),
    quality_grade: str | None = Form(None, max_length=50),
    location: str = Form(..., min_length=2, max_length=120),
    latitude: float | None = Form(None, ge=-90, le=90),
    longitude: float | None = Form(None, ge=-180, le=180),
    post_cultivation_photo: UploadFile = File(...),        # mandatory, per spec
    pre_cultivation_photo: UploadFile | None = File(None),  # optional trust nudge
    db: Session = Depends(get_db),
):
    """
    ONE request: photo(s) + listing fields together. This is what makes
    'who uploaded this photo' a non-question — the photo is saved and the
    listing row (with its owner) is created in the same call, so there's
    never a moment where an uploaded file exists without a known owner.
    """
    return await FarmerService(db).create_with_photos(
        user_id=current.id,
        crop_name=crop_name,
        category=category,
        quantity=quantity,
        unit=unit,
        price_per_kg=price_per_kg,
        quality_grade=quality_grade,
        location=location,
        latitude=latitude,
        longitude=longitude,
        post_cultivation_photo=post_cultivation_photo,
        pre_cultivation_photo=pre_cultivation_photo,
    )


@router.put("/{listing_id}", response_model=FarmerResponse)
async def update_crop_listing(
    listing_id: int,
    current: CurrentUser,
    crop_name: str = Form(..., min_length=2, max_length=100),
    category: str = Form(..., min_length=2, max_length=50),
    quantity: float = Form(..., gt=0, le=10_000_000),
    unit: str = Form(..., min_length=1, max_length=20),
    price_per_kg: int = Form(..., gt=0, le=1_000_000),
    location: str = Form(..., min_length=2, max_length=120),
    quality_grade: str | None = Form(None, max_length=50),
    latitude: float | None = Form(None, ge=-90, le=90),
    longitude: float | None = Form(None, ge=-180, le=180),
    status: str = Form(...),
    expires_at: datetime | None = Form(None),
    post_cultivation_photo: UploadFile | None = File(None),
    pre_cultivation_photo: UploadFile | None = File(None),
    db: Session = Depends(get_db),
):
    payload = {
        "crop_name": crop_name,
        "category": category,
        "quantity": quantity,
        "unit": unit,
        "price_per_kg": price_per_kg,
        "location": location,
        "quality_grade": quality_grade,
        "latitude": latitude,
        "longitude": longitude,
        "status": status,
        "expires_at": expires_at,
    }
    return await FarmerService(db).update_with_photos(
        listing_id, current.id, payload, post_cultivation_photo, pre_cultivation_photo
    )


@router.patch("/{listing_id}/availability", response_model=FarmerResponse)
def update_crop_availability(
    listing_id: int,
    current: CurrentUser, status: str,
    db: Session = Depends(get_db),
):
    return FarmerService(db).update_availability(listing_id, current.id, status)


@router.delete("/{listing_id}", status_code=204)
def delete_crop_listing(listing_id: int, current: CurrentUser, db: Session = Depends(get_db)):
    FarmerService(db).delete(listing_id, current.id)