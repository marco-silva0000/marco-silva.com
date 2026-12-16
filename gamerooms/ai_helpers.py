"""Shared CT 104 (qwen4:35b) AI helpers for party games (Stop!, Rank It!, Impostor, SmartN)."""

import asyncio
import json
import random
import uuid
import weakref
from typing import Any, Optional

from gamerooms.prompt_engine.evaluator import _get_default_model, clean_answer_key, query_llm_json
from impostor.word_pairs import normalize_text

_LOOP_LOCKS: weakref.WeakKeyDictionary[asyncio.AbstractEventLoop, dict[str, asyncio.Lock]] = weakref.WeakKeyDictionary()


def get_room_lock(namespace: str, code: str) -> asyncio.Lock:
    """Return a per-event-loop, per-room asyncio.Lock safe across test loops."""
    loop = asyncio.get_running_loop()
    room_map = _LOOP_LOCKS.setdefault(loop, {})
    key = f"{namespace}:{code.upper()}"
    lock = room_map.get(key)
    if lock is None:
        lock = asyncio.Lock()
        room_map[key] = lock
    return lock


def _lang_code(language: Optional[str]) -> str:
    return (language or "en").split("-")[0].lower() or "en"


def _resolve_pack_for_ai(
    pack_or_packs: str | list[str] | tuple[str, ...] | set[str] | None,
    desc_map: dict[str, str],
    default_key: str = "mix",
) -> tuple[str, str]:
    """Resolve a single pack string or sequence of packs into (chosen_pack, description)."""
    if isinstance(pack_or_packs, (list, tuple, set)):
        valid = [str(p).strip().lower() for p in pack_or_packs if str(p).strip()]
        if not valid or default_key in valid:
            return default_key, desc_map.get(default_key, "")
        chosen = valid[0] if len(valid) == 1 else random.choice(valid)
        return chosen, desc_map.get(chosen, desc_map.get(default_key, ""))
    key = str(pack_or_packs or default_key).strip().lower() or default_key
    return key, desc_map.get(key, desc_map.get(default_key, ""))


# ---------------------------------------------------------------------------
# Stop! (Categories & Letter Speed Race)
# ---------------------------------------------------------------------------

_STOP_PACK_DESCRIPTIONS: dict[str, str] = {
    "mix": "Classic party categories (countries, foods, animals, movies, jobs, everyday objects)",
    "database": "Clear encyclopedic noun categories (animals, countries, cities, foods, plants, sports)",
    "party": "Playful pop-culture and humorous party categories",
    "spicy": "Playful 18+ adult party categories (dating, nightlife, cheeky habits — keep consensual & witty)",
    "custom": "Creative general-interest categories",
}


