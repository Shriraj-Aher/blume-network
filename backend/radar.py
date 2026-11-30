"""
Blume Radar -- Live Signal Aggregation, AI Scoring & Blume Partner Warm-Intro Matching.

Free Public Sources (no LinkedIn scraping walls, works on Vercel):
  1. Inc42 RSS          (Indian startup funding, launches, early-stage deals)
  2. YourStory RSS      (Indian founders, early products, ecosystem stories)
  3. Hacker News Algolia (Show HN / Launch HN + India / Indian builder signals)
  4. GitHub Search API  (Rising open-source AI / DevTools products built in India)
  5. Product Hunt RSS   (New SaaS, AI, and consumer product launches)

AI Synthesis & Scoring:
  Uses Groq (openai/gpt-oss-120b) or Gemini/OpenRouter to extract startup names,
  stages, sectors, founder pedigrees, 2-line Blume investment theses, and Fit Scores (0-100)
  prioritizing early-stage (Pre-seed / Seed / unlaunched) and traction velocity.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import re
from typing import Optional
import xml.etree.ElementTree as ET

import httpx
from bs4 import BeautifulSoup

from models import (
    DeepMemoResponse,
    FounderInfo,
    StartupDeal,
    WarmIntroPath,
)

logger = logging.getLogger(__name__)

_UA = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0.0.0 Safari/537.36"
)

_SCHOOL_ALIASES = {
    "indianinstituteoftechnologybombay": "iitbombay",
    "iitb": "iitbombay",
    "indianinstituteoftechnologydelhi": "iitdelhi",
    "iitd": "iitdelhi",
    "indianinstituteoftechnologyroorkee": "iitroorkee",
    "iitr": "iitroorkee",
    "birlainstituteoftechnologyandsciencepilani": "bitspilani",
    "indianinstituteofmanagementahmedabad": "iimahmedabad",
    "iima": "iimahmedabad",
    "indianinstituteofmanagementbangalore": "iimbangalore",
    "iimb": "iimbangalore",
    "wharton": "whartonschool",
    "whartonschool": "whartonschool",
    "universityofpennsylvania": "whartonschool",
    "ucla": "uclaanderson",
    "uclaanderson": "uclaanderson",
    "nittrichy": "nittrichy",
}


def _norm_inst(name: str) -> str:
    cleaned = re.sub(
        r"\b(inc|llc|ltd|pvt|private|limited|corp|corporation)\b\.?",
        "",
        name.lower(),
    )
    slug = re.sub(r"[^a-z0-9]", "", cleaned)
    return _SCHOOL_ALIASES.get(slug, slug)


def load_blume_partners() -> list[dict]:
    """Load verified Blume Partners directory with normalized institutions."""
    path = os.path.join(os.path.dirname(__file__), "blume_directory.json")
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        partners = json.load(f)

    for p in partners:
        p["_schools"] = {
            _norm_inst(e["school"]): e["school"]
            for e in p.get("education", [])
            if e.get("school")
        }
        p["_companies"] = {
            _norm_inst(e["company"]): e["company"]
            for e in p.get("experiences", [])
            if e.get("company") and "blume" not in e["company"].lower()
        }
    return partners


def match_warm_intros(
    founders: list[FounderInfo], partners: list[dict]
) -> list[WarmIntroPath]:
    """Check if any founder shares a school or past company with a Blume partner."""
    paths: list[WarmIntroPath] = []
    seen: set[tuple[str, str]] = set()

    for f in founders:
        f_schools = {_norm_inst(s): s for s in f.schools if s}
        f_companies = {_norm_inst(c): c for c in f.ex_companies if c}

        for p in partners:
            for sid, label in f_schools.items():
                if sid in p["_schools"]:
                    key = (p["name"], sid)
                    if key not in seen:
                        seen.add(key)
                        paths.append(
                            WarmIntroPath(
                                partner=p["name"],
                                partner_role=p.get("headline", "Partner"),
                                via=p["_schools"][sid],
                                via_type="school",
                            )
                        )
            for cid, label in f_companies.items():
                if cid in p["_companies"]:
                    key = (p["name"], cid)
                    if key not in seen:
                        seen.add(key)
                        paths.append(
                            WarmIntroPath(
                                partner=p["name"],
                                partner_role=p.get("headline", "Partner"),
                                via=p["_companies"][cid],
                                via_type="company",
                            )
                        )

    return paths


# ---------------------------------------------------------------------------
# Live Signal Collectors
# ---------------------------------------------------------------------------


def _clean_html(raw: str) -> str:
    if not raw:
        return ""
    return BeautifulSoup(raw, "lxml").get_text(" ", strip=True)[:280]


async def _fetch_rss_feed(
    client: httpx.AsyncClient, source_name: str, url: str, limit: int = 8
) -> list[dict]:
    signals: list[dict] = []
    try:
        resp = await client.get(url, headers={"User-Agent": _UA})
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.text)

        # Standard RSS 2.0 (<item>) or Atom (<entry>)
        items = root.findall(".//item")
        if items:
            for item in items[:limit]:
                title = (item.findtext("title") or "").strip()
                link = (item.findtext("link") or "").strip()
                pub = (item.findtext("pubDate") or "").strip()[:16]
                desc = _clean_html(item.findtext("description") or "")
                if title and link:
                    signals.append(
                        {
                            "source": source_name,
                            "title": title,
                            "url": link,
                            "published_at": pub,
                            "summary": desc,
                            "traction": "Press signal",
                        }
                    )
        else:
            ns = {"atom": "http://www.w3.org/2005/Atom"}
            for entry in root.findall(".//atom:entry", ns)[:limit]:
                title = (entry.findtext("atom:title", default="", namespaces=ns) or "").strip()
                link_el = entry.find("atom:link", ns)
                link = link_el.get("href", "") if link_el is not None else ""
                pub = (entry.findtext("atom:published", default="", namespaces=ns) or "")[:10]
                desc = _clean_html(
                    entry.findtext("atom:content", default="", namespaces=ns)
                    or entry.findtext("atom:summary", default="", namespaces=ns)
                )
                if title and link:
                    signals.append(
                        {
                            "source": source_name,
                            "title": title,
                            "url": link,
                            "published_at": pub,
                            "summary": desc,
                            "traction": "New launch",
                        }
                    )
    except Exception as exc:
        logger.warning("RSS fetch failed for %s: %s", source_name, exc)
    return signals


async def _fetch_hn_signals(
    client: httpx.AsyncClient, theme: str = "", limit: int = 8
) -> list[dict]:
    signals: list[dict] = []
    try:
        q = f"{theme} India".strip() if theme else "India OR Show HN India OR Bengaluru"
        resp = await client.get(
            "https://hn.algolia.com/api/v1/search_by_date",
            params={"query": q, "tags": "(show_hn,story)", "hitsPerPage": limit},
        )
        if resp.status_code == 200:
            for hit in resp.json().get("hits", []):
                title = hit.get("title") or ""
                url = hit.get("url") or f"https://news.ycombinator.com/item?id={hit.get('objectID')}"
                pts = hit.get("points") or 0
                comments = hit.get("num_comments") or 0
                created = (hit.get("created_at") or "")[:10]
                if title:
                    signals.append(
                        {
                            "source": "Show HN" if "show hn" in title.lower() else "Hacker News",
                            "title": title,
                            "url": url,
                            "published_at": created,
                            "summary": _clean_html(hit.get("story_text") or ""),
                            "traction": f"{pts} HN pts, {comments} comments",
                            "raw_points": pts,
                        }
                    )
    except Exception as exc:
        logger.warning("HN Algolia fetch failed: %s", exc)
    return signals


async def _fetch_github_signals(
    client: httpx.AsyncClient, theme: str = "", limit: int = 8
) -> list[dict]:
    signals: list[dict] = []
    try:
        q = f"{theme} india created:>2025-01-01".strip() if theme else "india startup OR ai created:>2025-01-01"
        resp = await client.get(
            "https://api.github.com/search/repositories",
            params={"q": q, "sort": "stars", "order": "desc", "per_page": limit},
            headers={"Accept": "application/vnd.github+json", "User-Agent": "BlumeRadar/1.0"},
        )
        if resp.status_code == 200:
            for repo in resp.json().get("items", []):
                stars = repo.get("stargazers_count", 0)
                owner = repo.get("owner", {}).get("login", "")
                signals.append(
                    {
                        "source": "GitHub",
                        "title": repo.get("name", ""),
                        "url": repo.get("html_url", ""),
                        "published_at": (repo.get("created_at") or "")[:10],
                        "summary": f"{repo.get('description') or ''} (Builder: @{owner})",
                        "traction": f"{stars} GitHub stars",
                        "raw_points": stars,
                    }
                )
    except Exception as exc:
        logger.warning("GitHub fetch failed: %s", exc)
    return signals


async def collect_ecosystem_signals(theme: str = "") -> tuple[list[dict], list[str]]:
    """Gather live startup & product signals concurrently from Indian & builder sources."""
    async with httpx.AsyncClient(timeout=12.0, follow_redirects=True) as client:
        tasks = [
            _fetch_rss_feed(client, "Inc42", "https://inc42.com/feed/", limit=10),
            _fetch_rss_feed(client, "YourStory", "https://yourstory.com/feed", limit=10),
            _fetch_rss_feed(client, "Product Hunt", "https://www.producthunt.com/feed", limit=6),
            _fetch_hn_signals(client, theme=theme, limit=8),
            _fetch_github_signals(client, theme=theme, limit=8),
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

    all_signals: list[dict] = []
    active_sources: list[str] = []
    source_labels = ["Inc42", "YourStory", "Product Hunt", "Hacker News", "GitHub"]

    for label, res in zip(source_labels, results):
        if isinstance(res, list) and res:
            active_sources.append(label)
            all_signals.extend(res)

    if theme.strip():
        terms = [t.lower() for t in re.split(r"\W+", theme) if len(t) > 2]
        scored = []
        for s in all_signals:
            blob = f"{s['title']} {s['summary']}".lower()
            hits = sum(1 for t in terms if t in blob)
            scored.append((hits, s))
        scored.sort(key=lambda x: x[0], reverse=True)
        # Keep matching signals first, plus top remaining for AI context
        all_signals = [s for _, s in scored]

    return all_signals[:26], active_sources


# ---------------------------------------------------------------------------
# AI Deal Extraction & Scoring (Groq / OpenRouter)
# ---------------------------------------------------------------------------

_RADAR_SYSTEM_PROMPT = """
You are an investment analyst at Blume Ventures (a premier Indian & India-US cross-border Pre-seed/Seed VC).
Given raw live signals (news headlines, Show HN launches, GitHub repos, Product Hunt launches) and an optional investor theme query:
Select and structure up to 12 of the BEST up-and-coming startups, products, or founder launches that Blume could invest in.

