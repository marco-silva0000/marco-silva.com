"""Import broken SmartN cards from card_processor staging into the database.

Reads the ``_review_gated.json`` / ``_quarantine.json`` lists produced by the
card_processor ingest bridge (``scripts/ingest_to_smartn.py``), loads the
corresponding stage-2 deck JSON, and creates ``SmartNCard`` rows with
``status=broken`` so they can be fixed in the Django admin.

Final site ids are assigned per pack, continuing after the highest existing
id in the static decks and the database (``sn_<pack>_NNN+``). Re-running is
safe: cards whose stem is already in the database are skipped.

``--update-manifest`` switches to update mode for cards the pipeline
regenerated (card_processor ``scripts/rerun_broken_stage2.py``): the deck
content of every stem listed in the manifest overwrites the database row,
and the card becomes ``fixed`` only when the QA gate passed *and* the
result is structurally clean — otherwise it stays ``broken`` for the admin.
Operator-fixed cards are never overwritten unless ``--force``.

Usage:
    uv run python manage.py import_broken_cards \
        --staging ~/projects/card_processor/output/smartn_staging \
        --deck-dir ~/projects/card_processor/output/batch/deck [--dry-run]

    uv run python manage.py import_broken_cards \
        --update-manifest ~/projects/card_processor/output/smartn_staging/_regenerated.json \
        --update-deck-dir ~/projects/card_processor/output/batch/deck_v2 [--dry-run]
"""

import json
from pathlib import Path
from typing import Any

from django.core.management.base import BaseCommand, CommandError

from smartn.models import DECK_ID_RE, SmartNCard, structural_problems
from smartn.questions import SMARTN_QUESTIONS

DEFAULT_STAGING = Path("~/projects/card_processor/output/smartn_staging").expanduser()
DEFAULT_DECK_DIR = Path("~/projects/card_processor/output/batch/deck").expanduser()
DEFAULT_UPDATE_DECK_DIR = Path("~/projects/card_processor/output/batch/deck_v2").expanduser()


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
        parser.add_argument(
            "--update-manifest",
            type=Path,
            default=None,
            help="Regenerated-cards manifest from card_processor; update existing rows instead of importing new ones.",
        )
        parser.add_argument(
            "--update-deck-dir",
            type=Path,
            default=DEFAULT_UPDATE_DECK_DIR,
            help="Directory holding the regenerated deck JSON files (manifest 'file' names).",
        )
        parser.add_argument(
            "--force",
            action="store_true",
            help="Update mode: also overwrite operator-fixed cards.",
        )

    def handle(self, *args, **options):
        if options["update_manifest"]:
            return self._update(options)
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

    def _update(self, options):
        """Overwrite existing broken cards from a regenerated-cards manifest.

        The deck JSON of each manifest entry replaces the row's content; the
        card is promoted to ``fixed`` only when the stage-2.5 QA gate passed
        and the saved row is structurally clean. Operator-fixed cards are
        left alone unless ``--force``.
        """
        manifest_path: Path = options["update_manifest"]
        deck_dir: Path = options["update_deck_dir"]
        dry_run: bool = options["dry_run"]
        force: bool = options["force"]

        if not manifest_path.exists():
            raise CommandError(f"manifest not found: {manifest_path}")
        with open(manifest_path, encoding="utf-8") as f:
            entries: list[dict[str, Any]] = json.load(f)
        if not entries:
            raise CommandError(f"empty manifest: {manifest_path}")

        updated = made_fixed = kept_broken = skipped = 0
        for entry in sorted(entries, key=lambda e: e.get("stem") or ""):
            stem = entry.get("stem")
            if not stem:
                self.stderr.write(self.style.WARNING(f"{entry.get('file')}: no stem, skipping"))
                continue
            card = SmartNCard.objects.filter(stem=stem).first()
            if card is None:
                self.stderr.write(self.style.WARNING(f"{stem}: not in the database, skipping"))
                skipped += 1
                continue
            if card.status == SmartNCard.Status.FIXED and not force:
                self.stdout.write(f"skip {stem}: operator-fixed (use --force to overwrite)")
                skipped += 1
                continue
            deck_path = deck_dir / entry.get("file", "")
            if not deck_path.exists():
                self.stderr.write(self.style.ERROR(f"{stem}: deck file missing: {deck_path}"))
                continue
            with open(deck_path, encoding="utf-8") as f:
                card_data = json.load(f)

            problems = structural_problems(card)
            qa_ok = bool(entry.get("qa_ok"))
            status = SmartNCard.Status.FIXED if (qa_ok and not problems) else SmartNCard.Status.BROKEN
            if dry_run:
                verb = "would fix" if status == SmartNCard.Status.FIXED else "would keep broken"
                self.stdout.write(
                    f"{verb} {stem} [{card_data.get('type', '?')}, "
                    f"{len(card_data.get('items', []))} items] qa_ok={qa_ok}"
                )
                updated += 1
                if status == SmartNCard.Status.FIXED:
                    made_fixed += 1
                else:
                    kept_broken += 1
                continue

            card.prompt = card_data.get("prompt", "")
            card.type = card_data.get("type", "true_false")
            card.n = card_data.get("n", len(card_data.get("items", [])))
            card.source_notes = str(entry.get("summary", ""))[:2000]
            card.save()
            card.items.all().delete()
            for it in card_data.get("items", []):
                card.items.create(
                    slot=it.get("slot", 0),
                    label=it.get("label", ""),
                    value=it.get("value", ""),
                    is_correct=bool(it.get("is_correct", False)),
                    aliases="\n".join(it.get("aliases") or []),
                    explanation=it.get("explanation", ""),
                )
            # Re-check after the items are in place: slots/values come from
            # the deck, so the structural verdict can only change now.
            problems = structural_problems(card)
            status = SmartNCard.Status.FIXED if (qa_ok and not problems) else SmartNCard.Status.BROKEN
            if card.status != status:
                card.status = status
                card.save(update_fields=["status", "updated_at"])
            updated += 1
            if status == SmartNCard.Status.FIXED:
                made_fixed += 1
                self.stdout.write(self.style.SUCCESS(f"updated+fixed {stem} -> {card.deck_id}"))
            else:
                kept_broken += 1
                note = "; ".join(problems) or "QA gate failed"
                self.stdout.write(self.style.WARNING(f"updated, still broken {stem}: {note}"))

        verb = "would update" if dry_run else "updated"
        self.stdout.write(
            self.style.SUCCESS(
                f"{verb} {updated} card(s), {made_fixed} fixed, {kept_broken} still broken, {skipped} skipped"
            )
        )
