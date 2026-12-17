"""Combinatorial Prompt Synthesizer based on Linguistic Semantic Frames.

Generates prompts adhering to:
[<mod1>] <thing> that <action> [<article>] [<mod2>] <target> [<limiters>]

Also manages fallback to curated gold prompts in deck.py.
"""

import random
from typing import Any, Optional

from gamerooms.question_heat import pick_weighted_question

from .deck import GOLD_PROMPTS, get_curated_deck
from .frames import ALL_FRAMES, ActionSlot, LimiterSlot, SemanticFrame, SubjectSlot, TargetSlot

_rng = random.SystemRandom()
_STATIC_DECK_USAGE: dict[str, int] = {}

PACK_CHOICES = (
    ("mix", "🎲 Mixed Variety"),
    ("geo", "🌍 Geography & Places"),
    ("media", "🎬 Pop Culture & Cinema"),
    ("food", "🍕 Culinary & Food"),
    ("nature", "🐾 Nature & Wildlife"),
    ("history", "📜 History & Inventions"),
    ("weird", "🤪 Quirky & Everyday"),
)


def _clean_str(text: str) -> str:
    """Normalize excess whitespace and capitalize first character."""
    s = " ".join((text or "").split()).strip()
    return s[0].upper() + s[1:] if s else ""


def _inferred_prompt_difficulty(prompt: dict[str, Any]) -> str:
    """Return explicit difficulty or infer it cleanly from cardinality bracket."""
    explicit = str(prompt.get("difficulty") or "").strip().lower()
    if explicit in ("easy", "medium", "hard", "very_hard"):
        return explicit
    bracket = str(prompt.get("cardinality_bracket") or "").strip().lower()
    if not bracket:
        card = int(prompt.get("cardinality", 15) or 15)
        if card <= 8:
            bracket = "narrow"
        elif card <= 14:
            bracket = "tight"
        elif card <= 22:
            bracket = "medium"
        else:
            bracket = "broad"
    return {"narrow": "hard", "tight": "medium", "medium": "medium", "broad": "easy"}.get(bracket, "medium")


def _pick_from_db(
    pack: str | list[str] | tuple[str, ...] | set[str] = "mix",
    language: str = "en",
    used_ids: Optional[set[str]] = None,
    round_num: int = 1,
    pacing_mode: str = "funnel",
    game_type: str = "dontsay",
) -> Optional[dict[str, Any]]:
    """Query curated and approved GamePrompt models, prioritizing least-used prompts for variety."""
    try:
        from django.db import models

        from gamerooms.models import GamePrompt

        qs = GamePrompt.objects.filter(
            status=GamePrompt.STATUS_APPROVED,
            is_active=True,
            game_type=game_type,
        )
        if not qs.exists():
            return None

        # 1. Filter pack/domain if not generic mix
        if isinstance(pack, (list, tuple, set)):
            allowed = [str(p).strip().lower() for p in pack if str(p).strip()]
            if allowed and "mix" not in allowed:
                domain_qs = qs.filter(domain__in=allowed)
                if domain_qs.exists():
                    qs = domain_qs
        elif pack and pack != "mix":
            domain_qs = qs.filter(domain=pack)
            if domain_qs.exists():
                qs = domain_qs

        # 2. Exclude prompts already asked in this room session
        unused_qs = qs.exclude(prompt_id__in=used_ids or set())
        candidates_qs = unused_qs if unused_qs.exists() else qs

        # 3. Apply Dual-Axis Goldilocks Pacing (cardinality bracket + knowledge difficulty)
        paced_qs = candidates_qs
        if pacing_mode in ("funnel", "narrowing"):
            if round_num <= 2:
                card_q = models.Q(cardinality_bracket="broad") | models.Q(estimated_cardinality__gte=18)
                diff_tiers = [card_q & models.Q(difficulty__in=["easy", "medium"]), card_q]
            elif round_num in (3, 4):
                card_q = models.Q(cardinality_bracket="medium") | models.Q(
                    estimated_cardinality__gte=10, estimated_cardinality__lte=22
                )
                diff_tiers = [card_q & models.Q(difficulty__in=["easy", "medium"]), card_q]
            elif round_num in (5, 6):
                card_q = models.Q(cardinality_bracket="tight") | models.Q(
                    estimated_cardinality__gte=4, estimated_cardinality__lte=12
                )
                diff_tiers = [card_q & models.Q(difficulty__in=["medium", "hard", "very_hard"]), card_q]
            else:
                narrow_q = models.Q(cardinality_bracket="narrow") | models.Q(estimated_cardinality__lte=8)
                tight_or_narrow_q = models.Q(cardinality_bracket__in=["tight", "narrow"]) | models.Q(
                    estimated_cardinality__lte=12
                )
                diff_tiers = [
                    narrow_q & models.Q(difficulty__in=["hard", "very_hard"]),
                    tight_or_narrow_q & models.Q(difficulty__in=["hard", "very_hard"]),
                    narrow_q,
                ]
            for tier_q in diff_tiers:
                filtered = candidates_qs.filter(tier_q)
                if filtered.exists():
                    paced_qs = filtered
                    break
        elif pacing_mode in ("narrow", "sudden_death"):
            narrow_q = models.Q(cardinality_bracket="narrow") | models.Q(estimated_cardinality__lte=8)
            for tier_q in (narrow_q & models.Q(difficulty__in=["hard", "very_hard"]), narrow_q):
                filtered = candidates_qs.filter(tier_q)
                if filtered.exists():
                    paced_qs = filtered
                    break

        # 4. Sprinkle variety: select from the least-used bracket
        min_usage = paced_qs.aggregate(min_u=models.Min("times_used"))["min_u"] or 0
        least_used_pool = list(paced_qs.filter(times_used__lte=min_usage + 1))
        if not least_used_pool:
            least_used_pool = list(paced_qs)

        if not least_used_pool:
            return None

        chosen_prompt = pick_weighted_question(
            game_type,
            least_used_pool,
            lambda obj: str(obj.prompt_id),
        )
        chosen_prompt.record_usage()
        return chosen_prompt.to_dict(language=language)
    except Exception:
        return None


