"""Localized SmartN card content (question decks) per language.

Data files live in ``smartn/data/deck_i18n/<lang>.json`` and are generated
from the canonical English decks by ``scripts/translate_smartn_decks.py``
(CT 104 local LLM, zero cloud tokens). Catalog shape::

    {
      "<card_id>": {
        "prompt": "<translated question>",
        "items": {"<slot>": {"label": "...", "value": "...", "explanation": "..."}}
      }
    }

Every field falls back to the canonical English card when missing, so a
partially translated catalog degrades gracefully per field. ``aliases`` are
intentionally NOT localized: they keep the original Finnish/English print
forms of the physical Smart10 cards, so players can always match the text
they see on the card.
"""

import copy
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_I18N_DIR = Path(__file__).resolve().parent / "data" / "deck_i18n"

_LANG_ALIASES = {
    "he": "iw",
    "nb": "no",
    "fil": "tl",
    "zh-hans": "zh-cn",
    "zh-hant": "zh-tw",
    "oritano": "it-or",
}
_KEEP_SUBTAG = frozenset({"zh-cn", "zh-tw", "it-or"})


@lru_cache(maxsize=1)
def available_languages() -> frozenset[str]:
    """Locale codes (file stems) that have a deck catalog on disk."""
    if not _I18N_DIR.is_dir():
        return frozenset()
    return frozenset(p.stem for p in _I18N_DIR.glob("*.json"))


def _normalize_lang(lang: str | None) -> str:
    """Normalize locale strings (e.g. zh-CN, pt-br, it_OR) against disk catalogs."""
    if not lang:
        return "en"
    norm = str(lang).strip().lower().replace("_", "-")
    norm = _LANG_ALIASES.get(norm, norm)
    if norm in ("", "en"):
        return "en"
    avail = available_languages()
    if norm in avail:
        return norm
    if "-" in norm and norm not in _KEEP_SUBTAG:
        base = norm.split("-", 1)[0]
        if base in avail:
            return base
    return norm


def clear_caches() -> None:
    """Clear LRU caches (useful after generating catalogs or in tests)."""
    available_languages.cache_clear()
    load_catalog.cache_clear()


@lru_cache(maxsize=80)
def load_catalog(lang: str) -> dict[str, Any]:
    """Load (and cache) the deck catalog for *lang*; empty when unavailable."""
    norm = _normalize_lang(lang)
    if norm == "en":
        return {}
    path = _I18N_DIR / f"{norm}.json"
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def has_catalog(lang: str | None) -> bool:
    norm = _normalize_lang(lang)
    return bool(norm) and norm != "en" and norm in available_languages()


def localize_card(card: dict[str, Any], lang: str | None) -> dict[str, Any]:
    """Return *card* with localized prompt/item fields applied (EN fallback).

    The input card is never mutated: a localized copy is returned only when
    the catalog has an entry for the card id, otherwise the original object
    is passed through (callers deepcopy the selected card anyway).
    """
    norm = _normalize_lang(lang)
    if not norm or norm == "en":
        return card
    entry = load_catalog(norm).get(card.get("id"))
    if not isinstance(entry, dict):
        return card
    out = copy.deepcopy(card)
    prompt = entry.get("prompt")
    if isinstance(prompt, str) and prompt.strip():
        out["prompt"] = prompt
    items_entry = entry.get("items")
    if isinstance(items_entry, dict):
        for it in out.get("items", []):
            override = items_entry.get(str(it.get("slot")))
            if not isinstance(override, dict):
                continue
            for field in ("label", "value", "explanation"):
                val = override.get(field)
                if isinstance(val, str) and val.strip():
                    it[field] = val
    return out


def localize_deck(questions: list[dict[str, Any]], lang: str | None) -> list[dict[str, Any]]:
    """Localize every card that has a catalog entry; no-op for en/unknown."""
    if not has_catalog(lang):
        return questions
    return [localize_card(q, lang) for q in questions]
