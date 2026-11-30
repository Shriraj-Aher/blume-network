"""
Data models for the Blume LP Diligence Network Visualizer.

The graph contains three entity types:
  - person  : an LP, Founder, or Contact (warm-intro bridge)
  - company : a workplace from Experience
  - school  : a school, college, or university from Education

Edges carry role/degree labels and optional year bounds so the UI can
compute and display exact tenure overlaps between profiles.
"""

from __future__ import annotations

import uuid
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class EntityType(str, Enum):
    PERSON = "person"
    COMPANY = "company"
    SCHOOL = "school"


class PersonRole(str, Enum):
    LP = "lp"
    FOUNDER = "founder"
    CONTACT = "contact"


class Node(BaseModel):
    """A single node in the diligence graph."""

    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:12])
    label: str
    type: EntityType
    role: Optional[PersonRole] = None
    url: Optional[str] = None
    metadata: dict = Field(default_factory=dict)


class Edge(BaseModel):
    """A directed relationship between a person node and a school/company node."""

    source: str
    target: str
    label: str
    start_year: Optional[int] = None
    end_year: Optional[int] = None
    is_current: bool = False
    years_display: str = ""
    metadata: dict = Field(default_factory=dict)


class Graph(BaseModel):
    """Graph payload representing one or more profiles."""

    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)


class ProfileRequest(BaseModel):
    """Payload sent when looking up a Founder, LP, or Contact profile."""

    url: Optional[str] = None
    query: Optional[str] = None
    raw_text: Optional[str] = None
    mutual_connections: list[str] = Field(default_factory=list)
    role: PersonRole = PersonRole.FOUNDER
    gemini_api_key: Optional[str] = None


class ExtractResponse(BaseModel):
    """Response returned by /api/extract (and /api/profile)."""

    status: str  # "ok" | "blocked_need_text"
    message: Optional[str] = None
    source: str = ""  # "gemini_search" | "ai_scraped" | "ai_text" | "text_heuristic" | "demo"
    ai_warning: Optional[str] = None
    profile_name: Optional[str] = None
    profile_url: Optional[str] = None
    role: Optional[PersonRole] = None
    graph: Optional[Graph] = None


class CSVImportRequest(BaseModel):
    """Payload containing raw LinkedIn Connections.csv text."""

    csv_text: str


class CSVConnection(BaseModel):
    """A single contact parsed from LinkedIn Connections.csv."""

    name: str
    company: str
    company_id: str
    position: str = ""
    connected_on: str = ""
    url: Optional[str] = None


class CSVImportResponse(BaseModel):
    """Normalized connections index returned after parsing Connections.csv."""

    total_connections: int
    companies_indexed: int
    connections: list[CSVConnection] = Field(default_factory=list)
