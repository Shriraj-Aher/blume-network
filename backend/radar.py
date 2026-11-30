"""
Blume Radar -- Grounded Indian & Cross-Border Startup Discovery Engine.

Sources (100% public, free, zero LinkedIn blocking):
  1. Inc42 RSS                    (Indian startups, early deals, consumer & tech)
  2. YourStory RSS                (Indian founders, early products, D2C & deep tech)
  3. Google News India RSS        (Seed / Pre-seed, DeepTech, Consumer Brands / D2C)
  4. Hacker News Algolia API      (Show HN / Launch HN + India builder launches)
  5. GitHub Search + User/README  (Rising Indian AI, DevTools & DeepTech OSS products)
  6. Product Hunt RSS             (New SaaS, AI, and consumer product launches)

Accuracy Guardrails:
  - Enriches top signals with full article body / GitHub README + owner profile.
  - Zero-hallucination prompt: founder names, schools, and ex-companies must come
    strictly from fetched text (empty list if not stated).
  - Deduplicates multi-source mentions into a single canonical startup row.
  - Cross-checks every deal against Blume Partners (warm intros) and Blume Portfolio
    (existing portfolio / adjacency flags).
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
    "madraschristiancollege": "madraschristiancollege",
}


def _norm_inst(name: str) -> str:
    cleaned = re.sub(
        r"\b(inc|llc|ltd|pvt|private|limited|corp|corporation)\b\.?",
        "",
        name.lower(),
    )
    slug = re.sub(r"[^a-z0-9]", "", cleaned)
    return _SCHOOL_ALIASES.get(slug, slug)


def _norm_startup(name: str) -> str:
    cleaned = re.sub(
        r"\b(inc|llc|ltd|pvt|private|limited|ai|labs|technologies|tech)\b\.?",
        "",
        name.lower(),
    )
    return re.sub(r"[^a-z0-9]", "", cleaned) or re.sub(r"[^a-z0-9]", "", name.lower())


def load_blume_partners() -> list[dict]:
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


def load_blume_portfolio() -> list[dict]:
    path = os.path.join(os.path.dirname(__file__), "blume_portfolio.json")
    if not os.path.exists(path):
        return []
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def match_warm_intros(
    founders: list[FounderInfo], partners: list[dict]
) -> list[WarmIntroPath]:
    paths: list[WarmIntroPath] = []
    seen: set[tuple[str, str]] = set()

    for f in founders:
        f_schools = {_norm_inst(s): s for s in f.schools if s}
        f_companies = {_norm_inst(c): c for c in f.ex_companies if c}

        for p in partners:
            for sid in f_schools:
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
            for cid in f_companies:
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


def match_blume_portfolio(
    name: str, tagline: str, sector: str, portfolio: list[dict]
) -> str:
    norm_name = _norm_startup(name)
    blob = f"{name} {tagline} {sector}".lower()

    for item in portfolio:
        if _norm_startup(item["name"]) == norm_name:
            return "Existing Blume Portfolio"

    best_adj = ""
    best_hits = 0
    for item in portfolio:
        hits = sum(1 for kw in item.get("keywords", []) if kw.lower() in blob)
        if hits >= 2 and hits > best_hits:
            best_hits = hits
            best_adj = item["name"]

    return f"Adjacent: {best_adj}" if best_adj else ""


# ---------------------------------------------------------------------------
# Live Signal Collectors + Full-Text Enrichment
# ---------------------------------------------------------------------------


def _clean_html(raw: str, limit: int = 350) -> str:
    if not raw:
        return ""
    return BeautifulSoup(raw, "lxml").get_text(" ", strip=True)[:limit]


async def _fetch_rss_feed(
    client: httpx.AsyncClient, source_name: str, url: str, limit: int = 7
) -> list[dict]:
    signals: list[dict] = []
    try:
        resp = await client.get(url, headers={"User-Agent": _UA})
        if resp.status_code != 200:
            return []
        root = ET.fromstring(resp.text)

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
                            "full_text": "",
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
                            "traction": "Product launch",
                            "full_text": "",
                        }
                    )
    except Exception as exc:
        logger.warning("RSS fetch failed for %s: %s", source_name, exc)
    return signals


async def _fetch_hn_signals(
    client: httpx.AsyncClient, theme: str = "", limit: int = 7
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
                            "full_text": "",
                        }
                    )
    except Exception as exc:
        logger.warning("HN Algolia fetch failed: %s", exc)
    return signals


async def _fetch_github_signals(
    client: httpx.AsyncClient, theme: str = "", limit: int = 6
) -> list[dict]:
    signals: list[dict] = []
    try:
        q = (
            f"{theme} india created:>2025-01-01".strip()
            if theme
            else "(india OR bengaluru OR deeptech OR robotics OR fintech) created:>2025-01-01"
        )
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
                        "full_text": "",
                        "_gh_full_name": repo.get("full_name", ""),
                        "_gh_owner": owner,
                    }
                )
    except Exception as exc:
        logger.warning("GitHub fetch failed: %s", exc)
    return signals


async def _fetch_arxiv_india_signals(
    client: httpx.AsyncClient, theme: str = "", limit: int = 5
) -> list[dict]:
    """Fetch recent commercializable DeepTech/AI/Robotics/Bio papers from Indian labs."""
    signals: list[dict] = []
    try:
        inst_clause = (
            '(all:"IIT Bombay" OR all:"IIT Madras" OR all:"IIT Delhi" OR all:"IISc" OR all:"IIIT Hyderabad")'
        )
        cat_clause = "(cat:cs.AI OR cat:cs.RO OR cat:cs.CV OR cat:cs.LG OR cat:q-bio OR cat:physics.app-ph)"
        q = f"{inst_clause} AND {cat_clause}"
        if theme.strip():
            # Focus on first two meaningful theme keywords if provided
            words = [w for w in re.findall(r"[A-Za-z0-9]+", theme) if w.lower() not in ("india", "indian", "startup", "deeptech")][:2]
            if words:
                q = f"{q} AND all:{words[0]}"

        resp = await client.get(
            "https://export.arxiv.org/api/query",
            params={
                "search_query": q,
                "sortBy": "submittedDate",
                "sortOrder": "descending",
                "max_results": limit,
            },
        )
        if resp.status_code == 200:
            root = ET.fromstring(resp.text)
            ns = {"a": "http://www.w3.org/2005/Atom"}
            for entry in root.findall("a:entry", ns)[:limit]:
                title = re.sub(r"\s+", " ", (entry.findtext("a:title", "", ns) or "")).strip()
                link = (entry.findtext("a:id", "", ns) or "").strip()
                pub = (entry.findtext("a:published", "", ns) or "")[:10]
                summary = re.sub(r"\s+", " ", (entry.findtext("a:summary", "", ns) or "")).strip()
                authors = [
                    a.findtext("a:name", "", ns).strip()
                    for a in entry.findall("a:author", ns)[:4]
                    if a.findtext("a:name", "", ns)
                ]
                if title and link:
                    signals.append(
                        {
                            "source": "arXiv Labs",
                            "title": title,
                            "url": link,
                            "published_at": pub,
                            "summary": f"Researchers: {', '.join(authors)}. {summary[:220]}",
                            "traction": "Pre-commercial research",
                            "full_text": f"Authors: {', '.join(authors)}\nAbstract: {summary[:1200]}",
                        }
                    )
    except Exception as exc:
        logger.warning("arXiv India fetch failed: %s", exc)
    return signals


async def _enrich_single_signal(client: httpx.AsyncClient, sig: dict) -> None:
    """Fetch full article body or GitHub README + owner profile for strict grounding."""
    try:
        if sig.get("_gh_full_name"):
            full_name = sig["_gh_full_name"]
            owner = sig.get("_gh_owner", "")
            readme_req = client.get(
                f"https://raw.githubusercontent.com/{full_name}/main/README.md"
            )
            user_req = client.get(
                f"https://api.github.com/users/{owner}",
                headers={"Accept": "application/vnd.github+json", "User-Agent": "BlumeRadar/1.0"},
            )
            r_resp, u_resp = await asyncio.gather(readme_req, user_req, return_exceptions=True)

            parts = []
            if isinstance(u_resp, httpx.Response) and u_resp.status_code == 200:
                u = u_resp.json()
                parts.append(
                    f"Builder Name: {u.get('name') or owner}; Location: {u.get('location') or 'Unknown'}; "
                    f"Company: {u.get('company') or 'Independent'}; Bio: {u.get('bio') or ''}"
                )
            if isinstance(r_resp, httpx.Response) and r_resp.status_code == 200:
                parts.append(f"README excerpt: {r_resp.text[:1400]}")
            sig["full_text"] = "\n".join(parts)
            return

        url = sig.get("url", "")
        if not url.startswith("http") or "news.google.com" in url:
            return

        resp = await client.get(url, headers={"User-Agent": _UA}, timeout=4.5)
        if resp.status_code == 200 and "text/html" in resp.headers.get("content-type", ""):
            soup = BeautifulSoup(resp.text, "lxml")
            article = soup.find("article") or soup.find("main") or soup
            paras = [p.get_text(" ", strip=True) for p in article.find_all("p")[:10]]
            body = " ".join(p for p in paras if len(p) > 35)
            if body:
                sig["full_text"] = body[:1800]
    except Exception:
        pass


async def collect_ecosystem_signals(theme: str = "") -> tuple[list[dict], list[str]]:
    """Gather and full-text enrich live startup signals across Blume themes."""
    gnews_seed = (
        "https://news.google.com/rss/search?q=(pre-seed+OR+seed)+startup+India+"
        "(deeptech+OR+consumer+OR+AI+OR+fintech+OR+SaaS)+when:14d&hl=en-IN&gl=IN&ceid=IN:en"
    )
    gnews_themes = (
        "https://news.google.com/rss/search?q=Indian+(deeptech+OR+robotics+OR+"
        "%22consumer+brand%22+OR+D2C+OR+climate+OR+%22AI+startup%22)+(raises+OR+launches)"
        "+when:14d&hl=en-IN&gl=IN&ceid=IN:en"
    )
    gnews_incubators = (
        "https://news.google.com/rss/search?q=(%22IIT+Madras%22+OR+%22IIT+Bombay%22+OR+"
        "%22SINE%22+OR+%22IISc%22+OR+%22C-CAMP%22)+(startup+OR+spinout+OR+incubated+OR+deeptech)"
        "+when:30d&hl=en-IN&gl=IN&ceid=IN:en"
    )

    if theme.strip():
        q_enc = httpx.URL("", params={"q": f"{theme} startup India when:30d"}).query.decode()
        gnews_theme_url = f"https://news.google.com/rss/search?{q_enc}&hl=en-IN&gl=IN&ceid=IN:en"
    else:
        gnews_theme_url = gnews_themes

    async with httpx.AsyncClient(timeout=10.0, follow_redirects=True) as client:
        tasks = [
            _fetch_rss_feed(client, "Inc42", "https://inc42.com/feed/", limit=8),
            _fetch_rss_feed(client, "YourStory", "https://yourstory.com/feed", limit=8),
            _fetch_rss_feed(client, "Google News India", gnews_seed, limit=6),
            _fetch_rss_feed(client, "Google News Themes", gnews_theme_url, limit=6),
            _fetch_rss_feed(client, "IIT / Incubators", gnews_incubators, limit=6),
            _fetch_rss_feed(client, "Product Hunt", "https://www.producthunt.com/feed", limit=5),
            _fetch_hn_signals(client, theme=theme, limit=6),
            _fetch_github_signals(client, theme=theme, limit=6),
            _fetch_arxiv_india_signals(client, theme=theme, limit=5),
        ]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        source_buckets: list[list[dict]] = []
        active_sources: list[str] = []
        labels = [
            "Inc42",
            "YourStory",
            "Google News India",
            "Google News Themes",
            "IIT / Incubators",
            "Product Hunt",
            "Hacker News",
            "GitHub",
            "arXiv Labs",
        ]
        for label, res in zip(labels, results):
            if isinstance(res, list) and res:
                if label != "Google News Themes" or "Google News India" not in active_sources:
                    active_sources.append(label)
                source_buckets.append(res)

        all_signals: list[dict] = []
        max_len = max((len(b) for b in source_buckets), default=0)
        for idx in range(max_len):
            for b in source_buckets:
                if idx < len(b):
                    all_signals.append(b[idx])

        if theme.strip():
            terms = [t.lower() for t in re.split(r"\W+", theme) if len(t) > 2]
            scored = []
            for s in all_signals:
                blob = f"{s['title']} {s['summary']}".lower()
                hits = sum(1 for t in terms if t in blob)
                scored.append((hits, s))
            scored.sort(key=lambda x: x[0], reverse=True)
            all_signals = [s for _, s in scored]

        top_signals = all_signals[:18]
        # Full-text enrich top 12 signals concurrently
        await asyncio.gather(
            *[_enrich_single_signal(client, s) for s in top_signals[:12]],
            return_exceptions=True,
        )

    return top_signals, active_sources


# ---------------------------------------------------------------------------
# AI Zero-Hallucination Extraction & Blume Theme Scoring
# ---------------------------------------------------------------------------

_RADAR_SYSTEM_PROMPT = """
You are a senior investment analyst at Blume Ventures (India & India-US cross-border Pre-seed / Seed VC).
Blume's core themes include:
- DeepTech, Robotics, Space, Climate & EV
- Consumer Brands / D2C, Consumer Tech & Marketplaces
- AI / Agents & Developer Tools
- FinTech & B2B Commerce
- Enterprise SaaS & Cloud Infra
- HealthTech & Neurotech

