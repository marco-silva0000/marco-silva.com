#!/usr/bin/env python3
"""Localize SmartN question-card content with the CT 104 local LLM.

Translates the canonical English decks (``smartn.questions.SMARTN_QUESTIONS``)
into per-language JSON catalogs under ``smartn/data/deck_i18n/<lang>.json``,
which ``smartn/deck_i18n.py`` merges into ``get_deck()`` at deal time.

Zero cloud tokens: same OpenAI-compatible endpoint and model as
``scripts/translate_with_local_llm.py`` (UI/game strings). Question cards are
translated in chunks because each card carries a prompt plus 10 items with
labels, values, and explanations. Aliases are intentionally left untouched —
they keep the original Finnish/English print forms of the physical Smart10
cards.

Usage:
  uv run python scripts/translate_smartn_decks.py --langs pt,es
  uv run python scripts/translate_smartn_decks.py --langs pt --packs kysymykset
  uv run python scripts/translate_smartn_decks.py --langs pt --limit 2 --dry-run
"""

import argparse
import json
import sys
import time
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.translate_with_local_llm import (  # noqa: E402
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    LANGUAGE_NAMES,
    check_llm_health,
    get_clean_language_name,
    strip_json_fence,
)
from smartn.questions import SMARTN_QUESTIONS  # noqa: E402

CATALOG_DIR = PROJECT_ROOT / "smartn" / "data" / "deck_i18n"


def card_source(card: dict) -> dict:
    """Compact source payload for one card (what gets translated)."""
    return {
        "prompt": card.get("prompt", ""),
        "items": [
            {
                "slot": it.get("slot"),
                "label": it.get("label", ""),
                "value": it.get("value", ""),
                "explanation": it.get("explanation", ""),
            }
            for it in card.get("items", [])
        ],
    }


def build_prompt(chunk: list[dict], lang: str, lang_name: str) -> str:
    source_map = {c["id"]: card_source(c) for c in chunk}
    compact = json.dumps(source_map, ensure_ascii=False, separators=(",", ":"))
    return (
        f"Translate SmartN trivia question cards from English into idiomatic "
        f"{lang_name} ({lang}). Each card has a quiz prompt and 10 answer items "
        f"(label, value, explanation).\n"
        "Rules:\n"
        "1) Keep the quiz meaning exact — these are factual trivia questions.\n"
        "2) Translate proper nouns only when the target language convention "
        "requires it; otherwise keep widely-known names as-is.\n"
        "3) Never change numbers, years, or rankings.\n"
        "4) Keep EVERY item: same slots 1..N, same count; empty explanation "
        "stays empty.\n"
        "5) For true/false items, value must be the natural word for Yes/No in "
        "the target language.\n"
        '6) Return ONLY a raw JSON object: {"<card_id>": {"prompt": "...", '
        '"items": {"<slot>": {"label": "...", "value": "...", "explanation": '
        '"..."}}}} covering every input card id.\n'
        f"Input JSON:\n{compact}"
    )


def call_local_llm(prompt: str, base_url: str, model: str, max_tokens: int, timeout: int) -> tuple[dict, float]:
    """One non-thinking JSON-mode chat completion against CT 104."""
    import urllib.request

    url = f"{base_url.rstrip('/')}/chat/completions"
    body = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You are a precise software localization engine. Reply ONLY with a valid JSON object.",
            },
            {"role": "user", "content": prompt},
        ],
        "temperature": 0.1,
        "max_tokens": max_tokens,
        "reasoning_effort": "none",
        "response_format": {"type": "json_object"},
    }
    req = urllib.request.Request(
        url,
        data=json.dumps(body, ensure_ascii=False).encode("utf-8"),
        headers={"Content-Type": "application/json"},
    )
    t0 = time.time()
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    elapsed = time.time() - t0
    return strip_json_fence(data["choices"][0]["message"]["content"]), elapsed


def validate_chunk(result: dict, chunk: list[dict]) -> dict[str, dict]:
    """Keep only fully-valid card entries; drop partials (retried on rerun)."""
    valid: dict[str, dict] = {}
    for card in chunk:
        entry = result.get(card["id"])
        if not isinstance(entry, dict):
            continue
        prompt = entry.get("prompt")
        items = entry.get("items")
        if not isinstance(prompt, str) or not prompt.strip() or not isinstance(items, dict):
            continue
        slots_ok = True
        clean_items: dict[str, dict] = {}
        for it in card.get("items", []):
            slot = str(it.get("slot"))
            override = items.get(slot)
            if not isinstance(override, dict):
                slots_ok = False
                break
            label = override.get("label")
            value = override.get("value")
            if not isinstance(label, str) or not label.strip():
                slots_ok = False
                break
            if not isinstance(value, str) or not value.strip():
                slots_ok = False
                break
            clean_items[slot] = {
                "label": label.strip(),
                "value": value.strip(),
                "explanation": (override.get("explanation") or "").strip(),
            }
        if slots_ok and len(clean_items) == len(card.get("items", [])):
            valid[card["id"]] = {"prompt": prompt.strip(), "items": clean_items}
    return valid