def evaluate_stop_round_with_ai(
    category_title: str,
    letter: str,
    answers_by_key: dict[str, str],
    language: str = "en",
    detect_semantic_clashes: bool = True,
    timeout: float = 10.0,
) -> Optional[dict[str, Any]]:
    """
    Single-call batched AI Judge for Stop!:
    - Validates category fit and starting letter (accounting for accents/typos).
    - Detects semantic collisions (synonyms, abbreviations, translations).
    - Produces 1 witty host commentary line in the room language.
    """
    ordered: list[tuple[str, str]] = []
    seen: set[str] = set()
    for ckey, raw in answers_by_key.items():
        if ckey and raw and ckey not in seen:
            seen.add(ckey)
            ordered.append((ckey, str(raw).strip()))

    if not ordered:
        return None

    lang = _lang_code(language)
    id_to_key: dict[str, str] = {}
    id_to_raw: dict[str, str] = {}
    answers_payload: list[dict[str, str]] = []
    for idx, (ckey, raw) in enumerate(ordered, start=1):
        aid = f"a{idx}"
        id_to_key[aid] = ckey
        id_to_raw[aid] = raw
        answers_payload.append({"id": aid, "text": raw})

    can_cluster = bool(detect_semantic_clashes and len(ordered) >= 2)
    system_prompt = (
        'You are the AI Judge for the party game "Stop! / Scattergories". '
        f"Evaluate EVERY answer ID for Category: '{category_title}' and Starting Letter: '{letter}'. "
        "1) Set valid=true ONLY if the answer genuinely belongs to the category AND starts with the required letter "
        "(ignore leading articles like 'the'/'a'/'o'/'el' if appropriate, allow accents/diacritics matching the letter, "
        "and forgive minor spelling typos, accepting room language or English). "
        f"2) Write each reason in <= 14 words in language '{lang}'. "
        + (
            "3) In semantic_clusters, group answer IDs ONLY when they mean the EXACT SAME entity/concept "
            "(abbreviations, full vs short names, synonyms, or cross-language equivalents like 'USA'/'United States'). "
            "NEVER merge distinct items in the same category (e.g. 'Apple' vs 'Apricot'). "
            if can_cluster
            else "3) Leave semantic_clusters as []. "
        )
        + f"4) Write commentary as 1 short witty game-show sentence (<= 22 words) in language '{lang}'. Reply strictly in JSON."
    )
    user_payload = {
        "category": category_title,
        "starting_letter": letter,
        "language": lang,
        "answers": answers_payload,
        "required_json_schema": {
            "evaluations": {"<id>": {"valid": "bool", "reason": "<=14 words in room language"}},
            "semantic_clusters": [
                {"ids": ["id1", "id2"], "canonical": "canonical label", "reason": "<=10 words why same concept"}
            ],
            "commentary": "1 short witty sentence <=22 words in room language",
        },
    }

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=min(1100, 250 + 80 * len(ordered)),
        temperature=0.1,
    )
    if parsed is None:
        return None

    evaluations_out: dict[str, dict[str, Any]] = {}
    raw_evals = parsed.get("evaluations")
    if isinstance(raw_evals, dict):
        for aid, ckey in id_to_key.items():
            entry = raw_evals.get(aid)
            if isinstance(entry, dict):
                evaluations_out[ckey] = {
                    "valid": bool(entry.get("valid", True)),
                    "reason": str(entry.get("reason") or "Evaluated by AI").strip()[:160],
                    "source": "ai_evaluation",
                }

    semantic_merges: list[dict[str, Any]] = []
    if can_cluster:
        raw_clusters = parsed.get("semantic_clusters")
        seen_merged: set[str] = set()
        if isinstance(raw_clusters, list):
            for cluster in raw_clusters:
                if not isinstance(cluster, dict):
                    continue
                raw_ids = cluster.get("ids")
                if not isinstance(raw_ids, list):
                    continue
                merge_keys: list[str] = []
                for rid in raw_ids:
                    ckey = id_to_key.get(str(rid))
                    if ckey and ckey not in merge_keys and ckey not in seen_merged:
                        merge_keys.append(ckey)
                if len(merge_keys) >= 2:
                    for k in merge_keys:
                        seen_merged.add(k)
                    semantic_merges.append(
                        {
                            "keys": merge_keys,
                            "canonical": str(cluster.get("canonical") or id_to_raw.get(str(raw_ids[0]), "")).strip()[
                                :80
                            ],
                            "reason": str(cluster.get("reason") or "Same meaning").strip()[:120],
                        }
                    )

    commentary = str(parsed.get("commentary") or "").strip()[:180]
    return {
        "evaluations": evaluations_out,
        "semantic_merges": semantic_merges,
        "commentary": commentary,
        "model": _get_default_model(),
    }


def generate_stop_ai_category(
    pack: str | list[str] | tuple[str, ...] | set[str] = "mix",
    language: str = "en",
    used_titles: Optional[list[str]] = None,
    custom_theme: str = "",
    timeout: float = 8.0,
) -> Optional[dict[str, Any]]:
    """Generate a crisp, wide-letter Stop! category title in the room language."""
    lang = _lang_code(language)
    theme_clean = str(custom_theme or "").strip()[:80]
    resolved_pack, resolved_desc = _resolve_pack_for_ai(pack, _STOP_PACK_DESCRIPTIONS, default_key="mix")
    theme_desc = theme_clean or resolved_desc
    has_spicy = (
        any(str(p).strip().lower() == "spicy" for p in pack)
        if isinstance(pack, (list, tuple, set))
        else str(pack or "").strip().lower() == "spicy"
    )
    safety_rule = (
        "Keep it playful and adult-party themed (18+) without explicit slurs."
        if has_spicy and resolved_pack == "spicy"
        else "Keep it strictly family-friendly and safe for all ages."
    )
    recent_used = [str(t).strip() for t in (used_titles or [])[-20:] if str(t).strip()]

    system_prompt = (
        'You create crisp category titles for the speed word game "Stop! / Scattergories". '
        f"Write the category in language '{lang}'. {safety_rule} "
        "The category must be short (2 to 8 words), clear, and allow many real-world answers across many starting letters. "
        "Do NOT include a specific starting letter in the category title, and do NOT repeat avoid_categories. "
        "Reply strictly in JSON."
    )
    user_payload = {
        "theme": theme_desc,
        "language": lang,
        "avoid_categories": recent_used,
        "required_json_schema": {"title": "short category title in target language"},
    }

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=160,
        temperature=0.75,
    )
    if not parsed:
        return None

    title = " ".join(str(parsed.get("title") or "").split()).strip().strip('"').strip("'")
    if len(title) < 4 or len(title) > 85:
        return None
    norm_new = clean_answer_key(title)
    if any(clean_answer_key(u.lstrip("✨ ")) == norm_new for u in recent_used):
        return None

    return {
        "id": f"ai_stop_{uuid.uuid4().hex[:8]}",
        "title": f"✨ {title}",
        "raw_title": title,
        "source": "ai_generated",
        "pack": resolved_pack or "mix",
        "is_ai_generated": True,
        "custom_theme": theme_clean,
    }