STRICT ACCURACY & ZERO-HALLUCINATION RULES:
1. Extract ONLY startups, products, or founder launches that appear directly in the Live Signals below.
2. NEVER invent founder names, schools, universities, past companies, funding amounts, or metrics that are NOT explicitly written in the signal text or full_text below. If a founder's school or ex-company is not explicitly stated in the signal, output `"schools": []` and `"ex_companies": []`.
3. Every deal MUST include an `"evidence_quote"` copied or tightly grounded in the signal text proving its stage/product/traction.
4. Scoring (`blume_fit_score` 0-100):
   - 80-95: Pre-seed, Seed, unlaunched/early product, or rising OSS tool in India / India-US cross-border fitting Blume themes (especially DeepTech, Consumer Brands/D2C, AI, FinTech, SaaS).
   - 55-79: Series A or promising product where stage is unspecified.
   - 10-44: Late-stage Series B/C/D+, IPOs, or public corporations (strongly penalize). Drop generic news roundups that do not feature a specific startup/product.

Return strictly valid JSON:
{
  "deals": [
    {
      "name": "Exact Startup or Product Name",
      "tagline": "Concise 1-line description grounded in source text",
      "sector": "DeepTech | Consumer Brands | AI / Agents | FinTech | SaaS / DevTools | HealthTech | Climate / EV",
      "stage": "Pre-seed / Early | Seed | Series A | Series B+ | Open Source / Product",
      "geography": "India | India-US Cross-Border | Global",
      "source": "Exact source name from signal",
      "source_url": "Exact URL from signal",
      "published_at": "Date from signal",
      "traction": "Exact traction/funding stated in source",
      "blume_fit_score": 85,
      "thesis_memo": "2 concise sentences on why this fits Blume Ventures' thesis.",
      "evidence_quote": "Short verbatim/grounded fact from the source text.",
      "founders": [
        {
          "name": "Founder Name (only if explicitly stated in source, else omit founder)",
          "background": "Grounded bio note if stated",
          "schools": [],
          "ex_companies": []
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
                        "temperature": 0.05,
                        "response_format": {"type": "json_object"},
                        "messages": [
                            {"role": "system", "content": system_prompt},
                            {"role": "user", "content": user_prompt[:28000]},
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


def _dedupe_deals(deals: list[StartupDeal]) -> list[StartupDeal]:
    """Merge multi-source mentions of the same startup into one canonical row."""
    merged: dict[str, StartupDeal] = {}
    for d in deals:
        key = _norm_startup(d.name)
        if key not in merged:
            d.sources = [d.source]
            merged[key] = d
        else:
            existing = merged[key]
            if d.source not in existing.sources:
                existing.sources.append(d.source)
                existing.source = " + ".join(existing.sources)
                existing.blume_fit_score = min(99, existing.blume_fit_score + 4)
            if len(d.founders) > len(existing.founders):
                existing.founders = d.founders
            if not existing.evidence_quote and d.evidence_quote:
                existing.evidence_quote = d.evidence_quote
    out = list(merged.values())
    out.sort(key=lambda x: x.blume_fit_score, reverse=True)
    return out


def _heuristic_deals_from_signals(
    signals: list[dict], partners: list[dict], portfolio: list[dict]
) -> list[StartupDeal]:
    deals: list[StartupDeal] = []
    for s in signals[:15]:
        title = s["title"]
        body = s.get("full_text") or s["summary"]
        lower = f"{title} {body}".lower()

        if any(k in lower for k in ("series b", "series c", "series d", "ipo", "unicorn")):
            score = 40
            stage = "Series B+"
        elif any(k in lower for k in ("pre-seed", "seed", "show hn", "launches", "stealth")):
            score = 82
            stage = "Pre-seed / Early"
        else:
            score = 68
            stage = "Early Stage"

        sector = "Technology"
        if any(k in lower for k in ("deeptech", "robot", "space", "quantum", "semiconductor", "drone", "climate", "battery", "ev")):
            sector = "DeepTech"
        elif any(k in lower for k in ("d2c", "consumer brand", "skincare", "beauty", "jewelry", "beverage", "food brand", "apparel")):
            sector = "Consumer Brands"
        elif any(k in lower for k in ("ai", "llm", "agent", "ml")):
            sector = "AI / Agents"
        elif any(k in lower for k in ("fintech", "payment", "upi", "lending", "credit", "insur")):
            sector = "FinTech"
        elif any(k in lower for k in ("saas", "b2b", "cloud", "dev")):
            sector = "SaaS / DevTools"
        elif any(k in lower for k in ("health", "medtech", "diagnostic", "clinic")):
            sector = "HealthTech"

        pflag = match_blume_portfolio(title, body, sector, portfolio)

        deals.append(
            StartupDeal(
                name=title[:70],
                tagline=s["summary"] or f"Trending launch from {s['source']}",
                sector=sector,
                stage=stage,
                geography="India" if s["source"] in ("Inc42", "YourStory", "Google News India", "Google News Themes") else "India / Cross-Border",
                source=s["source"],
                sources=[s["source"]],
                source_url=s["url"],
                published_at=s["published_at"],
                traction=s["traction"],
                blume_fit_score=score,
                thesis_memo=f"Surfaced from {s['source']}. Grounded in live article/repo feed.",
                evidence_quote=(body[:180] + "...") if len(body) > 180 else body,
                portfolio_flag=pflag,
                founders=[],
                warm_intros=[],
            )
        )
    return _dedupe_deals(deals)


async def run_radar_scan(theme: str = "") -> dict:
    """Scan live Blume-theme signals, enrich full text, score strictly, and match partners/portfolio."""
    signals, active_sources = await collect_ecosystem_signals(theme=theme)
    partners = load_blume_partners()
    portfolio = load_blume_portfolio()

    signal_blocks = []
    for i, s in enumerate(signals):
        full_excerpt = f"\n   Full Text: {s['full_text']}" if s.get("full_text") else ""
        signal_blocks.append(
            f"[{i+1}] Source: {s['source']} | Date: {s['published_at']} | Traction: {s['traction']} | "
            f"Title: {s['title']} | URL: {s['url']} | Summary: {s['summary']}{full_excerpt}"
        )

    theme_instruction = (
        f"Investor Theme Focus: '{theme}'. Filter and score startups/products strictly grounded in the signals below that match this theme."
        if theme.strip()
        else "Daily scan across all Blume Ventures themes (DeepTech, Consumer Brands/D2C, AI, FinTech, SaaS, Climate, HealthTech) in India & Cross-Border."
    )

    user_prompt = f"{theme_instruction}\n\nLive Grounded Signals:\n" + "\n".join(signal_blocks)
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
            name = str(raw.get("name") or "Unnamed Startup")
            tagline = str(raw.get("tagline") or "")
            sector = str(raw.get("sector") or "Technology")
            pflag = match_blume_portfolio(name, tagline, sector, portfolio)

            score = int(raw.get("blume_fit_score") or 70)
            if warm_intros:
                score = min(99, score + 5)

            deals.append(
                StartupDeal(
                    name=name,
                    tagline=tagline,
                    sector=sector,
                    stage=str(raw.get("stage") or "Pre-seed / Early"),
                    geography=str(raw.get("geography") or "India"),
                    source=str(raw.get("source") or "Signal"),
                    sources=[str(raw.get("source") or "Signal")],
                    source_url=str(raw.get("source_url") or ""),
                    published_at=str(raw.get("published_at") or ""),
                    traction=str(raw.get("traction") or ""),
                    blume_fit_score=max(0, min(100, score)),
                    thesis_memo=str(raw.get("thesis_memo") or ""),
                    evidence_quote=str(raw.get("evidence_quote") or ""),
                    portfolio_flag=pflag,
                    founders=founders,
                    warm_intros=warm_intros,
                )
            )
        deals = _dedupe_deals(deals)
    else:
        deals = _heuristic_deals_from_signals(signals, partners, portfolio)

    return {
        "deals": deals,
        "sources_scanned": active_sources,
        "ai_powered": ai_powered,
        "note": None if ai_powered else "Running heuristic scoring (AI key unavailable or quota reached).",
    }


async def generate_deep_memo(
    name: str, tagline: str, sector: str, source_url: str, founders: list[FounderInfo]
) -> DeepMemoResponse:
    """Live-crawl source_url to verify facts and generate grounded diligence questions."""
    live_status: Optional[int] = None
    verified_text = ""

    if source_url and source_url.startswith("http"):
        try:
            async with httpx.AsyncClient(timeout=6.0, follow_redirects=True) as client:
                resp = await client.get(source_url, headers={"User-Agent": _UA})
                live_status = resp.status_code
                if resp.status_code == 200:
                    soup = BeautifulSoup(resp.text, "lxml")
                    article = soup.find("article") or soup.find("main") or soup
                    paras = [p.get_text(" ", strip=True) for p in article.find_all("p")[:12]]
                    verified_text = " ".join(p for p in paras if len(p) > 30)[:2400]
        except Exception:
            pass

    founder_str = ", ".join(
        f"{f.name} ({', '.join(f.schools + f.ex_companies)})" for f in founders
    ) or "Not listed"

    prompt = (
        f"Startup: {name}\nTagline: {tagline}\nSector: {sector}\n"
        f"Founders: {founder_str}\nLive URL ({live_status}): {source_url}\n"
        f"Live Verified Source Excerpt:\n{verified_text or 'Unavailable'}\n\n"
        "Return JSON strictly grounded in the facts above: "
        "{\"verified_summary\": \"2-sentence factual summary of verified details\", "
        "\"thesis_angle\": \"1-2 sentences on the market wedge\", "
        "\"risks\": [\"Risk 1\", \"Risk 2\", \"Risk 3\"], "
        "\"diligence_questions\": [\"Question 1 for the founder\", \"Question 2\", \"Question 3\"]}"
    )

    ai_data = await _call_ai_json(
        "You are a Blume Ventures Partner conducting zero-hallucination due diligence.",
        prompt,
    )
    if ai_data:
        return DeepMemoResponse(
            live_url_status=live_status,
            verified_summary=str(ai_data.get("verified_summary") or verified_text[:280]),
            thesis_angle=str(ai_data.get("thesis_angle") or ""),
            risks=[str(r) for r in (ai_data.get("risks") or [])][:4],
            diligence_questions=[str(q) for q in (ai_data.get("diligence_questions") or [])][:4],
        )

    return DeepMemoResponse(
        live_url_status=live_status,
        verified_summary=verified_text[:280] if verified_text else "Live source excerpt unavailable; open URL directly.",
        thesis_angle=f"Evaluate {name}'s early wedge in {sector} and distribution advantage in India / cross-border.",
        risks=[
            "Customer acquisition cost and enterprise/SMB willingness to pay in India",
            "Defensibility against incumbent platforms or global tools",
        ],
        diligence_questions=[
            "What non-obvious technical or distribution insight led you to build this now?",
            "Who are your first 5-10 design partners or customers and what is their retention?",
            "Why is your founding team uniquely suited to win this category?",
        ],
    )
