#!/usr/bin/env python3
"""Convert verified international SmartN cards into Don't Say prompts.

Filters ``smartn/data/decks/*.json`` to non-Finnish ``true_false`` and
``order`` cards whose items are short, nameable entities (at least 4 positive
items for ``true_false``), asks CT 104 local LLM (``qwen4:35b``, zero cloud
tokens) to evaluate suitability and convert each suitable card into a standalone
multilingual Don't Say prompt, and post-validates verified valid/trap answers
before writing ``gamerooms/data/smartn_dontsay_prompts.json``.

Usage:
  uv run python scripts/convert_smartn_to_dontsay.py --packs food --dry-run
  uv run python scripts/convert_smartn_to_dontsay.py
"""

import argparse
import json
import statistics
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from gamerooms.prompt_engine.evaluator import clean_answer_key  # noqa: E402
from scripts.translate_with_local_llm import (  # noqa: E402
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    check_llm_health,
    strip_json_fence,
)

DECKS_DIR = PROJECT_ROOT / "smartn" / "data" / "decks"
OUT_PATH = PROJECT_ROOT / "gamerooms" / "data" / "smartn_dontsay_prompts.json"
DEFAULT_REPORT_PATH = Path("/tmp/smartn_to_dontsay_report.json")

VALID_DOMAINS = ("geo", "media", "food", "nature", "history", "weird")
REQUIRED_LANGS = ("pt", "es", "it", "fr", "de")
FORBIDDEN_PHRASES = (
    "which of these",
    "these ",
    "true or false",
    "chronological",
    "in order of",
    "from earliest to",
    "from mildest to",
    "from smallest to",
    "from largest to",
    "1 = ",
    "10 = ",
)


def passes_prefilter(card: dict[str, Any]) -> tuple[bool, str]:
    """Deterministic filter keeping non-Finnish true_false/order cards with short labels."""
    if card.get("is_finnish_specific") is True:
        return False, "finnish_specific"
    ctype = card.get("type")
    if ctype not in ("true_false", "order"):
        return False, f"unsupported_type:{ctype}"
    items = card.get("items") or []
    if len(items) < 4:
        return False, "too_few_items"
    if ctype == "true_false":
        pos = [it for it in items if it.get("is_correct") is True]
        if len(pos) < 4:
            return False, f"too_few_positive:{len(pos)}"
    labels = [str(it.get("label") or "").strip() for it in items]
    med_len = statistics.median(len(lbl) for lbl in labels)
    med_words = statistics.median(len(lbl.split()) for lbl in labels)
    if med_len > 45 or med_words > 6:
        return False, f"sentence_items(med_len={med_len:.0f},med_words={med_words:.1f})"
    return True, "ok"


def _card_payload(card: dict[str, Any]) -> dict[str, Any]:
    items = card.get("items") or []
    return {
        "id": card["id"],
        "pack_hint": card.get("pack", ""),
        "type": card["type"],
        "difficulty": card.get("difficulty", "medium"),
        "prompt": card.get("prompt", ""),
        "positive_items": [
            {"label": it["label"], "explanation": (it.get("explanation") or "")[:110]}
            for it in items
            if card["type"] == "order" or it.get("is_correct") is True
        ],
        "negative_items": [
            {"label": it["label"], "explanation": (it.get("explanation") or "")[:110]}
            for it in items
            if card["type"] == "true_false" and it.get("is_correct") is not True
        ],
    }


