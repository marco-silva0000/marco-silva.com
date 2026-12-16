#!/usr/bin/env python3
"""Two-pass SmartN card QA and difficulty classification via CT 104 Local LLM.

Runs two sequential passes over the canonical JSON decks in
``smartn/data/decks/*.json`` using the local OpenAI-compatible inference server
on CT 104 (``qwen4:35b``, zero cloud tokens):

1. **Pass 1 (Finnish-specificity QA)**: evaluates whether each card relies on
   Finland-specific domestic knowledge (``is_finnish_specific: bool``).
   Pack names and Finnish/Swedish card aliases are deliberately omitted from the
   prompt so every card is judged purely on its English prompt and items.
2. **Pass 2 (Difficulty categorization)**: feeds Pass 1's qualification into
   difficulty scoring (``easy | medium | hard | very_hard``) for an
   international trivia audience. Cards flagged ``is_finnish_specific=True`` are
   deterministically clamped to ``very_hard`` while remaining in the deck.

Usage:
  uv run python scripts/classify_smartn_decks.py --packs food --dry-run
  uv run python scripts/classify_smartn_decks.py --pass both
  uv run python scripts/classify_smartn_decks.py --pass 2 --force
"""

import argparse
import json
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

SCRIPT_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = SCRIPT_DIR.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from scripts.translate_with_local_llm import (  # noqa: E402
    DEFAULT_BASE_URL,
    DEFAULT_MODEL,
    check_llm_health,
    strip_json_fence,
)

DECKS_DIR = PROJECT_ROOT / "smartn" / "data" / "decks"
DEFAULT_REPORT_PATH = Path("/tmp/smartn_classification_report.json")
VALID_DIFFICULTIES = ("easy", "medium", "hard", "very_hard")


def _truncate(text: str, limit: int = 140) -> str:
    clean = " ".join(str(text or "").split())
    if len(clean) <= limit:
        return clean
    return clean[: limit - 3].rstrip() + "..."


def card_payload(card: dict[str, Any], *, include_finnish: dict[str, Any] | None = None) -> dict[str, Any]:
    """Compact payload omitting ``pack`` and ``aliases`` to avoid bias."""
    payload: dict[str, Any] = {
        "id": card["id"],
        "type": card.get("type", ""),
        "prompt": card.get("prompt", ""),
        "items": [
            {
                "label": it.get("label", ""),
                "value": str(it.get("value", "")),
                "explanation": _truncate(it.get("explanation", ""), 140),
            }
            for it in card.get("items", [])
        ],
    }
    if include_finnish is not None:
        payload["is_finnish_specific"] = bool(include_finnish.get("is_finnish_specific", False))
        payload["finnish_reason"] = str(include_finnish.get("finnish_reason", ""))
    return payload


def build_pass1_prompt(chunk: list[dict[str, Any]]) -> str:
    payload = [card_payload(c) for c in chunk]
    compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        "You are performing a cultural/geographic QA pass on English trivia cards "
        "that will be played by an international audience.\n"
        "For each card, determine `is_finnish_specific` (boolean):\n"
        "- `true` if answering the card fairly requires Finland-specific domestic knowledge "
        "that an educated non-Finnish international player would rarely know. Specifically:\n"
        "  * The prompt itself asks about Finland, Finnish geography, Finnish history, Finnish politics, "
        "Finnish language/idioms/translations, Finnish TV/films/books/music/celebrities, Finnish sports leagues, "
        "or Finnish institutions/laws/brands.\n"
        "  * OR 4 or more of the 10 items require domestic Finnish knowledge (e.g., Finnish municipalities, lakes, "
        "national parks, local politicians, domestic athletes, local companies, Finnish-language puns).\n"
        "- `false` if the card tests international or general knowledge (world geography, world history, global "
        "science/nature/astronomy, international movies/music/gaming/internet culture, international sports/food), "
        "even if 1-2 items happen to mention Finland or a globally famous Finn (such as Nokia, Linux, Sibelius, or "
        "Finland as one country among ten).\n\n"
        "Return ONLY a raw JSON object keyed by card id:\n"
        '{"<card_id>": {"is_finnish_specific": true|false, "reason": "<concise 1-sentence reason>"}}\n'
        f"Cards:\n{compact}"
    )


