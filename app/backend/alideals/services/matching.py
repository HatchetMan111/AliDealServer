"""Ähnlichkeitsvergleich für „gleiches Produkt billiger“."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

STOPWORDS = {
    "the", "and", "for", "with", "from", "new", "hot", "sale", "free", "shipping",
    "original", "genuine", "high", "quality", "best", "top", "2023", "2024", "2025",
    "2026", "de", "der", "die", "das", "und", "mit", "für", "von", "zum", "zur",
    "inkl", "inklusive", "versand", "kostenlos", "original", "neu", "angebot",
    "aliexpress", "stück", "stk", "pcs", "pc", "set", "pack", "offiziell",
}


def normalize_text(text: str) -> str:
    raw = unicodedata.normalize("NFKD", (text or "").lower())
    raw = "".join(ch for ch in raw if not unicodedata.combining(ch))
    return re.sub(r"\s+", " ", raw).strip()


def tokenize(title: str) -> set[str]:
    tokens = re.findall(r"[a-z0-9]+", normalize_text(title))
    result = set()
    for token in tokens:
        if token in STOPWORDS:
            continue
        if len(token) == 1 and not token.isdigit():
            continue
        result.add(token)
    return result


def extract_model_tokens(title: str) -> set[str]:
    return {tok for tok in tokenize(title) if any(ch.isdigit() for ch in tok) and len(tok) >= 2}


def similarity(reference: dict[str, Any], candidate: dict[str, Any]) -> dict[str, Any]:
    ref_tokens = tokenize(reference.get("title", ""))
    cand_tokens = tokenize(candidate.get("title", ""))
    reasons: list[str] = []
    score = 0.0

    if not ref_tokens or not cand_tokens:
        token_score = 0.0
    else:
        inter = ref_tokens & cand_tokens
        union = ref_tokens | cand_tokens
        jaccard = len(inter) / len(union)
        containment = len(inter) / min(len(ref_tokens), len(cand_tokens))
        token_score = 0.55 * jaccard + 0.45 * containment
        if inter:
            reasons.append(f"{len(inter)} gemeinsame Begriffe")
    score += 0.55 * token_score

    ref_models = extract_model_tokens(reference.get("title", ""))
    cand_models = extract_model_tokens(candidate.get("title", ""))
    if ref_models and cand_models:
        shared_models = ref_models & cand_models
        if shared_models:
            score += 0.25
            reasons.append("Modellnummer: " + ", ".join(sorted(shared_models)[:3]))
        else:
            score -= 0.08

    ref_gtin = str(reference.get("gtin") or "").strip()
    cand_gtin = str(candidate.get("gtin") or "").strip()
    if ref_gtin and cand_gtin:
        if ref_gtin == cand_gtin:
            score += 0.5
            reasons.append("gleiche GTIN/EAN")
        else:
            score -= 0.2

    ref_brand = normalize_text(reference.get("brand") or "")
    cand_brand = normalize_text(candidate.get("brand") or "")
    if ref_brand and cand_brand:
        if ref_brand == cand_brand:
            score += 0.12
            reasons.append("gleiche Marke")
        else:
            score -= 0.1
    elif ref_brand and ref_brand in normalize_text(candidate.get("title", "")):
        score += 0.06
        reasons.append("Marke im Titel")

    ref_cat = reference.get("category")
    cand_cat = candidate.get("category")
    if ref_cat and cand_cat:
        if ref_cat == cand_cat:
            score += 0.08
            reasons.append("gleiche Warenart")
        else:
            score -= 0.05

    score = max(0.0, min(1.0, score))
    if score >= 0.62:
        confidence = "hoch"
    elif score >= 0.38:
        confidence = "mittel"
    else:
        confidence = "niedrig"

    return {
        "similarity": round(score, 3),
        "confidence": confidence,
        "reasons": reasons or ["ähnliche Warenart"],
    }
