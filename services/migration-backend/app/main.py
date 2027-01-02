from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from .config import settings

from . import db
from .cloudcopy import ProviderError, QuotaExceeded
from .routers import agentcard, assistant, auditing, a2a, auth, cloud, connections, mcp, signin, devices, jobs, policies, sharing


@asynccontextmanager
async def lifespan(app: FastAPI):
    await db.connect()
    from . import background
    await background.mark_interrupted(db.get_db())
    yield


app = FastAPI(title="Data Migration Platform API", version="0.1.0", lifespan=lifespan)

if settings.cors_origins:       # only the listed web origins may call the API from a browser; native apps are not affected
    app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_methods=["*"], allow_headers=["Authorization", "Content-Type", "X-Upload-Window"])

from . import localupload
for module in (auth, devices, jobs, policies, auditing, assistant, sharing, cloud, connections, mcp, signin, a2a, localupload):
    app.include_router(module.router, prefix="/api")


@app.exception_handler(QuotaExceeded)
async def provider_busy(_: Request, e: QuotaExceeded):
    return JSONResponse({"detail": "The cloud provider asked us to slow down. Try again in a few minutes."}, 503,
                        {"Retry-After": str(e.retry_after_seconds)})


@app.exception_handler(ProviderError)
async def provider_failed(_: Request, e: ProviderError):
    return JSONResponse({"detail": "The cloud provider did not answer as expected. Try again, or reconnect the account."}, 502)


app.include_router(agentcard.router)   # served at /.well-known/agent-card.json, outside /api


@app.get("/api/health")
async def health():
    return {"ok": True}
