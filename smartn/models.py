"""Database-backed SmartN cards for operator corrections.

The static Python decks (``smartn/decks/``) hold curated and digitized cards
as-is. Cards the card_processor ingest bridge held back (QA review gate or
structural quarantine) can be imported into the tables below with
``manage.py import_broken_cards``, fixed in the Django admin, and marked
``fixed`` to become playable.

Contract: ``status=fixed`` always means *structurally playable*. Fixed cards
are merged into ``smartn.questions.get_deck()`` at deal time — a fixed card
replaces the static card with the same id (operator corrections win) or is
appended when its id is new. Broken cards are editable drafts and may be
incomplete.
"""

import re
from typing import Any

from django.core.exceptions import ValidationError
from django.db import models
from django.utils.translation import gettext_lazy as _

VALID_CARD_TYPES = ("true_false", "order", "number", "match")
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
    """A single SmartN question card, editable in the Django admin.

    Imported broken cards start as drafts (``status=broken``) with the
    stage-2 content the pipeline produced; an operator fixes the fields and
    flips the card to ``fixed`` (validated) to put it into rotation.
    """

    class Status(models.TextChoices):
        BROKEN = "broken", "Broken — needs fixing"
        FIXED = "fixed", "Fixed — live in game"

    stem = models.CharField(max_length=16, unique=True, help_text=_("Source photo stem, e.g. IMG_1808."))
    deck_id = models.CharField(
        max_length=48,
        unique=True,
        help_text=_("Site card id, e.g. sn_kysymykset_370. Must match the pack segment."),
    )
    pack = models.CharField(max_length=32, help_text=_("Site pack id, e.g. kysymykset."))
    prompt = models.TextField()
    type = models.CharField(max_length=16, choices=[(t, t) for t in VALID_CARD_TYPES])
    n = models.PositiveIntegerField(help_text=_("Item count; slots must run 1..n."))
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.BROKEN)
    source_reason = models.CharField(
        max_length=128,
        blank=True,
        help_text=_("Why the card_processor ingest bridge held this card back."),
    )
    source_notes = models.TextField(
        blank=True, help_text=_("QA review summary / structural problems (context for the fixer).")
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ["pack", "deck_id"]

    def __str__(self) -> str:
        return f"{self.deck_id} ({self.get_status_display()})"

    def clean(self) -> None:
        """Validate id conventions; fixed cards must also be fully playable."""
        problems: list[str] = []
        m = DECK_ID_RE.match(self.deck_id or "")
        if not m:
            problems.append("id must look like sn_<pack>_<number>, e.g. sn_kysymykset_370")
        elif self.pack and m.group(1) != self.pack:
            problems.append(f"id pack segment '{m.group(1)}' does not match pack '{self.pack}'")
        elif self.pk and SmartNCard.objects.filter(deck_id=self.deck_id).exclude(pk=self.pk).exists():
            problems.append("another card already uses this id")
        if self.type not in VALID_CARD_TYPES:
            problems.append(f"unknown type '{self.type}'")
        if self.status == self.Status.FIXED:
            problems.extend(structural_problems(self))
        if problems:
            raise ValidationError("; ".join(problems))

    def to_deck_card(self) -> dict[str, Any]:
        """Render as a site deck card dict (``get_deck`` format)."""
        return {
            "id": self.deck_id,
            "pack": self.pack,
            "prompt": self.prompt,
            "type": self.type,
            "n": self.n,
            "items": [it.to_deck_item() for it in self.items.all()],
        }


class SmartNCardItem(models.Model):
    """One answer slot of a :class:`SmartNCard`."""

    card = models.ForeignKey(SmartNCard, related_name="items", on_delete=models.CASCADE)
    slot = models.PositiveIntegerField(help_text=_("1-based slot number."))
    label = models.CharField(max_length=255)
    value = models.TextField()
    is_correct = models.BooleanField(default=False)
    aliases = models.TextField(blank=True, help_text=_("Accepted aliases, one per line."))
    explanation = models.TextField()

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