# ---------------------------------------------------------------------------
# Rank It! (ito Cooperative 1-100 Spectrum)
# ---------------------------------------------------------------------------

_RANKIT_PACK_DESCRIPTIONS: dict[str, str] = {
    "mix": "Fun everyday comparisons, pop culture, food, and hypothetical dilemmas",
    "classic": "Classic hilarious party scales and social comparisons",
    "everyday": "Everyday life habits, mild annoyances, and relatable moments",
    "superpowers": "Sci-fi gadgets, superpowers, fantasy abilities, and video game perks",
    "food": "Foods, snacks, drinks, toppings, and culinary experiences",
    "scary": "Spooky situations, phobias, survival odds, and danger levels",
    "deep": "Thought-provoking life priorities, emotions, and philosophical dilemmas",
    "nsfw": "Cheeky 18+ adult party scales (dating, awkward confessions, spicy dilemmas)",
}


def generate_rankit_ai_prompt(
    pack: str | list[str] | tuple[str, ...] | set[str] = "mix",
    language: str = "en",
    allow_nsfw: bool = False,
    used_titles: Optional[list[str]] = None,
    custom_theme: str = "",
    timeout: float = 8.0,
) -> Optional[dict[str, Any]]:
    """Generate a 1-100 subjective spectrum prompt for Rank It!, enforcing allow_nsfw safety."""
    lang = _lang_code(language)
    theme_clean = str(custom_theme or "").strip()[:80]
    if isinstance(pack, (list, tuple, set)):
        filtered_packs = [
            str(p).strip().lower() for p in pack if str(p).strip() and (allow_nsfw or str(p).strip().lower() != "nsfw")
        ]
        effective_pack, resolved_desc = _resolve_pack_for_ai(
            filtered_packs, _RANKIT_PACK_DESCRIPTIONS, default_key="mix"
        )
    else:
        raw_pack = str(pack or "mix").strip().lower()
        safe_pack = raw_pack if (allow_nsfw or raw_pack != "nsfw") else "mix"
        effective_pack, resolved_desc = _resolve_pack_for_ai(safe_pack, _RANKIT_PACK_DESCRIPTIONS, default_key="mix")
    theme_desc = theme_clean or resolved_desc
    safety_rule = (
        "18+ spicy/adult humor is allowed if appropriate for the pack/theme."
        if allow_nsfw
        else "Strictly family-friendly, clean, and safe for all ages (NO sexual, explicit, or NSFW content)."
    )
    recent_used = [str(t).strip() for t in (used_titles or [])[-20:] if str(t).strip()]

    system_prompt = (
        'You design subjective 1-to-100 spectrum prompts for the cooperative party game "Rank It! (ito)". '
        "Players receive secret numbers 1..100 and give creative examples fitting the scale. "
        f"Write everything in language '{lang}'. {safety_rule} "
        "Provide a vivid scale title, a clear 1 (minimum) anchor, and a clear 100 (maximum) anchor. "
        "Do NOT repeat avoid_titles. Reply strictly in JSON."
    )
    user_payload = {
        "theme": theme_desc,
        "language": lang,
        "avoid_titles": recent_used,
        "required_json_schema": {
            "title": "spectrum theme title (8-120 chars)",
            "low_desc": "1 (Minimum): short anchor description",
            "high_desc": "100 (Maximum): short anchor description",
        },
    }

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=260,
        temperature=0.75,
    )
    if not parsed:
        return None

    title = " ".join(str(parsed.get("title") or "").split()).strip()
    low_desc = " ".join(str(parsed.get("low_desc") or "").split()).strip()
    high_desc = " ".join(str(parsed.get("high_desc") or "").split()).strip()
    if len(title) < 8 or len(title) > 160 or not low_desc or not high_desc:
        return None
    if any(title.lower() == u.lower() for u in recent_used):
        return None

    return {
        "id": f"ai_rk_{uuid.uuid4().hex[:8]}",
        "pack": effective_pack,
        "title": title,
        "low_desc": low_desc[:120],
        "high_desc": high_desc[:120],
        "is_nsfw": bool(allow_nsfw and effective_pack == "nsfw"),
        "is_ai_generated": True,
        "custom_theme": theme_clean,
    }


