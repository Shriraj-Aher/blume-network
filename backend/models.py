"""
Data models for Blume Radar -- Indian & Cross-Border Startup Discovery & Deal Sourcing.
"""

from __future__ import annotations

import uuid
from typing import Optional

from pydantic import BaseModel, Field


class FounderInfo(BaseModel):
    name: str
    background: str = ""
    schools: list[str] = Field(default_factory=list)
    ex_companies: list[str] = Field(default_factory=list)


class WarmIntroPath(BaseModel):
    partner: str
    partner_role: str
    via: str
    via_type: str  # "school" | "company"


class StartupDeal(BaseModel):
    id: str = Field(default_factory=lambda: uuid.uuid4().hex[:10])
    name: str
    tagline: str
    sector: str = "Technology"
    stage: str = "Pre-seed / Early"
    geography: str = "India"
    source: str
    sources: list[str] = Field(default_factory=list)
    source_url: str
    published_at: str = ""
    traction: str = ""
    blume_fit_score: int = 70
    thesis_memo: str = ""
    evidence_quote: str = ""
    portfolio_flag: str = ""  # "" | "Existing Blume Portfolio" | "Adjacent: <Company>"
    founders: list[FounderInfo] = Field(default_factory=list)
    warm_intros: list[WarmIntroPath] = Field(default_factory=list)


class HuntRequest(BaseModel):
    theme: str


class DeepMemoRequest(BaseModel):
    name: str
    tagline: str = ""
    sector: str = ""
    source_url: str = ""
    founders: list[FounderInfo] = Field(default_factory=list)


class DeepMemoResponse(BaseModel):
    risks: list[str] = Field(default_factory=list)
    diligence_questions: list[str] = Field(default_factory=list)
    thesis_angle: str = ""
    live_url_status: Optional[int] = None
    verified_summary: str = ""


class ScanResponse(BaseModel):
    deals: list[StartupDeal] = Field(default_factory=list)
    sources_scanned: list[str] = Field(default_factory=list)
    ai_powered: bool = False
    note: Optional[str] = None