def build_prompt(chunk: list[dict[str, Any]]) -> str:
    payload = [_card_payload(c) for c in chunk]
    compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        'You are curating trivia cards for "Don\'t Say the Same Thing as Me", a fast party game where '
        "every player types ONE short standalone answer (1-4 words) to a category prompt without colliding.\n\n"
        "Evaluate each candidate card:\n"
        "1) Set `suitable`: `true` ONLY when players can answer with a concrete short noun/entity/name AND "
        "at least 4 distinct valid answers exist.\n"
        "   - Set `suitable`: `false` for statement verification ('Are these statements true?'), vague/obscure "
        "year events ('Did this happen in 1960?'), comparative quizzes that only work with SmartN's 10 given options, "
        "or cards whose positive items are fake/impossible to phrase cleanly as a standalone category.\n"
        "2) When `suitable` is `true`, provide:\n"
        '   - `text`: Standalone English prompt ("Name a ...", "Country that ...", "Chemical element that ...") '
        'NEVER referencing "these", "which of these", "true or false", "order", "rank", or "1 = ...".\n'
        "   - `translations`: exact translations under keys `pt`, `es`, `it`, `fr`, `de` using natural imperative verbs "
        "(e.g. `pt`: 'Diz um(a)...', `es`: 'Nombra un(a)...', `it`: 'Nomina un(a)...', `fr`: 'Cite un(e)...', `de`: 'Nenne ein(e)...').\n"
        "   - `domain`: exactly one of `geo`, `media`, `food`, `nature`, `history`, `weird`.\n"
        "   - `estimated_cardinality`: realistic integer count (4..60) of valid real-world answers to `text`.\n"
        "   - `sample_answers`: list of >= 4 clean canonical English answer strings derived STRICTLY from "
        "`positive_items` (strip parenthetical Latin/scientific glosses or translations like "
        '"Potato (Solanum tuberosum)" -> "Potato"). Do NOT invent items not present in `positive_items`.\n'
        "   - `obscurity_examples`: 2-4 genuinely less-obvious answers picked verbatim from `sample_answers`.\n"
        "   - `invalid_answers`: for `true_false` cards ONLY, plausible real-world trap items strictly from "
        '`negative_items` formatted as `{"answer": "<clean short name>", "reason": "<=14 words factual reason>"}` '
        "(omit obviously invented fake titles/nonsense distractors; empty list `[]` for `order` cards).\n\n"
        "Return ONLY a raw JSON object keyed by card id:\n"
        '{"<id>": {"suitable": false, "reject_reason": "..."}}\n'
        "or\n"
        '{"<id>": {"suitable": true, "text": "...", "translations": {"pt":"...","es":"...","it":"...","fr":"...","de":"..."}, '
        '"domain": "food", "estimated_cardinality": 12, "sample_answers": [...], "obscurity_examples": [...], '
        '"invalid_answers": [{"answer": "...", "reason": "..."}]}}\n'
        f"Cards:\n{compact}"
    )


def call_local_llm(prompt: str, base_url: str, model: str, max_tokens: int, timeout: int) -> tuple[dict, float]:
    url = f"{base_url.rstrip('/')}/chat/completions"
    body = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You are a precise trivia game designer and linguist. Reply ONLY with a valid JSON object.",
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


def _bracket_for(cardinality: int) -> str:
    if cardinality <= 8:
        return "narrow"
    if cardinality <= 14:
        return "tight"
    if cardinality <= 22:
        return "medium"
    return "broad"


