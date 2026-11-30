"""
LinkedIn profile extraction for Blume LP Diligence Network.

Extraction pipeline ("In One Go"):
  1. Built-in sample LP / Founder / Co-Founder profiles for instant onboarding.
  2. Raw pasted text -> Gemini AI (or heuristic fallback).
  3. Direct public LinkedIn URL fetch (JSON-LD + visible text extraction).
  4. Gemini + Google Search Grounding: searches Google's live public index for
     a LinkedIn URL or "Founder Name, Company" when LinkedIn blocks direct HTTP
     requests, extracting Education, Work Experience, and public Co-Founders.
  5. LinkedIn Connections.csv parser so LPs can match founder companies against
     their entire 1st-degree network locally.
"""

from __future__ import annotations

import csv
import datetime
import io
import json
import logging
import os
import re
from typing import Optional

import httpx
from bs4 import BeautifulSoup

from models import CSVConnection, Edge, EntityType, Graph, Node, PersonRole

logger = logging.getLogger(__name__)

_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/124.0.0.0 Safari/537.36"
    ),
    "Accept-Language": "en-US,en;q=0.9",
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

_CURRENT_YEAR = datetime.date.today().year

# ---------------------------------------------------------------------------
# Sample profiles for first-time tutorial & instant demo
# ---------------------------------------------------------------------------

_SAMPLE_PROFILES: dict[str, dict] = {
    "ananya-mehta-lp": {
        "name": "Ananya Mehta",
        "headline": "Partner & LP Investor | Early-Stage India & US Tech",
        "education": [
            {
                "school": "IIT Bombay",
                "degree": "B.Tech, Electrical Engineering",
                "start_year": 2009,
                "end_year": 2013,
                "is_current": False,
            },
            {
                "school": "Stanford University",
                "degree": "MBA, Graduate School of Business",
                "start_year": 2015,
                "end_year": 2017,
                "is_current": False,
            },
        ],
        "experiences": [
            {
                "company": "McKinsey & Company",
                "title": "Business Analyst",
                "start_year": 2013,
                "end_year": 2015,
                "is_current": False,
            },
            {
                "company": "Flipkart",
                "title": "Director of Product",
                "start_year": 2017,
                "end_year": 2021,
                "is_current": False,
            },
            {
                "company": "Blume Ventures",
                "title": "LP & Venture Advisor",
                "start_year": 2021,
                "end_year": None,
                "is_current": True,
            },
        ],
    },
    "devika-rao-lp": {
        "name": "Devika Rao",
        "headline": "Blume LP | FinTech Operator & Angel Investor",
        "education": [
            {
                "school": "BITS Pilani",
                "degree": "B.E., Electronics",
                "start_year": 2010,
                "end_year": 2014,
                "is_current": False,
            },
            {
                "school": "IIM Ahmedabad",
                "degree": "MBA",
                "start_year": 2015,
                "end_year": 2017,
                "is_current": False,
            },
        ],
        "experiences": [
            {
                "company": "Razorpay",
                "title": "VP, Strategy & Partnerships",
                "start_year": 2019,
                "end_year": 2023,
                "is_current": False,
            },
            {
                "company": "Blume Ventures",
                "title": "Limited Partner",
                "start_year": 2023,
                "end_year": None,
                "is_current": True,
            },
        ],
    },
    "arjun-nair-lp": {
        "name": "Arjun Nair",
        "headline": "Blume Venture Partner | SaaS & Infra",
        "education": [
            {
                "school": "IIT Delhi",
                "degree": "B.Tech, Computer Science",
                "start_year": 2008,
                "end_year": 2012,
                "is_current": False,
            },
        ],
        "experiences": [
            {
                "company": "Google",
                "title": "Staff Software Engineer",
                "start_year": 2013,
                "end_year": 2018,
                "is_current": False,
            },
            {
                "company": "Blume Ventures",
                "title": "Venture Partner",
                "start_year": 2018,
                "end_year": None,
                "is_current": True,
            },
        ],
    },
    "rohan-kapoor-founder": {
        "name": "Rohan Kapoor",
        "headline": "Co-Founder & CEO at FinStack | B2B Payments Infrastructure",
        "education": [
            {
                "school": "IIT Bombay",
                "degree": "B.Tech, Computer Science",
                "start_year": 2010,
                "end_year": 2014,
                "is_current": False,
            },
        ],
        "experiences": [
            {
                "company": "Google",
                "title": "Software Engineer",
                "start_year": 2014,
                "end_year": 2018,
                "is_current": False,
            },
            {
                "company": "Flipkart",
                "title": "Principal Product Manager",
                "start_year": 2018,
                "end_year": 2022,
                "is_current": False,
            },
            {
                "company": "FinStack",
                "title": "Co-Founder & CEO",
                "start_year": 2022,
                "end_year": None,
                "is_current": True,
            },
        ],
    },
    "vikram-iyer-contact": {
        "name": "Vikram Iyer",
        "headline": "Co-Founder & CTO at FinStack | Ex-Google, Ex-Razorpay",
        "education": [
            {
                "school": "BITS Pilani",
                "degree": "B.E., Computer Science",
                "start_year": 2011,
                "end_year": 2015,
                "is_current": False,
            },
            {
                "school": "Stanford University",
                "degree": "M.S., Computer Science",
                "start_year": 2015,
                "end_year": 2017,
                "is_current": False,
            },
        ],
        "experiences": [
            {
                "company": "Google",
                "title": "Senior Software Engineer",
                "start_year": 2017,
                "end_year": 2020,
                "is_current": False,
            },
            {
                "company": "Razorpay",
                "title": "Engineering Manager",
                "start_year": 2020,
                "end_year": 2022,
                "is_current": False,
            },
            {
                "company": "FinStack",
                "title": "Co-Founder & CTO",
                "start_year": 2022,
                "end_year": None,
                "is_current": True,
            },
        ],
    },
}

