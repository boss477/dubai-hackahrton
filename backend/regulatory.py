"""Curated Dubai regulatory reference registry.

Stores official metadata ONLY. Does not invent legal provisions or claim
unverified requirements are official rules.
"""
from __future__ import annotations

from typing import Any

REGULATORY_REFERENCES: list[dict[str, Any]] = [
    {
        "id": "REG-DXB-273-2025",
        "issuing_org": "Dubai Government / Legislation Portal",
        "title": "Administrative Resolution No. 273 of 2025",
        "official_url": "https://dlp.dubai.gov.ae/",
        "publication_date": "2025",
        "relevant_section": "Referenced in project brief; verify exact section against live portal before legal reliance.",
        "retrieval_date": "2026-12-27",
        "scope_of_applicability": "Dubai administrative / urban coordination context",
        "retrieval_status": "offline_reference_only",
    },
    {
        "id": "REG-DXB-54-2021",
        "issuing_org": "The Executive Council of Dubai",
        "title": "Executive Council Resolution No. 54 of 2021",
        "official_url": "https://dlp.dubai.gov.ae/",
        "publication_date": "2021",
        "relevant_section": "Referenced in project brief; verify exact provisions against official Dubai Legislation Portal.",
        "retrieval_date": "2026-12-27",
        "scope_of_applicability": "Dubai building permits & multi-authority coordination",
        "retrieval_status": "offline_reference_only",
    },
    {
        "id": "REG-DM-UDC",
        "issuing_org": "Dubai Municipality",
        "title": "Dubai Universal Design Code (Accessibility Guidance)",
        "official_url": "https://www.dm.gov.ae/",
        "publication_date": "2017 (check latest edition)",
        "relevant_section": "Pedestrian realm, step-free access, tactile paving, accessible parking",
        "retrieval_date": "2026-12-27",
        "scope_of_applicability": "Public pavement and building entrance accessibility (synthetic 2.0m demo threshold is NOT cited as official code)",
        "retrieval_status": "offline_reference_only",
    },
    {
        "id": "REG-RTA-NOC",
        "issuing_org": "Roads and Transport Authority (RTA)",
        "title": "Right-of-Way & Access NOC Guidance",
        "official_url": "https://www.rta.ae/",
        "publication_date": "Current portal guidance",
        "relevant_section": "Vehicle access points, kerb cuts, pedestrian crossings, traffic impact",
        "retrieval_date": "2026-12-27",
        "scope_of_applicability": "Private plot driveway interfacing with public road frontage",
        "retrieval_status": "offline_reference_only",
    },
    {
        "id": "REG-DEWA-NOC",
        "issuing_org": "Dubai Electricity and Water Authority (DEWA)",
        "title": "Infrastructure NOC & Utility Corridor Protection Guidance",
        "official_url": "https://www.dewa.gov.ae/",
        "publication_date": "Current portal guidance",
        "relevant_section": "Water main and 11kV cable corridor clearance & crossing protection",
        "retrieval_date": "2026-12-27",
        "scope_of_applicability": "Subsurface water and electrical utility protection",
        "retrieval_status": "offline_reference_only",
    },
]


def list_regulatory_references() -> dict[str, Any]:
    return {
        "references": REGULATORY_REFERENCES,
        "count": len(REGULATORY_REFERENCES),
        "note": "Offline metadata registry. Live retrieval requires network access to official portals. Plotline never invents legal provisions.",
    }
