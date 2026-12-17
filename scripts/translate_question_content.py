#!/usr/bin/env python3
"""Unified CT 104 Local-LLM Question-Content Translation Pipeline.

Translates party-game question/prompt/category content from English across all
64 non-English site languages, ordered strictly from biggest global languages
(Major 15) -> Secondary regional languages (25) -> Minor/classical languages
(24), running SmartN first before Rank It!, Don't Say, and Stop!.

Catalog targets (chunk-resumable, atomically persisted):
  - smartn  -> smartn/data/deck_i18n/<lang>.json
  - rankit  -> rankit/data/prompt_i18n/<lang>.json
  - dontsay -> gamerooms/data/dontsay_i18n/<lang>.json
  - stop    -> stop/data/category_i18n/<lang>.json

Usage:
  uv run python scripts/translate_question_content.py --status
  uv run python scripts/translate_question_content.py --games smartn,rankit,dontsay,stop --langs es --limit 4
  uv run python scripts/translate_question_content.py --games smartn,rankit,dontsay,stop --tier all
"""

import argparse
import json
import sys
import time
from pathlib import Path
from types import SimpleNamespace

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gamerooms.prompt_engine.deck import GOLD_PROMPTS, load_smartn_dontsay_prompts  # noqa: E402
from gamerooms.prompt_i18n import _I18N_DIR as DONTSAY_CATALOG_DIR  # noqa: E402
from rankit.prompt_i18n import _I18N_DIR as RANKIT_CATALOG_DIR  # noqa: E402
from rankit.prompts import RANKIT_PROMPTS  # noqa: E402
from scripts.translate_smartn_decks import (  # noqa: E402
    ALL_ORDERED_LANGS,
    TIER_MAJOR,
    TIER_MINOR,
    TIER_SECONDARY,
    atomic_write_json,
    call_local_llm,
    resolve_langs,
)
from scripts.translate_smartn_decks import (  # noqa: E402
    CATALOG_DIR as SMARTN_CATALOG_DIR,
)
from scripts.translate_smartn_decks import (  # noqa: E402
    translate_language as translate_smartn_language,
)
from scripts.translate_with_local_llm import (  # noqa: E402
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    LANGUAGE_NAMES,
    check_llm_health,
    get_clean_language_name,
)
from smartn.questions import SMARTN_QUESTIONS  # noqa: E402
from stop.categories import DB_CATEGORIES, WEB_PARTY_CATEGORIES  # noqa: E402
from stop.category_i18n import _I18N_DIR as STOP_CATALOG_DIR  # noqa: E402

GAME_ORDER = ("smartn", "rankit", "dontsay", "stop")


def _dialect_note(lang: str) -> str:
    if lang == "it-or":
        return (
            " Dialect note: translate naturally into Oritano (Northern Salentino dialect "
            "spoken in Oria, Brindisi, Puglia), keeping clear Italian spelling conventions.\n"
        )
    return ""


def _load_existing_catalog(path: Path, lang: str, force: bool) -> dict:
    if force or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        print(f"[{lang}] existing catalog {path.name} unreadable, starting fresh", flush=True)
        return {}


# ---------------------------------------------------------------------------
# Rank It! (200 spectrum prompts: title, low_desc, high_desc)
# ---------------------------------------------------------------------------


def _build_rankit_prompt(chunk: list[dict], lang: str, lang_name: str) -> str:
    src = {
        p["id"]: {
            "title": p.get("title", ""),
            "low_desc": p.get("low_desc", ""),
            "high_desc": p.get("high_desc", ""),
        }
        for p in chunk
    }
    compact = json.dumps(src, ensure_ascii=False, separators=(",", ":"))
    return (
        f"Translate these 'Rank It!' party game 1-to-100 spectrum prompts from English to idiomatic {lang_name} ({lang}).\n"
        f"{_dialect_note(lang)}"
        "Rules:\n"
        "1) Keep exact JSON object structure and prompt IDs.\n"
        "2) Translate title, low_desc (keeping '1 (...):'), and high_desc (keeping '100 (...):').\n"
        "3) Return ONLY a raw JSON object.\n"
        f"{compact}"
    )