# ---------------------------------------------------------------------------
# Entity normalization for accurate overlap matching
# ---------------------------------------------------------------------------

_SCHOOL_ALIASES = {
    "indianinstituteoftechnologybombay": "iitbombay",
    "iitb": "iitbombay",
    "indianinstituteoftechnologydelhi": "iitdelhi",
    "iitd": "iitdelhi",
    "indianinstituteoftechnologymadras": "iitmadras",
    "iitm": "iitmadras",
    "indianinstituteoftechnologykanpur": "iitkanpur",
    "iitk": "iitkanpur",
    "indianinstituteoftechnologykharagpur": "iitkharagpur",
    "stanfordgraduateschoolofbusiness": "stanforduniversity",
    "stanfordgsb": "stanforduniversity",
    "stanford": "stanforduniversity",
    "birlainstituteoftechnologyandsciencepilani": "bitspilani",
    "indianinstituteofmanagementahmedabad": "iimahmedabad",
    "iima": "iimahmedabad",
    "indianinstituteofmanagementbangalore": "iimbangalore",
    "iimb": "iimbangalore",
    "massachusettsinstituteoftechnology": "mit",
    "harvardbusinessschool": "harvarduniversity",
    "universityofcaliforniaberkeley": "ucberkeley",
}

_COMPANY_SUFFIXES = (
    "private limited",
    "pvt ltd",
    "pvt. ltd.",
    "limited",
    "inc.",
    "inc",
    "llc",
    "corp.",
    "corp",
    "corporation",
    "ltd.",
    "ltd",
    "co.",
)


def normalize_entity_id(name: str, entity_type: EntityType) -> str:
    """Create a deterministic normalized ID so shared schools/companies merge."""
    cleaned = name.strip().lower()
    if entity_type == EntityType.COMPANY:
        for suffix in _COMPANY_SUFFIXES:
            cleaned = re.sub(rf"\b{re.escape(suffix)}$", "", cleaned).strip()
        cleaned = cleaned.rstrip(".,- ")

    slug = re.sub(r"[^a-z0-9]", "", cleaned)
    if entity_type == EntityType.SCHOOL and slug in _SCHOOL_ALIASES:
        return _SCHOOL_ALIASES[slug]
    return slug or re.sub(r"[^a-z0-9]", "", name.lower())


def _format_years(
    start_year: Optional[int], end_year: Optional[int], is_current: bool
) -> str:
    if start_year and is_current:
        return f"{start_year} - Present"
    if start_year and end_year:
        return f"{start_year} - {end_year}"
    if start_year:
        return f"{start_year}"
    if end_year:
        return f"Until {end_year}"
    if is_current:
        return "Present"
    return ""


def _extract_years_from_text(text: str) -> tuple[Optional[int], Optional[int], bool]:
    """Extract (start_year, end_year, is_current) from strings like '2018 - 2021'."""
    if not text:
        return None, None, False
    is_current = bool(re.search(r"\b(present|current|now)\b", text, re.IGNORECASE))
    years = [int(y) for y in re.findall(r"\b(19\d{2}|20\d{2})\b", text)]
    if len(years) >= 2:
        return years[0], years[1], False
    if len(years) == 1:
        return years[0], None if is_current else years[0], is_current
    return None, None, is_current


def _extract_json_block(text: str) -> Optional[dict]:
    """Extract a JSON object from raw model output (handles markdown fences)."""
    if not text:
        return None
    fenced = re.search(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", text)
    candidate = fenced.group(1) if fenced else None
    if not candidate:
        raw_match = re.search(r"\{[\s\S]*\}", text)
        candidate = raw_match.group(0) if raw_match else None
    if not candidate:
        return None
    try:
        parsed = json.loads(candidate)
        return parsed if isinstance(parsed, dict) else None
    except json.JSONDecodeError:
        return None


# ---------------------------------------------------------------------------
# Google Gemini API (Text Parsing + Google Search Grounding)
# ---------------------------------------------------------------------------

_GEMINI_SCHEMA_TEXT = """
Return ONLY a JSON object matching this exact schema (no commentary outside JSON):
{
  "name": "Full Name",
  "headline": "Short headline or current role",
  "education": [
    {
      "school": "Institution Name",
      "degree": "Degree and field if available",
      "start_year": 2015,
      "end_year": 2019,
      "is_current": false
    }
  ],
  "experiences": [
    {
      "company": "Company Name",
      "title": "Job title",
      "start_year": 2019,
      "end_year": 2022,
      "is_current": false
    }
  ],
  "notable_connections": ["Optional Co-Founder or known colleague name if publicly listed"]
}
Rules:
- Focus ONLY on Education (schools/colleges/universities), Work Experience (companies), and notable public co-founders.
- Do NOT include skills or locations.
- Normalize obvious institutional variations ("IITB" or "Indian Institute of Technology, Bombay" -> "IIT Bombay"; "Stanford GSB" -> "Stanford University"; strip "Pvt Ltd" or "Inc" from company names).
- If a year is unknown, set it to null. If currently working/studying there, set "is_current": true and "end_year": null.
- Never invent roles or schools not supported by the input or search results.
"""


async def _extract_with_gemini(
    raw_content: str, api_key: str, url_hint: str = ""
) -> tuple[Optional[dict], Optional[str]]:
    """Call Google Gemini API to parse profile HTML or pasted text. Returns (data, error_msg)."""
    if not api_key or not raw_content.strip():
        return None, None

    trimmed = raw_content[:24000]
    user_input = f"Profile URL hint: {url_hint}\n\nProfile content:\n{trimmed}"
    models = ["gemini-3.8-flash", "gemini-3.0-flash", "gemini-2.5-flash"]
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": f"Extract structured LinkedIn profile information.\n{_GEMINI_SCHEMA_TEXT}"},
                    {"text": user_input},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    last_error = None
    async with httpx.AsyncClient(timeout=25.0) as client:
        for model in models:
            endpoint = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent"
            )
            try:
                resp = await client.post(
                    endpoint,
                    headers={"x-goog-api-key": api_key},
                    json=payload,
                )
                if resp.status_code != 200:
                    last_error = f"Gemini {resp.status_code}: {resp.text[:180]}"
                    logger.warning("Gemini model %s returned %s", model, resp.status_code)
                    continue
                data = resp.json()
                text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                parsed = _extract_json_block(text)
                if parsed and (parsed.get("education") or parsed.get("experiences")):
                    return parsed, None
            except Exception as exc:
                last_error = str(exc)
                logger.warning("Gemini extraction failed on %s: %s", model, exc)
                continue

    return None, last_error


