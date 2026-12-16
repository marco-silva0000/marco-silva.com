"""Question bank loader and deck queries for SmartN.

Canonical seed cards live in ``smartn/data/decks/*.json`` and are seeded into
``SmartNCard`` / ``SmartNCardItem`` (via migrations and ``manage.py
sync_smartn_cards``). At runtime, :func:`get_deck` queries published database
cards as the single source of truth, falling back to the JSON seed files only
when the database is unavailable or unseeded (offline tooling).
"""

import json
from functools import lru_cache
from pathlib import Path
from typing import Any

from smartn.deck_i18n import localize_deck

_SEED_DIR = Path(__file__).resolve().parent / "data" / "decks"


@lru_cache(maxsize=1)
def load_seed_questions() -> list[dict[str, Any]]:
    """Load the canonical JSON seed cards from ``smartn/data/decks/*.json``."""
    if not _SEED_DIR.is_dir():
        return []
    cards: list[dict[str, Any]] = []
    for path in sorted(_SEED_DIR.glob("*.json")):
        data = json.loads(path.read_text(encoding="utf-8"))
        for card in data:
            cards.append(
                {
                    "id": card["id"],
                    "pack": card["pack"],
                    "prompt": card["prompt"],
                    "type": card["type"],
                    "n": card["n"],
                    "is_finnish_specific": bool(card.get("is_finnish_specific", False)),
                    "difficulty": card.get("difficulty", "medium"),
                    "items": card["items"],
                }
            )
    return cards


SMARTN_QUESTIONS: list[dict[str, Any]] = load_seed_questions()


def _cards_from_db() -> list[dict[str, Any]] | None:
    """Return published cards from the DB, or ``None`` if unseeded/unreachable."""
    try:
        from django.core.exceptions import ImproperlyConfigured
        from django.db import DatabaseError

        from smartn.models import SmartNCard

        if not SmartNCard.objects.exists():
            return None
        return [
            c.to_deck_card()
            for c in SmartNCard.objects.filter(status=SmartNCard.Status.PUBLISHED).prefetch_related("items")
        ]
    except (DatabaseError, ImproperlyConfigured):
        return None


def _base_deck() -> list[dict[str, Any]]:
    """Published database catalog, with offline fallback to JSON seed files."""
    db_cards = _cards_from_db()
    if db_cards is not None:
        return db_cards
    return load_seed_questions()


def get_pack_card_counts() -> dict[str, int]:
    """Return the count of playable cards per pack in the active catalog."""
    counts: dict[str, int] = {}
    for card in _base_deck():
        pack = str(card.get("pack") or "").strip().lower()
        if pack:
            counts[pack] = counts.get(pack, 0) + 1
    return counts


def get_deck(
    pack_filter: str | list[str] | tuple[str, ...] | set[str] = "mix",
    count_filter: str = "all",
    type_filter: str = "all",
    lang: str | None = None,
    difficulty_filter: str = "all",
    exclude_finnish_specific: bool = False,
) -> list[dict[str, Any]]:
    """Return filtered questions matching pack, answer count, type, and difficulty.

    Reads published cards from the database (falling back to the JSON seed
    catalog when the DB is unavailable or unseeded). When *lang* is a locale
    with a deck catalog (see ``smartn/deck_i18n.py``), prompts and item fields
    are localized with per-field English fallback.
    """
    base = _base_deck()
    deck = base
    if isinstance(pack_filter, (list, tuple, set)):
        allowed = {str(p).strip().lower() for p in pack_filter if str(p).strip()}
        if allowed and "mix" not in allowed:
            deck = [q for q in deck if q.get("pack") in allowed]
            if not deck:
                deck = base
    elif pack_filter and pack_filter != "mix":
        deck = [q for q in deck if q.get("pack") == pack_filter]
        if not deck:
            deck = base

    if count_filter == "exactly_10":
        deck = [q for q in deck if q.get("n", 10) == 10]
        if not deck:
            deck = base

    if type_filter and type_filter != "all":
        type_deck = [q for q in deck if q.get("type") == type_filter]
        if type_deck:
            deck = type_deck
        else:
            type_deck_all = [q for q in base if q.get("type") == type_filter]
            if type_deck_all:
                deck = type_deck_all

    if exclude_finnish_specific:
        non_fi_deck = [q for q in deck if not q.get("is_finnish_specific")]
        if non_fi_deck:
            deck = non_fi_deck

    if difficulty_filter and difficulty_filter != "all":
        diff_deck = [q for q in deck if q.get("difficulty") == difficulty_filter]
        if diff_deck:
            deck = diff_deck
        else:
            diff_deck_all = [q for q in base if q.get("difficulty") == difficulty_filter]
            if diff_deck_all:
                deck = diff_deck_all

    return localize_deck(deck, lang)
