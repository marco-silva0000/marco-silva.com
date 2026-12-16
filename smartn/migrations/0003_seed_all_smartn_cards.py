"""Seed all canonical curated + digitized SmartN cards into SmartNCard."""

import json
from pathlib import Path

from django.db import migrations, models

DECKS_DIR = Path(__file__).resolve().parents[1] / "data" / "decks"


def seed_all_cards(apps, schema_editor):
    SmartNCard = apps.get_model("smartn", "SmartNCard")
    SmartNCardItem = apps.get_model("smartn", "SmartNCardItem")

    # Clean reset of legacy v186-v188 broken/auto-fixed digitized rows.
    SmartNCard.objects.filter(
        models.Q(status__in=["broken", "fixed"]) | models.Q(stem__startswith="IMG_")
    ).delete()

    if not DECKS_DIR.is_dir():
        return

    raw_cards = []
    for path in sorted(DECKS_DIR.glob("*.json")):
        raw_cards.extend(json.loads(path.read_text(encoding="utf-8")))

    existing_ids = set(SmartNCard.objects.values_list("deck_id", flat=True))
    to_create = []
    for c in raw_cards:
        if c["id"] in existing_ids:
            continue
        stem = (c.get("stem") or "").strip() or None
        source = c.get("source") or ("digitized" if stem else "curated")
        to_create.append(
            SmartNCard(
                stem=stem,
                deck_id=c["id"],
                pack=c["pack"],
                source=source,
                prompt=c["prompt"],
                type=c["type"],
                n=c.get("n", len(c.get("items", []))),
                status="published",
                notes="",
            )
        )

    if to_create:
        SmartNCard.objects.bulk_create(to_create, batch_size=500)

    pk_by_deck_id = dict(SmartNCard.objects.values_list("deck_id", "pk"))
    created_ids = {c.deck_id for c in to_create}
    item_objs = []
    for c in raw_cards:
        if c["id"] not in created_ids:
            continue
        card_pk = pk_by_deck_id[c["id"]]
        for it in c.get("items", []):
            item_objs.append(
                SmartNCardItem(
                    card_id=card_pk,
                    slot=it["slot"],
                    label=it.get("label", ""),
                    value=str(it.get("value", "")),
                    is_correct=bool(it.get("is_correct", False)),
                    aliases="\n".join(it.get("aliases") or []),
                    explanation=it.get("explanation", ""),
                )
            )
    if item_objs:
        SmartNCardItem.objects.bulk_create(item_objs, batch_size=1000)


def unseed_cards(apps, schema_editor):
    SmartNCard = apps.get_model("smartn", "SmartNCard")
    SmartNCard.objects.filter(source__in=["curated", "digitized"]).delete()


class Migration(migrations.Migration):

    dependencies = [
        ("smartn", "0002_unified_card_catalog"),
    ]

    operations = [
        migrations.RunPython(seed_all_cards, unseed_cards),
    ]