def translate_language(
    lang: str,
    cards: list[dict],
    args,
    catalog: dict[str, dict],
) -> tuple[int, int]:
    """Translate *cards* into *lang*; returns (translated_new, failed)."""
    lang_name = get_clean_language_name(lang) or LANGUAGE_NAMES.get(lang, lang)
    todo = [c for c in cards if c["id"] not in catalog] if not args.force else cards
    if args.limit:
        todo = todo[: args.limit]
    if not todo:
        print(f"[{lang}] nothing to do ({len(cards)} cards already in catalog)")
        return 0, 0

    chunks = [todo[i : i + args.chunk_size] for i in range(0, len(todo), args.chunk_size)]
    print(
        f"[{lang}] {lang_name}: {len(todo)} cards in {len(chunks)} chunks "
        f"(chunk={args.chunk_size}, max_tokens={args.max_tokens})"
    )
    if args.dry_run:
        for i, ch in enumerate(chunks, 1):
            print(f"  chunk {i}/{len(chunks)}: {', '.join(c['id'] for c in ch)}")
        return 0, 0

    translated = 0
    failed = 0
    catalog_path = CATALOG_DIR / f"{lang}.json"
    for i, chunk in enumerate(chunks, 1):
        prompt = build_prompt(chunk, lang, lang_name)
        entry_ok = False
        for attempt in range(1, args.retries + 1):
            try:
                result, elapsed = call_local_llm(prompt, args.base_url, args.model, args.max_tokens, args.timeout)
                valid = validate_chunk(result, chunk)
                if len(valid) == len(chunk):
                    catalog.update(valid)
                    translated += len(valid)
                    entry_ok = True
                    print(
                        f"  [{lang}] chunk {i}/{len(chunks)} ok "
                        f"({len(valid)} cards, {elapsed:.1f}s, total {translated})"
                    )
                    break
                print(
                    f"  [{lang}] chunk {i}/{len(chunks)} partial "
                    f"({len(valid)}/{len(chunk)} valid), attempt {attempt}/{args.retries}"
                )
            except Exception as exc:  # noqa: BLE001 — keep going, catalog stays valid
                print(f"  [{lang}] chunk {i}/{len(chunks)} failed attempt {attempt}/{args.retries}: {exc}")
            time.sleep(2 * attempt)
        if not entry_ok:
            failed += len(chunk)
            print(f"  [{lang}] chunk {i}/{len(chunks)} SKIPPED after retries")
        # Persist progress after every chunk so reruns resume cleanly.
        CATALOG_DIR.mkdir(parents=True, exist_ok=True)
        catalog_path.write_text(
            json.dumps(catalog, ensure_ascii=False, indent=1, sort_keys=True),
            encoding="utf-8",
        )
    return translated, failed


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--langs",
        default="pt,es,fr,it",
        help="Comma-separated target locale codes (default: pt,es,fr,it). 'all' = every locale with a UI catalog.",
    )
    ap.add_argument("--packs", default=None, help="Optional comma-separated pack filter (e.g. kysymykset,geo).")
    ap.add_argument("--limit", type=int, default=0, help="Max cards per language (smoke tests).")
    ap.add_argument("--chunk-size", type=int, default=5, help="Cards per LLM call (default 5).")
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--force", action="store_true", help="Re-translate cards already in the catalog.")
    ap.add_argument("--dry-run", action="store_true", help="Print the plan without calling the LLM.")
    args = ap.parse_args()

    if args.langs.strip().lower() == "all":
        ui_locales = sorted(
            p.name for p in (PROJECT_ROOT / "locale").iterdir() if (p / "LC_MESSAGES" / "django.po").is_file()
        )
        langs = [loc for loc in ui_locales if loc != "en"]
    else:
        langs = [loc.strip() for loc in args.langs.split(",") if loc.strip()]

    packs = {p.strip() for p in args.packs.split(",")} if args.packs else None
    cards = [c for c in SMARTN_QUESTIONS if not packs or c.get("pack") in packs]
    if not cards:
        print("no cards match the pack filter", file=sys.stderr)
        return 1
    print(f"source: {len(cards)} cards" + (f" (packs={sorted(packs)})" if packs else ""))

    if not args.dry_run:
        try:
            check_llm_health(args.base_url, args.model)
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 1

    total_ok = total_fail = 0
    for lang in langs:
        catalog_path = CATALOG_DIR / f"{lang}.json"
        catalog: dict[str, dict] = {}
        if catalog_path.is_file() and not args.force:
            try:
                catalog = json.loads(catalog_path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                print(f"[{lang}] existing catalog unreadable, starting fresh")
                catalog = {}
        ok, fail = translate_language(lang, cards, args, catalog)
        total_ok += ok
        total_fail += fail

    print(f"\ndone: {total_ok} card translations written, {total_fail} failed (catalogs in {CATALOG_DIR})")
    return 1 if total_fail and not total_ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