def _validate_rankit_chunk(result: dict, chunk: list[dict]) -> dict[str, dict[str, str]]:
    valid: dict[str, dict[str, str]] = {}
    if not isinstance(result, dict):
        return valid
    for item in chunk:
        entry = result.get(item["id"])
        if not isinstance(entry, dict):
            continue
        title = entry.get("title")
        low_desc = entry.get("low_desc")
        high_desc = entry.get("high_desc")
        if (
            isinstance(title, str)
            and title.strip()
            and isinstance(low_desc, str)
            and low_desc.strip()
            and isinstance(high_desc, str)
            and high_desc.strip()
        ):
            valid[item["id"]] = {
                "title": title.strip(),
                "low_desc": low_desc.strip(),
                "high_desc": high_desc.strip(),
            }
    return valid


# ---------------------------------------------------------------------------
# Don't Say (~345 prompts: id -> text)
# ---------------------------------------------------------------------------


def _get_dontsay_items() -> list[dict]:
    items: list[dict] = []
    seen: set[str] = set()
    for p in list(GOLD_PROMPTS) + load_smartn_dontsay_prompts():
        pid = str(p.get("id") or "").strip()
        text = str(p.get("text") or "").strip()
        if pid and text and pid not in seen:
            seen.add(pid)
            items.append({"id": pid, "text": text})
    return items


def _build_dontsay_prompt(chunk: list[dict], lang: str, lang_name: str) -> str:
    src = {p["id"]: p["text"] for p in chunk}
    compact = json.dumps(src, ensure_ascii=False, separators=(",", ":"))
    return (
        f"Translate these 'Don't Say the Same Thing as Me' party prompts from English to idiomatic {lang_name} ({lang}).\n"
        f"{_dialect_note(lang)}"
        "Rules:\n"
        "1) Keep exact JSON keys (prompt IDs) mapped to translated prompt string values.\n"
        "2) Keep factual constraints, numbers, and years exact.\n"
        "3) Return ONLY a raw JSON object.\n"
        f"{compact}"
    )


def _validate_string_map_chunk(result: dict, chunk: list[dict]) -> dict[str, str]:
    valid: dict[str, str] = {}
    if not isinstance(result, dict):
        return valid
    for item in chunk:
        val = result.get(item["id"])
        if isinstance(val, str) and val.strip():
            valid[item["id"]] = val.strip()
    return valid


# ---------------------------------------------------------------------------
# Stop! (75 preset categories: id -> title preserving emoji)
# ---------------------------------------------------------------------------


def _get_stop_items() -> list[dict]:
    items: list[dict] = []
    seen: set[str] = set()
    for cat in list(DB_CATEGORIES) + list(WEB_PARTY_CATEGORIES):
        cid = str(cat.get("id") or "").strip()
        title = str(cat.get("title") or "").strip()
        if cid and title and cid not in seen:
            seen.add(cid)
            items.append({"id": cid, "text": title})
    return items


def _build_stop_prompt(chunk: list[dict], lang: str, lang_name: str) -> str:
    src = {c["id"]: c["text"] for c in chunk}
    compact = json.dumps(src, ensure_ascii=False, separators=(",", ":"))
    return (
        f"Translate these 'Stop!' (Scattergories) category titles from English to idiomatic {lang_name} ({lang}).\n"
        f"{_dialect_note(lang)}"
        "Rules:\n"
        "1) Keep exact JSON keys (category IDs) mapped to translated title strings.\n"
        "2) Preserve any leading emoji intact.\n"
        "3) Return ONLY a raw JSON object.\n"
        f"{compact}"
    )


# ---------------------------------------------------------------------------
# Shared resumable runner with salvage & singleton retry
# ---------------------------------------------------------------------------