async def _fetch_public_web_snippets(query: str) -> tuple[str, list[dict]]:
    """Fetch public web search snippets via DuckDuckGo HTML (free, no API key)."""
    search_q = query.strip()
    if "linkedin.com/in/" in search_q.lower():
        slug = search_q.rstrip("/").split("/")[-1].split("?")[0].replace("-", " ")
        search_q = f"{slug} linkedin education experience"
    else:
        search_q = f"{search_q} founder education career linkedin crunchbase"

    snippets: list[str] = []
    sources: list[dict] = []
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=12.0) as client:
            resp = await client.post(
                "https://html.duckduckgo.com/html/",
                data={"q": search_q},
                headers={"User-Agent": _HEADERS["User-Agent"]},
            )
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "lxml")
            for res in soup.select(".result")[:6]:
                title_el = res.select_one(".result__a")
                snip_el = res.select_one(".result__snippet")
                title = title_el.get_text(" ", strip=True) if title_el else ""
                href = title_el.get("href", "") if title_el else ""
                snip = snip_el.get_text(" ", strip=True) if snip_el else ""
                if title or snip:
                    snippets.append(f"- {title}: {snip}")
                if href.startswith("http") and len(sources) < 5:
                    sources.append({"title": title or href, "url": href})
    except Exception as exc:
        logger.warning("DuckDuckGo snippet fetch failed: %s", exc)

    # Also query Wikipedia's free public API (never blocks Vercel/AWS IPs)
    if not snippets:
        try:
            clean_name = query.split(",")[0].strip()
            if "linkedin.com/in/" in clean_name.lower():
                clean_name = clean_name.rstrip("/").split("/")[-1].split("?")[0].replace("-", " ")
            async with httpx.AsyncClient(timeout=8.0) as client:
                w_resp = await client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "list": "search",
                        "srsearch": clean_name,
                        "format": "json",
                        "srlimit": 3,
                    },
                    headers={"User-Agent": "BlumeNetwork/1.0"},
                )
            if w_resp.status_code == 200:
                for item in w_resp.json().get("query", {}).get("search", []):
                    title = item.get("title", "")
                    raw_snip = re.sub(r"<[^>]+>", "", item.get("snippet", ""))
                    if title or raw_snip:
                        snippets.append(f"- Wikipedia ({title}): {raw_snip}")
                        sources.append({
                            "title": f"Wikipedia: {title}",
                            "url": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
                        })
        except Exception as exc:
            logger.warning("Wikipedia search failed: %s", exc)

    return "\n".join(snippets), sources


async def _extract_with_openai_compat(
    raw_content: str,
    api_key: str,
    endpoint: str,
    models: list[str],
    sources: Optional[list[dict]] = None,
) -> tuple[Optional[dict], Optional[str]]:
    """Extract structured profile using Groq or OpenRouter (OpenAI-compatible API)."""
    if not api_key or not raw_content.strip():
        return None, None

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    last_err = None
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            candidates = list(models)
            for model in candidates:
                payload = {
                    "model": model,
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {
                            "role": "system",
                            "content": f"Extract structured founder/investor profile info.\n{_GEMINI_SCHEMA_TEXT}",
                        },
                        {"role": "user", "content": raw_content[:20000]},
                    ],
                }
                resp = await client.post(endpoint, headers=headers, json=payload)
                if resp.status_code != 200:
                    last_err = f"AI {resp.status_code} ({model}): {resp.text[:160]}"
                    continue
                data = resp.json()
                text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                parsed = _extract_json_block(text)
                if parsed and (parsed.get("education") or parsed.get("experiences")):
                    if sources:
                        parsed["sources"] = sources
                    return parsed, None
    except Exception as exc:
        return None, str(exc)

    return None, last_err


