#!/usr/bin/env python3
"""Zero-Cloud-Token Localization Pipeline powered by CT 104 Local LLM (`qwen4:35b`).

Targets the OpenAI-compatible inference endpoint on CT 104 (`http://192.168.1.104:11434/v1`)
using only the Python standard library and `scripts.translations_tool` so full catalog
localization across all 65 site languages consumes zero cloud LLM tokens or quotas.
"""

import argparse
import csv
import json
import os
import re
import sys
import time
import urllib.error
import urllib.request
from collections import Counter
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.translations_tool import (  # noqa: E402
    LANGUAGE_NAMES,
    LANGUAGES,
    LOCALE_DIR,
    cmd_export_csv,
    extract_translatable_strings,
    get_locale_dir,
    is_entry_untranslated,
    load_all_catalogs,
    load_cognates,
    parse_po_file,
    prefill_catalogs_locally,
    save_cognates,
    write_po_file,
)

DEFAULT_BASE_URL = os.environ.get("LOCAL_LLM_URL", "http://192.168.1.104:11434/v1")
DEFAULT_MODEL = os.environ.get("LOCAL_LLM_MODEL", "qwen4:35b")

TIER_CORE_LANGS = [
    "it-or",
    "pt",
    "es",
    "it",
    "fr",
    "de",
    "el",
    "ru",
    "hi",
    "kn",
    "ar",
    "fa",
    "ur",
]
TIER_PRIORITY_LANGS = TIER_CORE_LANGS + [
    "pl",
    "fi",
    "sv",
    "sw",
    "az",
    "nl",
    "ja",
    "ko",
    "zh-cn",
    "zh-tw",
]
LANG_ALIASES = {"fn": "fi", "oritano": "it-or", "it_or": "it-or", "or": "it-or"}

_PLACEHOLDER_RE = re.compile(r"%\([^)]+\)[sdif]|%[sdif]|\{\{[^}]+\}\}|\{[a-zA-Z0-9_]+\}")


def get_clean_language_name(code: str) -> str:
    """Return clean human-readable language name without flag emoji."""
    if code == "it-or":
        return "Oritano (Northern Salentino dialect of Oria, Brindisi, Puglia, Southern Italy)"
    raw = LANGUAGE_NAMES.get(code, code.upper())
    parts = raw.split(" ", 1)
    return parts[1] if len(parts) > 1 else raw


def normalize_lang_list(langs: list[str] | None) -> list[str] | None:
    """Normalize CLI language arguments and expand convenience aliases."""
    if not langs:
        return None
    result: list[str] = []
    for raw in langs:
        low = raw.lower().strip()
        code = LANG_ALIASES.get(low, low)
        if code not in result:
            result.append(code)
    return result


def resolve_target_langs(avail_langs: list[str], target_langs: list[str] | None, tier: str) -> list[str]:
    """Select target languages filtered by explicit --lang or requested --tier."""
    if target_langs:
        return [code for code in target_langs if code in avail_langs]
    if tier == "core":
        return [code for code in TIER_CORE_LANGS if code in avail_langs]
    if tier == "priority":
        return [code for code in TIER_PRIORITY_LANGS if code in avail_langs]
    priority_first = [code for code in TIER_PRIORITY_LANGS if code in avail_langs]
    remaining = [code for code in avail_langs if code not in priority_first]
    return priority_first + remaining


def extract_placeholders(text: str) -> Counter[str]:
    """Extract format tokens from a string to validate placeholder preservation."""
    return Counter(_PLACEHOLDER_RE.findall(text or ""))


def placeholders_valid(source: str, candidate: str) -> bool:
    """Verify candidate translation preserves all format placeholders from source."""
    expected = extract_placeholders(source)
    if not expected:
        return True
    actual = extract_placeholders(candidate)
    return expected == actual


def strip_json_fence(raw: str) -> dict:
    """Parse JSON object from LLM completion output, stripping any stray markdown fences."""
    clean = (raw or "").strip()
    fence_match = re.search(r"```(?:json)?\s*(\{[\s\S]*\})\s*```", clean)
    if fence_match:
        clean = fence_match.group(1)
    try:
        data = json.loads(clean)
        if isinstance(data, dict):
            return data
    except Exception:
        pass
    start = clean.find("{")
    end = clean.rfind("}")
    if start != -1 and end > start:
        data = json.loads(clean[start : end + 1])
        if isinstance(data, dict):
            return data
    raise ValueError(f"Invalid JSON object in LLM response: {clean[:200]}")


