"""
FastAPI backend for Blume Radar -- Indian & Cross-Border Startup Discovery & Deal Pipeline.

Endpoints:
  GET  /api/radar/scan      - scans live Indian & builder sources (Inc42, YourStory, HN, GitHub, PH)
  POST /api/radar/hunt      - AI thesis search for a sector, theme, or founder background
  POST /api/radar/memo      - deep diligence memo (risks + questions) for a selected startup
  GET  /api/blume-directory - returns real Blume Partners base directory for warm-intro graph
  GET  /api/health          - health check
  GET  /                    - serves the Notion-inspired frontend
"""

from __future__ import annotations

import json
import logging
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dotenv import load_dotenv
from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from models import DeepMemoRequest, DeepMemoResponse, HuntRequest, ScanResponse
from radar import generate_deep_memo, run_radar_scan

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Blume Radar - Startup & Founder Discovery",
    description="Notion-style Indian & Cross-Border deal sourcing pipeline + warm intro graph",
    version="1.0.0",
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
        "groq_configured": bool(os.getenv("GROQ_API_KEY")),
        "openrouter_configured": bool(os.getenv("OPENROUTER_API_KEY")),
    }


@app.get("/api/blume-directory")
async def blume_directory():
    path = Path(__file__).resolve().parent / "blume_directory.json"
    if not path.exists():
        return {"partners": []}
    with open(path, "r", encoding="utf-8") as f:
        return {"partners": json.load(f)}


@app.get("/api/radar/scan", response_model=ScanResponse)
async def scan_signals(theme: str = ""):
    result = await run_radar_scan(theme=theme)
    return ScanResponse(**result)


@app.post("/api/radar/hunt", response_model=ScanResponse)
async def hunt_thesis(req: HuntRequest):
    result = await run_radar_scan(theme=req.theme.strip())
    return ScanResponse(**result)


@app.post("/api/radar/memo", response_model=DeepMemoResponse)
async def deep_memo(req: DeepMemoRequest):
    return await generate_deep_memo(
        name=req.name,
        tagline=req.tagline,
        sector=req.sector,
        source_url=req.source_url,
        founders=req.founders,
    )


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

if (FRONTEND_DIR / "css").exists():
    app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")
if (FRONTEND_DIR / "js").exists():
    app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")


@app.get("/")
async def serve_index():
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        return {"status": "ok", "service": "Blume Radar API"}
    return FileResponse(index_path)