def _run_generic_batch(
    pending: list[dict],
    lang: str,
    lang_name: str,
    build_fn,
    validate_fn,
    args,
    catalog: dict,
    catalog_path: Path,
    label: str,
) -> tuple[int, list[dict]]:
    remaining = list(pending)
    added_total = 0
    for attempt in range(1, args.retries + 1):
        if not remaining:
            break
        prompt = build_fn(remaining, lang, lang_name)
        try:
            result, elapsed = call_local_llm(prompt, args.base_url, args.model, args.max_tokens, args.timeout)
            valid = validate_fn(result, remaining)
            if valid:
                catalog.update(valid)
                atomic_write_json(catalog_path, catalog)
                added_total += len(valid)
                remaining = [item for item in remaining if item["id"] not in valid]
            if not remaining:
                print(f"  [{lang}] {label} ok (+{added_total}, {elapsed:.1f}s)", flush=True)
                return added_total, []
            print(
                f"  [{lang}] {label} partial ({len(valid)} valid, {len(remaining)} left), "
                f"attempt {attempt}/{args.retries}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"  [{lang}] {label} failed attempt {attempt}/{args.retries}: {exc}", flush=True)
        time.sleep(2 * attempt)
    return added_total, remaining


def translate_generic_game(
    game: str,
    items: list[dict],
    catalog_dir: Path,
    chunk_size: int,
    build_fn,
    validate_fn,
    langs: list[str],
    args,
) -> tuple[int, int]:
    total_ok = 0
    total_fail = 0
    for lang in langs:
        lang_name = get_clean_language_name(lang) or LANGUAGE_NAMES.get(lang, lang)
        catalog_path = catalog_dir / f"{lang}.json"
        catalog = _load_existing_catalog(catalog_path, lang, args.force)
        todo = list(items) if args.force else [it for it in items if it["id"] not in catalog]
        if args.limit:
            todo = todo[: args.limit]
        if not todo:
            print(f"[{game}:{lang}] nothing to do ({len(catalog)}/{len(items)} entries)", flush=True)
            continue

        chunks = [todo[i : i + chunk_size] for i in range(0, len(todo), chunk_size)]
        print(f"[{game}:{lang}] {lang_name}: {len(todo)} items in {len(chunks)} chunks", flush=True)
        if args.dry_run:
            continue

        for idx, chunk in enumerate(chunks, 1):
            added, missing = _run_generic_batch(
                chunk,
                lang,
                lang_name,
                build_fn,
                validate_fn,
                args,
                catalog,
                catalog_path,
                label=f"{game} chunk {idx}/{len(chunks)}",
            )
            total_ok += added
            if missing and len(missing) > 1:
                for single in missing:
                    s_added, s_missing = _run_generic_batch(
                        [single],
                        lang,
                        lang_name,
                        build_fn,
                        validate_fn,
                        args,
                        catalog,
                        catalog_path,
                        label=f"{game} singleton {single['id']}",
                    )
                    total_ok += s_added
                    total_fail += len(s_missing)
            elif missing:
                total_fail += len(missing)
                print(f"  [{game}:{lang}] SKIPPED: {', '.join(m['id'] for m in missing)}", flush=True)
    return total_ok, total_fail


def _catalog_count(path: Path, valid_ids: set[str]) -> int:
    if not path.is_file():
        return 0
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            return sum(1 for k in valid_ids if k in data)
    except (OSError, json.JSONDecodeError):
        pass
    return 0


def print_status(langs: list[str], selected_games: list[str]) -> None:
    smartn_ids = {c["id"] for c in SMARTN_QUESTIONS}
    rankit_ids = {p["id"] for p in RANKIT_PROMPTS}
    dontsay_ids = {p["id"] for p in _get_dontsay_items()}
    stop_ids = {c["id"] for c in _get_stop_items()}

    specs = {
        "smartn": (SMARTN_CATALOG_DIR, smartn_ids),
        "rankit": (RANKIT_CATALOG_DIR, rankit_ids),
        "dontsay": (DONTSAY_CATALOG_DIR, dontsay_ids),
        "stop": (STOP_CATALOG_DIR, stop_ids),
    }

    print(
        f"Question content translation coverage (SmartN={len(smartn_ids)}, "
        f"RankIt={len(rankit_ids)}, DontSay={len(dontsay_ids)}, Stop={len(stop_ids)}):"
    )
    for tier_name, tier_langs in (
        ("Tier 1 Major (15)", TIER_MAJOR),
        ("Tier 2 Secondary (25)", TIER_SECONDARY),
        ("Tier 3 Minor (24)", TIER_MINOR),
    ):
        shown = [lc for lc in tier_langs if lc in langs]
        if not shown:
            continue
        print(f"\n[{tier_name}]")
        for lc in shown:
            cols = []
            for g in selected_games:
                cdir, ids = specs[g]
                cnt = _catalog_count(cdir / f"{lc}.json", ids)
                cols.append(f"{g}:{cnt}/{len(ids)}")
            print(f"  {lc:<6}  " + "  |  ".join(cols))


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument(
        "--games",
        default="smartn,rankit,dontsay,stop",
        help="Comma-separated games in execution order (default: smartn,rankit,dontsay,stop).",
    )
    ap.add_argument(
        "--tier",
        choices=["major", "secondary", "minor", "all"],
        default="all",
        help="Ordered tier to translate when --langs is not specified (default: all).",
    )
    ap.add_argument(
        "--langs",
        default="",
        help="Optional comma-separated locale override (e.g. es,pt,fr).",
    )
    ap.add_argument("--limit", type=int, default=0, help="Max items per game/language (smoke tests).")
    ap.add_argument("--chunk-size-smartn", type=int, default=4)
    ap.add_argument("--max-tokens", type=int, default=8192)
    ap.add_argument("--timeout", type=int, default=300)
    ap.add_argument("--retries", type=int, default=2)
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--force", action="store_true")
    ap.add_argument("--dry-run", action="store_true")
    ap.add_argument("--status", action="store_true")
    args = ap.parse_args()

    selected_games = [g.strip().lower() for g in args.games.split(",") if g.strip()]
    invalid_games = [g for g in selected_games if g not in GAME_ORDER]
    if invalid_games:
        print(f"Unsupported games: {invalid_games}; valid={GAME_ORDER}", file=sys.stderr)
        return 1

    langs = resolve_langs(args.langs, None if args.langs.strip() else args.tier)
    if not langs:
        langs = list(ALL_ORDERED_LANGS)

    if args.status:
        print_status(langs, selected_games)
        return 0

    print(
        f"Plan: games={selected_games}, langs={len(langs)} "
        f"(first={langs[:5]}...), model={args.model} @ {args.base_url}",
        flush=True,
    )

    if not args.dry_run:
        try:
            check_llm_health(args.base_url, args.model)
        except RuntimeError as exc:
            print(exc, file=sys.stderr)
            return 1

    grand_ok = 0
    grand_fail = 0
    for game in selected_games:
        print(f"\n=== Translating {game.upper()} across {len(langs)} languages ===", flush=True)
        if game == "smartn":
            smartn_args = SimpleNamespace(
                chunk_size=args.chunk_size_smartn,
                max_tokens=args.max_tokens,
                timeout=args.timeout,
                retries=args.retries,
                base_url=args.base_url,
                model=args.model,
                force=args.force,
                dry_run=args.dry_run,
                limit=args.limit,
            )
            for lang in langs:
                catalog = _load_existing_catalog(SMARTN_CATALOG_DIR / f"{lang}.json", lang, args.force)
                ok, fail = translate_smartn_language(lang, list(SMARTN_QUESTIONS), smartn_args, catalog)
                grand_ok += ok
                grand_fail += fail
        elif game == "rankit":
            ok, fail = translate_generic_game(
                "rankit",
                list(RANKIT_PROMPTS),
                RANKIT_CATALOG_DIR,
                20,
                _build_rankit_prompt,
                _validate_rankit_chunk,
                langs,
                args,
            )
            grand_ok += ok
            grand_fail += fail
        elif game == "dontsay":
            ok, fail = translate_generic_game(
                "dontsay",
                _get_dontsay_items(),
                DONTSAY_CATALOG_DIR,
                30,
                _build_dontsay_prompt,
                _validate_string_map_chunk,
                langs,
                args,
            )
            grand_ok += ok
            grand_fail += fail
        elif game == "stop":
            ok, fail = translate_generic_game(
                "stop",
                _get_stop_items(),
                STOP_CATALOG_DIR,
                25,
                _build_stop_prompt,
                _validate_string_map_chunk,
                langs,
                args,
            )
            grand_ok += ok
            grand_fail += fail

    print(f"\nALL DONE: {grand_ok} translated entries written, {grand_fail} failed.", flush=True)
    return 1 if grand_fail and not grand_ok else 0


if __name__ == "__main__":
    raise SystemExit(main())
