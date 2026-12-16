"""Database-backed SmartN card catalog (single source of truth).

All SmartN question cards — curated (``source=curated``), digitized from the
Smart10 photo batch (``source=digitized``), and operator-authored
(``source=manual``) — live in :class:`SmartNCard` and :class:`SmartNCardItem`
and are editable in the Django admin.

Contract: ``status=published`` always means *structurally playable*. Published
cards are served directly by :func:`smartn.questions.get_deck`. Draft cards
(``status=draft``) may be incomplete and stay hidden from gameplay until
validated and published.
"""

import re
from typing import Any

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

VALID_CARD_TYPES = ("true_false", "order", "number", "match")
VALID_CARD_DIFFICULTIES = ("easy", "medium", "hard", "very_hard")
CARD_PACK_CHOICES = [
    ("geo", "geo"),
    ("media", "media"),
    ("science", "science"),
    ("history", "history"),
    ("food", "food"),
    ("sports", "sports"),
    ("historia", "historia"),
    ("internetkulture", "internetkulture"),
    ("luonto", "luonto"),
    ("sciencefi", "sciencefi"),
    ("kysymykset", "kysymykset"),
]
VALID_CARD_PACKS = frozenset(p for p, _ in CARD_PACK_CHOICES)
# Early seed cards in smartn used short prefixes (sn_sci_001, sn_hist_001, sn_sport_001).
LEGACY_ID_PREFIXES = {
    "science": "sci",
    "history": "hist",
    "sports": "sport",
}
DECK_ID_RE = re.compile(r"^sn_([a-z]+)_(\d+)$")


def structural_problems(card: "SmartNCard") -> list[str]:
    """Reasons why *card* cannot be dealt; mirrors the site deck structure rules.

    Empty for cards that satisfy: non-empty prompt, ``n == len(items)``,
    slots exactly 1..n in order, and non-empty label/value/explanation per
    item. ``n != 10`` is allowed (the game handles any item count; the
    ``exactly_10`` count filter simply excludes the card).
    """
    problems: list[str] = []
    if not str(card.prompt or "").strip():
        problems.append("empty prompt")
    items = list(card.items.all())
    if not items:
        problems.append("no items")
    if card.n != len(items):
        problems.append(f"n={card.n} but {len(items)} items")
    for i, it in enumerate(items, 1):
        if it.slot != i:
            problems.append(f"item slot {it.slot} != {i}")
        if not str(it.label or "").strip():
            problems.append(f"item {it.slot} empty label")
        if not str(it.value or "").strip():
            problems.append(f"item {it.slot} empty value")
        if not str(it.explanation or "").strip():
            problems.append(f"item {it.slot} empty explanation")
    return problems


