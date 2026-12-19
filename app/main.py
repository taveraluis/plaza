from contextlib import asynccontextmanager

from apscheduler.schedulers.background import BackgroundScheduler
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, JSONResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy.exc import IntegrityError

from app.config import get_settings
from app.database import SessionLocal
from app.routers import (
    analytics,
    api_admin,
    api_auth,
    api_business,
    api_catalog,
    api_commissions,
    api_notifications,
    api_orders,
    api_payments,
    api_recurring,
    pages,
)
from app.schema_setup import ensure_schema
from app.seed import seed_if_empty
from app.services.delivery import process_jobs
from app.services.recurring import process_due_recurring

tags_metadata = [
    {"name": "Website", "description": "Server-rendered marketplace pages."},
    {"name": "Auth", "description": "Register, login, logout, and current session."},
    {"name": "Catalog", "description": "Categories, shops, catalogs, and listings."},
    {"name": "Orders", "description": "Per-shop quote, submit, approve, mark ready for pickup, and fulfill."},
    {"name": "Notifications", "description": "Browser push subscriptions for people who can see an order."},
    {"name": "Business", "description": "Seller dashboard, staff, catalogs, and allowlist."},
    {"name": "Recurring", "description": "B2B weekly standing orders against another shop."},
    {"name": "Commissions", "description": "Custom-quote requests for commission listings."},
    {"name": "Admin", "description": "Platform settings, users, and businesses."},
]


def run_recurring_job() -> None:
    process_due_recurring()


@asynccontextmanager
async def lifespan(_: FastAPI):
    ensure_schema()
    db = SessionLocal()
    try:
        seed_if_empty(db)
    finally:
        db.close()
    scheduler = BackgroundScheduler(timezone=get_settings().timezone)
    scheduler.add_job(run_recurring_job, "interval", minutes=15, id="recurring")
    scheduler.add_job(process_jobs, "interval", seconds=4, id="push", coalesce=True)
    scheduler.start()
    run_recurring_job()
    yield
    scheduler.shutdown(wait=False)


_settings = get_settings()

app = FastAPI(
    title=f"{_settings.marketplace_name} API",
    summary="Mercado local de comida, oficios, arte y servicios.",
    description=(
        "Browse public shops without an account. Register to place orders. "
        "The first registered user is the platform admin. "
        "Interactive docs: Swagger UI at `/docs`, ReDoc at `/redoc`."
    ),
    version="2.0.0",
    openapi_tags=tags_metadata,
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
    swagger_ui_parameters={"persistAuthorization": True},
    contact={"name": _settings.marketplace_name},
    license_info={"name": "Proprietary"},
)

app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.get("/sw.js", include_in_schema=False)
def service_worker():
    return FileResponse("app/static/sw.js", media_type="application/javascript")
app.include_router(analytics.router)
app.include_router(pages.router)
app.include_router(api_auth.router)
app.include_router(api_catalog.router)
app.include_router(api_orders.router)
app.include_router(api_payments.router)
app.include_router(api_notifications.router)
app.include_router(api_business.router)
app.include_router(api_recurring.router)
app.include_router(api_commissions.router)
app.include_router(api_admin.router)


@app.get("/health", tags=["Website"], summary="Process health")
def health() -> dict:
    return {"ok": True, "marketplace": get_settings().marketplace_name}


@app.exception_handler(HTTPException)
async def http_error(request: Request, exc: HTTPException):
    wants_html = "text/html" in request.headers.get("accept", "") and not request.url.path.startswith("/api")
    if exc.status_code == 401 and wants_html:
        return RedirectResponse("/login", status_code=302)
    detail = exc.detail if isinstance(exc.detail, (str, list, dict)) else str(exc.detail)
    return JSONResponse({"detail": detail}, status_code=exc.status_code)


@app.exception_handler(IntegrityError)
async def integrity(_: Request, __: IntegrityError):
    return JSONResponse({"detail": "That value is already in use."}, status_code=409)
