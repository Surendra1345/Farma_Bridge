import sys
import os

# Add src/farma_bridge directory to sys.path so modules like 'api' can be resolved regardless of working directory
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from api import user, user_role, farmer, storage_listing, machine_listing, buyer
from api import order, booking, review, user_report, payment_transaction, admin, crop_doctor, assistant
from config.database import Base, DATABASE_URL, engine

# Interactive API docs are handy in development; hide them when APP_ENV=production.
_prod = os.getenv("APP_ENV", "development").lower() == "production"
app = FastAPI(title="Farma Bridge API", docs_url=None if _prod else "/docs", redoc_url=None if _prod else "/redoc", openapi_url=None if _prod else "/openapi.json")

# A fresh local checkout works without PostgreSQL. Production deployments use
# Alembic (`alembic upgrade head`) and therefore never rely on this shortcut.
if DATABASE_URL.startswith("sqlite"):
    Base.metadata.create_all(bind=engine)

app.mount("/static", StaticFiles(directory=os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(__file__))), "static")), name="static")
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173").split(",") if o.strip()],
    allow_credentials=False,  # auth is a Bearer header, not cookies
    allow_methods=["*"],
    allow_headers=["*"],
)

@app.exception_handler(RequestValidationError)
def _invalid_request(request: Request, exc: RequestValidationError):
    """Same shape as FastAPI's default, minus the echoed input: echoing Infinity crashed the response,
    and echoing whole uploads or passwords back is never useful."""
    return JSONResponse({"detail": [{"type": e["type"], "loc": list(e["loc"]), "msg": e["msg"]} for e in exc.errors()]}, status_code=422)


@app.exception_handler(OverflowError)
@app.exception_handler(DataError)
def _unstorable_value(request: Request, exc: Exception):
    """Absurd ids/numbers that don't fit a database column are a client mistake, not a server crash."""
    return JSONResponse({"detail": "A value in the request is out of range"}, status_code=422)


@app.exception_handler(ValueError)
def _nul_byte(request: Request, exc: ValueError):
    """PostgreSQL cannot store NUL characters; the driver raises ValueError."""
    if "NUL" in str(exc):
        return JSONResponse({"detail": "Text contains characters that are not allowed"}, status_code=422)
    raise exc


@app.get("/health", tags=["health"])
def health():
    return {"status": "ok"}


app.include_router(user.router)
app.include_router(user_role.router)
app.include_router(farmer.router)
app.include_router(storage_listing.router)
app.include_router(machine_listing.router)
app.include_router(buyer.router)
app.include_router(order.router)
app.include_router(booking.router)
app.include_router(review.router)
app.include_router(user_report.router)
app.include_router(payment_transaction.router)
app.include_router(admin.router)
app.include_router(crop_doctor.router)
app.include_router(assistant.router)