class SmartNCard(models.Model):
    """A single SmartN question card, editable in the Django admin."""

    class Status(models.TextChoices):
        PUBLISHED = "published", _("Published — live in game")
        DRAFT = "draft", _("Draft — hidden from game")

    class Source(models.TextChoices):
        CURATED = "curated", _("Curated")
        DIGITIZED = "digitized", _("Digitized (Smart10)")
        MANUAL = "manual", _("Manual (Admin)")

    class Difficulty(models.TextChoices):
        EASY = "easy", _("Easy")
        MEDIUM = "medium", _("Medium")
        HARD = "hard", _("Hard")
        VERY_HARD = "very_hard", _("Very Hard")

    stem = models.CharField(
        max_length=32,
        unique=True,
        blank=True,
        null=True,
        default=None,
        help_text=_("Optional source photo stem, e.g. IMG_1808."),
    )
    deck_id = models.CharField(
        max_length=48,
        unique=True,
        blank=True,
        help_text=_("Site card id, e.g. sn_kysymykset_370. Leave blank to auto-assign."),
    )
    pack = models.CharField(
        max_length=32,
        choices=CARD_PACK_CHOICES,
        help_text=_("Site pack id, e.g. kysymykset."),
    )
    source = models.CharField(
        max_length=16,
        choices=Source.choices,
        default=Source.MANUAL,
    )
    prompt = models.TextField()
    type = models.CharField(max_length=16, choices=[(t, t) for t in VALID_CARD_TYPES])
    n = models.PositiveIntegerField(default=10, help_text=_("Item count; slots must run 1..n."))
    is_finnish_specific = models.BooleanField(
        default=False,
        help_text=_("Requires Finland-specific cultural, geographic, or language knowledge."),
    )
    difficulty = models.CharField(
        max_length=16,
        choices=Difficulty.choices,
        default=Difficulty.MEDIUM,
        help_text=_("Estimated trivia difficulty for an international audience."),
    )
    status = models.CharField(
        max_length=16,
        choices=Status.choices,
        default=Status.PUBLISHED,
    )
    notes = models.TextField(
        blank=True,
        help_text=_("Optional editorial or provenance notes."),
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["pack", "deck_id"]

    def __str__(self) -> str:
        return f"{self.deck_id} ({self.get_status_display()})"

    @classmethod
    def next_deck_id(cls, pack: str, *, min_start: int = 201) -> str:
        """Return the next free ``sn_<pack>_NNN`` id for *pack*."""
        max_num = max(min_start - 1, 0)
        prefixes = {pack}
        if pack in LEGACY_ID_PREFIXES:
            prefixes.add(LEGACY_ID_PREFIXES[pack])
        used: set[str] = set()
        for existing in cls.objects.filter(pack=pack).values_list("deck_id", flat=True):
            used.add(existing)
            m = DECK_ID_RE.match(existing or "")
            if m and m.group(1) in prefixes:
                max_num = max(max_num, int(m.group(2)))
        num = max_num + 1
        while f"sn_{pack}_{num:03d}" in used:
            num += 1
        return f"sn_{pack}_{num:03d}"

    def clean(self) -> None:
        """Validate id conventions; published cards must also be structurally playable."""
        self.stem = (self.stem or "").strip() or None
        problems: list[str] = []
        if self.pack not in VALID_CARD_PACKS:
            problems.append(f"unknown pack '{self.pack}'")
        if self.deck_id:
            m = DECK_ID_RE.match(self.deck_id)
            allowed_prefixes = {self.pack}
            if self.pack in LEGACY_ID_PREFIXES:
                allowed_prefixes.add(LEGACY_ID_PREFIXES[self.pack])
            if not m:
                problems.append("id must look like sn_<pack>_<number>, e.g. sn_kysymykset_370")
            elif self.pack and m.group(1) not in allowed_prefixes:
                problems.append(f"id pack segment '{m.group(1)}' does not match pack '{self.pack}'")
            elif self.pk and SmartNCard.objects.filter(deck_id=self.deck_id).exclude(pk=self.pk).exists():
                problems.append("another card already uses this id")
        if self.type not in VALID_CARD_TYPES:
            problems.append(f"unknown type '{self.type}'")
        if self.difficulty not in VALID_CARD_DIFFICULTIES:
            problems.append(f"unknown difficulty '{self.difficulty}'")
        if self.status == self.Status.PUBLISHED and self.pk:
            problems.extend(structural_problems(self))
        if problems:
            raise ValidationError("; ".join(problems))

    def save(self, *args, **kwargs) -> None:
        self.stem = (self.stem or "").strip() or None
        if not (self.deck_id or "").strip() and self.pack:
            min_start = 1 if self.source == self.Source.CURATED else 201
            self.deck_id = self.next_deck_id(self.pack, min_start=min_start)
        super().save(*args, **kwargs)

    def to_deck_card(self) -> dict[str, Any]:
        """Render as a site deck card dict (``get_deck`` format)."""
        return {
            "id": self.deck_id,
            "pack": self.pack,
            "prompt": self.prompt,
            "type": self.type,
            "n": self.n,
            "is_finnish_specific": self.is_finnish_specific,
            "difficulty": self.difficulty,
            "items": [it.to_deck_item() for it in self.items.all()],
        }


class SmartNCardItem(models.Model):
    """One answer slot of a :class:`SmartNCard`."""

    card = models.ForeignKey(SmartNCard, related_name="items", on_delete=models.CASCADE)
    slot = models.PositiveIntegerField(help_text=_("1-based slot number."))
    label = models.CharField(max_length=255, blank=True)
    value = models.TextField(blank=True)
    is_correct = models.BooleanField(default=False)
    aliases = models.TextField(blank=True, help_text=_("Accepted aliases, one per line."))
    explanation = models.TextField(blank=True)

    class Meta:
        ordering = ["slot"]
        constraints = [
            models.UniqueConstraint(fields=["card", "slot"], name="unique_item_slot_per_card"),
        ]

    def __str__(self) -> str:
        return f"slot {self.slot}: {self.label}"

    def aliases_list(self) -> list[str]:
        return [a.strip() for a in (self.aliases or "").splitlines() if a.strip()]

    def to_deck_item(self) -> dict[str, Any]:
        """Render as a site deck item dict (``get_deck`` format)."""
        return {
            "slot": self.slot,
            "label": self.label,
            "value": self.value,
            "is_correct": self.is_correct,
            "aliases": self.aliases_list(),
            "explanation": self.explanation,
        }
