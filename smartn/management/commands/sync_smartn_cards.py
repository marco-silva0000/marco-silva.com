"""Sync canonical JSON SmartN deck files into the database catalog.

Reads ``smartn/data/decks/*.json`` (curated and digitized packs), validates each
card against :func:`smartn.models.structural_problems`, and upserts
:class:`smartn.models.SmartNCard` + :class:`smartn.models.SmartNCardItem` rows.
Manually authored cards (``source=manual``) are never overwritten.

Usage:
    uv run python manage.py sync_smartn_cards [--dry-run]
    uv run python manage.py sync_smartn_cards --pack historia --overwrite
    uv run python manage.py sync_smartn_cards --reset-digitized
"""

import json
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError
from django.db import transaction

from smartn.models import SmartNCard, SmartNCardItem

DEFAULT_DECKS_DIR = Path(__file__).resolve().parents[2] / "data" / "decks"


def _card_structural_problems(card_data: dict[str, Any]) -> list[str]:
    problems: list[str] = []
    if not str(card_data.get("prompt", "")).strip():
        problems.append("empty prompt")
    items = card_data.get("items") or []
    if not items:
        problems.append("no items")
    n = int(card_data.get("n", len(items)))
    if n != len(items):
        problems.append(f"n={n} but {len(items)} items")
    for i, it in enumerate(items, 1):
        if it.get("slot") != i:
            problems.append(f"item slot {it.get('slot')} != {i}")
        if not str(it.get("label", "")).strip():
            problems.append(f"item {i} empty label")
        if not str(it.get("value", "")).strip():
            problems.append(f"item {i} empty value")
        if not str(it.get("explanation", "")).strip():
            problems.append(f"item {i} empty explanation")
    return problems


class Command(BaseCommand):
    help = "Sync canonical JSON deck files (smartn/data/decks/*.json) into SmartNCard."

    def add_arguments(self, parser):
        parser.add_argument(
            "--decks-dir",
            type=Path,
            default=DEFAULT_DECKS_DIR,
            help="Directory containing <pack>.json deck files.",
        )
        parser.add_argument(
            "--pack",
            default=None,
            help="Only sync a single pack (e.g. historia).",
        )
        parser.add_argument(
            "--overwrite",
            action="store_true",
            help="Overwrite existing curated/digitized cards (manual cards are never overwritten).",
        )
        parser.add_argument(
            "--reset-digitized",
            action="store_true",
            help="Delete all source=digitized rows before syncing.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Report planned database changes without writing.",
        )

    @transaction.atomic
    def handle(self, *args, **options):
        decks_dir: Path = options["decks_dir"]
        pack_filter: str | None = options["pack"]
        overwrite: bool = options["overwrite"]
        reset_digitized: bool = options["reset_digitized"]
        dry_run: bool = options["dry_run"]

        if not decks_dir.is_dir():
            raise CommandError(f"decks directory not found: {decks_dir}")

        files = sorted(decks_dir.glob("*.json"))
        if pack_filter:
            files = [p for p in files if p.stem == pack_filter]
        if not files:
            raise CommandError(f"no deck JSON files found in {decks_dir}")

        cards_to_sync: list[dict[str, Any]] = []
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            if not isinstance(data, list):
                raise CommandError(f"{path}: expected a JSON list of cards")
            cards_to_sync.extend(data)

        if reset_digitized:
            qs = SmartNCard.objects.filter(source=SmartNCard.Source.DIGITIZED)
            if pack_filter:
                qs = qs.filter(pack=pack_filter)
            if dry_run:
                self.stdout.write(f"would delete {qs.count()} existing digitized card(s)")
            else:
                deleted, _ = qs.delete()
                self.stdout.write(f"deleted {deleted} existing digitized row(s)")

        created = updated = skipped = 0
        for c in cards_to_sync:
            deck_id = c["id"]
            stem = (c.get("stem") or "").strip() or None
            source = c.get("source") or (SmartNCard.Source.DIGITIZED if stem else SmartNCard.Source.CURATED)
            is_finnish_specific = bool(c.get("is_finnish_specific", False))
            difficulty = c.get("difficulty") or SmartNCard.Difficulty.MEDIUM
            problems = _card_structural_problems(c)
            status = SmartNCard.Status.DRAFT if problems else SmartNCard.Status.PUBLISHED

            existing = SmartNCard.objects.filter(deck_id=deck_id).first()
            if existing is None and stem:
                existing = SmartNCard.objects.filter(stem=stem).first()

            if existing is not None:
                if existing.source == SmartNCard.Source.MANUAL or not overwrite:
                    skipped += 1
                    continue
                if dry_run:
                    self.stdout.write(f"would update {deck_id} ({c['pack']}, {status})")
                    updated += 1
                    continue
                existing.deck_id = deck_id
                existing.stem = stem
                existing.pack = c["pack"]
                existing.source = source
                existing.prompt = c["prompt"]
                existing.type = c["type"]
                existing.n = c.get("n", len(c.get("items", [])))
                existing.is_finnish_specific = is_finnish_specific
                existing.difficulty = difficulty
                existing.status = status
                existing.notes = "; ".join(problems) if problems else existing.notes
                existing.save()
                existing.items.all().delete()
                SmartNCardItem.objects.bulk_create(
                    [
                        SmartNCardItem(
                            card=existing,
                            slot=it["slot"],
                            label=it.get("label", ""),
                            value=str(it.get("value", "")),
                            is_correct=bool(it.get("is_correct", False)),
                            aliases="\n".join(it.get("aliases") or []),
                            explanation=it.get("explanation", ""),
                        )
                        for it in c.get("items", [])
                    ]
                )
                updated += 1
            else:
                if dry_run:
                    self.stdout.write(f"would create {deck_id} ({c['pack']}, {status})")
                    created += 1
                    continue
                card = SmartNCard.objects.create(
                    deck_id=deck_id,
                    stem=stem,
                    pack=c["pack"],
                    source=source,
                    prompt=c["prompt"],
                    type=c["type"],
                    n=c.get("n", len(c.get("items", []))),
                    is_finnish_specific=is_finnish_specific,
                    difficulty=difficulty,
                    status=status,
                    notes="; ".join(problems) if problems else "",
                )
                SmartNCardItem.objects.bulk_create(
                    [
                        SmartNCardItem(
                            card=card,
                            slot=it["slot"],
                            label=it.get("label", ""),
                            value=str(it.get("value", "")),
                            is_correct=bool(it.get("is_correct", False)),
                            aliases="\n".join(it.get("aliases") or []),
                            explanation=it.get("explanation", ""),
                        )
                        for it in c.get("items", [])
                    ]
                )
                created += 1

        verb = "would " if dry_run else ""
        self.stdout.write(
            self.style.SUCCESS(f"{verb}sync complete: {created} created, {updated} updated, {skipped} skipped")
        )