def generate_rankit_reveal_commentary(
    prompt_title: str,
    timeline_entries: list[dict[str, Any]],
    clashes: int,
    lives_left: int,
    language: str = "en",
    timeout: float = 6.0,
) -> str:
    """Generate a 1-sentence witty AI host reaction after Rank It! timeline reveal."""
    if not timeline_entries:
        return ""
    lang = _lang_code(language)
    compact_timeline = [
        {
            "player": str(item.get("player_name", "Player")),
            "number": item.get("number"),
            "clue": str(item.get("clue") or "")[:60],
            "clash": bool(item.get("is_clash")),
        }
        for item in timeline_entries[:12]
    ]
    system_prompt = (
        'You are the witty game-show host for "Rank It! (ito)". '
        f"Write 1 short witty reaction sentence (<= 24 words) in language '{lang}' "
        "commenting on the revealed timeline clues, numbers, and whether the team nailed or botched the order. "
        'Reply strictly in JSON: {"commentary": "..."}.'
    )
    user_payload = {
        "spectrum": prompt_title,
        "timeline": compact_timeline,
        "clashes": clashes,
        "lives_left": lives_left,
        "language": lang,
    }
    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=140,
        temperature=0.6,
    )
    if not parsed:
        return ""
    return str(parsed.get("commentary") or "").strip()[:200]


# ---------------------------------------------------------------------------
# Word Impostor (Undercover / Spyfall Word Deduction)
# ---------------------------------------------------------------------------

_IMPOSTOR_CAT_DESCRIPTIONS: dict[str, str] = {
    "all": "Any fun everyday category (food, places, objects, animals, hobbies, pop culture)",
    "no_theme": "Any clever word pair with subtle overlap",
    "food": "Food, drinks, desserts, ingredients, dishes",
    "animal": "Animals, birds, sea creatures, insects",
    "animals": "Animals, birds, sea creatures, insects",
    "thing": "Everyday tools, household items, gadgets, clothing, instruments",
    "objects": "Everyday tools, household items, gadgets, clothing",
    "place": "Locations, landmarks, venues, types of buildings",
    "places": "Locations, landmarks, venues, types of buildings",
    "person": "Professions, characters, heroes, roles, historical archetypes",
    "movie": "Movies, TV series, blockbusters, pop culture franchises",
    "sport": "Sports, games, athletic competitions, outdoor activities",
    "nature": "Weather, landscapes, space, plants, natural elements",
    "pop_culture": "Movies, music, games, fictional tropes, celebrities",
}