async def _extract_with_gemini_search(
    url_or_query: str, api_key: str
) -> tuple[Optional[dict], Optional[str]]:
    """
    Use Gemini with Google Search Grounding to find a founder's public
    career, education, and co-founders from Google's index when LinkedIn
    blocks direct scraping.
    """
    if not api_key or not url_or_query.strip():
        return None, None

    # Build a clean search query hint from LinkedIn slug or free-text query
    search_target = url_or_query.strip()
    if "linkedin.com/in/" in search_target.lower():
        slug = search_target.rstrip("/").split("/")[-1].split("?")[0]
        readable = slug.replace("-", " ")
        search_prompt = (
            f"Find the public background, education (schools/colleges), work history (companies, titles, years), "
            f"and co-founders for the person with LinkedIn profile {search_target} (name likely around '{readable}'). "
            f"Search LinkedIn public pages, Crunchbase, company bios, and press articles.\n\n"
            f"{_GEMINI_SCHEMA_TEXT}"
        )
    else:
        search_prompt = (
            f"Find the public background, LinkedIn profile URL if available, education (schools/colleges), "
            f"work history (companies, titles, years), and co-founders for startup founder / investor: '{search_target}'. "
            f"Search LinkedIn public snippets, Crunchbase, company websites, and press.\n\n"
            f"{_GEMINI_SCHEMA_TEXT}"
        )

    models = ["gemini-3.8-flash", "gemini-3.0-flash", "gemini-2.5-flash"]
    payload = {
        "contents": [{"parts": [{"text": search_prompt}]}],
        "tools": [{"google_search": {}}],
        "generationConfig": {"temperature": 0.1},
    }

    last_error = None
    async with httpx.AsyncClient(timeout=30.0) as client:
        for model in models:
            endpoint = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent"
            )
            try:
                resp = await client.post(
                    endpoint,
                    headers={"x-goog-api-key": api_key},
                    json=payload,
                )
                if resp.status_code != 200:
                    last_error = f"Gemini Search {resp.status_code}: {resp.text[:180]}"
                    logger.warning("Gemini Search %s returned %s", model, resp.status_code)
                    continue

                data = resp.json()
                candidate = data.get("candidates", [{}])[0]
                text = (
                    candidate.get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                parsed = _extract_json_block(text)
                if parsed and (parsed.get("education") or parsed.get("experiences")):
                    # Attach grounding citation links for LP verification
                    grounding = candidate.get("groundingMetadata", {})
                    chunks = grounding.get("groundingChunks", [])
                    sources = []
                    for ch in chunks[:5]:
                        web = ch.get("web", {})
                        if web.get("uri"):
                            sources.append(
                                {"title": web.get("title", web["uri"]), "url": web["uri"]}
                            )
                    if sources:
                        parsed["sources"] = sources
                    return parsed, None
            except Exception as exc:
                last_error = str(exc)
                logger.warning("Gemini Search failed on %s: %s", model, exc)
                continue

    return None, last_error


async def _fetch_public_web_snippets(query: str) -> tuple[str, list[dict]]:
    """Fetch public web search snippets via DuckDuckGo HTML (free, no API key)."""
    search_q = query.strip()
    if "linkedin.com/in/" in search_q.lower():
        slug = search_q.rstrip("/").split("/")[-1].split("?")[0].replace("-", " ")
        search_q = f"{slug} linkedin education experience"
    else:
        search_q = f"{search_q} founder education career linkedin crunchbase"

    snippets: list[str] = []
    sources: list[dict] = []
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=12.0) as client:
            resp = await client.post(
                "https://html.duckduckgo.com/html/",
                data={"q": search_q},
                headers={"User-Agent": _HEADERS["User-Agent"]},
            )
        if resp.status_code == 200:
            soup = BeautifulSoup(resp.text, "lxml")
            for res in soup.select(".result")[:6]:
                title_el = res.select_one(".result__a")
                snip_el = res.select_one(".result__snippet")
                title = title_el.get_text(" ", strip=True) if title_el else ""
                href = title_el.get("href", "") if title_el else ""
                snip = snip_el.get_text(" ", strip=True) if snip_el else ""
                if title or snip:
                    snippets.append(f"- {title}: {snip}")
                if href.startswith("http") and len(sources) < 5:
                    sources.append({"title": title or href, "url": href})
    except Exception as exc:
        logger.warning("DuckDuckGo snippet fetch failed: %s", exc)

    # Also query Wikipedia's free public API (never blocks Vercel/AWS IPs)
    if not snippets:
        try:
            clean_name = query.split(",")[0].strip()
            if "linkedin.com/in/" in clean_name.lower():
                clean_name = clean_name.rstrip("/").split("/")[-1].split("?")[0].replace("-", " ")
            async with httpx.AsyncClient(timeout=8.0) as client:
                w_resp = await client.get(
                    "https://en.wikipedia.org/w/api.php",
                    params={
                        "action": "query",
                        "list": "search",
                        "srsearch": clean_name,
                        "format": "json",
                        "srlimit": 3,
                    },
                    headers={"User-Agent": "BlumeNetwork/1.0"},
                )
            if w_resp.status_code == 200:
                for item in w_resp.json().get("query", {}).get("search", []):
                    title = item.get("title", "")
                    raw_snip = re.sub(r"<[^>]+>", "", item.get("snippet", ""))
                    if title or raw_snip:
                        snippets.append(f"- Wikipedia ({title}): {raw_snip}")
                        sources.append({
                            "title": f"Wikipedia: {title}",
                            "url": f"https://en.wikipedia.org/wiki/{title.replace(' ', '_')}",
                        })
        except Exception as exc:
            logger.warning("Wikipedia search failed: %s", exc)

    return "\n".join(snippets), sources