def synthesize_prompt_from_frame(
    frame: SemanticFrame,
    language: str = "en",
    include_limiter: bool = True,
) -> dict[str, Any]:
    """Synthesize a combinatorial prompt from a semantic frame across languages."""
    sub: SubjectSlot = _rng.choice(frame.subjects)
    # Filter compatible actions if any tag overlap exists
    comp_actions = [
        a for a in frame.actions if not a.compatible_tags or any(t in a.compatible_tags for t in sub.tags)
    ] or frame.actions
    act: ActionSlot = _rng.choice(comp_actions)

    tgt: TargetSlot = _rng.choice(frame.targets)

    limiter: Optional[LimiterSlot] = None
    if include_limiter and frame.limiters and _rng.random() < 0.65:
        limiter = _rng.choice(frame.limiters)

    # Construction Grammar variation (CxG): direct imperative, interrogative, or attributive relative
    construction = _rng.choice(["attributive", "imperative", "can_you_name"])

    # 1. English Assembly
    subj_en = f"{sub.mod1} {sub.thing}".strip()
    target_parts = [p for p in (tgt.article, tgt.mod2, tgt.target) if p]
    target_en = " ".join(target_parts).strip()
    limiter_en = limiter.limiter if limiter else ""

    if construction == "imperative":
        art = "an" if subj_en and subj_en[0].lower() in "aeiou" else "a"
        text_en = f"Name {art} {subj_en} {act.relativizer} {act.action} {target_en}"
    elif construction == "can_you_name":
        art = "an" if subj_en and subj_en[0].lower() in "aeiou" else "a"
        text_en = f"Can you name {art} {subj_en} {act.relativizer} {act.action} {target_en}?"
    else:
        text_en = f"{subj_en} {act.relativizer} {act.action} {target_en}"

    if limiter_en:
        text_en = f"{text_en} ({limiter_en})"
    text_en = _clean_str(text_en)

    # 2. Translations Assembly (pt, es, it, fr)
    translations: dict[str, str] = {}
    prefix_map = {
        "imperative": {
            "pt": "Diz um(a)",
            "es": "Nombra un(a)",
            "it": "Nomina un",
            "fr": "Cite un(e)",
        },
        "can_you_name": {
            "pt": "Consegues dizer um(a)",
            "es": "¿Puedes nombrar un(a)",
            "it": "Puoi nominare un",
            "fr": "Peux-tu citer un(e)",
        },
    }

    for lang in ("pt", "es", "it", "fr"):
        sub_tr = sub.translations.get(lang, subj_en)
        act_tr = act.translations.get(lang, f"{act.relativizer} {act.action}")
        tgt_tr = tgt.translations.get(lang, target_en)
        lim_tr = limiter.translations.get(lang, limiter_en) if limiter else ""

        core = f"{sub_tr} {act_tr} {tgt_tr}".strip()
        if construction in prefix_map:
            prefix = prefix_map[construction].get(lang, "")
            assembled = f"{prefix} {core}"
            if construction == "can_you_name":
                assembled = f"{assembled}?"
        else:
            assembled = core

        if lim_tr:
            assembled = f"{assembled} ({lim_tr})"
        translations[lang] = _clean_str(assembled)

    prompt_id = f"synth_{frame.category}_{_rng.randint(1000, 9999)}"

    return {
        "id": prompt_id,
        "pack": frame.category,
        "is_synthetic": True,
        "text": text_en,
        "translations": translations,
        "components": {
            "mod1": sub.mod1,
            "thing": sub.thing,
            "relativizer": act.relativizer,
            "action": act.action,
            "article": tgt.article,
            "mod2": tgt.mod2,
            "target": tgt.target,
            "limiter": limiter.limiter if limiter else None,
        },
        "sample_answers": [],
        "cardinality": 15,
    }