Scoring rules for `blume_fit_score` (0 to 100):
- HIGHEST priority (78-95): Early-stage (Pre-seed, Seed, unlaunched/stealth, or rising open-source/Show HN product) with strong traction velocity and India or India-US cross-border relevance.
- MEDIUM (55-77): Series A or solid early-stage products with unclear stage.
- PENALIZE (below 45): Late-stage Series B/C/D+, IPOs, public companies, or pure macro policy news articles that are NOT an investable startup/product. Drop pure news opinion pieces unless a specific early startup is featured.

Return strictly valid JSON:
{
  "deals": [
    {
      "name": "Startup or Product Name",
      "tagline": "Clear 1-line description of what they build",
      "sector": "e.g. AI / Agents, FinTech, DevTools, SaaS, Consumer, DeepTech, HealthTech, B2B",
      "stage": "Pre-seed / Early | Seed | Series A | Series B+ | Open Source / Product",
      "geography": "India | India-US Cross-Border | Global",
      "source": "Exact source name from signal (e.g. Inc42, YourStory, Show HN, GitHub, Product Hunt, AI Discovery)",
      "source_url": "URL from signal",
      "published_at": "Date string from signal",
      "traction": "Traction string from signal or raised amount",
      "blume_fit_score": 86,
      "thesis_memo": "2 concise sentences explaining why this fits Blume Ventures and what makes the timing/wedge compelling.",
      "founders": [
        {
          "name": "Founder Name (if mentioned or known, else 'Founding Team')",
          "background": "Short pedigree note if known",
          "schools": ["Only include if mentioned or publicly known, e.g. IIT Bombay"],
          "ex_companies": ["Only include if mentioned or publicly known, e.g. Flipkart"]
        }
      ]
    }
  ]
}
"""


async def _call_ai_json(system_prompt: str, user_prompt: str) -> Optional[dict]:
    groq_key = (os.getenv("GROQ_API_KEY") or "").strip()
    openrouter_key = (os.getenv("OPENROUTER_API_KEY") or "").strip()

    candidates: list[tuple[str, str, str]] = []
    if groq_key:
        candidates.append(
            ("https://api.groq.com/openai/v1/chat/completions", groq_key, "openai/gpt-oss-120b")
        )
    if openrouter_key:
        candidates.append(
            ("https://openrouter.ai/api/v1/chat/completions", openrouter_key, "meta-llama/llama-3.3-70b-instruct:free")
        )

    if not candidates:
        return None

    async with httpx.AsyncClient(timeout=30.0) as client:
        for endpoint, key, model in candidates:
            try:
                resp = await client.post(
                    endpoint,
                    headers={
                        "Authorization": f"Bearer {key}",
                        "Content-Type": "application/json",
                    },
                    json={
                        "model": model,
                        "temperature": 0.15,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt[:24000]},
                        ],
                    },
                )
                if resp.status_code != 200:
                    logger.warning("Radar AI %s returned %s", model, resp.status_code)
                    continue
                content = resp.json()["choices"][0]["message"]["content"]
                parsed = json.loads(content)
                if isinstance(parsed, dict):
                    return parsed
            except Exception as exc:
                logger.warning("Radar AI call failed (%s): %s", model, exc)
                continue
    return None


def _heuristic_deals_from_signals(signals: list[dict], partners: list[dict]) -> list[StartupDeal]:
    """Clean deterministic fallback if AI quota is unavailable."""
    deals: list[StartupDeal] = []
    for s in signals[:14]:
        title = s["title"]
        lower = f"{title} {s['summary']}".lower()
        # Penalize obvious late-stage articles
        if any(k in lower for k in ("series b", "series c", "series d", "ipo", "unicorn")):
            score = 42
            stage = "Series B+"
        elif any(k in lower for k in ("pre-seed", "seed", "show hn", "launches", "stealth")):
            score = 82
            stage = "Pre-seed / Early"
        else:
            score = 68
            stage = "Early Stage"

        sector = "Technology"
        if any(k in lower for k in ("ai", "llm", "agent", "ml")):
            sector = "AI / Agents"
        elif any(k in lower for k in ("fintech", "payment", "upi", "lending", "credit")):
            sector = "FinTech"
        elif any(k in lower for k in ("saas", "b2b", "cloud", "dev")):
            sector = "SaaS / DevTools"
        elif any(k in lower for k in ("d2c", "consumer", "commerce", "food", "gaming")):
            sector = "Consumer"

        deals.append(
            StartupDeal(
                name=title[:65],
                tagline=s["summary"] or f"Trending launch from {s['source']}",
                sector=sector,
                stage=stage,
                geography="India" if s["source"] in ("Inc42", "YourStory") else "India / Cross-Border",
                source=s["source"],
                source_url=s["url"],
                published_at=s["published_at"],
                traction=s["traction"],
                blume_fit_score=score,
                thesis_memo=f"Surfaced from {s['source']}. Review founding team and early traction for Pre-seed / Seed fit.",
                founders=[],
                warm_intros=[],
            )
        )
    deals.sort(key=lambda d: d.blume_fit_score, reverse=True)
    return deals


async def run_radar_scan(theme: str = "") -> dict:
    """Scan live Indian startup & builder signals, score with AI, and attach Blume Partner warm intros."""
    signals, active_sources = await collect_ecosystem_signals(theme=theme)
    partners = load_blume_partners()

    signal_lines = [
        f"[{i+1}] Source: {s['source']} | Date: {s['published_at']} | Traction: {s['traction']} | Title: {s['title']} | URL: {s['url']} | Summary: {s['summary']}"
        for i, s in enumerate(signals)
    ]

    theme_instruction = (
        f"Investor Thesis / Hunt Prompt: '{theme}'. Prioritize startups/products matching this theme—if live signals don't have enough matches, you may include up to 4 well-known real early-stage Indian/cross-border startups matching the theme (marking source as 'AI Discovery')."
        if theme.strip()
        else "General daily scan for up-and-coming early-stage Indian & India-US cross-border startups and new products."
    )

    user_prompt = f"{theme_instruction}\n\nLive Signals:\n" + "\n".join(signal_lines)
    ai_data = await _call_ai_json(_RADAR_SYSTEM_PROMPT, user_prompt)

    deals: list[StartupDeal] = []
    ai_powered = False

    if ai_data and isinstance(ai_data.get("deals"), list) and ai_data["deals"]:
        ai_powered = True
        for raw in ai_data["deals"]:
            founders = [
                FounderInfo(**f)
                for f in (raw.get("founders") or [])
                if isinstance(f, dict) and f.get("name")
            ]
            warm_intros = match_warm_intros(founders, partners)
            score = int(raw.get("blume_fit_score") or 70)
            if warm_intros:
                score = min(99, score + 6)

            deals.append(
                StartupDeal(
                    name=str(raw.get("name") or "Unnamed Startup"),
                    tagline=str(raw.get("tagline") or ""),
                    sector=str(raw.get("sector") or "Technology"),
                    stage=str(raw.get("stage") or "Pre-seed / Early"),
                    geography=str(raw.get("geography") or "India"),
                    source=str(raw.get("source") or "Signal"),
                    source_url=str(raw.get("source_url") or ""),
                    published_at=str(raw.get("published_at") or ""),
                    traction=str(raw.get("traction") or ""),
                    blume_fit_score=max(0, min(100, score)),
                    thesis_memo=str(raw.get("thesis_memo") or ""),
                    founders=founders,
                    warm_intros=warm_intros,
                )
            )
        deals.sort(key=lambda d: d.blume_fit_score, reverse=True)
    else:
        deals = _heuristic_deals_from_signals(signals, partners)

    return {
        "deals": deals,
        "sources_scanned": active_sources,
        "ai_powered": ai_powered,
        "note": None if ai_powered else "Running heuristic scoring (AI key unavailable or quota reached).",
    }


async def generate_deep_memo(
    name: str, tagline: str, sector: str, source_url: str, founders: list[FounderInfo]
) -> DeepMemoResponse:
    """Generate deep diligence questions and key risks for a specific startup."""
    founder_str = ", ".join(
        f"{f.name} ({', '.join(f.schools + f.ex_companies)})" for f in founders
    ) or "Not listed"

    prompt = (
        f"Startup: {name}\nTagline: {tagline}\nSector: {sector}\n"
        f"Founders: {founder_str}\nURL: {source_url}\n\n"
        "Return JSON: {\"thesis_angle\": \"1-2 sentences on the market wedge\", "
        "\"risks\": [\"Risk 1\", \"Risk 2\", \"Risk 3\"], "
        "\"diligence_questions\": [\"Question 1 for the founder\", \"Question 2\", \"Question 3\"]}"
    )

    ai_data = await _call_ai_json(
        "You are a Blume Ventures Partner preparing for a first Seed investment meeting.",
        prompt,
    )
    if ai_data:
        return DeepMemoResponse(
            thesis_angle=str(ai_data.get("thesis_angle") or ""),
            risks=[str(r) for r in (ai_data.get("risks") or [])][:4],
            diligence_questions=[str(q) for q in (ai_data.get("diligence_questions") or [])][:4],
        )

    return DeepMemoResponse(
        thesis_angle=f"Evaluate {name}'s early wedge in {sector} and distribution advantage in India / cross-border.",
        risks=[
            "Customer acquisition cost and enterprise/SMB willingness to pay in India",
            "Defensibility against incumbent platforms or well-funded global tools",
        ],
        diligence_questions=[
            "What non-obvious insight led you to build this now?",
            "Who are your first 5-10 design partners or paying users and how did you acquire them?",
            "Why is your founding team uniquely suited to win this market?",
        ],
    )