async def _extract_with_openai_compat(
    raw_content: str,
    api_key: str,
    endpoint: str,
    models: list[str],
    sources: Optional[list[dict]] = None,
) -> tuple[Optional[dict], Optional[str]]:
    """Extract structured profile using Groq or OpenRouter (OpenAI-compatible API)."""
    if not api_key or not raw_content.strip():
        return None, None

    headers = {
        "Authorization": f"Bearer {api_key}",
        "Content-Type": "application/json",
    }

    last_err = None
    try:
        async with httpx.AsyncClient(timeout=25.0) as client:
            candidates = list(models)
            for model in candidates:
                payload = {
                    "model": model,
                    "temperature": 0.1,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {
                            "role": "system",
                            "content": f"Extract structured founder/investor profile info.\n{_GEMINI_SCHEMA_TEXT}",
                        },
                        {"role": "user", "content": raw_content[:20000]},
                    ],
                }
                resp = await client.post(endpoint, headers=headers, json=payload)
                if resp.status_code != 200:
                    last_err = f"AI {resp.status_code} ({model}): {resp.text[:160]}"
                    continue
                data = resp.json()
                text = data.get("choices", [{}])[0].get("message", {}).get("content", "")
                parsed = _extract_json_block(text)
                if parsed and (parsed.get("education") or parsed.get("experiences")):
                    if sources:
                        parsed["sources"] = sources
                    return parsed, None
    except Exception as exc:
        return None, str(exc)

    return None, last_err


# ---------------------------------------------------------------------------
# Public LinkedIn URL scraping
# ---------------------------------------------------------------------------


def _is_authwall(status_code: int, html: str, final_url: str) -> bool:
    if status_code in (401, 403, 429, 999):
        return True
    lower = html.lower()
    if "authwall" in str(final_url).lower() or "/uas/login" in str(final_url).lower():
        return True
    if "sign in to view" in lower and "experience" not in lower:
        return True
    return False


def _parse_jsonld_person(data: dict) -> dict:
    experiences = []
    education = []

    for item in data.get("worksFor", []):
        if isinstance(item, dict) and item.get("name"):
            experiences.append(
                {
                    "company": item.get("name", ""),
                    "title": item.get("description", "") or "Team Member",
                    "start_year": None,
                    "end_year": None,
                    "is_current": True,
                }
            )

    for item in data.get("alumniOf", []):
        if not isinstance(item, dict) or not item.get("name"):
            continue
        item_type = str(item.get("@type", ""))
        member = item.get("member", {}) if isinstance(item.get("member"), dict) else {}
        start_y, end_y, is_curr = _extract_years_from_text(
            f"{member.get('startDate', '')} - {member.get('endDate', '')}"
        )
        if "Organization" in item_type and "Educational" not in item_type:
            experiences.append(
                {
                    "company": item.get("name", ""),
                    "title": member.get("roleName", "") or "Worked at",
                    "start_year": start_y,
                    "end_year": end_y,
                    "is_current": is_curr,
                }
            )
        else:
            education.append(
                {
                    "school": item.get("name", ""),
                    "degree": member.get("roleName", "") or "Studied at",
                    "start_year": start_y,
                    "end_year": end_y,
                    "is_current": is_curr,
                }
            )

    return {
        "name": data.get("name", "Unknown Profile"),
        "headline": data.get("jobTitle", "") or data.get("description", ""),
        "education": education,
        "experiences": experiences,
    }


async def _scrape_public_url(
    url: str, gemini_key: Optional[str]
) -> tuple[Optional[dict], str, Optional[str]]:
    """Attempt to scrape a public LinkedIn URL. Returns (profile, source, ai_error)."""
    ai_err = None
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=12.0) as client:
            resp = await client.get(url, headers=_HEADERS)

        if _is_authwall(resp.status_code, resp.text, str(resp.url)):
            logger.info("LinkedIn authwall/block (%s) for %s", resp.status_code, url)
            return None, "blocked", None

        soup = BeautifulSoup(resp.text, "lxml")

        if gemini_key:
            visible_text = soup.get_text("\n", strip=True)
            if len(visible_text) > 250 and "join linkedin" not in visible_text[:400].lower():
                ai_profile, ai_err = await _extract_with_gemini(visible_text, gemini_key, url)
                if ai_profile:
                    return ai_profile, "ai_scraped", None

        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                if isinstance(data, dict) and data.get("@type") == "Person":
                    parsed = _parse_jsonld_person(data)
                    if parsed["education"] or parsed["experiences"]:
                        return parsed, "scraped", ai_err
                elif isinstance(data, dict) and isinstance(data.get("@graph"), list):
                    for node in data["@graph"]:
                        if isinstance(node, dict) and node.get("@type") == "Person":
                            parsed = _parse_jsonld_person(node)
                            if parsed["education"] or parsed["experiences"]:
                                return parsed, "scraped", ai_err
            except (json.JSONDecodeError, KeyError, TypeError):
                continue

        return None, "blocked", ai_err

    except Exception as exc:
        logger.warning("Public fetch error for %s: %s", url, exc)
        return None, "blocked", ai_err


