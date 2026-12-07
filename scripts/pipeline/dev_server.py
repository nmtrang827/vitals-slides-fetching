"""Development API Server for VITALS Slides Integration.

Runs a lightweight FastAPI app hosting the Google Slides ingestion router.
Usage:
    python scripts/pipeline/dev_server.py
"""

import sys
from pathlib import Path

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

ROOT_DIR = Path(__file__).resolve().parents[2]
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

try:
    from .api_router import router as slides_router
except (ImportError, ValueError):
    from scripts.pipeline.api_router import router as slides_router

app = FastAPI(
    title="VITALS Google Slides Ingestion API",
    description="Backend API for 1-click Google Slides changelog ingestion and reflection metrics.",
    version="1.0.0",
)

# Enable CORS for Chrome extensions, Vite dev servers, and localhost dashboards
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

app.include_router(slides_router, prefix="/api")

FRONTEND_DIST = ROOT_DIR / "frontend" / "dist"
FRONTEND_ASSETS = FRONTEND_DIST / "assets"
if FRONTEND_ASSETS.exists():
    app.mount("/assets", StaticFiles(directory=str(FRONTEND_ASSETS)), name="frontend-assets")


@app.get("/")
async def root():
    index_file = FRONTEND_DIST / "index.html"
    if index_file.exists():
        return FileResponse(str(index_file))
    return {
        "service": "VITALS Google Slides Ingestion API",
        "docs_url": "/docs",
        "endpoints": [
            "POST /api/slides/upload-changelog",
            "GET /api/slides/reflections?team_id=<id>",
            "GET /api/slides/teams",
            "GET /api/slides/health",
        ],
    }


if __name__ == "__main__":
    print("Starting VITALS Slides API server on http://127.0.0.1:8000...")
    uvicorn.run(app, host="127.0.0.1", port=8000)
