#!/usr/bin/env python3
"""Localize SmartN question-card content with the CT 104 local LLM.

Translates the canonical English decks (``smartn.questions.SMARTN_QUESTIONS``)
into per-language JSON catalogs under ``smartn/data/deck_i18n/<lang>.json``,
which ``smartn/deck_i18n.py`` merges into ``get_deck()`` at deal time.

Zero cloud tokens: same OpenAI-compatible endpoint and model as
``scripts/translate_with_local_llm.py`` (UI/game strings). Question cards are
translated in sequential chunks because each card carries a prompt plus up to
10 items with labels, values, and explanations. Aliases are intentionally left
untouched — they keep the original Finnish/English print forms of the physical
Smart10 cards.

Usage:
  uv run python scripts/translate_smartn_decks.py --langs pt,es
  uv run python scripts/translate_smartn_decks.py --tier major
  uv run python scripts/translate_smartn_decks.py --status
  uv run python scripts/translate_smartn_decks.py --langs es --limit 4 --dry-run
"""

import argparse
import json
import os
import sys
import time
import urllib.request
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

# All 64 non-English site locales ordered from biggest global/core languages
# to secondary regional languages and finally minor/classical languages.
TIER_MAJOR = [
    "es",
    "zh-cn",
    "hi",
    "ar",
    "pt",
    "fr",
    "ru",
    "de",
    "ja",
    "it",
    "ko",
    "bn",
    "id",
    "tr",
    "ur",
]
TIER_SECONDARY = [
    "vi",
    "pl",
    "nl",
    "fi",
    "sv",
    "zh-tw",
    "fa",
    "uk",
    "th",
    "el",
    "ta",
    "te",
    "kn",
    "gu",
    "sw",
    "ms",
    "tl",
    "ro",
    "cs",
    "hu",
    "da",
    "no",
    "iw",
    "az",
    "it-or",
]
TIER_MINOR = [
    "ca",
    "bg",
    "hr",
    "sr",
    "sk",
    "sl",
    "lt",
    "lv",
    "et",
    "sq",
    "mk",
    "be",
    "ka",
    "af",
    "eu",
    "gl",
    "is",
    "ga",
    "cy",
    "mt",
    "ht",
    "eo",
    "la",
    "yi",
]
ALL_ORDERED_LANGS = TIER_MAJOR + TIER_SECONDARY + TIER_MINOR


def resolve_langs(langs_arg: str, tier: str | None) -> list[str]:
    """Return ordered list of target locale codes based on --tier or --langs."""
    if tier:
        tier_norm = tier.strip().lower()
        if tier_norm == "major":
            return list(TIER_MAJOR)
        if tier_norm == "secondary":
            return list(TIER_SECONDARY)
        if tier_norm == "minor":
            return list(TIER_MINOR)
        return list(ALL_ORDERED_LANGS)
    raw = (langs_arg or "").strip()
    if raw.lower() == "all":
        return list(ALL_ORDERED_LANGS)
    out: list[str] = []
    for loc in raw.split(","):
        code = loc.strip()
        if code and code != "en" and code not in out:
            out.append(code)
    return out


