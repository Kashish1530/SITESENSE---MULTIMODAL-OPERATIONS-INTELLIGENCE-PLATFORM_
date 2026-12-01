"""
postprocessing.py
-----------------
Cleans, normalizes, and spell-corrects raw PaddleOCR output before returning it to the caller.

Steps:
  1. Strip leading/trailing whitespace from each recognised text string.
  2. Drop results whose confidence score is below MIN_CONFIDENCE.
  3. Normalize spacing and repair common OCR misspellings on site-safety / operations vocabulary.
  4. Remove exact duplicates (same text + identical bounding box).
  5. Convert raw polygon arrays to plain Python lists for JSON serialisation.
  6. Assemble the structured OCRTextResult list and full_text string.
"""

from __future__ import annotations

from difflib import get_close_matches
import logging
import re
from typing import List

import numpy as np

from ocr_module.config import MIN_CONFIDENCE, STRIP_WHITESPACE
from ocr_module.models import OCRTextResult

logger = logging.getLogger(__name__)

# Direct OCR confusion repairs for common site/PPE/safety terms
_DIRECT_SPELLING_FIXES = {
    "peison": "person",
    "pers0n": "person",
    "p3rson": "person",
    "peron": "person",
    "prson": "person",
    "afetv": "safety",
    "safcty": "safety",
    "satey": "safety",
    "saftey": "safety",
    "safty": "safety",
    "satety": "safety",
    "ty_vest": "safety_vest",
    "y_vest": "safety_vest",
    "edfety_vest": "safety_vest",
    "afetv_st": "safety_vest",
    "safety_vcst": "safety_vest",
    "safety_v3st": "safety_vest",
    "he1met": "helmet",
    "helmel": "helmet",
    "helmat": "helmet",
    "hemet": "helmet",
    "safety_he1met": "safety_helmet",
    "safety_helmel": "safety_helmet",
    "safety_helmat": "safety_helmet",
    "safet_helmet": "safety_helmet",
    "vellow": "yellow",
    "extingu1sher": "extinguisher",
    "extingusher": "extinguisher",
    "extinguishcr": "extinguisher",
    "emergencv": "emergency",
    "emcrgency": "emergency",
    "warnlng": "warning",
    "warninq": "warning",
    "cautlon": "caution",
    "caut1on": "caution",
    "dangcr": "danger",
    "danqer": "danger",
    "forkllft": "forklift",
    "forkiift": "forklift",
    "machlnery": "machinery",
    "machincry": "machinery",
    "machinary": "machinery",
    "vehical": "vehicle",
    "vehicie": "vehicle",
    "vehic1e": "vehicle",
    "equipmcnt": "equipment",
    "obstac1e": "obstacle",
    "harncss": "harness",
    "gogg1es": "goggles",
    "glovcs": "gloves",
    "flammab1e": "flammable",
    "inspectlon": "inspection",
}

_DOMAIN_VOCAB = sorted(
    {
        "safety_helmet",
        "safety_vest",
        "safety_signage",
        "safety_cone",
        "safety_gloves",
        "safety_goggles",
        "safety_boots",
        "fire_extinguisher",
        "fire_hose",
        "exit_sign",
        "empty_shelf",
        "safety",
        "helmet",
        "hardhat",
        "vest",
        "gloves",
        "goggles",
        "harness",
        "person",
        "forklift",
        "machinery",
        "vehicle",
        "pallet",
        "obstacle",
        "warning",
        "caution",
        "danger",
        "emergency",
        "extinguisher",
        "restricted",
        "equipment",
        "serial",
        "model",
        "capacity",
        "inspection",
        "flammable",
        "authorized",
        "personnel",
        "protective",
        "required",
        "gettyimages",
    }
)


def _match_case(template: str, replacement: str) -> str:
    if template.isupper():
        return replacement.upper()
    if template.istitle():
        return replacement.title()
    return replacement