# ---------------------------------------------------------------------------
# Heuristic fallback parser for pasted LinkedIn profile text
# ---------------------------------------------------------------------------


def _parse_pasted_text_heuristic(raw_text: str, url_hint: str = "") -> Optional[dict]:
    """
    Lightweight fallback parser when the user pastes LinkedIn profile text
    and Gemini API is unavailable.
    """
    lines = [line.strip() for line in raw_text.splitlines() if line.strip()]
    if not lines:
        return None

    name = lines[0][:80]
    if url_hint and ("linkedin" in name.lower() or len(name.split()) > 6):
        slug = url_hint.rstrip("/").split("/")[-1].split("?")[0]
        name = slug.replace("-", " ").title()

    headline = lines[1][:120] if len(lines) > 1 else ""

    experiences = []
    education = []

    section = None
    buffer: list[str] = []

    def flush_block(sec: Optional[str], buf: list[str]) -> None:
        if not sec or not buf:
            return
        joined = " | ".join(buf)
        start_y, end_y, is_curr = _extract_years_from_text(joined)
        if sec == "experience":
            title = buf[0]
            company = buf[1] if len(buf) > 1 else buf[0]
            company = company.split("·")[0].strip()
            experiences.append(
                {
                    "company": company,
                    "title": title,
                    "start_year": start_y,
                    "end_year": end_y,
                    "is_current": is_curr,
                }
            )
        elif sec == "education":
            school = buf[0]
            degree = buf[1] if len(buf) > 1 else "Studied at"
            education.append(
                {
                    "school": school,
                    "degree": degree,
                    "start_year": start_y,
                    "end_year": end_y,
                    "is_current": is_curr,
                }
            )

    for line in lines[1:]:
        lower = line.lower()
        if lower in ("experience", "work experience"):
            flush_block(section, buffer)
            buffer = []
            section = "experience"
            continue
        if lower == "education":
            flush_block(section, buffer)
            buffer = []
            section = "education"
            continue
        if lower in (
            "skills",
            "licenses & certifications",
            "honors & awards",
            "recommendations",
            "interests",
            "activity",
        ):
            flush_block(section, buffer)
            buffer = []
            section = None
            continue

        if section in ("experience", "education"):
            buffer.append(line)
            if re.search(r"\b(19\d{2}|20\d{2})\b", line) and len(buffer) >= 2:
                flush_block(section, buffer)
                buffer = []

    flush_block(section, buffer)

    if not experiences and not education:
        return None

    return {
        "name": name,
        "headline": headline,
        "education": education,
        "experiences": experiences,
    }


# ---------------------------------------------------------------------------
# LinkedIn Connections.csv Parser
# ---------------------------------------------------------------------------


def parse_connections_csv(csv_text: str) -> list[CSVConnection]:
    """
    Parse LinkedIn's official Connections.csv export.
    LinkedIn CSV exports typically have 2-3 header notes lines before the
    'First Name,Last Name,...' column header row.
    """
    lines = csv_text.splitlines()
    header_idx = None
    for idx, line in enumerate(lines[:15]):
        lower = line.lower()
        if "first name" in lower and ("company" in lower or "last name" in lower):
            header_idx = idx
            break

    if header_idx is None:
        return []

    trimmed_csv = "\n".join(lines[header_idx:])
    reader = csv.DictReader(io.StringIO(trimmed_csv))

    connections: list[CSVConnection] = []
    for row in reader:
        first = (row.get("First Name") or "").strip()
        last = (row.get("Last Name") or "").strip()
        company = (row.get("Company") or "").strip()
        position = (row.get("Position") or "").strip()
        connected_on = (row.get("Connected On") or "").strip()
        url = (row.get("URL") or "").strip() or None

        full_name = f"{first} {last}".strip()
        if not full_name or not company:
            continue

        connections.append(
            CSVConnection(
                name=full_name,
                company=company,
                company_id=normalize_entity_id(company, EntityType.COMPANY),
                position=position,
                connected_on=connected_on,
                url=url,
            )
        )

    return connections


# ---------------------------------------------------------------------------
# Graph builder & sample base network
# ---------------------------------------------------------------------------


