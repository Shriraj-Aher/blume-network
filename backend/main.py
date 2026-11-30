"""
FastAPI backend for Blume LP Diligence Network Visualizer.

Endpoints:
  POST /api/extract         - extracts a profile (URL, Name+Company query, or pasted text)
  POST /api/profile         - alias for /api/extract
  POST /api/import-csv      - parses an LP's LinkedIn Connections.csv export
  GET  /api/sample-network  - returns the pre-seeded Blume Sample LP base network
  GET  /api/health          - health check & Gemini key availability flag
  GET  /                    - serves the Notion-inspired frontend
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

from models import (
    CSVImportRequest,
    CSVImportResponse,
    ExtractResponse,
    ProfileRequest,
)
from scraper import (
    extract_profile,
    get_blume_directory,
    get_sample_base_network,
    parse_connections_csv,
)

load_dotenv()

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

app = FastAPI(
    title="Blume LP Diligence Network",
    description="Obsidian-style LP-to-Founder overlap & diligence graph",
    version="0.3.0",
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
        "groq_configured": bool(os.getenv("GROQ_API_KEY")),
        "openrouter_configured": bool(os.getenv("OPENROUTER_API_KEY")),
    }


@app.get("/api/blume-directory")
async def blume_directory():
    """Return real Blume Ventures Partners directory as the base diligence graph."""
    return {"profiles": get_blume_directory()}


@app.get("/api/sample-network")
async def sample_network():
    """Return pre-seeded Blume sample LP network for 1-go evaluation."""
    return {"profiles": get_sample_base_network()}


@app.post("/api/import-csv", response_model=CSVImportResponse)
async def import_connections_csv(req: CSVImportRequest):
    """Parse an LP's LinkedIn Connections.csv export into company-indexed contacts."""
    if not req.csv_text or not req.csv_text.strip():
        raise HTTPException(status_code=400, detail="CSV file is empty.")

    connections = parse_connections_csv(req.csv_text)
    if not connections:
        raise HTTPException(
            status_code=400,
            detail="No connections with company info detected. Ensure this is a LinkedIn Connections.csv export.",
        )

    company_ids = {c.company_id for c in connections}
    return CSVImportResponse(
        total_connections=len(connections),
        companies_indexed=len(company_ids),
        connections=connections,
    )


@app.post("/api/extract", response_model=ExtractResponse)
@app.post("/api/profile", response_model=ExtractResponse)
async def extract_linkedin_profile(req: ProfileRequest):
    """Extract a profile's Education & Work Experience via URL, Name+Company query, or pasted text."""
    url = (req.url or "").strip()
    query = (req.query or "").strip()
    raw_text = (req.raw_text or "").strip()

    if not url and not query and not raw_text:
        raise HTTPException(
            status_code=400,
            detail="Please provide a LinkedIn profile URL, a Founder Name + Company, or paste profile text.",
        )

    result = await extract_profile(
        url=url or None,
        query=query or None,
        raw_text=raw_text or None,
        role=req.role,
        gemini_api_key=req.gemini_api_key,
        mutual_connections=req.mutual_connections,
    )

    return ExtractResponse(**result)


FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"

if (FRONTEND_DIR / "css").exists():
    app.mount("/css", StaticFiles(directory=FRONTEND_DIR / "css"), name="css")
if (FRONTEND_DIR / "js").exists():
    app.mount("/js", StaticFiles(directory=FRONTEND_DIR / "js"), name="js")


@app.get("/")
async def serve_index():
    index_path = FRONTEND_DIR / "index.html"
    if not index_path.exists():
        return {"status": "ok", "service": "Blume LP Diligence API"}
    return FileResponse(index_path)