def build_pass2_prompt(chunk: list[dict[str, Any]], report: dict[str, dict[str, Any]]) -> str:
    payload = [card_payload(c, include_finnish=report.get(c["id"], {})) for c in chunk]
    compact = json.dumps(payload, ensure_ascii=False, separators=(",", ":"))
    return (
        "You are calibrating trivia difficulty for SmartN cards played by an "
        "educated **international** general-trivia audience (NOT Finnish locals).\n"
        "Each card already includes `is_finnish_specific` and `finnish_reason` from Pass 1.\n"
        "Assign each card one `difficulty` value from exactly these four levels:\n"
        '- "easy": Widely known mainstream trivia (famous world capitals, iconic global films/songs/brands, '
        "basic school science, major historical landmarks). Most casual players get 6+/10.\n"
        '- "medium": Solid general-knowledge trivia requiring breadth across world geography, history, science, '
        "pop culture, or sports. Average trivia players get 4-6/10.\n"
        '- "hard": Challenging specialist or niche international trivia (lesser-known historical dates/treaties, '
        "biological taxonomy, precise measurements/records, deep literature/film/internet lore). Even strong players "
        "work for 4+/10.\n"
        '- "very_hard": Extremely obscure specialist trivia OR any Finland-specific domestic card '
        "(`is_finnish_specific: true`), because domestic Finnish knowledge is very hard for an international player.\n\n"
        "Calibration guidance:\n"
        "- If `is_finnish_specific` is `true`, you MUST assign `very_hard`.\n"
        "- For non-Finnish cards (`is_finnish_specific: false`), carefully distinguish `easy`, `medium`, `hard`, "
        "and genuinely obscure `very_hard` rather than defaulting everything to `medium`.\n"
        "- Judge all 10 items together: match/number/order cards requiring exact dates, measurements, or obscure "
        "names are harder than recognizable true/false pop-culture or schoolbook facts.\n\n"
        "Return ONLY a raw JSON object keyed by card id:\n"
        '{"<card_id>": {"difficulty": "easy"|"medium"|"hard"|"very_hard", "reason": "<concise 1-sentence reason>"}}\n'
        f"Cards:\n{compact}"
    )


