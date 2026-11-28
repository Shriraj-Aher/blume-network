"""
LinkedIn profile extraction for Blume LP Diligence Network.

Extraction pipeline:
  1. Built-in sample LP / Founder / Co-Founder profiles for instant onboarding.
  2. Direct public LinkedIn URL fetch (JSON-LD + visible text extraction).
  3. Google Gemini free-tier API extraction & entity normalization (when
     GEMINI_API_KEY is configured via env or request).
  4. Section-aware heuristic parser when the user pastes LinkedIn profile text
     directly (fallback when LinkedIn blocks automated requests).

Only Education (schools/colleges) and Work Experience (companies) are extracted.
"""

from __future__ import annotations

import datetime
import json
import logging
import os
import re
from typing import Optional

import httpx
from bs4 import BeautifulSoup

from models import Edge, EntityType, Graph, Node, PersonRole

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
    "birlaInstituteoftechnologyandsciencepilani": "bitspilani",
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


def _normalize_entity_id(name: str, entity_type: EntityType) -> str:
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


# ---------------------------------------------------------------------------
# Google Gemini free-tier API extraction
# ---------------------------------------------------------------------------

_GEMINI_PROMPT = """
Extract structured LinkedIn profile information from the input below.
Focus ONLY on the person's identity, Education (schools/colleges/universities), and Work Experience (companies).
Do NOT include skills or locations.
Normalize obvious institutional variations (e.g. "IITB" or "Indian Institute of Technology, Bombay" -> "IIT Bombay"; "Stanford GSB" -> "Stanford University"; strip "Pvt Ltd" or "Inc" from company names).

Return strictly valid JSON matching this schema:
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
  ]
}
If a year is unknown, set it to null. If currently working/studying there, set "is_current": true and "end_year": null.
"""


async def _extract_with_gemini(
    raw_content: str, api_key: str, url_hint: str = ""
) -> Optional[dict]:
    """Call Google Gemini API (free tier) to parse profile HTML or pasted text."""
    if not api_key or not raw_content.strip():
        return None

    trimmed = raw_content[:24000]
    user_input = f"Profile URL hint: {url_hint}\n\nProfile content:\n{trimmed}"

    models = ["gemini-2.5-flash", "gemini-2.0-flash"]
    payload = {
        "contents": [
            {
                "parts": [
                    {"text": _GEMINI_PROMPT},
                    {"text": user_input},
                ]
            }
        ],
        "generationConfig": {
            "temperature": 0.1,
            "responseMimeType": "application/json",
        },
    }

    async with httpx.AsyncClient(timeout=25.0) as client:
        for model in models:
            endpoint = (
                f"https://generativelanguage.googleapis.com/v1beta/models/"
                f"{model}:generateContent?key={api_key}"
            )
            try:
                resp = await client.post(endpoint, json=payload)
                if resp.status_code != 200:
                    logger.warning(
                        "Gemini model %s returned %s: %s",
                        model,
                        resp.status_code,
                        resp.text[:200],
                    )
                    continue
                data = resp.json()
                text = (
                    data.get("candidates", [{}])[0]
                    .get("content", {})
                    .get("parts", [{}])[0]
                    .get("text", "")
                )
                parsed = json.loads(text)
                if isinstance(parsed, dict) and (
                    parsed.get("education") or parsed.get("experiences")
                ):
                    return parsed
            except Exception as exc:
                logger.warning("Gemini extraction failed on %s: %s", model, exc)
                continue

    return None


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
) -> tuple[Optional[dict], str]:
    """
    Attempt to scrape a public LinkedIn URL.
    Returns (profile_dict_or_None, source_tag).
    """
    try:
        async with httpx.AsyncClient(follow_redirects=True, timeout=15.0) as client:
            resp = await client.get(url, headers=_HEADERS)

        if _is_authwall(resp.status_code, resp.text, str(resp.url)):
            logger.info("LinkedIn authwall/block (%s) for %s", resp.status_code, url)
            return None, "blocked"

        soup = BeautifulSoup(resp.text, "lxml")

        # 1. If Gemini key is available, pass clean page text to Gemini for rich extraction
        if gemini_key:
            visible_text = soup.get_text("\n", strip=True)
            if len(visible_text) > 250 and "join linkedin" not in visible_text[:400].lower():
                ai_profile = await _extract_with_gemini(visible_text, gemini_key, url)
                if ai_profile:
                    return ai_profile, "ai_scraped"

        # 2. Fallback to embedded JSON-LD Person schema
        for script in soup.find_all("script", type="application/ld+json"):
            try:
                data = json.loads(script.string or "")
                if isinstance(data, dict) and data.get("@type") == "Person":
                    parsed = _parse_jsonld_person(data)
                    if parsed["education"] or parsed["experiences"]:
                        return parsed, "scraped"
                elif isinstance(data, dict) and isinstance(data.get("@graph"), list):
                    for node in data["@graph"]:
                        if isinstance(node, dict) and node.get("@type") == "Person":
                            parsed = _parse_jsonld_person(node)
                            if parsed["education"] or parsed["experiences"]:
                                return parsed, "scraped"
            except (json.JSONDecodeError, KeyError, TypeError):
                continue

        return None, "blocked"

    except Exception as exc:
        logger.warning("Public fetch error for %s: %s", url, exc)
        return None, "blocked"