def generate_impostor_ai_pair(
    category: str | list[str] | tuple[str, ...] | set[str] = "all",
    language: str = "en",
    used_pairs: Optional[list[str]] = None,
    custom_theme: str = "",
    timeout: float = 8.0,
) -> Optional[dict[str, Any]]:
    """Generate a calibrated Citizen / Poison / Lethal word triplet for Word Impostor."""
    lang = _lang_code(language)
    theme_clean = str(custom_theme or "").strip()[:80]
    resolved_cat, resolved_desc = _resolve_pack_for_ai(category, _IMPOSTOR_CAT_DESCRIPTIONS, default_key="all")
    cat_desc = theme_clean or resolved_desc
    used_set = set(used_pairs or [])

    system_prompt = (
        'You design word pairs for the social deduction game "Word Impostor / Undercover". '
        f"Write all words in language '{lang}'. "
        "Pick two closely related but clearly distinct concrete concepts: "
        "1) citizen_word (common main secret word), "
        "2) poison_word (impostor's subtly different neighbor word, e.g. Coffee vs Tea, Violin vs Cello), "
        "3) lethal_word (an obvious taboo clue word strongly tied to citizen_word, e.g. Caffeine or Espresso), "
        "4) citizen_aliases (0 to 3 natural short synonyms/spellings of citizen_word). "
        "All three words MUST be distinct. Reply strictly in JSON."
    )
    user_payload = {
        "theme": cat_desc,
        "language": lang,
        "avoid_pair_keys": list(used_set)[-15:],
        "required_json_schema": {
            "category_label": "short category label",
            "citizen_word": "1-3 word noun",
            "poison_word": "1-3 word distinct neighbor noun",
            "lethal_word": "1-3 word taboo clue word",
            "citizen_aliases": ["optional synonyms"],
        },
    }

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=260,
        temperature=0.75,
    )
    if not parsed:
        return None

    citizen = " ".join(str(parsed.get("citizen_word") or "").split()).strip()
    poison = " ".join(str(parsed.get("poison_word") or "").split()).strip()
    lethal = " ".join(str(parsed.get("lethal_word") or "").split()).strip()
    if not citizen or not poison or not lethal:
        return None
    if len(citizen) > 50 or len(poison) > 50 or len(lethal) > 50:
        return None

    norm_c = normalize_text(citizen)
    norm_p = normalize_text(poison)
    norm_l = normalize_text(lethal)
    if len({norm_c, norm_p, norm_l}) < 3 or not norm_c or not norm_p or not norm_l:
        return None

    pair_key = f"{norm_c}::{norm_p}"
    if pair_key in used_set:
        return None

    raw_aliases = parsed.get("citizen_aliases")
    aliases = [str(a).strip() for a in raw_aliases if str(a).strip()][:4] if isinstance(raw_aliases, list) else []
    citizen_matches = list(dict.fromkeys([citizen, *aliases]))
    cat_label = theme_clean or str(parsed.get("category_label") or resolved_cat or "custom").strip()[:32]

    return {
        "pair_key": pair_key,
        "category": cat_label,
        "citizen_word": citizen,
        "citizen_display": citizen,
        "citizen_matches": citizen_matches,
        "poison_word": poison,
        "poison_display": poison,
        "poison_matches": [poison],
        "lethal_word": lethal,
        "lethal_display": lethal,
        "lethal_matches": [lethal],
        "is_ai_generated": True,
        "custom_theme": theme_clean,
    }


def verify_impostor_steal_with_ai(
    guess_text: str,
    citizen_word: str,
    poison_word: str = "",
    language: str = "en",
    timeout: float = 6.0,
) -> Optional[dict[str, Any]]:
    """Judge whether an Impostor's Last-Chance Steal guess semantically matches the Citizen Word."""
    if not guess_text or not citizen_word:
        return None
    lang = _lang_code(language)
    system_prompt = (
        'You are the referee for "Word Impostor" Last-Chance Steal. '
        "Decide whether the caught Impostor's guess means the EXACT SAME thing as the Citizen Word "
        "(allowing minor typos, singular/plural, abbreviations, exact synonyms, or direct translations). "
        "STRICTLY return matched=false if the guess is the Poison Word, a broader category, or only a related concept. "
        f"Write reason (<= 14 words) in language '{lang}'. Reply strictly in JSON."
    )
    user_payload = {
        "guess": guess_text,
        "citizen_word": citizen_word,
        "poison_word": poison_word,
        "language": lang,
        "required_json_schema": {"matched": "bool", "reason": "<=14 words"},
    }
    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=160,
        temperature=0.05,
    )
    if parsed is None:
        return None
    return {
        "matched": bool(parsed.get("matched", False)),
        "reason": str(parsed.get("reason") or "AI verified steal").strip()[:160],
    }


