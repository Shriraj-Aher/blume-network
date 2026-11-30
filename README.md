# ScoutDesk - Internal VC Deal Discovery

An ultra-minimalist, Notion-inspired internal deal-sourcing pipeline and interactive network graph built for early-stage venture capital teams to discover up-and-coming founders, companies, and products across the Indian and cross-border startup ecosystem.

## Features

- **Live Ecosystem & Research Monitors**: Aggregates real-time feeds from **Inc42**, **YourStory**, **Google News India**, **IIT / Incubator Spinouts**, **arXiv Research Labs** (IITs / IISc / IIIT-H), **Product Hunt**, **Hacker News (Show HN)**, and **GitHub**.
- **Full-Text Grounding & Zero-Hallucination Scoring**: Crawls article bodies and GitHub READMEs/profiles, filters out late-stage Series B+ noise, scores **Thesis Fit (0-100)**, and surfaces verbatim `evidence_quote` citations.
- **Thesis Hunt & Sector Chips**: 1-click sector hunts across **DeepTech & EV**, **IIT & Lab Spinouts**, **Consumer Brands / D2C**, **AI & DevTools**, **FinTech**, **SaaS**, and **HealthTech**.
- **Customizable Partner Network & Portfolio Check**: Cross-references founder schools/ex-companies against [firm_directory.json](backend/firm_directory.json) for warm-intro paths and checks [firm_portfolio.json](backend/firm_portfolio.json) for portfolio adjacencies.
- **Deal Pipeline, Watchlist & Network Graph**: KPI summary strip, Watchlist status tracking (`New`, `Reviewing`, `Partner Intro`, `Pass`) in `localStorage`, live Deep Verify diligence memo drawer, CSV export, and interactive D3 network graph.

## Deploy on Vercel

1. Set `GROQ_API_KEY` (or `OPENROUTER_API_KEY`) in Vercel -> **Settings -> Environment Variables**.
2. Push to `main`; [vercel.json](vercel.json) serves `frontend/` via CDN and routes `/api/*` to [backend/main.py](backend/main.py).
