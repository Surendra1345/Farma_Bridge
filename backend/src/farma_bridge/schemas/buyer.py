from datetime import date, datetime
from pydantic import BaseModel, Field, field_validator, model_validator


class BuyerCreate(BaseModel):
    crop_type: str = Field(min_length=2, max_length=100)
    quantity_needed: float = Field(gt=0, le=10_000_000, allow_inf_nan=False)
    unit: str = Field(min_length=1, max_length=20)
    quality_grade: str | None = Field(default=None, max_length=50)
    budget_min: int | None = Field(default=None, ge=0, le=100_000_000)
    budget_max: int | None = Field(default=None, ge=0, le=100_000_000)
    delivery_location: str = Field(min_length=2, max_length=200)          # mandatory per spec
    delivery_latitude: float | None = Field(default=None, ge=-90, le=90)
    delivery_longitude: float | None = Field(default=None, ge=-180, le=180)
    deadline: date                  # mandatory per spec
    status: str | None = Field(default="Open", max_length=20)

    @field_validator("deadline")
    @classmethod
    def _future(cls, v: date) -> date:
        if v < date.today():
            raise ValueError("The deadline cannot be in the past")
        return v

    @model_validator(mode="after")
    def _budget_order(self):
        if self.budget_min is not None and self.budget_max is not None and self.budget_min > self.budget_max:
            raise ValueError("budget_min cannot be higher than budget_max")
        return self


class BuyerResponse(BaseModel):
    id: int
    user_id: int
    crop_type: str
    quantity_needed: float
    unit: str
    quality_grade: str | None = None
    budget_min: int | None = None
    budget_max: int | None = None
    delivery_location: str
    delivery_latitude: float | None = None
    delivery_longitude: float | None = None
    deadline: date
    status: str | None = "Open"
    posted_at: datetime | None = None

    class Config:
        from_attributes = True