def get_next_prompt(
    pack: str | list[str] | tuple[str, ...] | set[str] = "mix",
    language: str = "en",
    used_ids: Optional[set[str]] = None,
    allow_generative: bool = True,
    round_num: int = 1,
    pacing_mode: str = "funnel",
) -> dict[str, Any]:
    """
    Select the next round prompt with progressive Goldilocks narrowing and variety tracking.
    - 'funnel': Wide open questions in early rounds (N >= 18) -> moderate mid rounds (10 <= N <= 22)
      -> tight late rounds (4 <= N <= 12) -> sudden death collisions in deep elimination (N <= 7).
    - 'narrow': High-collision sudden death prompts only (N <= 8).
    - 'random': Pure random mix without cardinality weighting.
    """
    used = used_ids or set()

    # 1. First check curated GamePrompt database model for variety & usage distribution
    db_choice = _pick_from_db(
        pack=pack,
        language=language,
        used_ids=used,
        round_num=round_num,
        pacing_mode=pacing_mode,
    )
    if db_choice:
        return db_choice

    # 2. Curated in-memory fallback deck with static variety tracking
    curated = get_curated_deck(pack)
    unused_curated = [p for p in curated if p.get("id") not in used]

    if unused_curated:
        candidates = []
        if pacing_mode in ("funnel", "narrowing"):
            if round_num <= 2:
                broad = [p for p in unused_curated if p.get("cardinality", 15) >= 18]
                candidates = [p for p in broad if _inferred_prompt_difficulty(p) in ("easy", "medium")] or broad
            elif round_num in (3, 4):
                med = [p for p in unused_curated if 10 <= p.get("cardinality", 15) <= 22]
                candidates = [p for p in med if _inferred_prompt_difficulty(p) in ("easy", "medium")] or med
            elif round_num in (5, 6):
                tight = [p for p in unused_curated if 4 <= p.get("cardinality", 15) <= 12]
                candidates = [
                    p for p in tight if _inferred_prompt_difficulty(p) in ("medium", "hard", "very_hard")
                ] or tight
            else:
                narrow = [p for p in unused_curated if p.get("cardinality", 15) <= 8]
                tight_or_narrow = [p for p in unused_curated if p.get("cardinality", 15) <= 12]
                candidates = (
                    [p for p in narrow if _inferred_prompt_difficulty(p) in ("hard", "very_hard")]
                    or [p for p in tight_or_narrow if _inferred_prompt_difficulty(p) in ("hard", "very_hard")]
                    or narrow
                )
        elif pacing_mode in ("narrow", "sudden_death"):
            narrow = [p for p in unused_curated if p.get("cardinality", 15) <= 8]
            candidates = [p for p in narrow if _inferred_prompt_difficulty(p) in ("hard", "very_hard")] or narrow

        pool_to_pick = candidates if candidates else unused_curated

        # Sprinkle variety: prioritize least-used prompts from the static pool
        min_u = min((_STATIC_DECK_USAGE.get(p.get("id", ""), 0) for p in pool_to_pick), default=0)
        least_used_pool = [p for p in pool_to_pick if _STATIC_DECK_USAGE.get(p.get("id", ""), 0) <= min_u + 1]
        chosen = dict(
            pick_weighted_question(
                "dontsay",
                least_used_pool or pool_to_pick,
                lambda p: str(p.get("id", "")),
            )
        )
        chosen.setdefault("difficulty", _inferred_prompt_difficulty(chosen))

        p_id = chosen.get("id", "")
        _STATIC_DECK_USAGE[p_id] = _STATIC_DECK_USAGE.get(p_id, 0) + 1
        chosen["times_used"] = _STATIC_DECK_USAGE[p_id]

        card = chosen.get("cardinality", 15)
        if card >= 18:
            chosen["cardinality_bracket"] = "broad"
        elif card >= 10:
            chosen["cardinality_bracket"] = "medium"
        elif card >= 5:
            chosen["cardinality_bracket"] = "tight"
        else:
            chosen["cardinality_bracket"] = "narrow"

        # Localize prompt text: external i18n catalog -> embedded dict -> canonical English
        from gamerooms.prompt_i18n import _normalize_lang as _norm_ds_lang
        from gamerooms.prompt_i18n import get_localized_dontsay_text

        lang_norm = _norm_ds_lang(language)
        lang_base = (language or "en").strip().lower().replace("_", "-").split("-")[0]
        ext_text = get_localized_dontsay_text(chosen.get("id", ""), language)
        translations = chosen.get("translations") or {}
        if ext_text:
            chosen["display_text"] = ext_text
        elif lang_norm != "en" and isinstance(translations, dict):
            chosen["display_text"] = translations.get(lang_norm) or translations.get(lang_base) or chosen["text"]
        else:
            chosen["display_text"] = chosen["text"]
        return chosen

    # If deck is exhausted or generative mode requested, use semantic frames
    if allow_generative:
        if isinstance(pack, (list, tuple, set)):
            valid_frames = [str(p).strip().lower() for p in pack if str(p).strip().lower() in ALL_FRAMES]
            target_pack = _rng.choice(valid_frames or list(ALL_FRAMES.keys()))
        else:
            target_pack = pack
            if target_pack == "mix" or target_pack not in ALL_FRAMES:
                target_pack = _rng.choice(list(ALL_FRAMES.keys()))

        frame = ALL_FRAMES[target_pack]
        need_strict_limiter = (round_num >= 4) or (pacing_mode in ("narrow", "sudden_death"))
        synth = synthesize_prompt_from_frame(frame, language=language, include_limiter=need_strict_limiter)
        synth["cardinality_bracket"] = "narrow" if need_strict_limiter else "broad"
        lang_code = (language or "en").split("-")[0].lower()
        if lang_code != "en" and lang_code in synth.get("translations", {}):
            synth["display_text"] = synth["translations"][lang_code]
        else:
            synth["display_text"] = synth["text"]
        return synth

    # Ultimate fallback to any gold prompt
    from gamerooms.prompt_i18n import _normalize_lang as _norm_ds_lang
    from gamerooms.prompt_i18n import get_localized_dontsay_text

    chosen = dict(pick_weighted_question("dontsay", GOLD_PROMPTS, lambda p: str(p.get("id", ""))))
    chosen["cardinality_bracket"] = "broad"
    lang_norm = _norm_ds_lang(language)
    lang_base = (language or "en").strip().lower().replace("_", "-").split("-")[0]
    ext_text = get_localized_dontsay_text(chosen.get("id", ""), language)
    translations = chosen.get("translations") or {}
    if ext_text:
        chosen["display_text"] = ext_text
    elif lang_norm != "en" and isinstance(translations, dict):
        chosen["display_text"] = translations.get(lang_norm) or translations.get(lang_base) or chosen["text"]
    else:
        chosen["display_text"] = chosen["text"]
    return chosen
