"""
FastAPI backend for Blume LP Diligence Network Visualizer.

Endpoints:
  POST /api/extract   - extracts a single profile (URL or pasted text) with role
  POST /api/profile   - alias for /api/extract (backwards compatible)
  GET  /api/health    - health check & Gemini key availability flag
  GET  /              - serves the Notion-inspired frontend
"""

from __future__ import annotations

import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from models import ExtractResponse, ProfileRequest
from scraper import extract_profile

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Blume LP Diligence Network",
    description="Obsidian-style LP-to-Founder overlap & diligence graph",
    version="0.2.0",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "gemini_configured": bool(os.getenv("GEMINI_API_KEY")),
    }


@app.post("/api/extract", response_model=ExtractResponse)
@app.post("/api/profile", response_model=ExtractResponse)
async def extract_linkedin_profile(req: ProfileRequest):
    """Extract a LinkedIn profile's Education & Work Experience into graph nodes."""
    url = (req.url or "").strip()
    raw_text = (req.raw_text or "").strip()

    if not url and not raw_text:
        raise HTTPException(
            status_code=400,
            detail="Please provide a LinkedIn profile URL or paste profile text.",
        )

    if url and "linkedin.com/in/" not in url.lower() and not raw_text:
        raise HTTPException(
            status_code=400,
            detail="Please enter a valid LinkedIn profile URL (e.g. https://linkedin.com/in/username).",
        )

    result = await extract_profile(
        url=url or None,
        raw_text=raw_text or None,
        role=req.role,
        gemini_api_key=req.gemini_api_key,
        mutual_connections=req.mutual_connections,
    )

    return ExtractResponse(**result)


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")
app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")


@app.get("/")
async def serve_index():
    return FileResponse(FRONTEND_DIR / "index.html")