def build_graph_from_profile(
    profile: dict,
    profile_url: str,
    role: PersonRole,
    mutual_connections: Optional[list[str]] = None,
) -> Graph:
    """Convert extracted profile data into a Graph of Person, Company, and School nodes."""
    nodes: dict[str, Node] = {}
    edges: list[Edge] = []

    person_name = profile.get("name") or "Unknown Profile"
    person_id = f"{role.value}_{re.sub(r'[^a-z0-9]', '', person_name.lower())}"
    if profile_url and "linkedin.com/in/" in profile_url.lower():
        slug = profile_url.rstrip("/").split("/")[-1].split("?")[0]
        if slug:
            person_id = f"{role.value}_{re.sub(r'[^a-z0-9]', '', slug.lower())}"

    metadata = {"headline": profile.get("headline", "")}
    if profile.get("sources"):
        metadata["sources"] = profile["sources"]

    nodes[person_id] = Node(
        id=person_id,
        label=person_name,
        type=EntityType.PERSON,
        role=role,
        url=profile_url or None,
        metadata=metadata,
    )

    # Companies (Work Experience)
    for exp in profile.get("experiences", []):
        company_name = (exp.get("company") or "").strip()
        if not company_name:
            continue
        cid = normalize_entity_id(company_name, EntityType.COMPANY)
        if cid not in nodes:
            nodes[cid] = Node(
                id=cid,
                label=company_name,
                type=EntityType.COMPANY,
            )

        start_y = exp.get("start_year")
        end_y = exp.get("end_year")
        is_curr = bool(exp.get("is_current"))
        years_str = _format_years(start_y, end_y, is_curr)

        edges.append(
            Edge(
                source=person_id,
                target=cid,
                label=exp.get("title") or "Worked at",
                start_year=start_y,
                end_year=_CURRENT_YEAR if is_curr and not end_y else end_y,
                is_current=is_curr,
                years_display=years_str,
            )
        )

    # Schools (Education)
    for edu in profile.get("education", []):
        school_name = (edu.get("school") or "").strip()
        if not school_name:
            continue
        sid = normalize_entity_id(school_name, EntityType.SCHOOL)
        if sid not in nodes:
            nodes[sid] = Node(
                id=sid,
                label=school_name,
                type=EntityType.SCHOOL,
            )

        start_y = edu.get("start_year")
        end_y = edu.get("end_year")
        is_curr = bool(edu.get("is_current"))
        years_str = _format_years(start_y, end_y, is_curr)

        edges.append(
            Edge(
                source=person_id,
                target=sid,
                label=edu.get("degree") or "Studied at",
                start_year=start_y,
                end_year=_CURRENT_YEAR if is_curr and not end_y else end_y,
                is_current=is_curr,
                years_display=years_str,
            )
        )

    # Mutual / Notable Connections (from bookmarklet or public grounding)
    combined_conns = list(mutual_connections or []) + list(
        profile.get("notable_connections") or []
    )
    for conn_name in combined_conns:
        clean_conn = (conn_name or "").strip()
        if not clean_conn:
            continue
        conn_id = f"contact_{re.sub(r'[^a-z0-9]', '', clean_conn.lower())}"
        if conn_id not in nodes and conn_id != person_id:
            nodes[conn_id] = Node(
                id=conn_id,
                label=clean_conn,
                type=EntityType.PERSON,
                role=PersonRole.CONTACT,
                metadata={"headline": "Public Co-Founder / Mutual Contact"},
            )
        if conn_id != person_id:
            edges.append(
                Edge(
                    source=person_id,
                    target=conn_id,
                    label="Connected / Co-Founder",
                )
            )

    return Graph(nodes=list(nodes.values()), edges=edges)


def get_blume_directory() -> list[dict]:
    """Load real Blume Ventures Partner base directory from blume_directory.json."""
    dir_path = os.path.join(os.path.dirname(__file__), "blume_directory.json")
    if not os.path.exists(dir_path):
        return get_sample_base_network()
    with open(dir_path, "r", encoding="utf-8") as f:
        entries = json.load(f)

    items = []
    for entry in entries:
        url = entry.get("url", "")
        role = PersonRole(entry.get("role", "lp"))
        graph = build_graph_from_profile(entry, url, role)
        items.append(
            {
                "profile_name": entry["name"],
                "profile_url": url,
                "role": role,
                "source": "blume_directory",
                "graph": graph,
            }
        )
    return items


def get_sample_base_network() -> list[dict]:
    """Return the pre-seeded Blume Sample LP network (3 LPs/Venture Partners)."""
    lp_slugs = ["ananya-mehta-lp", "devika-rao-lp", "arjun-nair-lp"]
    items = []
    for slug in lp_slugs:
        profile = _SAMPLE_PROFILES[slug]
        url = f"https://www.linkedin.com/in/{slug}"
        graph = build_graph_from_profile(profile, url, PersonRole.LP)
        items.append(
            {
                "profile_name": profile["name"],
                "profile_url": url,
                "role": PersonRole.LP,
                "source": "demo",
                "graph": graph,
            }
        )
    return items


# ---------------------------------------------------------------------------
# Public orchestrator
# ---------------------------------------------------------------------------