def generate_impostor_round_commentary(
    outcome: str,
    citizen_word: str,
    poison_word: str,
    impostor_name: str,
    clues: list[dict[str, Any]],
    language: str = "en",
    timeout: float = 6.0,
) -> str:
    """Generate a 1-sentence witty detective recap after Word Impostor reveal (zero spoilers before reveal)."""
    lang = _lang_code(language)
    compact_clues = [
        {"player": str(c.get("player_name", "?")), "clue": str(c.get("clue", ""))[:40]} for c in (clues or [])[:12]
    ]
    system_prompt = (
        'You are a witty detective game-show narrator for "Word Impostor". '
        f"Write 1 short witty sentence (<= 24 words) in language '{lang}' reacting to the reveal, "
        'the secret words, and the clues given. Reply strictly in JSON: {"commentary": "..."}.'
    )
    user_payload = {
        "outcome": outcome,
        "citizen_word": citizen_word,
        "poison_word": poison_word,
        "impostor": impostor_name,
        "clues": compact_clues,
        "language": lang,
    }
    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=150,
        temperature=0.65,
    )
    if not parsed:
        return ""
    return str(parsed.get("commentary") or "").strip()[:200]


# ---------------------------------------------------------------------------
# SmartN (Push-Your-Luck 10-Capsule Trivia)
# ---------------------------------------------------------------------------

_SMARTN_PACK_DESCRIPTIONS: dict[str, str] = {
    "mix": "General trivia (geography, science, pop culture, history, food, sports)",
    "geo": "World geography, countries, capitals, rivers, landmarks",
    "media": "Cinema, TV series, music, video games, pop culture",
    "science": "Science, astronomy, biology, physics, nature",
    "history": "World history, civilizations, inventions, historical figures",
    "food": "World cuisine, ingredients, drinks, culinary trivia",
    "sports": "Sports, rules, Olympics, legendary athletes, records",
    "historia": "Finnish and world history, historical eras, figures, and events",
    "internetkulture": "Internet culture, memes, gaming, tech history, digital pop culture",
    "luonto": "Nature, wildlife, flora, fauna, ecology, and Nordic/world biology",
    "sciencefi": "Science, physics, chemistry, medicine, astronomy, and inventions",
    "kysymykset": "General knowledge trivia across culture, society, geography, and everyday facts",
}


