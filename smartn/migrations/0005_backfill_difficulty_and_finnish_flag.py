"""Backfill is_finnish_specific and difficulty from canonical deck JSON files."""

import json
from pathlib import Path

from django.db import migrations

DECKS_DIR = Path(__file__).resolve().parents[1] / "data" / "decks"


def backfill_classification(apps, schema_editor):
    SmartNCard = apps.get_model("smartn", "SmartNCard")
    if not DECKS_DIR.is_dir():
        return

    meta_by_id: dict[str, tuple[bool, str]] = {}
    for path in sorted(DECKS_DIR.glob("*.json")):
        for c in json.loads(path.read_text(encoding="utf-8")):
            meta_by_id[c["id"]] = (
                bool(c.get("is_finnish_specific", False)),
                str(c.get("difficulty") or "medium"),
            )

    to_update = []
    for card in SmartNCard.objects.all():
        entry = meta_by_id.get(card.deck_id)
        if not entry:
            continue
        fi_flag, diff = entry
        if card.is_finnish_specific != fi_flag or card.difficulty != diff:
            card.is_finnish_specific = fi_flag
            card.difficulty = diff
            to_update.append(card)

    if to_update:
        SmartNCard.objects.bulk_update(to_update, ["is_finnish_specific", "difficulty"], batch_size=500)


def reset_classification(apps, schema_editor):
    SmartNCard = apps.get_model("smartn", "SmartNCard")
    SmartNCard.objects.filter(source__in=["curated", "digitized"]).update(
        is_finnish_specific=False,
        difficulty="medium",
    )


class Migration(migrations.Migration):

    dependencies = [
        ("smartn", "0004_card_difficulty_and_finnish_flag"),
    ]

    operations = [
        migrations.RunPython(backfill_classification, reset_classification),
    ]
