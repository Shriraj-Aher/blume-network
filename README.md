# Blume Network - LP Diligence Graph

An ultra-minimalist, Notion-inspired social network tool for Blume LPs to evaluate founders and discover warm connections. Paste an LP profile and a founder's LinkedIn URL to visualize overlapping schools, colleges, and companies—complete with exact tenure and year-overlap timelines.

## Quick start

```bash
cd linkedin-graph
python -m venv .venv && source .venv/bin/activate
pip install -r backend/requirements.txt

# Optional: configure free Google Gemini API key for AI extraction
export GEMINI_API_KEY="your-free-google-ai-studio-key"

cd backend && uvicorn main:app --reload --port 8000
```

Then open **http://localhost:8000**

## How it works

1. **Two-role comparison**: Enter **Your Profile (LP)** and a **Founder to Evaluate** (or click **Load sample LP vs Founder** to try it immediately).
2. **Scraping + AI extraction**: Attempts public LinkedIn profile parsing + Google Gemini free-tier normalization. If LinkedIn blocks automated access, you can paste the copied profile text (`Cmd+A`, `Cmd+C`) directly in the dialog.
3. **Overlap detection & timeline tab**: Shared schools and companies highlight with a red halo ring on the graph and appear in the **Overlaps** sidebar with computed year overlaps (e.g. `2018 - 2021`). Clicking an overlapped node opens its **Node & Timeline** breakdown.
4. **First-time spotlight tour**: Guides new LPs through the UI controls on first visit (replay anytime via `? Tour`).

## Deploy to Render (free, no credit card)

1. Push this folder to a GitHub repo.
2. Go to [render.com](https://render.com) and sign up with GitHub.
3. Click **New > Web Service** and connect your repo.
4. Render auto-detects `render.yaml`. Optionally add `GEMINI_API_KEY` in Environment Variables.
5. Deploy and share the public URL.

## Project structure

```
linkedin-graph/
  backend/
    main.py           # FastAPI app, /api/extract & /api/health routes, static serving
    models.py         # Pydantic models (Node, Edge, Graph, ExtractResponse)
    scraper.py        # Public URL scraper, Gemini AI extractor, heuristic text parser
    requirements.txt  # Python dependencies
  frontend/
    index.html        # Notion-inspired split-view shell + spotlight tour
    css/style.css     # Minimalist light theme & diligence sidebar styles
    js/graph.js       # D3.js force-directed graph renderer with overlap halos
    js/app.js         # Overlap timeline calculator, localStorage persistence, tour
  render.yaml         # Render.com free-tier deployment config
```