def generate_smartn_ai_card(
    pack: str | list[str] | tuple[str, ...] | set[str] = "mix",
    type_filter: str = "all",
    custom_theme: str = "",
    language: str = "en",
    used_prompts: Optional[list[str]] = None,
    timeout: float = 12.0,
) -> Optional[dict[str, Any]]:
    """Generate and validate a factually accurate 10-capsule SmartN trivia card."""
    lang = _lang_code(language)
    theme_clean = str(custom_theme or "").strip()[:80]
    resolved_pack, resolved_desc = _resolve_pack_for_ai(pack, _SMARTN_PACK_DESCRIPTIONS, default_key="mix")
    theme_desc = theme_clean or resolved_desc
    recent_used = [str(p).strip() for p in (used_prompts or [])[-15:] if str(p).strip()]

    if type_filter in ("true_false", "order", "number", "match"):
        card_type = type_filter
    else:
        card_type = random.choice(["true_false", "order"])

    if card_type == "order":
        type_instructions = (
            "Create a 'order' sequence question with 10 real-world items ranked cleanly from 1 to 10 "
            "(e.g. chronological order, size, population, release year). "
            "Set value to the exact rank string '1'..'10' (unique integers 1 to 10) and is_correct=true for all 10 items."
        )
    elif card_type == "number":
        type_instructions = (
            "Create a 'number' trivia card with 10 items where each item's value is a concise, unambiguous number or year "
            "and is_correct=true."
        )
    elif card_type == "match":
        type_instructions = "Create a 'match' trivia card with 10 items belonging to 3-4 clear categories (value = category name, is_correct=true)."
    else:
        type_instructions = (
            "Create a 'true_false' card asking which of 10 items satisfy a clear factual rule "
            "(at least 4 items must have is_correct=true with value='Yes', and at least 4 items must have is_correct=false with value='No')."
        )

    system_prompt = (
        'You author 100% factually accurate 10-capsule trivia cards for the party game "SmartN". '
        f"Write prompt, labels, and explanations in language '{lang}'. "
        f"{type_instructions} "
        "Each item MUST have: label (short item name), value (answer string), is_correct (boolean), "
        "explanation (<= 16 words), and aliases (1-3 lowercase search aliases). "
        "Avoid repeating avoid_prompts. Reply strictly in JSON."
    )
    user_payload = {
        "theme": theme_desc,
        "card_type": card_type,
        "language": lang,
        "avoid_prompts": recent_used,
        "required_json_schema": {
            "prompt": "clear question prompt",
            "items": [
                {
                    "label": "item label",
                    "value": "Yes/No or rank 1..10 or answer",
                    "is_correct": "boolean",
                    "explanation": "brief fact check",
                    "aliases": ["lowercase alias"],
                }
            ],
        },
    }

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=1500,
        temperature=0.45,
    )
    if not parsed:
        return None

    prompt_text = " ".join(str(parsed.get("prompt") or "").split()).strip()
    if len(prompt_text) < 10 or len(prompt_text) > 200:
        return None
    if any(prompt_text.lower() == u.lower() for u in recent_used):
        return None

    raw_items = parsed.get("items")
    if not isinstance(raw_items, list) or not (8 <= len(raw_items) <= 10):
        return None

    validated_items: list[dict[str, Any]] = []
    seen_labels: set[str] = set()
    for idx, it in enumerate(raw_items, start=1):
        if not isinstance(it, dict):
            return None
        label = " ".join(str(it.get("label") or "").split()).strip()
        if not label or label.lower() in seen_labels:
            return None
        seen_labels.add(label.lower())

        is_correct = bool(it.get("is_correct", True))
        raw_val = " ".join(str(it.get("value") or "").split()).strip()
        if card_type == "true_false" and not raw_val:
            raw_val = "Yes" if is_correct else "No"
        if not raw_val:
            return None

        explanation = " ".join(str(it.get("explanation") or "").split()).strip()[:180]
        raw_aliases = it.get("aliases")
        aliases = (
            [str(a).strip().lower() for a in raw_aliases if str(a).strip()] if isinstance(raw_aliases, list) else []
        )
        norm_lbl = normalize_text(label)
        if norm_lbl and norm_lbl not in aliases:
            aliases.append(norm_lbl)

        validated_items.append(
            {
                "slot": idx,
                "label": label,
                "value": raw_val,
                "is_correct": is_correct,
                "aliases": aliases[:5],
                "explanation": explanation or f"{label}: {raw_val}.",
            }
        )

    if card_type == "true_false":
        true_cnt = sum(1 for it in validated_items if it["is_correct"])
        false_cnt = len(validated_items) - true_cnt
        if true_cnt < 3 or false_cnt < 3:
            return None
    elif card_type == "order":
        ranks: list[int] = []
        for it in validated_items:
            digits = "".join(ch for ch in str(it["value"]) if ch.isdigit())
            if not digits:
                return None
            r = int(digits)
            ranks.append(r)
            it["value"] = str(r)
            it["is_correct"] = True
        if sorted(ranks) != list(range(1, len(validated_items) + 1)):
            return None

    return {
        "id": f"sn_ai_{uuid.uuid4().hex[:8]}",
        "pack": resolved_pack or "mix",
        "prompt": prompt_text,
        "type": card_type,
        "n": len(validated_items),
        "items": validated_items,
        "is_ai_generated": True,
        "custom_theme": theme_clean,
    }


def match_smartn_chat_with_ai(
    chat_text: str,
    prompt_text: str,
    unrevealed_items: list[dict[str, Any]],
    card_type: str,
    language: str = "en",
    timeout: float = 4.5,
) -> Optional[dict[str, Any]]:
    """
    Zero-spoiler semantic chat matcher for SmartN:
    Receives ONLY {slot, label} of unrevealed capsules (never secret values!).
    """
    if not chat_text or not unrevealed_items:
        return None
    lang = _lang_code(language)
    valid_slots = {int(it["slot"]) for it in unrevealed_items}
    candidates = [{"slot": int(it["slot"]), "label": str(it["label"])} for it in unrevealed_items]

    system_prompt = (
        "You map a player's chat message to one of the unrevealed SmartN capsules if and only if "
        "the player is clearly trying to pick/guess one of those items (allowing typos, nicknames, or translations). "
        "If the message is just casual chat banter or ambiguous, return slot=null. "
        "For true_false cards, set prediction='yes' or 'no' (default 'yes' unless the player clearly says no/false). "
        "For order cards, extract prediction as rank integer string if stated, else null. "
        'Reply strictly in JSON: {"slot": int or null, "prediction": string or null}.'
    )
    user_payload = {
        "prompt": prompt_text,
        "card_type": card_type,
        "language": lang,
        "chat_message": chat_text,
        "unrevealed_capsules": candidates,
    }

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=100,
        temperature=0.05,
    )
    if not parsed:
        return None
    raw_slot = parsed.get("slot")
    if raw_slot is None:
        return None
    try:
        slot_int = int(raw_slot)
    except (ValueError, TypeError):
        return None
    if slot_int not in valid_slots:
        return None

    pred = parsed.get("prediction")
    pred_str = str(pred).strip().lower() if pred is not None and str(pred).strip() else None
    return {"slot": slot_int, "prediction": pred_str}