def atomic_write_json(path: Path, data: dict) -> None:
    """Write JSON atomically via a temporary sibling file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp_path = path.with_suffix(".json.tmp")
    tmp_path.write_text(
        json.dumps(data, ensure_ascii=False, indent=1, sort_keys=True),
        encoding="utf-8",
    )
    os.replace(tmp_path, path)


def card_source(card: dict) -> dict:
    """Compact source payload for one card matching the target dict schema."""
    items_dict: dict[str, dict] = {}
    for it in card.get("items", []):
        slot_key = str(it.get("slot"))
        item_payload: dict[str, str] = {
            "label": str(it.get("label", "")),
            "value": str(it.get("value", "")),
        }
        explanation = (it.get("explanation") or "").strip()
        if explanation:
            item_payload["explanation"] = explanation
        items_dict[slot_key] = item_payload
    return {
        "prompt": str(card.get("prompt", "")),
        "items": items_dict,
    }


def build_prompt(chunk: list[dict], lang: str, lang_name: str) -> str:
    """Build strict JSON translation prompt with matching dict-keyed items."""
    source_map = {c["id"]: card_source(c) for c in chunk}
    compact = json.dumps(source_map, ensure_ascii=False, separators=(",", ":"))
    dialect_note = ""
    if lang == "it-or":
        dialect_note = (
            " Dialect note: translate naturally into Oritano (Northern Salentino dialect "
            "spoken in Oria, Brindisi, Puglia), keeping clear Italian spelling conventions.\n"
        )
    return (
        f"Translate these SmartN trivia cards from English to idiomatic {lang_name} ({lang}).\n"
        f"{dialect_note}"
        "Rules:\n"
        "1) Keep the exact JSON structure, all card IDs, and all slot keys (1..N).\n"
        "2) Keep trivia meanings, numbers, years, and rankings exact.\n"
        "3) For true/false items, translate value naturally as Yes/No in the target language.\n"
        "4) Translate prompt, label, value, and explanation (keep explanation empty if omitted).\n"
        "5) Preserve widely-known proper nouns unless the target language has a standard exonym.\n"
        "6) Return ONLY a raw JSON object.\n"
        f"{compact}"
    )


def call_local_llm(prompt: str, base_url: str, model: str, max_tokens: int, timeout: int) -> tuple[dict, float]:
    """One non-thinking JSON-mode chat completion against CT 104."""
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


def _coerce_value(val: object) -> str:
    """Coerce scalar LLM value fields into a stripped string."""
    if isinstance(val, bool):
        return "Yes" if val else "No"
    if isinstance(val, (int, float)):
        return str(val)
    if isinstance(val, str):
        return val.strip()
    return ""


def _items_by_slot(raw_items: object) -> dict[str, dict] | None:
    """Normalize dict or list-of-slot items returned by the LLM into {slot_str: dict}."""
    if isinstance(raw_items, dict):
        return {str(k): v for k, v in raw_items.items() if isinstance(v, dict)}
    if isinstance(raw_items, list):
        mapped: dict[str, dict] = {}
        for idx, item in enumerate(raw_items, 1):
            if isinstance(item, dict):
                slot_key = str(item.get("slot") if item.get("slot") is not None else idx)
                mapped[slot_key] = item
        return mapped
    return None


def validate_chunk(result: dict, chunk: list[dict]) -> dict[str, dict]:
    """Keep all fully-valid card entries; allow partial chunks to be salvaged."""
    valid: dict[str, dict] = {}
    if not isinstance(result, dict):
        return valid
    for card in chunk:
        entry = result.get(card["id"])
        if not isinstance(entry, dict):
            continue
        prompt = entry.get("prompt")
        if not isinstance(prompt, str) or not prompt.strip():
            continue
        items_map = _items_by_slot(entry.get("items"))
        if items_map is None:
            continue
        slots_ok = True
        clean_items: dict[str, dict] = {}
        for it in card.get("items", []):
            slot = str(it.get("slot"))
            override = items_map.get(slot)
            if not isinstance(override, dict):
                slots_ok = False
                break
            label = override.get("label")
            value = _coerce_value(override.get("value"))
            if not isinstance(label, str) or not label.strip():
                slots_ok = False
                break
            if not value:
                slots_ok = False
                break
            src_expl = (it.get("explanation") or "").strip()
            raw_expl = override.get("explanation")
            expl = raw_expl.strip() if isinstance(raw_expl, str) else ""
            if src_expl and not expl:
                expl = src_expl
            clean_items[slot] = {
                "label": label.strip(),
                "value": value,
                "explanation": expl,
            }
        if slots_ok and len(clean_items) == len(card.get("items", [])):
            valid[card["id"]] = {"prompt": prompt.strip(), "items": clean_items}
    return valid


def _run_batch_with_salvage(
    pending: list[dict],
    lang: str,
    lang_name: str,
    args,
    catalog: dict[str, dict],
    catalog_path: Path,
    label: str,
) -> tuple[int, list[dict], float]:
    """Translate a batch of cards, atomically persisting any partial valid subset."""
    remaining = list(pending)
    batch_translated = 0
    total_elapsed = 0.0
    for attempt in range(1, args.retries + 1):
        if not remaining:
            break
        prompt = build_prompt(remaining, lang, lang_name)
        try:
            result, elapsed = call_local_llm(prompt, args.base_url, args.model, args.max_tokens, args.timeout)
            total_elapsed += elapsed
            valid = validate_chunk(result, remaining)
            if valid:
                catalog.update(valid)
                atomic_write_json(catalog_path, catalog)
                batch_translated += len(valid)
                remaining = [c for c in remaining if c["id"] not in valid]
            if not remaining:
                print(
                    f"  [{lang}] {label} ok (+{batch_translated}, {total_elapsed:.1f}s)",
                    flush=True,
                )
                return batch_translated, [], total_elapsed
            print(
                f"  [{lang}] {label} partial ({len(valid)} valid, {len(remaining)} left), "
                f"attempt {attempt}/{args.retries}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001 — keep going, catalog stays valid
            print(f"  [{lang}] {label} failed attempt {attempt}/{args.retries}: {exc}", flush=True)
        time.sleep(2 * attempt)
    return batch_translated, remaining, total_elapsed


def translate_language(
    lang: str,
    cards: list[dict],
    args,
    catalog: dict[str, dict],
) -> tuple[int, int]:
    """Translate *cards* into *lang*; returns (translated_new, failed)."""
    lang_name = get_clean_language_name(lang) or LANGUAGE_NAMES.get(lang, lang)
    todo = [c for c in cards if c["id"] not in catalog] if not args.force else list(cards)
    if args.limit:
        todo = todo[: args.limit]
    if not todo:
        print(f"[{lang}] nothing to do ({len(catalog)}/{len(cards)} cards in catalog)", flush=True)
        return 0, 0

    chunks = [todo[i : i + args.chunk_size] for i in range(0, len(todo), args.chunk_size)]
    print(
        f"[{lang}] {lang_name}: {len(todo)} cards remaining in {len(chunks)} chunks "
        f"(chunk={args.chunk_size}, max_tokens={args.max_tokens})",
        flush=True,
    )
    if args.dry_run:
        for i, ch in enumerate(chunks, 1):
            print(f"  chunk {i}/{len(chunks)}: {', '.join(c['id'] for c in ch)}")
        return 0, 0

    translated = 0
    failed = 0
    lang_t0 = time.time()
    catalog_path = CATALOG_DIR / f"{lang}.json"
    for i, chunk in enumerate(chunks, 1):
        added, missing, _elapsed = _run_batch_with_salvage(
            chunk,
            lang,
            lang_name,
            args,
            catalog,
            catalog_path,
            label=f"chunk {i}/{len(chunks)}",
        )
        translated += added
        if missing and len(missing) > 1:
            for single in missing:
                s_added, s_missing, _ = _run_batch_with_salvage(
                    [single],
                    lang,
                    lang_name,
                    args,
                    catalog,
                    catalog_path,
                    label=f"singleton {single['id']}",
                )
                translated += s_added
                failed += len(s_missing)
        elif missing:
            failed += len(missing)
            print(f"  [{lang}] SKIPPED card(s): {', '.join(c['id'] for c in missing)}", flush=True)

        done_in_lang = translated + failed
        remaining_in_lang = max(0, len(todo) - done_in_lang)
        if translated > 0 and remaining_in_lang > 0 and i % 5 == 0:
            rate = (time.time() - lang_t0) / max(done_in_lang, 1)
            eta_min = (remaining_in_lang * rate) / 60.0
            print(
                f"  [{lang}] progress {len(catalog)}/{len(cards)} ({rate:.1f}s/card, ~{eta_min:.1f}m ETA)",
                flush=True,
            )

    return translated, failed


def print_status(cards: list[dict], target_langs: list[str] | None = None) -> None:
    """Print per-language catalog completion counts."""
    total = len(cards)
    card_ids = {c["id"] for c in cards}
    langs = target_langs or ALL_ORDERED_LANGS
    print(f"SmartN catalog coverage ({total} total cards):")
    for tier_name, tier_langs in (
        ("Major", TIER_MAJOR),
        ("Secondary", TIER_SECONDARY),
        ("Minor", TIER_MINOR),
    ):
        shown = [lc for lc in tier_langs if lc in langs]
        if not shown:
            continue
        parts: list[str] = []
        for lc in shown:
            path = CATALOG_DIR / f"{lc}.json"
            count = 0
            if path.is_file():
                try:
                    data = json.loads(path.read_text(encoding="utf-8"))
                    if isinstance(data, dict):
                        count = sum(1 for cid in card_ids if cid in data)
                except Exception:
                    count = 0
            parts.append(f"{lc}:{count}/{total}")
        print(f"  {tier_name}: " + "  ".join(parts))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--langs",
        default="pt,es,fr,it",
        help="Comma-separated target locale codes (default: pt,es,fr,it). 'all' = all 64 ordered site locales.",
    )
    ap.add_argument(
        "--tier",
        choices=["major", "secondary", "minor", "all"],
        default=None,
        help="Translate a prioritized language tier (overrides --langs).",
    )
    ap.add_argument("--packs", default=None, help="Optional comma-separated pack filter (e.g. kysymykset,geo).")
    ap.add_argument("--limit", type=int, default=0, help="Max cards per language (smoke tests).")
    ap.add_argument("--chunk-size", type=int, default=4, help="Cards per LLM call (default 4).")
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--force", action="store_true", help="Re-translate cards already in the catalog.")
    ap.add_argument("--dry-run", action="store_true", help="Print the plan without calling the LLM.")
    ap.add_argument("--status", action="store_true", help="Show per-language translation progress and exit.")
    args = ap.parse_args()

    langs = resolve_langs(args.langs, args.tier)
    packs = {p.strip() for p in args.packs.split(",")} if args.packs else None
    cards = [c for c in SMARTN_QUESTIONS if not packs or c.get("pack") in packs]
    if not cards:
        print("no cards match the pack filter", file=sys.stderr)
        return 1

    if args.status:
        print_status(cards, langs if (args.tier or args.langs != "pt,es,fr,it") else None)
        return 0

    print(f"source: {len(cards)} cards" + (f" (packs={sorted(packs)})" if packs else ""), flush=True)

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
                print(f"[{lang}] existing catalog unreadable, starting fresh", flush=True)
                catalog = {}
        ok, fail = translate_language(lang, cards, args, catalog)
        total_ok += ok
        total_fail += fail

    print(f"\ndone: {total_ok} card translations written, {total_fail} failed (catalogs in {CATALOG_DIR})")
    return 1 if total_fail and not total_ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
