import hmac
import os
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.presentation import router as presentation_router
from app.api.routes import router
from app.services import storage


@asynccontextmanager
async def lifespan(_: FastAPI):
    storage.recover_interrupted_jobs()
    yield


app = FastAPI(
    title="ArchiVision API",
    description="2D architectural floor plan to interactive 3D house model backend",
    version="1.1.0",
    lifespan=lifespan,
)


@app.middleware("http")
async def require_key(request: Request, call_next):
    """On the internet only the web app may call the API. Off unless ARCHIVISION_API_KEY is set."""
    key = os.environ.get("ARCHIVISION_API_KEY", "")
    given = request.headers.get("x-archivision-key", "")
    if key and request.url.path != "/api/health" and not hmac.compare_digest(given.encode(), key.encode()):
        return JSONResponse({"detail": "This API only answers the ArchiVision web app."}, status_code=401)
    return await call_next(request)


# The frontend normally reaches the API through the Next.js /api rewrite (same
# origin). CORS only matters when NEXT_PUBLIC_API_URL points the browser at the
# backend directly. There are no accounts, so pages from anywhere else must not be able to read
# or change projects through the visitor's browser. ARCHIVISION_ORIGINS adds origins, separated
# by commas, for a frontend that is served from another address.
app.add_middleware(
    CORSMiddleware,
    allow_origins=[o.strip() for o in os.environ.get("ARCHIVISION_ORIGINS", "").split(",") if o.strip()],
    allow_origin_regex=r"https?://(localhost|127\.0\.0\.1)(:\d+)?",
    allow_credentials=False,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(router)
app.include_router(presentation_router)
