"""Localized Rank It! prompt content per language.

Data files live in ``rankit/data/prompt_i18n/<lang>.json`` and are generated
by ``scripts/translate_question_content.py`` (CT 104 local LLM). Shape::

    {
      "<prompt_id>": {
        "title": "<translated spectrum prompt>",
        "low_desc": "<translated 1 label>",
        "high_desc": "<translated 100 label>"
      }
    }
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

_I18N_DIR = Path(__file__).resolve().parent / "data" / "prompt_i18n"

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
    """Locale codes (file stems) that have a Rank It! prompt catalog on disk."""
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
    """Load (and cache) the Rank It! catalog for *lang*; empty when unavailable."""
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


def get_localized_prompt(prompt_id: str, lang: str | None) -> dict[str, str] | None:
    """Return localized {title, low_desc, high_desc} override if available."""
    norm = _normalize_lang(lang)
    if not prompt_id or norm == "en":
        return None
    entry = load_catalog(norm).get(prompt_id)
    return entry if isinstance(entry, dict) else None