def normalize_ocr_text(text: str) -> str:
    """Clean spacing, split glued percentage suffixes, and fix common OCR spelling errors."""
    if not text:
        return text

    cleaned = text.strip()
    # Collapse excess whitespace
    cleaned = re.sub(r"\s+", " ", cleaned)

    # Repair known multi-token OCR splits & clipped YOLO labels
    cleaned = re.sub(r"\bgetty\s+mages\b", "gettyimages", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"(?:^|\s)/?est\s+afetv\s+st(?=\s*\d+%|$)", " safety_vest", cleaned, flags=re.IGNORECASE).strip()
    cleaned = re.sub(r"\bsafe['’]?\s+vest\b", "safety_vest", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bsafet[/_]+helmet\b", "safety_helmet", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bsafety\s+helmet\b", "safety_helmet", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\bsafety\s+vest\b", "safety_vest", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"^son\s+(\d{1,3}%)$", r"person \1", cleaned, flags=re.IGNORECASE)

    # Separate fused class/word + percentage (e.g. "safety_helmet38%" -> "safety_helmet 38%")
    cleaned = re.sub(r"([A-Za-z_])(\d{1,3}%)", r"\1 \2", cleaned)
    # Remove stray leading punctuation noise like "/est" when followed by percentage
    cleaned = re.sub(r"^[^A-Za-z0-9]+(?=[A-Za-z])", "", cleaned)

    tokens = cleaned.split(" ")
    fixed_tokens: List[str] = []
    for tok in tokens:
        lower = tok.lower()
        # Separate trailing punctuation if any (excluding underscore & %)
        m = re.match(r"^([A-Za-z_]+)([.,;:!?]*)$", tok)
        if m:
            word, punct = m.group(1), m.group(2)
            w_lower = word.lower()
            if w_lower in _DIRECT_SPELLING_FIXES:
                word = _match_case(word, _DIRECT_SPELLING_FIXES[w_lower])
            elif len(w_lower) >= 5 and w_lower.replace("_", "").isalpha() and w_lower not in _DOMAIN_VOCAB:
                matches = get_close_matches(w_lower, _DOMAIN_VOCAB, n=1, cutoff=0.84)
                if matches:
                    word = _match_case(word, matches[0])
            fixed_tokens.append(f"{word}{punct}")
        elif lower in _DIRECT_SPELLING_FIXES:
            fixed_tokens.append(_match_case(tok, _DIRECT_SPELLING_FIXES[lower]))
        else:
            fixed_tokens.append(tok)

    result = re.sub(r"\s+", " ", " ".join(fixed_tokens)).strip()
    return result


def postprocess(
    rec_texts:  List[str],
    rec_scores: List[float],
    rec_polys:  List[np.ndarray],
    min_confidence: float = MIN_CONFIDENCE,
) -> tuple[List[OCRTextResult], str]:
    """
    Filter, spell-normalize, and clean raw PaddleOCR results.

    Parameters
    ----------
    rec_texts  : list of recognised text strings
    rec_scores : list of float confidence values (one per text)
    rec_polys  : list of ndarray shape (4, 2) bounding-box polygons
    min_confidence : minimum confidence threshold

    Returns
    -------
    results   : list of OCRTextResult objects
    full_text : all accepted texts joined with spaces
    """
    results: List[OCRTextResult] = []
    seen: set[tuple] = set()   # for duplicate removal

    for text, score, poly in zip(rec_texts, rec_scores, rec_polys):
        # 1. Strip whitespace & normalize OCR spelling/formatting
        if STRIP_WHITESPACE:
            text = text.strip()
        text = normalize_ocr_text(text)

        # 2. Skip empty strings
        if not text:
            logger.debug("Skipping empty text at score=%.4f", score)
            continue

        # 3. Confidence filter
        if score < min_confidence:
            logger.debug("Dropped low-confidence result: '%s' (%.4f < %.4f)",
                         text, score, min_confidence)
            continue

        # 4. Polygon -> plain Python list of [x, y] pairs
        bbox = poly.tolist()   # list of 4 [x, y] points

        # 5. Duplicate removal (same text + same first corner)
        key = (text, tuple(bbox[0]))
        if key in seen:
            logger.debug("Duplicate removed: '%s'", text)
            continue
        seen.add(key)

        results.append(OCRTextResult(
            text=text,
            confidence=round(float(score), 6),
            bounding_box=bbox,
        ))

    full_text = " ".join(r.text for r in results)
    logger.debug("Post-processing: %d results retained, full_text=%r",
                 len(results), full_text[:80])
    return results, full_text