def check_llm_health(base_url: str, model: str, timeout: int = 10) -> list[str]:
    """Verify local OpenAI-compatible endpoint is reachable via GET /models."""
    url = f"{base_url.rstrip('/')}/models"
    req = urllib.request.Request(url, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.URLError as exc:
        raise RuntimeError(f"Local LLM endpoint unreachable at {url}: {exc}") from exc
    except Exception as exc:
        raise RuntimeError(f"Failed probing {url}: {exc}") from exc

    model_ids = [str(item.get("id", "")) for item in payload.get("data", []) if isinstance(item, dict)]
    if model_ids and model not in model_ids:
        print(f"⚠️  Warning: requested model '{model}' not listed in /models ({model_ids}); attempting anyway.")
    return model_ids


def build_prompt(items: list[dict[str, str]], lang_specs: list[tuple[str, str]]) -> str:
    """Build compact translation prompt targeting one or more languages."""
    source_map = {item["id"]: item["source"] for item in items}
    compact_json = json.dumps(source_map, ensure_ascii=False, separators=(",", ":"))
    if len(lang_specs) == 1:
        code, name = lang_specs[0]
        return (
            f"Translate all UI/game strings (portfolio, blog, photo gallery, Lupus/Werewolf, Codenames, "
            f"Word Impostor, Emojinary, Stop!, Don't Say, Rank It!, SmartN, Secret Santa) from English into "
            f"idiomatic {name} ({code}).\n"
            "Rules:\n"
            "1) Preserve placeholders EXACTLY as written: %s, %(name)s, {{var}}, {var}.\n"
            "2) Preserve HTML tags, emojis, and game/brand names cleanly.\n"
            "3) Return ONLY a raw JSON object mapping each numeric id string to the translated string.\n"
            f"Input JSON:\n{compact_json}"
        )

    langs_desc = ", ".join(f"{code}={name}" for code, name in lang_specs)
    sample_lang = lang_specs[0][0]
    return (
        f"Translate all UI/game strings (portfolio, blog, photo gallery, Lupus/Werewolf, Codenames, "
        f"Word Impostor, Emojinary, Stop!, Don't Say, Rank It!, SmartN, Secret Santa) from English into ALL of: "
        f"{langs_desc}.\n"
        "Rules:\n"
        "1) Preserve placeholders EXACTLY as written: %s, %(name)s, {{var}}, {var}.\n"
        "2) Preserve HTML tags, emojis, and game/brand names cleanly.\n"
        f'3) Return ONLY a raw nested JSON object {{"<id>":{{"<lang>":"<text>"}}}} (example: {{"0":{{"{sample_lang}":"..."}}}}).\n'
        f"Input JSON:\n{compact_json}"
    )


def call_local_llm(
    prompt: str,
    base_url: str,
    model: str,
    max_tokens: int,
    timeout: int,
) -> tuple[dict, float]:
    """Execute one non-thinking JSON-mode chat completion call against CT 104."""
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
    content = data["choices"][0]["message"]["content"]
    return strip_json_fence(content), elapsed


def sync_csv_to_po(lang: str, rows: list[dict[str, str]]) -> None:
    """Synchronize translated CSV cells into django.po, compiled .mo, and per-lang CSV if present."""
    po_path = get_locale_dir(lang) / "LC_MESSAGES" / "django.po"
    catalog = parse_po_file(po_path)
    updated = False
    for row in rows:
        msgid = (row.get("msgid") or "").strip()
        val = (row.get(lang) or "").strip()
        if msgid and val and catalog.get(msgid) != val:
            catalog[msgid] = val
            updated = True
    if updated:
        write_po_file(lang, catalog, po_path)

    per_lang_csv = LOCALE_DIR / f"translations_{lang}.csv"
    if per_lang_csv.exists():
        with open(per_lang_csv, "w", encoding="utf-8-sig", newline="") as f:
            writer = csv.DictWriter(f, fieldnames=["msgid", "context", "en", lang])
            writer.writeheader()
            for row in rows:
                writer.writerow(
                    {
                        "msgid": row.get("msgid", ""),
                        "context": row.get("context", ""),
                        "en": row.get("en", ""),
                        lang: row.get(lang, ""),
                    }
                )


def _persist_progress(
    csv_path: Path,
    fieldnames: list[str],
    rows: list[dict[str, str]],
    slice_langs: list[str],
    cognates: dict[str, set[str]],
    cognates_dirty: bool,
    sync_po: bool,
) -> bool:
    """Persist updated CSV, cognates JSON, and .po/.mo files immediately after a chunk."""
    with open(csv_path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows)

    if cognates_dirty:
        save_cognates(cognates)

    if sync_po:
        for lang in slice_langs:
            if lang in LANGUAGES:
                sync_csv_to_po(lang, rows)

    return False


def _translate_slice_with_retry(
    rows: list[dict[str, str]],
    row_slice: list[int],
    lang_batch: list[str],
    pending_by_lang: dict[str, set[int]],
    cognates: dict[str, set[str]],
    csv_path: Path,
    fieldnames: list[str],
    args: argparse.Namespace,
    depth: int = 0,
) -> tuple[int, int]:
    """Translate one (row_slice x lang_batch) chunk with retry, placeholder check, and half-split recovery."""
    slice_langs = [lang for lang in lang_batch if any(r_idx in pending_by_lang[lang] for r_idx in row_slice)]
    if not slice_langs or not row_slice:
        return 0, 0

    expected_cells = sum(1 for lang in slice_langs for r_idx in row_slice if r_idx in pending_by_lang[lang])
    chunk_items = [
        {"id": str(r_idx), "source": rows[r_idx].get("en", "") or rows[r_idx].get("msgid", "")} for r_idx in row_slice
    ]
    lang_specs = [(lang, get_clean_language_name(lang)) for lang in slice_langs]
    prompt = build_prompt(chunk_items, lang_specs)

    indent = "  " * (depth + 2)
    applied_total = 0
    rejected_total = 0

    for attempt in range(1, 3):
        try:
            raw_resp, elapsed = call_local_llm(
                prompt=prompt,
                base_url=args.base_url,
                model=args.model,
                max_tokens=args.max_tokens,
                timeout=args.timeout,
            )
            applied = 0
            rejected = 0
            cognates_dirty = False

            for r_idx in row_slice:
                sid = str(r_idx)
                en_val = (rows[r_idx].get("en", "") or rows[r_idx].get("msgid", "")).strip()
                payload = raw_resp.get(sid)
                if payload is None:
                    continue

                if len(slice_langs) == 1:
                    lang = slice_langs[0]
                    tr_val = str(payload.get(lang, "") if isinstance(payload, dict) else payload).strip()
                    if tr_val and r_idx in pending_by_lang[lang]:
                        if not placeholders_valid(en_val, tr_val):
                            rejected += 1
                            continue
                        rows[r_idx][lang] = tr_val
                        pending_by_lang[lang].discard(r_idx)
                        applied += 1
                        if tr_val == en_val:
                            cognates.setdefault(lang, set()).add(en_val)
                            cognates_dirty = True
                elif isinstance(payload, dict):
                    for lang in slice_langs:
                        if r_idx not in pending_by_lang[lang]:
                            continue
                        tr_val = str(payload.get(lang, "")).strip()
                        if not tr_val:
                            continue
                        if not placeholders_valid(en_val, tr_val):
                            rejected += 1
                            continue
                        rows[r_idx][lang] = tr_val
                        pending_by_lang[lang].discard(r_idx)
                        applied += 1
                        if tr_val == en_val:
                            cognates.setdefault(lang, set()).add(en_val)
                            cognates_dirty = True

            if applied > 0 or cognates_dirty:
                _persist_progress(
                    csv_path=csv_path,
                    fieldnames=fieldnames,
                    rows=rows,
                    slice_langs=slice_langs,
                    cognates=cognates,
                    cognates_dirty=cognates_dirty,
                    sync_po=not args.no_sync_po,
                )

            applied_total += applied
            rejected_total += rejected
            remaining_cells = sum(1 for lang in slice_langs for r_idx in row_slice if r_idx in pending_by_lang[lang])
            fill_ratio = (applied_total / expected_cells) if expected_cells else 1.0
            print(
                f"{indent}✅ {applied}/{expected_cells} cells in {elapsed:.1f}s"
                + (f" ({rejected} placeholder-rejected)" if rejected else "")
            )

            if fill_ratio >= 0.5 or remaining_cells == 0:
                return applied_total, rejected_total

            if attempt == 1:
                print(f"{indent}⚠️  Low fill ({applied_total}/{expected_cells}), retrying remaining...")
                prompt = build_prompt(
                    [
                        {"id": str(r_idx), "source": rows[r_idx].get("en", "") or rows[r_idx].get("msgid", "")}
                        for r_idx in row_slice
                        if any(r_idx in pending_by_lang[lang] for lang in slice_langs)
                    ],
                    lang_specs,
                )
                time.sleep(1)
                continue

        except Exception as exc:
            print(f"{indent}⚠️  Attempt {attempt}/2 failed: {exc}")
            if attempt == 1:
                time.sleep(1.5)
                continue

        # Retry exhausted or <50% filled: split chunk in half if > 5 rows
        if len(row_slice) > 5:
            mid = len(row_slice) // 2
            print(f"{indent}🔀 Splitting slice of {len(row_slice)} -> {mid} + {len(row_slice) - mid}")
            a1, r1 = _translate_slice_with_retry(
                rows, row_slice[:mid], lang_batch, pending_by_lang, cognates, csv_path, fieldnames, args, depth + 1
            )
            a2, r2 = _translate_slice_with_retry(
                rows, row_slice[mid:], lang_batch, pending_by_lang, cognates, csv_path, fieldnames, args, depth + 1
            )
            return applied_total + a1 + a2, rejected_total + r1 + r2

    return applied_total, rejected_total


def run_translation(args: argparse.Namespace) -> int:
    """Run local LLM translation across all pending rows of translations_master.csv."""
    master_csv = LOCALE_DIR / "translations_master.csv"

    if not args.dry_run:
        check_llm_health(args.base_url, args.model)

    extracted = extract_translatable_strings()
    print(f"Discovered {len(extracted)} unique translatable strings across templates and Python modules.")

    if not args.no_prefill and not args.dry_run:
        catalogs = load_all_catalogs()
        stats = prefill_catalogs_locally(catalogs, extracted, cleanup_placeholders=True)
        for lang_code in LANGUAGES:
            if lang_code == "en":
                catalogs["en"] = {s: s for s in extracted}
            po_path = get_locale_dir(lang_code) / "LC_MESSAGES" / "django.po"
            write_po_file(lang_code, catalogs[lang_code], po_path)
        print(
            f"⚡ Local prefill (0 tokens): {stats['filled']} filled, "
            f"{stats['placeholders_cleared']} placeholders cleared, "
            f"{stats['cognates_saved']} cognates tracked."
        )

    if args.dry_run:
        catalogs = load_all_catalogs()
        fieldnames = ["msgid", "context", "en"] + [lang for lang in LANGUAGES if lang != "en"]
        rows = []
        for msgid in sorted(extracted.keys()):
            row = {
                "msgid": msgid,
                "context": ", ".join(extracted[msgid]),
                "en": catalogs.get("en", {}).get(msgid, msgid),
            }
            for lang in LANGUAGES:
                if lang != "en":
                    row[lang] = catalogs.get(lang, {}).get(msgid, "")
            rows.append(row)
    else:

        class ExportArgs:
            lang = "all"
            output = str(master_csv)
            untranslated_only = False

        cmd_export_csv(ExportArgs())
        with open(master_csv, "r", encoding="utf-8-sig", newline="") as f:
            reader = csv.DictReader(f)
            fieldnames = list(reader.fieldnames or [])
            rows = list(reader)

    avail_langs = [col for col in fieldnames if col not in ("msgid", "context", "en")]
    langs_to_process = resolve_target_langs(avail_langs, args.lang, args.tier)
    if not langs_to_process:
        print("No matching target languages found.")
        return 0

    cognates = load_cognates()
    pending_by_lang: dict[str, set[int]] = {}
    for lang in langs_to_process:
        needed = {
            idx
            for idx, row in enumerate(rows)
            if is_entry_untranslated(row.get(lang, ""), row.get("en", "") or row.get("msgid", ""), lang, cognates)
        }
        if needed:
            pending_by_lang[lang] = needed
        else:
            print(f"  ✅ [{LANGUAGE_NAMES.get(lang, lang)}] already 100% complete.")

    active_langs = sorted(pending_by_lang.keys(), key=lambda c: len(pending_by_lang[c]))
    if not active_langs:
        print("\nAll selected languages are already 100% translated!")
        return 0

    batch_size = max(1, args.langs_per_call)
    total_applied = 0
    total_rejected = 0
    t_start = time.time()

    for b_start in range(0, len(active_langs), batch_size):
        lang_batch = active_langs[b_start : b_start + batch_size]
        union_indices = sorted({idx for lang in lang_batch for idx in pending_by_lang[lang]})
        total_chunks = (len(union_indices) + args.chunk_size - 1) // args.chunk_size
        print(f"\n🌐 Batch [{', '.join(lang_batch)}]: {len(union_indices)} source string(s) ({total_chunks} chunk(s))")

        chunks_done = 0
        for c_start in range(0, len(union_indices), args.chunk_size):
            if args.max_chunks and chunks_done >= args.max_chunks:
                print(f"  🛑 Reached --max-chunks={args.max_chunks}; stopping batch.")
                break

            row_slice = union_indices[c_start : c_start + args.chunk_size]
            slice_langs = [lang for lang in lang_batch if any(idx in pending_by_lang[lang] for idx in row_slice)]
            if not slice_langs:
                continue

            print(
                f"  ➡️  Chunk {chunks_done + 1}/{total_chunks} "
                f"({len(row_slice)} string(s) × {len(slice_langs)} lang(s) [{', '.join(slice_langs)}])"
            )
            if args.dry_run:
                chunks_done += 1
                continue

            applied, rejected = _translate_slice_with_retry(
                rows=rows,
                row_slice=row_slice,
                lang_batch=lang_batch,
                pending_by_lang=pending_by_lang,
                cognates=cognates,
                csv_path=master_csv,
                fieldnames=fieldnames,
                args=args,
            )
            total_applied += applied
            total_rejected += rejected
            chunks_done += 1

    elapsed = time.time() - t_start
    print(f"\n🏁 Done in {elapsed:.1f}s — applied {total_applied} cell(s), placeholder-rejected {total_rejected}.")
    return total_applied


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Local LLM Translation Pipeline via CT 104 (qwen4:35b) — 0 cloud tokens",
    )
    parser.add_argument("--base-url", default=DEFAULT_BASE_URL, help=f"OpenAI base URL (default: {DEFAULT_BASE_URL})")
    parser.add_argument("--model", default=DEFAULT_MODEL, help=f"Model ID (default: {DEFAULT_MODEL})")
    parser.add_argument(
        "--tier",
        choices=["core", "priority", "all"],
        default="priority",
        help="Language tier when --lang is omitted (default: priority=23 langs; core=13; all=64).",
    )
    parser.add_argument("--lang", nargs="+", help="Explicit target language code(s) (e.g. pt es fr de).")
    parser.add_argument("--langs-per-call", type=int, default=4, help="Languages batched per request (default: 4).")
    parser.add_argument("--chunk-size", type=int, default=30, help="Strings per request (default: 30).")
    parser.add_argument("--max-tokens", type=int, default=4096, help="Max completion tokens per call (default: 4096).")
    parser.add_argument("--timeout", type=int, default=180, help="HTTP timeout per call in seconds (default: 180).")
    parser.add_argument("--max-chunks", type=int, default=None, help="Maximum chunks per language batch.")
    parser.add_argument("--no-prefill", action="store_true", help="Skip 0-token local dictionary prefill.")
    parser.add_argument("--no-sync-po", action="store_true", help="Do not sync CSV back to .po/.mo files.")
    parser.add_argument("--dry-run", action="store_true", help="Show chunk plan without calling the local LLM.")

    args = parser.parse_args()
    args.lang = normalize_lang_list(args.lang)

    print("==================================================================")
    print("  🏠 Local LLM Localization Pipeline (CT 104 / 0 Cloud Tokens)")
    print("==================================================================")
    print(f"Endpoint / Model: {args.base_url}  [{args.model}]")
    print(f"Batch / Chunk:    {args.chunk_size} strings × {args.langs_per_call} lang(s)/call")
    print(f"Target Scope:     {', '.join(args.lang) if args.lang else args.tier}")
    if args.dry_run:
        print("Mode:             DRY-RUN")
    print("------------------------------------------------------------------")

    run_translation(args)


if __name__ == "__main__":
    main()
