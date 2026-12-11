"""Import broken SmartN cards from card_processor staging into the database.

Reads the ``_review_gated.json`` / ``_quarantine.json`` lists produced by the
card_processor ingest bridge (``scripts/ingest_to_smartn.py``), loads the
corresponding stage-2 deck JSON, and creates ``SmartNCard`` rows with
``status=broken`` so they can be fixed in the Django admin.

Final site ids are assigned per pack, continuing after the highest existing
id in the static decks and the database (``sn_<pack>_NNN+``). Re-running is
safe: cards whose stem is already in the database are skipped.

Usage:
    uv run python manage.py import_broken_cards \
        --staging ~/projects/card_processor/output/smartn_staging \
        --deck-dir ~/projects/card_processor/output/batch/deck [--dry-run]
"""

import json
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from smartn.models import DECK_ID_RE, SmartNCard
from smartn.questions import SMARTN_QUESTIONS

DEFAULT_STAGING = Path("~/projects/card_processor/output/smartn_staging").expanduser()
DEFAULT_DECK_DIR = Path("~/projects/card_processor/output/batch/deck").expanduser()


def _parse_deck_id(card_id: str) -> tuple[str, int] | None:
    """``(pack, number)`` for strict ``sn_<pack>_<num>`` ids, else None."""
    m = DECK_ID_RE.match(card_id or "")
    return (m.group(1), int(m.group(2))) if m else None


class Command(BaseCommand):
    help = "Import QA-gated and quarantined SmartN cards as editable broken drafts."

    def add_arguments(self, parser):
        parser.add_argument(
            "--staging",
            type=Path,
            default=DEFAULT_STAGING,
            help="card_processor staging dir holding _review_gated.json / _quarantine.json.",
        )
        parser.add_argument(
            "--deck-dir",
            type=Path,
            default=DEFAULT_DECK_DIR,
            help="Directory holding the stage-2 deck JSON files referenced by the lists.",
        )
        parser.add_argument(
            "--dry-run",
            action="store_true",
            help="Print what would be imported without writing.",
        )

    def handle(self, *args, **options):
        staging: Path = options["staging"]
        deck_dir: Path = options["deck_dir"]
        dry_run: bool = options["dry_run"]

        entries: list[dict[str, Any]] = []
        for name in ("_review_gated.json", "_quarantine.json"):
            path = staging / name
            if not path.exists():
                self.stderr.write(self.style.WARNING(f"missing {path}, skipping"))
                continue
            with open(path, encoding="utf-8") as f:
                entries.extend(json.load(f))
        if not entries:
            raise CommandError(f"no entries found in {staging}")

        existing_stems = set(SmartNCard.objects.values_list("stem", flat=True))

        # Highest existing id per pack: static decks + database.
        next_id: dict[str, int] = {}
        for q in SMARTN_QUESTIONS:
            parsed = _parse_deck_id(q.get("id", ""))
            if parsed:
                next_id[parsed[0]] = max(next_id.get(parsed[0], 0), parsed[1])
        for deck_id in SmartNCard.objects.values_list("deck_id", flat=True):
            parsed = _parse_deck_id(deck_id)
            if parsed:
                next_id[parsed[0]] = max(next_id.get(parsed[0], 0), parsed[1])

        imported = skipped = 0
        for entry in sorted(entries, key=lambda e: e.get("stem") or ""):
            stem = entry.get("stem")
            pack = entry.get("pack")
            if not stem:
                self.stderr.write(self.style.WARNING(f"{entry.get('file')}: no stem, skipping"))
                continue
            if not pack:
                self.stderr.write(self.style.WARNING(f"{stem}: no pack recorded, skipping (fix the pack map)"))
                continue
            if stem in existing_stems:
                self.stdout.write(f"skip {stem}: already imported")
                skipped += 1
                continue
            deck_path = deck_dir / entry.get("file", "")
            if not deck_path.exists():
                self.stderr.write(self.style.ERROR(f"{stem}: deck file missing: {deck_path}"))
                continue
            with open(deck_path, encoding="utf-8") as f:
                card_data = json.load(f)

            next_id[pack] = next_id.get(pack, 200) + 1
            deck_id = f"sn_{pack}_{next_id[pack]:03d}"

            if dry_run:
                self.stdout.write(
                    f"would import {stem} -> {deck_id} "
                    f"({entry.get('reason', '?')}, {len(card_data.get('items', []))} items)"
                )
                imported += 1
                continue

            items = card_data.get("items", [])
            card = SmartNCard.objects.create(
                stem=stem,
                deck_id=deck_id,
                pack=pack,
                prompt=card_data.get("prompt", ""),
                type=card_data.get("type", "true_false"),
                n=card_data.get("n", len(items)),
                status=SmartNCard.Status.BROKEN,
                source_reason=str(entry.get("reason", ""))[:128],
                source_notes=entry.get("summary") or "\n".join(entry.get("problems", [])),
            )
            for it in items:
                card.items.create(
                    slot=it.get("slot", 0),
                    label=it.get("label", ""),
                    value=it.get("value", ""),
                    is_correct=bool(it.get("is_correct", False)),
                    aliases="\n".join(it.get("aliases") or []),
                    explanation=it.get("explanation", ""),
                )
            imported += 1
            self.stdout.write(self.style.SUCCESS(f"imported {stem} -> {deck_id}"))

        verb = "would import" if dry_run else "imported"
        self.stdout.write(self.style.SUCCESS(f"{verb} {imported} card(s), skipped {skipped} existing"))