def call_local_llm(prompt: str, base_url: str, model: str, max_tokens: int, timeout: int) -> tuple[dict, float]:
    """One non-thinking JSON-mode chat completion against CT 104."""
    url = f"{base_url.rstrip('/')}/chat/completions"
    body = {
        "model": model,
        "messages": [
            {
                "role": "system",
                "content": "You are a precise trivia QA and difficulty classifier. Reply ONLY with a valid JSON object.",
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


def validate_pass1_chunk(result: dict, chunk: list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    valid: dict[str, dict[str, Any]] = {}
    if not isinstance(result, dict):
        return valid
    for card in chunk:
        entry = result.get(card["id"])
        if not isinstance(entry, dict):
            continue
        flag = entry.get("is_finnish_specific")
        reason = entry.get("reason")
        if not isinstance(flag, bool):
            continue
        if not isinstance(reason, str) or not reason.strip():
            continue
        valid[card["id"]] = {
            "is_finnish_specific": flag,
            "finnish_reason": reason.strip(),
        }
    return valid


def validate_pass2_chunk(
    result: dict,
    chunk: list[dict[str, Any]],
    report: dict[str, dict[str, Any]],
) -> dict[str, dict[str, Any]]:
    valid: dict[str, dict[str, Any]] = {}
    if not isinstance(result, dict):
        return valid
    for card in chunk:
        entry = result.get(card["id"])
        if not isinstance(entry, dict):
            continue
        diff = entry.get("difficulty")
        reason = entry.get("reason")
        if not isinstance(diff, str):
            continue
        diff = diff.strip().lower()
        if diff not in VALID_DIFFICULTIES:
            continue
        if not isinstance(reason, str) or not reason.strip():
            continue
        is_finnish = bool(report.get(card["id"], {}).get("is_finnish_specific", False))
        # Deterministic contract: Finnish-specific cards always sit at very_hard.
        if is_finnish:
            diff = "very_hard"
        valid[card["id"]] = {
            "difficulty": diff,
            "difficulty_reason": reason.strip(),
        }
    return valid


def load_report(path: Path) -> dict[str, dict[str, Any]]:
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def save_report(path: Path, report: dict[str, dict[str, Any]]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _run_pass_for_cards(
    pass_num: int,
    cards: list[dict[str, Any]],
    report: dict[str, dict[str, Any]],
    report_path: Path,
    args: argparse.Namespace,
) -> list[str]:
    """Run Pass 1 or Pass 2 with chunked batches + single-card retries; return missing ids."""
    if pass_num == 1:
        todo = [
            c for c in cards if args.force or not isinstance(report.get(c["id"], {}).get("is_finnish_specific"), bool)
        ]
    else:
        todo = [c for c in cards if args.force or report.get(c["id"], {}).get("difficulty") not in VALID_DIFFICULTIES]

    if not todo:
        print(f"[pass {pass_num}] nothing to do ({len(cards)} cards already classified)")
        return []

    chunks = [todo[i : i + args.chunk_size] for i in range(0, len(todo), args.chunk_size)]
    print(f"[pass {pass_num}] classifying {len(todo)}/{len(cards)} cards in {len(chunks)} chunks")

    still_missing: list[dict[str, Any]] = []
    for idx, chunk in enumerate(chunks, 1):
        prompt = build_pass1_prompt(chunk) if pass_num == 1 else build_pass2_prompt(chunk, report)
        accepted: dict[str, dict[str, Any]] = {}
        last_elapsed = 0.0
        for attempt in range(1, args.retries + 1):
            try:
                raw, last_elapsed = call_local_llm(prompt, args.base_url, args.model, args.max_tokens, args.timeout)
                parsed = validate_pass1_chunk(raw, chunk) if pass_num == 1 else validate_pass2_chunk(raw, chunk, report)
                accepted.update(parsed)
                if len(accepted) == len(chunk):
                    break
                print(
                    f"  [pass {pass_num}] chunk {idx}/{len(chunks)} partial "
                    f"({len(accepted)}/{len(chunk)}), attempt {attempt}/{args.retries}"
                )
            except Exception as exc:  # noqa: BLE001 — keep batch moving and retry individually
                print(f"  [pass {pass_num}] chunk {idx}/{len(chunks)} attempt {attempt}/{args.retries} error: {exc}")
            time.sleep(attempt)

        for cid, values in accepted.items():
            report.setdefault(cid, {}).update(values)
        save_report(report_path, report)

        missing_in_chunk = [c for c in chunk if c["id"] not in accepted]
        still_missing.extend(missing_in_chunk)
        print(
            f"  [pass {pass_num}] chunk {idx}/{len(chunks)} saved "
            f"({len(accepted)}/{len(chunk)} ok, {last_elapsed:.1f}s)"
        )

    if still_missing:
        print(f"[pass {pass_num}] retrying {len(still_missing)} missing card(s) individually")
        unrecovered: list[str] = []
        for card in still_missing:
            recovered = False
            prompt = build_pass1_prompt([card]) if pass_num == 1 else build_pass2_prompt([card], report)
            for attempt in range(1, args.retries + 1):
                try:
                    raw, elapsed = call_local_llm(prompt, args.base_url, args.model, args.max_tokens, args.timeout)
                    parsed = (
                        validate_pass1_chunk(raw, [card])
                        if pass_num == 1
                        else validate_pass2_chunk(raw, [card], report)
                    )
                    if card["id"] in parsed:
                        report.setdefault(card["id"], {}).update(parsed[card["id"]])
                        save_report(report_path, report)
                        print(f"  [pass {pass_num}] recovered {card['id']} ({elapsed:.1f}s)")
                        recovered = True
                        break
                except Exception as exc:  # noqa: BLE001
                    print(f"  [pass {pass_num}] {card['id']} retry {attempt}/{args.retries} error: {exc}")
                time.sleep(attempt)
            if not recovered:
                unrecovered.append(card["id"])
        return unrecovered

    return []


def _format_card_with_classification(card: dict[str, Any], entry: dict[str, Any]) -> dict[str, Any]:
    """Return card dict preserving key order with ``is_finnish_specific`` and ``difficulty`` before ``items``."""
    is_finnish = bool(entry["is_finnish_specific"])
    difficulty = "very_hard" if is_finnish else entry["difficulty"]
    ordered: dict[str, Any] = {}
    for key in ("id", "pack", "source", "stem", "prompt", "type", "n"):
        if key in card:
            ordered[key] = card[key]
    ordered["is_finnish_specific"] = is_finnish
    ordered["difficulty"] = difficulty
    for key, val in card.items():
        if key not in ordered:
            ordered[key] = val
    return ordered


def write_decks(deck_paths: list[Path], report: dict[str, dict[str, Any]]) -> tuple[int, int]:
    """Update ``smartn/data/decks/*.json`` in place with Pass 1 & Pass 2 fields."""
    updated_files = 0
    updated_cards = 0
    for path in deck_paths:
        cards = json.loads(path.read_text(encoding="utf-8"))
        out_cards = []
        for card in cards:
            entry = report.get(card["id"])
            if (
                not isinstance(entry, dict)
                or not isinstance(entry.get("is_finnish_specific"), bool)
                or entry.get("difficulty") not in VALID_DIFFICULTIES
            ):
                raise RuntimeError(f"missing complete classification for {card['id']} in {path.name}")
            out_cards.append(_format_card_with_classification(card, entry))
            updated_cards += 1
        path.write_text(json.dumps(out_cards, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        updated_files += 1
    return updated_files, updated_cards


def print_summary(cards: list[dict[str, Any]], report: dict[str, dict[str, Any]]) -> None:
    by_pack: dict[str, list[dict[str, Any]]] = {}
    for c in cards:
        by_pack.setdefault(c["pack"], []).append(c)

    print("\nPack breakdown:")
    for pack, pack_cards in sorted(by_pack.items()):
        total = len(pack_cards)
        fi_count = sum(1 for c in pack_cards if report.get(c["id"], {}).get("is_finnish_specific") is True)
        diffs = {d: 0 for d in VALID_DIFFICULTIES}
        for c in pack_cards:
            d = report.get(c["id"], {}).get("difficulty")
            if d in diffs:
                diffs[d] += 1
        print(
            f"  {pack:<16} n={total:>3} | finnish={fi_count:>3} ({100 * fi_count / total:5.1f}%) | "
            f"easy={diffs['easy']:>3} med={diffs['medium']:>3} hard={diffs['hard']:>3} vhard={diffs['very_hard']:>3}"
        )


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pass", dest="which_pass", choices=["1", "2", "both"], default="both")
    ap.add_argument("--packs", default=None, help="Optional comma-separated pack filter (e.g. food,kysymykset).")
    ap.add_argument("--chunk-size", type=int, default=8, help="Cards per LLM batch (default 8).")
    ap.add_argument("--max-tokens", type=int, default=2048)
    ap.add_argument("--timeout", type=int, default=180)
    ap.add_argument("--retries", type=int, default=3)
    ap.add_argument("--base-url", default=DEFAULT_BASE_URL)
    ap.add_argument("--model", default=DEFAULT_MODEL)
    ap.add_argument("--report", type=Path, default=DEFAULT_REPORT_PATH, help="Checkpoint and audit JSON path.")
    ap.add_argument("--force", action="store_true", help="Re-classify cards even if present in report.")
    ap.add_argument(
        "--dry-run",
        action="store_true",
        help="Run the LLM passes and save the report JSON without modifying smartn/data/decks/*.json.",
    )
    args = ap.parse_args()

    if not DECKS_DIR.is_dir():
        print(f"decks directory not found: {DECKS_DIR}", file=sys.stderr)
        return 1

    packs = {p.strip() for p in args.packs.split(",") if p.strip()} if args.packs else None
    deck_paths = sorted(DECKS_DIR.glob("*.json"))
    if packs:
        deck_paths = [p for p in deck_paths if p.stem in packs]
    if not deck_paths:
        print("no deck JSON files matched", file=sys.stderr)
        return 1

    cards: list[dict[str, Any]] = []
    for p in deck_paths:
        cards.extend(json.loads(p.read_text(encoding="utf-8")))
    print(f"loaded {len(cards)} card(s) from {len(deck_paths)} pack file(s)")

    try:
        check_llm_health(args.base_url, args.model)
    except RuntimeError as exc:
        print(exc, file=sys.stderr)
        return 1

    report = load_report(args.report)

    missing: list[str] = []
    if args.which_pass in ("1", "both"):
        missing.extend(_run_pass_for_cards(1, cards, report, args.report, args))
    if args.which_pass in ("2", "both"):
        need_pass1 = [
            c["id"] for c in cards if not isinstance(report.get(c["id"], {}).get("is_finnish_specific"), bool)
        ]
        if need_pass1:
            print(f"[pass 2] aborting: {len(need_pass1)} card(s) missing Pass 1 qualification", file=sys.stderr)
            return 1
        missing.extend(_run_pass_for_cards(2, cards, report, args.report, args))

    print_summary(cards, report)
    if missing:
        print(f"\nFAILED cards ({len(missing)}): {', '.join(missing)}", file=sys.stderr)
        return 1

    if args.dry_run:
        print(f"\ndry-run complete: report saved to {args.report}; smartn/data/decks/*.json untouched.")
        return 0

    if args.which_pass == "1":
        print(f"\npass 1 complete: report saved to {args.report}; run pass 2 before writing deck JSONs.")
        return 0

    files_written, cards_written = write_decks(deck_paths, report)
    print(f"\nwrote {cards_written} card(s) across {files_written} deck file(s); audit report in {args.report}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