def validate_chunk(raw: dict[str, Any], chunk: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """Validate LLM responses structurally against source SmartN cards."""
    valid: dict[str, dict[str, Any]] = {}
    if not isinstance(raw, dict):
        return valid

    for card in chunk:
        cid = card["id"]
        entry = raw.get(cid)
        if not isinstance(entry, dict) or not isinstance(entry.get("suitable"), bool):
            continue

        if entry["suitable"] is False:
            reason = str(entry.get("reject_reason") or "Unsuitable format for Don't Say").strip()
            valid[cid] = {
                "suitable": False,
                "reject_reason": reason[:200],
                "source_smartn_id": cid,
                "pack": card["pack"],
            }
            continue

        text = " ".join(str(entry.get("text") or "").split()).strip()
        if len(text) < 8:
            continue
        low = text.lower()
        if any(phrase in low for phrase in FORBIDDEN_PHRASES):
            valid[cid] = {
                "suitable": False,
                "reject_reason": "Prompt contained forbidden SmartN phrasing",
                "source_smartn_id": cid,
                "pack": card["pack"],
            }
            continue

        domain = str(entry.get("domain") or "").strip().lower()
        if domain not in VALID_DOMAINS:
            continue

        tr = entry.get("translations")
        if not isinstance(tr, dict):
            continue
        clean_tr = {}
        tr_ok = True
        for lang in REQUIRED_LANGS:
            val = " ".join(str(tr.get(lang) or "").split()).strip()
            if not val:
                tr_ok = False
                break
            clean_tr[lang] = val
        if not tr_ok:
            continue

        raw_samples = entry.get("sample_answers")
        if not isinstance(raw_samples, list):
            continue
        dedup_samples: list[str] = []
        seen_keys: set[str] = set()
        for s in raw_samples:
            clean_s = " ".join(str(s or "").split()).strip()
            ckey = clean_answer_key(clean_s)
            if clean_s and ckey and ckey not in seen_keys:
                seen_keys.add(ckey)
                dedup_samples.append(clean_s)
        if len(dedup_samples) < 4:
            continue

        sample_by_key = {clean_answer_key(s): s for s in dedup_samples}
        clean_obscure: list[str] = []
        obs_seen: set[str] = set()
        max_obscure = max(1, len(dedup_samples) - 2)
        for o in entry.get("obscurity_examples") or []:
            okey = clean_answer_key(str(o or ""))
            if okey in sample_by_key and okey not in obs_seen and len(clean_obscure) < max_obscure:
                obs_seen.add(okey)
                clean_obscure.append(sample_by_key[okey])
        # Keep non-obscure common examples first so sample_answers[0] never overlaps obscurity_examples.
        dedup_samples = [s for s in dedup_samples if clean_answer_key(s) not in obs_seen] + [
            s for s in dedup_samples if clean_answer_key(s) in obs_seen
        ]

        clean_invalid: list[dict[str, str]] = []
        if card["type"] == "true_false":
            inv_seen: set[str] = set()
            for inv in entry.get("invalid_answers") or []:
                if not isinstance(inv, dict):
                    continue
                ans = " ".join(str(inv.get("answer") or "").split()).strip()
                reason = " ".join(str(inv.get("reason") or "").split()).strip()
                ikey = clean_answer_key(ans)
                if not ans or not ikey or ikey in seen_keys or ikey in inv_seen:
                    continue
                inv_seen.add(ikey)
                clean_invalid.append({"answer": ans, "reason": reason[:160] or "Verified false for this category"})

        try:
            est_card = int(entry.get("estimated_cardinality") or len(dedup_samples))
        except (TypeError, ValueError):
            est_card = len(dedup_samples)
        cardinality = max(len(dedup_samples), min(60, est_card))
        bracket = _bracket_for(cardinality)

        valid[cid] = {
            "suitable": True,
            "prompt": {
                "id": f"sn_ds_{cid}",
                "pack": domain,
                "text": text,
                "translations": clean_tr,
                "sample_answers": dedup_samples,
                "obscurity_examples": clean_obscure,
                "invalid_answers": clean_invalid,
                "cardinality": cardinality,
                "cardinality_bracket": bracket,
                "difficulty": card.get("difficulty", "medium"),
                "source_smartn_id": cid,
                "source_type": card["type"],
            },
        }
    return valid


def load_report(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_report(path: Path, report: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--packs", default=None, help="Optional comma-separated SmartN pack filter (e.g. food,geo).")
    ap.add_argument("--chunk-size", type=int, default=6, help="Cards per LLM call (default 6).")
    ap.add_argument("--max-tokens", type=int, default=4096)
    ap.add_argument("--timeout", type=int, default=240)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH)
    ap.add_argument("--out", type=Path, default=OUT_PATH)
    ap.add_argument("--force", action="store_true", help="Re-evaluate cards already in report.")
    ap.add_argument("--dry-run", action="store_true", help="Write report only; do not write output prompt catalog.")
    args = ap.parse_args()

    packs = {p.strip() for p in args.packs.split(",") if p.strip()} if args.packs else None
    all_cards: list[dict[str, Any]] = []
    for p in sorted(DECKS_DIR.glob("*.json")):
        if packs and p.stem not in packs:
            continue
        all_cards.extend(json.loads(p.read_text(encoding="utf-8")))

    candidates: list[dict[str, Any]] = []
    prefilter_skips = 0
    for c in all_cards:
        ok, _ = passes_prefilter(c)
        if ok:
            candidates.append(c)
        else:
            prefilter_skips += 1

    print(
        f"loaded {len(all_cards)} card(s); {len(candidates)} passed prefilter ({prefilter_skips} skipped deterministically)"
    )

    try:
        check_llm_health(args.base_url, args.model)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1

    report = load_report(args.report)
    todo = [c for c in candidates if args.force or c["id"] not in report]
    chunks = [todo[i : i + args.chunk_size] for i in range(0, len(todo), args.chunk_size)]
    if chunks:
        print(f"evaluating {len(todo)} candidate card(s) in {len(chunks)} chunks")

    still_missing: list[dict[str, Any]] = []
    for idx, ch in enumerate(chunks, 1):
        prompt = build_prompt(ch)
        accepted: dict[str, dict[str, Any]] = {}
        elapsed = 0.0
        for attempt in range(1, args.retries + 1):
            try:
                raw, elapsed = call_local_llm(prompt, args.base_url, args.model, args.max_tokens, args.timeout)
                accepted.update(validate_chunk(raw, ch))
                if len(accepted) == len(ch):
                    break
                print(
                    f"  chunk {idx}/{len(chunks)} partial ({len(accepted)}/{len(ch)}), attempt {attempt}/{args.retries}"
                )
            except Exception as exc:  # noqa: BLE001
                print(f"  chunk {idx}/{len(chunks)} attempt {attempt}/{args.retries} error: {exc}")
            time.sleep(attempt)
        report.update(accepted)
        save_report(args.report, report)
        still_missing.extend([c for c in ch if c["id"] not in accepted])
        print(f"  chunk {idx}/{len(chunks)} saved ({len(accepted)}/{len(ch)} ok, {elapsed:.1f}s)")

    unrecovered: list[str] = []
    if still_missing:
        print(f"retrying {len(still_missing)} missing card(s) individually")
        for card in still_missing:
            recovered = False
            for attempt in range(1, args.retries + 1):
                try:
                    raw, elapsed = call_local_llm(
                        build_prompt([card]), args.base_url, args.model, args.max_tokens, args.timeout
                    )
                    parsed = validate_chunk(raw, [card])
                    if card["id"] in parsed:
                        report.update(parsed)
                        save_report(args.report, report)
                        print(f"  recovered {card['id']} ({elapsed:.1f}s)")
                        recovered = True
                        break
                except Exception as exc:  # noqa: BLE001
                    print(f"  {card['id']} retry {attempt}/{args.retries} error: {exc}")
                time.sleep(attempt)
            if not recovered:
                unrecovered.append(card["id"])

    converted = [
        report[c["id"]]["prompt"]
        for c in candidates
        if report.get(c["id"], {}).get("suitable") is True and "prompt" in report[c["id"]]
    ]
    rejected = [c for c in candidates if report.get(c["id"], {}).get("suitable") is False]

    print(
        f"\nSummary: {len(converted)} suitable / {len(rejected)} rejected / "
        f"{len(unrecovered)} failed (out of {len(candidates)} prefiltered candidates)"
    )
    if unrecovered:
        print(f"FAILED: {', '.join(unrecovered)}", file=sys.stderr)
        return 1

    if args.dry_run:
        print(f"dry-run complete: audit report saved to {args.report}; {args.out} untouched.")
        return 0

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(converted, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    print(f"wrote {len(converted)} converted prompt(s) to {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