# ---------------------------------------------------------------------------
# Heuristic fallback parser for pasted LinkedIn profile text
# ---------------------------------------------------------------------------


def _parse_pasted_text_heuristic(raw_text: str, url_hint: str = "") -> Optional[dict]:
    """
    Lightweight fallback parser when the user pastes LinkedIn profile text
    and no GEMINI_API_KEY is configured.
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
            # Strip LinkedIn "Full-time", "Internship" suffixes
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
        if lower in ("skills", "licenses & certifications", "honors & awards", "recommendations", "interests", "activity"):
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
# Graph builder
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
    if profile_url:
        slug = profile_url.rstrip("/").split("/")[-1].split("?")[0]
        if slug:
            person_id = f"{role.value}_{re.sub(r'[^a-z0-9]', '', slug.lower())}"

    nodes[person_id] = Node(
        id=person_id,
        label=person_name,
        type=EntityType.PERSON,
        role=role,
        url=profile_url or None,
        metadata={"headline": profile.get("headline", "")},
    )

    # Companies (Work Experience)
    for exp in profile.get("experiences", []):
        company_name = (exp.get("company") or "").strip()
        if not company_name:
            continue
        cid = _normalize_entity_id(company_name, EntityType.COMPANY)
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
        sid = _normalize_entity_id(school_name, EntityType.SCHOOL)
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

    # Mutual Connections (from bookmarklet)
    for conn_name in (mutual_connections or []):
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
                metadata={"headline": "Mutual LinkedIn Connection"},
            )
        if conn_id != person_id:
            edges.append(
                Edge(
                    source=person_id,
                    target=conn_id,
                    label="Mutual connection",
                )
            )

    return Graph(nodes=list(nodes.values()), edges=edges)


# ---------------------------------------------------------------------------
# Public orchestrator
# ---------------------------------------------------------------------------


async def extract_profile(
    url: Optional[str],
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
      4. Returns blocked_need_text if LinkedIn blocks access
    """
    clean_url = (url or "").strip()
    effective_key = (gemini_api_key or os.getenv("GEMINI_API_KEY") or "").strip() or None

    # 1. Built-in sample demo profiles
    if clean_url:
        slug = clean_url.rstrip("/").split("/")[-1].split("?")[0].lower()
        if slug in _SAMPLE_PROFILES:
            profile = _SAMPLE_PROFILES[slug]
            graph = build_graph_from_profile(profile, clean_url, role, mutual_connections)
            return {
                "status": "ok",
                "source": "demo",
                "profile_name": profile["name"],
                "profile_url": clean_url,
                "role": role,
                "graph": graph,
            }

    # 2. Pasted text path (fallback or direct paste)
    if raw_text and raw_text.strip():
        profile = None
        source = ""
        if effective_key:
            profile = await _extract_with_gemini(raw_text, effective_key, clean_url)
            if profile:
                source = "ai_text"

        if not profile:
            profile = _parse_pasted_text_heuristic(raw_text, clean_url)
            source = "text_heuristic"

        if not profile:
            return {
                "status": "blocked_need_text",
                "message": (
                    "Could not detect Experience or Education sections in the pasted text. "
                    "Try copying the full LinkedIn profile page (including Experience and Education headings)."
                ),
            }

        graph = build_graph_from_profile(profile, clean_url, role, mutual_connections)
        return {
            "status": "ok",
            "source": source,
            "profile_name": profile.get("name", "Profile"),
            "profile_url": clean_url,
            "role": role,
            "graph": graph,
        }

    # 3. Live URL scraping + Gemini AI
    if clean_url:
        profile, source = await _scrape_public_url(clean_url, effective_key)
        if profile:
            graph = build_graph_from_profile(profile, clean_url, role, mutual_connections)
            return {
                "status": "ok",
                "source": source,
                "profile_name": profile.get("name", "Profile"),
                "profile_url": clean_url,
                "role": role,
                "graph": graph,
            }

    return {
        "status": "blocked_need_text",
        "message": (
            "LinkedIn blocked automated access for this profile's full history. "
            "Open the profile in your browser, select all & copy (Cmd+A, Cmd+C), "
            "and paste the text below so AI can extract their schools and companies."
        ),
    }