async def extract_profile(
    url: Optional[str],
    query: Optional[str],
    raw_text: Optional[str],
    role: PersonRole,
    gemini_api_key: Optional[str] = None,
    mutual_connections: Optional[list[str]] = None,
) -> dict:
    """
    Orchestrates profile extraction:
      1. Sample demo profiles (instant)
      2. Raw pasted text -> Gemini AI (or heuristic fallback)
      3. Public URL fetch -> Gemini AI / JSON-LD
      4. Gemini + Google Search Grounding (for blocked URLs or Name + Company queries)
      5. Returns blocked_need_text with clear diagnostic if unavailable
    """
    clean_input = (url or query or "").strip()
    is_url = "linkedin.com/in/" in clean_input.lower()
    effective_key = (gemini_api_key or os.getenv("GEMINI_API_KEY") or "").strip() or None
    groq_key = (os.getenv("GROQ_API_KEY") or "").strip() or None
    openrouter_key = (os.getenv("OPENROUTER_API_KEY") or "").strip() or None
    ai_errors: list[str] = []

    # 1. Built-in sample demo profiles
    if is_url:
        slug = clean_input.rstrip("/").split("/")[-1].split("?")[0].lower()
        if slug in _SAMPLE_PROFILES:
            profile = _SAMPLE_PROFILES[slug]
            graph = build_graph_from_profile(profile, clean_input, role, mutual_connections)
            return {
                "status": "ok",
                "source": "demo",
                "profile_name": profile["name"],
                "profile_url": clean_input,
                "role": role,
                "graph": graph,
            }

    # 2. Pasted text path (fallback or direct paste)
    if raw_text and raw_text.strip():
        profile = None
        source = ""
        if effective_key:
            profile, err = await _extract_with_gemini(raw_text, effective_key, clean_input)
            if profile:
                source = "ai_text"
            elif err:
                ai_errors.append(err)

        if not profile and groq_key:
            profile, err = await _extract_with_openai_compat(
                raw_text,
                groq_key,
                "https://api.groq.com/openai/v1/chat/completions",
                ["openai/gpt-oss-120b", "llama-3.1-8b-instant", "openai/gpt-oss-20b"],
            )
            if profile:
                source = "ai_text"
            elif err:
                ai_errors.append(err)

        if not profile:
            profile = _parse_pasted_text_heuristic(raw_text, clean_input)
            source = "text_heuristic"

        if not profile:
            return {
                "status": "blocked_need_text",
                "ai_warning": ai_errors[0] if ai_errors else None,
                "message": (
                    "Could not detect Experience or Education sections in the pasted text. "
                    "Copy the Experience and Education sections or check GEMINI_API_KEY configuration."
                ),
            }

        graph = build_graph_from_profile(profile, clean_input if is_url else "", role, mutual_connections)
        return {
            "status": "ok",
            "source": source,
            "ai_warning": ai_errors[0] if ai_errors else None,
            "profile_name": profile.get("name", "Profile"),
            "profile_url": clean_input if is_url else "",
            "role": role,
            "graph": graph,
        }

    # 3. Live URL scraping + Gemini AI (if URL provided)
    if is_url:
        profile, source, err = await _scrape_public_url(clean_input, effective_key)
        if err:
            ai_errors.append(err)
        if profile:
            graph = build_graph_from_profile(profile, clean_input, role, mutual_connections)
            return {
                "status": "ok",
                "source": source,
                "ai_warning": ai_errors[0] if ai_errors else None,
                "profile_name": profile.get("name", "Profile"),
                "profile_url": clean_input,
                "role": role,
                "graph": graph,
            }

    # 4. Gemini + Google Search Grounding (works for blocked URLs AND "Name, Company" queries)
    if clean_input and effective_key:
        profile, err = await _extract_with_gemini_search(clean_input, effective_key)
        if err:
            ai_errors.append(err)
        if profile:
            graph = build_graph_from_profile(
                profile, clean_input if is_url else "", role, mutual_connections
            )
            return {
                "status": "ok",
                "source": "gemini_search",
                "profile_name": profile.get("name", "Profile"),
                "profile_url": clean_input if is_url else "",
                "role": role,
                "graph": graph,
            }

    # 5. Free Public Web Search + Groq / OpenRouter AI fallback
    if clean_input and (groq_key or openrouter_key):
        snippets, sources = await _fetch_public_web_snippets(clean_input)
        if snippets:
            prompt_text = f"Query: {clean_input}\n\nPublic Web Results:\n{snippets}"
        else:
            prompt_text = (
                f"Query: {clean_input}\n\n"
                "No live web snippets were returned. If this is a well-known public founder or investor, "
                "provide their known public education (schools/colleges) and work history (companies/titles)."
            )
        if groq_key:
            profile, err = await _extract_with_openai_compat(
                prompt_text,
                groq_key,
                "https://api.groq.com/openai/v1/chat/completions",
                ["openai/gpt-oss-120b", "llama-3.1-8b-instant", "openai/gpt-oss-20b"],
                sources,
            )
            if err:
                ai_errors.append(err)
            if profile:
                graph = build_graph_from_profile(
                    profile, clean_input if is_url else "", role, mutual_connections
                )
                return {
                    "status": "ok",
                    "source": "groq_search",
                    "profile_name": profile.get("name", "Profile"),
                    "profile_url": clean_input if is_url else "",
                    "role": role,
                    "graph": graph,
                }
        if openrouter_key:
            profile, err = await _extract_with_openai_compat(
                prompt_text,
                openrouter_key,
                "https://openrouter.ai/api/v1/chat/completions",
                ["meta-llama/llama-3.3-70b-instruct:free", "google/gemma-3-27b-it:free"],
                sources,
            )
            if err:
                ai_errors.append(err)
            if profile:
                graph = build_graph_from_profile(
                    profile, clean_input if is_url else "", role, mutual_connections
                )
                return {
                    "status": "ok",
                    "source": "openrouter_search",
                    "profile_name": profile.get("name", "Profile"),
                    "profile_url": clean_input if is_url else "",
                    "role": role,
                    "graph": graph,
                }

    ai_warning = ai_errors[-1] if ai_errors else None
    if ai_warning and ("401" in ai_warning or "UNAUTHENTICATED" in ai_warning):
        msg = (
            "LinkedIn blocked direct access and Gemini AI returned 401 Unauthorized for the configured GEMINI_API_KEY "
            "(check Google Cloud Console API restrictions or generate a valid AIza... key). "
            "You can still paste the founder's Experience & Education text below."
        )
    elif not effective_key:
        msg = (
            "LinkedIn blocked direct access and no GEMINI_API_KEY is active for Google Search Grounding. "
            "Paste the founder's profile text below to extract their schools and companies."
        )
    else:
        msg = (
            "Could not retrieve full career & school details automatically for this query. "
            "Paste the founder's LinkedIn Experience & Education text below."
        )

    return {
        "status": "blocked_need_text",
        "ai_warning": ai_warning,
        "message": msg,
    }
