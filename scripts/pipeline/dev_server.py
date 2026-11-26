"""Development API Server for VITALS Slides Integration.

Runs a lightweight FastAPI app hosting the Google Slides ingestion router.
Usage:
    python scripts/pipeline/dev_server.py
"""

import uvicorn
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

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


@app.get("/")
async def root():
    return {
        "service": "VITALS Google Slides Ingestion API",
        "docs_url": "/docs",
        "endpoints": [
            "POST /api/slides/upload-changelog",
            "GET /api/slides/reflections?team_id=<id>",
            "GET /api/slides/health",
        ],
    }


if __name__ == "__main__":
    print("Starting VITALS Slides API server on http://127.0.0.1:8000...")
    uvicorn.run(app, host="127.0.0.1", port=8000)
