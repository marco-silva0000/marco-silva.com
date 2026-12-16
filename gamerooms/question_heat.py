"""Global probabilistic question heat engine with exponential cooldown.

Tracks per-(game_type, question_id) usage in :class:`gamerooms.models.QuestionUsage`
so recently played questions/prompts/words are much less likely to repeat
across games while remaining possible and decaying naturally over time.
"""

import logging
import random
from datetime import datetime
from typing import Any, Callable, Sequence, TypeVar

from django.core.exceptions import ImproperlyConfigured
from django.db import DatabaseError, IntegrityError, models
from django.utils import timezone

logger = logging.getLogger(__name__)

T = TypeVar("T")

HALF_LIFE_DAYS = 14.0
HEAT_EXPONENT = 1.5
MIN_WEIGHT = 0.02

_rng = random.SystemRandom()


def effective_heat(
    stored_heat: float,
    last_used_at: datetime | None,
    now: datetime | None = None,
) -> float:
    """Compute exponentially decayed heat using a 14-day half-life."""
    raw = float(stored_heat or 0.0)
    if raw <= 0.0:
        return 0.0
    if last_used_at is None:
        return raw
    ref = now or timezone.now()
    last_dt = last_used_at
    if timezone.is_naive(last_dt) and not timezone.is_naive(ref):
        last_dt = timezone.make_aware(last_dt, timezone.get_current_timezone())
    elif timezone.is_naive(ref) and not timezone.is_naive(last_dt):
        ref = timezone.make_aware(ref, timezone.get_current_timezone())
    age_days = max(0.0, (ref - last_dt).total_seconds() / 86400.0)
    return raw * (0.5 ** (age_days / HALF_LIFE_DAYS))


def heat_weight(eff_heat: float) -> float:
    """Convert effective heat into a positive sampling weight with floor."""
    h = max(0.0, float(eff_heat or 0.0))
    return max(MIN_WEIGHT, 1.0 / ((1.0 + h) ** HEAT_EXPONENT))


def _load_usage_map(game_type: str, question_ids: Sequence[str]) -> dict[str, tuple[float, datetime | None]]:
    """Fetch {question_id: (heat, last_used_at)} in a single DB query."""
    clean_ids = {str(qid or "").strip()[:120] for qid in question_ids if str(qid or "").strip()}
    if not clean_ids:
        return {}
    try:
        from gamerooms.models import QuestionUsage

        rows = QuestionUsage.objects.filter(
            game_type=game_type,
            question_id__in=clean_ids,
        ).values_list("question_id", "heat", "last_used_at")
        return {qid: (float(heat or 0.0), last_dt) for qid, heat, last_dt in rows}
    except (DatabaseError, ImproperlyConfigured, Exception):
        return {}


def record_question_usage(game_type: str, question_id: str) -> None:
    """Atomically increment usage count and decayed heat (+1.0) for a dealt item."""
    gid = str(game_type or "").strip().lower()[:32]
    qid = str(question_id or "").strip()[:120]
    if not gid or not qid:
        return
    try:
        from gamerooms.models import QuestionUsage

        now = timezone.now()
        obj = QuestionUsage.objects.filter(game_type=gid, question_id=qid).first()
        if obj is not None:
            decayed = effective_heat(obj.heat, obj.last_used_at, now=now)
            QuestionUsage.objects.filter(pk=obj.pk).update(
                times_used=models.F("times_used") + 1,
                heat=decayed + 1.0,
                last_used_at=now,
            )
            return

        try:
            QuestionUsage.objects.create(
                game_type=gid,
                question_id=qid,
                times_used=1,
                heat=1.0,
                last_used_at=now,
            )
        except IntegrityError:
            obj = QuestionUsage.objects.filter(game_type=gid, question_id=qid).first()
            if obj is not None:
                decayed = effective_heat(obj.heat, obj.last_used_at, now=now)
                QuestionUsage.objects.filter(pk=obj.pk).update(
                    times_used=models.F("times_used") + 1,
                    heat=decayed + 1.0,
                    last_used_at=now,
                )
    except (DatabaseError, ImproperlyConfigured, Exception):
        # Never block gameplay if DB is unreachable or running under offline tools
        return


def pick_weighted_question(
    game_type: str,
    candidates: Sequence[T],
    id_getter: Callable[[T], Any],
    record: bool = True,
) -> T:
    """Select one item probabilistically favoring low-heat questions."""
    if not candidates:
        raise ValueError("pick_weighted_question requires a non-empty candidate sequence")

    gid = str(game_type or "").strip().lower()[:32]
    if len(candidates) == 1:
        chosen = candidates[0]
        if record:
            record_question_usage(gid, str(id_getter(chosen) or ""))
        return chosen

    ids = [str(id_getter(c) or "").strip()[:120] for c in candidates]
    usage_map = _load_usage_map(gid, ids)
    now = timezone.now()

    weights: list[float] = []
    for qid in ids:
        entry = usage_map.get(qid)
        if entry is None:
            weights.append(1.0)
        else:
            eff = effective_heat(entry[0], entry[1], now=now)
            weights.append(heat_weight(eff))

    chosen = _rng.choices(list(candidates), weights=weights, k=1)[0]
    if record:
        record_question_usage(gid, str(id_getter(chosen) or ""))
    return chosen