def generate_smartn_round_commentary(
    prompt_text: str,
    players: list[dict[str, Any]],
    revealed_capsules: dict[str, Any],
    language: str = "en",
    timeout: float = 6.0,
) -> str:
    """Generate a 1-sentence witty quiz-show host recap after a SmartN card concludes."""
    lang = _lang_code(language)
    scores = [{"name": str(p.get("name", "?")), "score": int(p.get("score", 0))} for p in (players or [])[:10]]
    busts = [
        str(v.get("revealed_by"))
        for v in (revealed_capsules or {}).values()
        if isinstance(v, dict) and v.get("revealed_result") == "wrong" and v.get("revealed_by")
    ]
    system_prompt = (
        'You are the witty quiz-show host for "SmartN". '
        f"Write 1 short witty sentence (<= 22 words) in language '{lang}' reacting to the card outcome, "
        'busted players, or score leaders. Reply strictly in JSON: {"commentary": "..."}.'
    )
    user_payload = {
        "card_prompt": prompt_text,
        "leaderboard": scores,
        "busted_players": busts[:6],
        "language": lang,
    }
    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=140,
        temperature=0.65,
    )
    if not parsed:
        return ""
    return str(parsed.get("commentary") or "").strip()[:200]


def clarify_smartn_capsule_with_ai(
    prompt_text: str,
    card_type: str,
    capsule: dict[str, Any],
    host_question: str = "",
    language: str = "en",
    timeout: float = 14.0,
) -> Optional[dict[str, Any]]:
    """
    Fact-check and explain an already-revealed SmartN trivia capsule for the table/host.
    MUST ONLY be called with an already-revealed capsule to uphold Zero-Spoiler invariants.
    """
    if not isinstance(capsule, dict) or not capsule.get("label"):
        return None

    lang = _lang_code(language)
    clean_question = " ".join((host_question or "").split())[:240]

    system_prompt = (
        'You are the Chief Trivia Arbiter for the party game "SmartN". '
        "A table wants a clearer fact-check or explanation for an ALREADY REVEALED capsule answer "
        "(either why the answer/rank is true/false or whether a player's verbal/table answer was close enough). "
        f"Provide a thorough, fair factual clarification in '{lang}' and reply strictly with JSON."
    )
    user_payload: dict[str, Any] = {
        "card_prompt": prompt_text,
        "card_type": card_type,
        "revealed_capsule": {
            "slot": capsule.get("slot"),
            "item_label": capsule.get("label"),
            "official_value": capsule.get("value"),
            "marked_correct": capsule.get("is_correct"),
            "guessed_value": capsule.get("guessed_value"),
            "card_explanation": capsule.get("explanation", ""),
        },
        "language": lang,
        "required_json_schema": {
            "headline": "1 concise fact-check summary sentence (<= 25 words)",
            "explanation": "detailed, friendly factual explanation covering nuance, dates/definitions, and edge cases (45-120 words)",
            "verdict_note": "practical recommendation whether keeping or overriding the point is fair (<= 35 words)",
            "confidence": "high, medium, or low",
        },
    }
    if clean_question:
        user_payload["host_question"] = clean_question

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=950,
        temperature=0.2,
    )
    if parsed is None:
        return None

    conf = str(parsed.get("confidence") or "high").strip().lower()
    if conf not in ("high", "medium", "low"):
        conf = "medium"

    return {
        "headline": str(parsed.get("headline") or "AI Fact-Check Clarification").strip()[:200],
        "explanation": str(parsed.get("explanation") or "").strip()[:1200],
        "verdict_note": str(parsed.get("verdict_note") or "").strip()[:350],
        "confidence": conf,
        "model": _get_default_model(),
    }
