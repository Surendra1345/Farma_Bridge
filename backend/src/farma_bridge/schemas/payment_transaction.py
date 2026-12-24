from datetime import datetime
from pydantic import BaseModel, Field, field_validator
from schemas.booking import to_naive_utc


class PaymentTransactionCreate(BaseModel):
    amount: float = Field(gt=0, le=1_000_000_000, allow_inf_nan=False)
    plan_type: str = Field(min_length=1, max_length=50)
    period_start: datetime
    period_end: datetime
    payment_gateway_ref: str | None = None

    @field_validator("period_start", "period_end")
    @classmethod
    def _naive_utc(cls, v: datetime) -> datetime:
        return to_naive_utc(v)


class PaymentStatusUpdate(BaseModel):
    payment_status: str
    payment_gateway_ref: str | None = None


class PaymentTransactionResponse(BaseModel):
    transaction_id: int
    user_id: int
    amount: float
    plan_type: str
    period_start: datetime
    period_end: datetime
    payment_status: str
    payment_gateway_ref: str | None = None
    created_at: datetime
    updated_at: datetime | None = None

    class Config:
        from_attributes = True
