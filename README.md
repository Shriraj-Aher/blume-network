# Blume Radar - Indian & Cross-Border Startup Discovery

A Notion-style deal-sourcing pipeline and interactive network graph built for **Blume Ventures** to discover up-and-coming early-stage founders, companies, and products across the Indian and India-US cross-border ecosystem.

## Features

- **Live Indian & Builder Signal Scanner**: Aggregates real-time feeds from **Inc42**, **YourStory**, **Product Hunt**, **Hacker News (Show HN)**, and **GitHub** (zero LinkedIn authwall blocks).
- **AI Thesis Scoring (0-100)**: Powered by **Groq** (`openai/gpt-oss-120b`), prioritizing Pre-seed/Seed/unlaunched products and traction velocity while filtering out late-stage Series B+ noise.
- **Theme Hunter**: Search any thesis prompt (e.g., `"AI agents India"`, `"ex-Flipkart fintech"`) to surface and score relevant startups on demand.
- **Blume Partner Warm-Intro Matching**: Cross-references founder schools and past companies against [blume_directory.json](backend/blume_directory.json) (Karthik Reddy, Sanjay Nath, Sajith Pai, Ashish Fafadia, Arpit Agarwal).
- **Notion Deal Pipeline + AI Memo Drawer + Network Graph**: Filterable table, deep diligence questions & risks generator, `localStorage` Watchlist, CSV export, and interactive D3 network graph.

## Deploy on Vercel

1. Set `GROQ_API_KEY` in Vercel -> **Settings -> Environment Variables**.
2. Push to `main`; [vercel.json](vercel.json) serves `frontend/` via CDN and routes `/api/*` to [backend/main.py](backend/main.py).
