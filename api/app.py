from contextlib import asynccontextmanager
from uuid import uuid4

from fastapi import FastAPI, Request, Response
from fastapi.middleware.cors import CORSMiddleware

from api.config import settings
from api.db.session import init_db
from api.routes import (
    analyze,
    audit,
    auth,
    cameras,
    counts,
    events,
    exports,
    health,
    ingest,
    metrics,
    models,
    report_schedules,
    sites,
)
from api.services.store import seed_demo_data


@asynccontextmanager
async def lifespan(app: FastAPI):
    del app
    init_db()
    from api.db.session import SessionLocal

    with SessionLocal() as session:
        seed_demo_data(session)
    yield


app = FastAPI(
    title="Kitchen Vision API",
    version="0.1.0",
    lifespan=lifespan,
)

if settings.CORS_ORIGINS:
    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )


@app.middleware("http")
async def add_request_id(request: Request, call_next) -> Response:
    request_id = request.headers.get("X-Request-ID") or str(uuid4())
    request.state.request_id = request_id
    response: Response = await call_next(request)
    response.headers["X-Request-ID"] = request_id
    return response


app.include_router(health.router)
app.include_router(metrics.router)
app.include_router(analyze.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(audit.router, prefix="/api/v1")
app.include_router(sites.router, prefix="/api/v1")
app.include_router(cameras.router, prefix="/api/v1")
app.include_router(events.router, prefix="/api/v1")
app.include_router(events.evidence_router, prefix="/api/v1")
app.include_router(counts.router, prefix="/api/v1")
app.include_router(exports.router, prefix="/api/v1")
app.include_router(ingest.router, prefix="/api/v1")
app.include_router(models.router, prefix="/api/v1")
app.include_router(report_schedules.router, prefix="/api/v1")
