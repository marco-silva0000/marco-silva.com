"""AI Evaluation and Answer Arbitration for party game prompts.

Integrates with CT 104's Gufo/llama-swap inference server (`qwen4:35b` via
OpenAI-compatible `/v1/chat/completions` and Ollama `/api/generate`), optional
Gemini fallback (`GEMINI_API_KEY`), and deterministic offline fallbacks.
"""

import difflib
import json
import logging
import os
import random
import re
import time
import urllib.request
import uuid
from typing import Any, Optional

from impostor.word_pairs import normalize_text

logger = logging.getLogger(__name__)

_IMPORT_OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://192.168.1.104:11434")
_IMPORT_DEFAULT_MODEL = os.environ.get("OLLAMA_MODEL", "qwen4:35b")

DEFAULT_OLLAMA_URL = _IMPORT_OLLAMA_URL
DEFAULT_MODEL = _IMPORT_DEFAULT_MODEL
DEFAULT_GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

_AI_STATUS_CACHE: dict[str, Any] = {"checked_at": 0.0, "data": None}
_AI_STATUS_TTL_SECONDS = 30.0
_ANSWER_VERDICT_CACHE: dict[tuple[str, str, str], dict[str, Any]] = {}
_ANSWER_CACHE_MAX_SIZE = 512

_PACK_DESCRIPTIONS: dict[str, str] = {
    "mix": "General variety (everyday objects, culture, places, food, history, nature)",
    "geo": "Geography, countries, cities, landmarks, rivers, mountains, flags",
    "media": "Pop culture, movies, TV series, music, video games, famous fictional characters",
    "food": "Culinary, dishes, ingredients, drinks, fruits, desserts, world cuisines",
    "nature": "Animals, wildlife, plants, space, natural phenomena",
    "history": "Historical events, inventions, historical figures, ancient civilizations",
    "weird": "Quirky everyday situations, funny habits, objects around the house, relatable moments",
}


def _get_ollama_url() -> str:
    if DEFAULT_OLLAMA_URL != _IMPORT_OLLAMA_URL:
        return DEFAULT_OLLAMA_URL
    return os.environ.get("OLLAMA_URL", DEFAULT_OLLAMA_URL)


def _get_default_model() -> str:
    if DEFAULT_MODEL != _IMPORT_DEFAULT_MODEL:
        return DEFAULT_MODEL
    return os.environ.get("OLLAMA_MODEL", DEFAULT_MODEL)


def _get_gemini_key() -> str:
    return os.environ.get("GEMINI_API_KEY", "").strip()


def _get_gemini_model() -> str:
    return os.environ.get("GEMINI_MODEL", DEFAULT_GEMINI_MODEL)


def _cache_verdict(prompt_text: str, clean_ans: str, lang_code: str, verdict: dict[str, Any]) -> None:
    if not clean_ans:
        return
    cache_key = (clean_answer_key(prompt_text), clean_ans, lang_code)
    if cache_key not in _ANSWER_VERDICT_CACHE and len(_ANSWER_VERDICT_CACHE) >= _ANSWER_CACHE_MAX_SIZE:
        oldest_key = next(iter(_ANSWER_VERDICT_CACHE))
        _ANSWER_VERDICT_CACHE.pop(oldest_key, None)
    _ANSWER_VERDICT_CACHE[cache_key] = dict(verdict)


def clean_answer_key(text: str) -> str:
    """Normalize answer text for collision detection (lowercase, accents, leading articles)."""
    norm = normalize_text(text)
    # Strip common leading articles in en/pt/es/it/fr
    norm = re.sub(
        r"^(the|a|an|o|a|os|as|um|uma|el|la|los|las|un|una|il|lo|la|le|gli|i|un'|l'|le|la|les|un|une)\s+", "", norm
    ).strip()
    return norm


def levenshtein(s1: str, s2: str) -> int:
    """Compute Levenshtein distance between two strings."""
    if len(s1) < len(s2):
        return levenshtein(s2, s1)
    if len(s2) == 0:
        return len(s1)
    prev = range(len(s2) + 1)
    for i, c1 in enumerate(s1):
        curr = [i + 1]
        for j, c2 in enumerate(s2):
            insertions = prev[j + 1] + 1
            deletions = curr[j] + 1
            substitutions = prev[j] + (c1 != c2)
            curr.append(min(insertions, deletions, substitutions))
        prev = curr
    return prev[-1]


def are_similar_answers(w1: str, w2: str) -> bool:
    """
    Check if two cleaned answer strings represent the same word with minor typos,
    phonetic variants, singular/plural, or internal space differences.
    Prevents players from evading collisions or earning unfair rarity points due to misspellings.
    """
    if not w1 or not w2:
        return False
    w1 = w1.strip().lower()
    w2 = w2.strip().lower()
    if w1 == w2:
        return True

    # Compound space differences: 'mona lisa' vs 'monalisa'
    s1 = w1.replace(" ", "")
    s2 = w2.replace(" ", "")
    if s1 == s2:
        return True

    # Plural / singular variants (English / Romance)
    if s1 + "s" == s2 or s2 + "s" == s1 or s1 + "es" == s2 or s2 + "es" == s1:
        return True

    min_len = min(len(s1), len(s2))
    if min_len <= 3:
        return False

    dist = levenshtein(s1, s2)
    ratio = difflib.SequenceMatcher(None, s1, s2).ratio()

    # For 4-letter words, avoid false collisions between distinct words (e.g. rome/rose, bear/beer).
    if min_len == 4:
        if len(s1) == len(s2):
            diff_chars = [(c1, c2) for c1, c2 in zip(s1, s2) if c1 != c2]
            if len(diff_chars) == 1:
                c1, c2 = diff_chars[0]
                if {c1, c2} in [{"i", "y"}, {"c", "k"}, {"s", "z"}]:
                    return True
            return False
        return dist == 1 and (s1 in s2 or s2 in s1) and ratio >= 0.88

    # For 5-letter words
    if min_len == 5:
        if len(s1) == len(s2):
            diff_chars = [(c1, c2) for c1, c2 in zip(s1, s2) if c1 != c2]
            if len(diff_chars) == 1:
                c1, c2 = diff_chars[0]
                if {c1, c2} in [{"i", "y"}, {"c", "k"}, {"s", "z"}, {"u", "v"}]:
                    return True
                return ratio >= 0.82
            return dist <= 2 and ratio >= 0.80
        return dist <= 1 and ratio >= 0.82

    # For 6-8 letter words
    if min_len <= 8:
        return dist <= 2 and ratio >= 0.80

    # For long words (9+ letters)
    return dist <= 3 and ratio >= 0.82


def cluster_answer_keys(
    entries: list[tuple[str, Any]],
    fuzzy: bool = True,
) -> dict[str, list[Any]]:
    """
    Cluster a list of (cleaned_key, item) pairs so that exact matches and close typos
    are merged into a single canonical collision group.
    Returns: dict mapping canonical_key -> list of grouped items.
    """
    clusters: list[tuple[str, list[Any]]] = []

    for key, val in entries:
        if not key:
            continue
        matched_idx = -1
        if fuzzy:
            for idx, (rep_key, _) in enumerate(clusters):
                if are_similar_answers(key, rep_key):
                    matched_idx = idx
                    break
        else:
            for idx, (rep_key, _) in enumerate(clusters):
                if key == rep_key:
                    matched_idx = idx
                    break

        if matched_idx >= 0:
            clusters[matched_idx][1].append(val)
        else:
            clusters.append((key, [val]))

    return {rep_key: vals for rep_key, vals in clusters}


def _extract_json_object(raw: Optional[str]) -> Optional[dict[str, Any]]:
    """Extract a JSON object from LLM text, stripping <think> blocks and code fences."""
    if not raw or not isinstance(raw, str):
        return None
    cleaned = re.sub(r"<think>.*?</think>", "", raw, flags=re.DOTALL).strip()
    if "```json" in cleaned:
        cleaned = cleaned.split("```json", 1)[1].split("```", 1)[0].strip()
    elif "```" in cleaned:
        cleaned = cleaned.split("```", 1)[1].split("```", 1)[0].strip()
    try:
        parsed = json.loads(cleaned)
        if isinstance(parsed, dict):
            return parsed
    except Exception:
        pass
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        try:
            parsed = json.loads(cleaned[start : end + 1])
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            pass
    return None


def query_ollama(prompt: str, model: Optional[str] = None, timeout: float = 5.5) -> Optional[str]:
    """Query local Ollama `/api/generate` endpoint with strict timeout; returns response string or None."""
    resolved_model = model or _get_default_model()
    url = f"{_get_ollama_url().rstrip('/')}/api/generate"
    payload = {
        "model": resolved_model,
        "prompt": prompt,
        "stream": False,
        "format": "json",
        "think": False,
        "options": {
            "temperature": 0.1,
            "num_predict": 320,
        },
    }
    try:
        if not url.startswith(("http://", "https://")):
            raise ValueError("Unsupported Ollama URL scheme")
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})  # nosec B310
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            if resp.status == 200:
                body = json.loads(resp.read().decode("utf-8"))
                return body.get("response")
    except Exception as exc:
        logger.debug("Ollama request failed or timed out: %s", exc)
        return None
    return None


def _query_openai_chat(
    system_prompt: str,
    user_prompt: str,
    model: Optional[str] = None,
    timeout: float = 8.0,
    max_tokens: int = 700,
    temperature: float = 0.1,
) -> Optional[str]:
    """Query OpenAI-compatible `/v1/chat/completions` on Gufo/llama-swap with reasoning disabled."""
    resolved_model = model or _get_default_model()
    url = f"{_get_ollama_url().rstrip('/')}/v1/chat/completions"
    payload = {
        "model": resolved_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": temperature,
        "max_tokens": max_tokens,
        "reasoning_effort": "none",
        "response_format": {"type": "json_object"},
    }
    try:
        if not url.startswith(("http://", "https://")):
            raise ValueError("Unsupported OpenAI URL scheme")
        data = json.dumps(payload).encode("utf-8")
        req = urllib.request.Request(url, data=data, headers={"Content-Type": "application/json"})  # nosec B310
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # nosec B310
            if resp.status == 200:
                body = json.loads(resp.read().decode("utf-8"))
                choices = body.get("choices") or []
                if choices and isinstance(choices[0], dict):
                    msg = choices[0].get("message") or {}
                    return msg.get("content")
    except Exception as exc:
        logger.debug("OpenAI-compatible chat request failed: %s", exc)
        return None
    return None


def _query_gemini_json(system_prompt: str, user_prompt: str, timeout: float = 8.0) -> Optional[str]:
    """Optional Gemini fallback when GEMINI_API_KEY is configured."""
    api_key = _get_gemini_key()
    if not api_key:
        return None
    try:
        from google import genai

        client = genai.Client(api_key=api_key)
        resp = client.models.generate_content(
            model=_get_gemini_model(),
            contents=f"{system_prompt}\n\n{user_prompt}",
            config=genai.types.GenerateContentConfig(
                response_mime_type="application/json",
            ),
        )
        return getattr(resp, "text", None)
    except Exception as exc:
        logger.debug("Gemini JSON fallback failed: %s", exc)
        return None


def query_llm_json(
    system_prompt: str,
    user_prompt: str,
    model: Optional[str] = None,
    timeout: float = 8.0,
    max_tokens: int = 700,
    temperature: float = 0.1,
) -> Optional[dict[str, Any]]:
    """Query LLM expecting a JSON object: OpenAI `/v1/chat/completions` -> Ollama `/api/generate` -> Gemini."""
    resolved_model = model or _get_default_model()

    openai_raw = _query_openai_chat(
        system_prompt=system_prompt,
        user_prompt=user_prompt,
        model=resolved_model,
        timeout=timeout,
        max_tokens=max_tokens,
        temperature=temperature,
    )
    parsed = _extract_json_object(openai_raw)
    if parsed is not None:
        return parsed

    ollama_raw = query_ollama(
        f"{system_prompt}\n\n{user_prompt}",
        model=resolved_model,
        timeout=timeout,
    )
    parsed = _extract_json_object(ollama_raw)
    if parsed is not None:
        return parsed

    if _get_gemini_key():
        gemini_raw = _query_gemini_json(system_prompt=system_prompt, user_prompt=user_prompt, timeout=timeout)
        parsed = _extract_json_object(gemini_raw)
        if parsed is not None:
            return parsed

    return None


def get_ai_status(force: bool = False) -> dict[str, Any]:
    """Check local inference server health (30s TTL cache) with Gemini/offline awareness."""
    now = time.time()
    cached = _AI_STATUS_CACHE.get("data")
    if (
        not force
        and cached is not None
        and (now - float(_AI_STATUS_CACHE.get("checked_at", 0.0))) < _AI_STATUS_TTL_SECONDS
    ):
        return dict(cached)

    resolved_model = _get_default_model()
    url = f"{_get_ollama_url().rstrip('/')}/v1/models"
    result: dict[str, Any] = {
        "available": False,
        "provider": "offline",
        "model": resolved_model,
        "models": [],
    }
    try:
        if not url.startswith(("http://", "https://")):
            raise ValueError("Unsupported AI status URL scheme")
        req = urllib.request.Request(url, method="GET")  # nosec B310
        with urllib.request.urlopen(req, timeout=1.5) as resp:  # nosec B310
            if resp.status == 200:
                body = json.loads(resp.read().decode("utf-8"))
                raw_models = body.get("data") or []
                model_ids = [str(m.get("id")) for m in raw_models if isinstance(m, dict) and m.get("id")]
                result = {
                    "available": True,
                    "provider": "local",
                    "model": resolved_model,
                    "models": model_ids[:8],
                }
    except Exception as exc:
        logger.debug("Local AI health check failed: %s", exc)
        if _get_gemini_key():
            gem_model = _get_gemini_model()
            result = {
                "available": True,
                "provider": "gemini",
                "model": gem_model,
                "models": [gem_model],
            }

    _AI_STATUS_CACHE["checked_at"] = now
    _AI_STATUS_CACHE["data"] = dict(result)
    return result


def validate_player_answer(
    prompt_text: str,
    answer: str,
    sample_answers: Optional[list[str]] = None,
    obscurity_examples: Optional[list[str]] = None,
    use_ai: bool = True,
    timeout: float = 5.5,
    language: str = "en",
    force_ai: bool = False,
    invalid_answers: Optional[list[Any]] = None,
) -> dict[str, Any]:
    """
    Arbitrate a player answer against a prompt.
    1. Fast deterministic check against curated sample answers (instant <1ms) and
       verified trap/invalid answers unless force_ai=True.
    2. Cached or live AI arbitration via CT 104 (`qwen4:35b`) or Gemini fallback.
    3. Safe fallback marked for host review if unavailable.
    """
    lang_code = (language or "en").split("-")[0].lower()
    clean_ans = clean_answer_key(answer)
    if not clean_ans:
        return {
            "valid": False,
            "is_obscure": False,
            "source": "empty",
            "reason": "Empty answer",
            "pending_host_review": False,
        }

    # 1. Deterministic match against known answers & cached AI verdicts
    if not force_ai:
        samples = sample_answers or []
        for s in samples:
            if clean_answer_key(s) == clean_ans:
                is_obs = bool(obscurity_examples and any(clean_answer_key(o) == clean_ans for o in obscurity_examples))
                return {
                    "valid": True,
                    "is_obscure": is_obs,
                    "source": "curated_match",
                    "reason": "Matches verified sample answer",
                    "pending_host_review": False,
                }

        for inv in invalid_answers or []:
            if isinstance(inv, dict):
                inv_ans = str(inv.get("answer") or "")
                inv_reason = str(inv.get("reason") or "").strip()
            else:
                inv_ans = str(inv or "")
                inv_reason = ""
            if inv_ans and clean_answer_key(inv_ans) == clean_ans:
                return {
                    "valid": False,
                    "is_obscure": False,
                    "source": "curated_reject",
                    "reason": inv_reason or "Verified invalid trap answer",
                    "pending_host_review": False,
                }

        cache_key = (clean_answer_key(prompt_text), clean_ans, lang_code)
        cached = _ANSWER_VERDICT_CACHE.get(cache_key)
        if cached is not None:
            return dict(cached)

    # 2. AI verification if enabled
    if use_ai:
        system_prompt = (
            'You are the AI Judge for the party game "Don\'t Say the Same Thing as Me". '
            "Judge whether the player's answer legitimately fits the prompt/category. "
            "Accept valid answers in the room's language or English and forgive minor spelling typos. "
            "Set is_obscure=true ONLY if valid=true AND the answer is genuinely uncommon or creative "
            "(outside the top ~10 most obvious answers most people say first). "
            f"Write the brief reason (<= 14 words) in language '{lang_code}'. Reply strictly with JSON."
        )
        user_payload: dict[str, Any] = {
            "prompt": prompt_text,
            "language": lang_code,
            "answer": answer,
            "required_json": {
                "valid": "boolean",
                "is_obscure": "boolean",
                "reason": "brief explanation <= 14 words",
            },
        }
        if sample_answers:
            user_payload["reference_common_answers"] = sample_answers[:8]

        parsed = query_llm_json(
            system_prompt=system_prompt,
            user_prompt=json.dumps(user_payload, ensure_ascii=False),
            timeout=timeout,
            max_tokens=220,
            temperature=0.1,
        )
        if parsed is not None:
            is_valid = bool(parsed.get("valid", True))
            is_obs = bool(parsed.get("is_obscure", False)) and is_valid
            reason = str(parsed.get("reason") or "Evaluated by AI").strip()[:160]
            result = {
                "valid": is_valid,
                "is_obscure": is_obs,
                "source": "ai_evaluation",
                "reason": reason,
                "pending_host_review": False,
            }
            _cache_verdict(prompt_text, clean_ans, lang_code, result)
            return result

    # 3. Rule-based offline fallback (assume valid pending host review if non-empty)
    fallback_reason = "AI unavailable — pending host review" if use_ai else "Pending host review"
    return {
        "valid": True,
        "is_obscure": len(clean_ans) > 10,
        "source": "unverified_fallback",
        "reason": fallback_reason,
        "pending_host_review": True,
    }


def evaluate_round_with_ai(
    prompt_text: str,
    answers_by_key: dict[str, str],
    language: str = "en",
    sample_answers: Optional[list[str]] = None,
    obscurity_examples: Optional[list[str]] = None,
    detect_semantic_clashes: bool = True,
    the_me_key: Optional[str] = None,
    the_me_raw: Optional[str] = None,
    timeout: float = 10.0,
    invalid_answers: Optional[list[Any]] = None,
) -> Optional[dict[str, Any]]:
    """
    Single-call batched AI Judge for an entire round:
    - Evaluates validity & obscurity of every distinct answer.
    - Detects semantic collisions (synonyms, abbreviations, cross-language equivalents).
    - Generates a 1-sentence witty game-show host commentary in the room language.
    """
    ordered_entries: list[tuple[str, str]] = []
    seen_keys: set[str] = set()
    for ckey, raw in answers_by_key.items():
        if ckey and raw and ckey not in seen_keys:
            seen_keys.add(ckey)
            ordered_entries.append((ckey, str(raw).strip()))

    if the_me_key and the_me_raw and the_me_key not in seen_keys:
        seen_keys.add(the_me_key)
        ordered_entries.append((the_me_key, str(the_me_raw).strip()))

    if not ordered_entries:
        return None

    lang_code = (language or "en").split("-")[0].lower()
    id_to_key: dict[str, str] = {}
    id_to_raw: dict[str, str] = {}
    answers_payload: list[dict[str, str]] = []
    the_me_aid: Optional[str] = None

    for idx, (ckey, raw) in enumerate(ordered_entries, start=1):
        aid = f"a{idx}"
        id_to_key[aid] = ckey
        id_to_raw[aid] = raw
        answers_payload.append({"id": aid, "text": raw})
        if the_me_key and ckey == the_me_key:
            the_me_aid = aid

    can_detect_clashes = bool(detect_semantic_clashes and len(ordered_entries) >= 2)
    system_prompt = (
        'You are the AI Judge for the party game "Don\'t Say the Same Thing as Me". '
        "Evaluate EVERY submitted answer ID for the round prompt. "
        "1) Set valid=true if the answer genuinely fits the prompt/category (forgive minor typos, accept room language or English). "
        "2) Set is_obscure=true ONLY when valid=true AND the answer is genuinely uncommon/creative outside the top ~10 obvious answers. "
        "3) Write each reason in <= 14 words in language '"
        + lang_code
        + "'. "
        + (
            "4) In semantic_clusters, apply the true spirit of the game (SAME IDEA = COLLISION): group answer IDs whenever "
            "they express the same underlying entity, concept, or idea across ANY language (e.g. 'Apple'/'Maçã'/'Manzana', "
            "'Germany'/'Alemanha'/'Deutschland', 'Soccer'/'Futebol'), synonyms/abbreviations/regional aliases "
            "('UK'/'United Kingdom', 'Cell phone'/'Telemóvel', 'Coke'/'Coca-Cola'), or slightly different phrasings, "
            "plurals, or trivial qualifiers of the exact same answer ('French fries'/'Fried potatoes'/'Batatas fritas', "
            "'Dead phone'/'Out of battery', 'Red apple'/'Apple' on a fruit prompt). "
            "NEVER merge genuinely distinct items in the same category (e.g. 'Apple' vs 'Pear', 'Paris' vs 'Lyon', 'Dog' vs 'Cat'). "
            if can_detect_clashes
            else "4) Leave semantic_clusters as an empty list []. "
        )
        + "5) Write commentary as 1 short witty game-show host sentence (<= 22 words) in language '"
        + lang_code
        + "'. Reply strictly in JSON."
    )

    user_payload: dict[str, Any] = {
        "prompt": prompt_text,
        "language": lang_code,
        "answers": answers_payload,
        "required_json_schema": {
            "evaluations": {"<id>": {"valid": "bool", "is_obscure": "bool", "reason": "<=14 words in room language"}},
            "semantic_clusters": [
                {"ids": ["id1", "id2"], "canonical": "canonical label", "reason": "<=10 words why same concept"}
            ],
            "commentary": "1 short witty sentence <=22 words in room language",
        },
    }
    if sample_answers:
        user_payload["reference_common_answers"] = sample_answers[:8]
    if obscurity_examples:
        user_payload["reference_obscure_answers"] = obscurity_examples[:4]
    if invalid_answers:
        trap_strs = [inv.get("answer", "") if isinstance(inv, dict) else str(inv or "") for inv in invalid_answers[:6]]
        trap_strs = [t for t in trap_strs if t]
        if trap_strs:
            user_payload["reference_invalid_trap_answers"] = trap_strs
    if the_me_aid:
        user_payload["the_me_answer_id"] = the_me_aid

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=min(1200, 260 + 85 * len(ordered_entries)),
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
                is_valid = bool(entry.get("valid", True))
                is_obs = bool(entry.get("is_obscure", False)) and is_valid
                reason = str(entry.get("reason") or "Evaluated by AI").strip()[:160]
                verdict = {
                    "valid": is_valid,
                    "is_obscure": is_obs,
                    "source": "ai_evaluation",
                    "reason": reason,
                    "pending_host_review": False,
                }
                evaluations_out[ckey] = verdict
                _cache_verdict(prompt_text, ckey, lang_code, verdict)

    semantic_merges: list[dict[str, Any]] = []
    if can_detect_clashes:
        raw_clusters = parsed.get("semantic_clusters")
        seen_merged_keys: set[str] = set()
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
                    if ckey and ckey not in merge_keys and ckey not in seen_merged_keys:
                        merge_keys.append(ckey)
                if len(merge_keys) >= 2:
                    for k in merge_keys:
                        seen_merged_keys.add(k)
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


def check_semantic_duplicates_with_ai(
    prompt_text: str,
    answers_by_pid: dict[str, dict[str, str]],
    language: str = "en",
    host_note: str = "",
    timeout: float = 14.0,
) -> Optional[dict[str, Any]]:
    """
    Dedicated conceptual & multilingual duplicate detector following the spirit of Don't Say:
    different words, phrasings, or languages expressing the same core idea count as a collision.
    """
    ordered: list[tuple[str, str, str]] = []
    for pid, info in answers_by_pid.items():
        raw = str((info or {}).get("raw") or "").strip()
        if pid and raw:
            pname = str((info or {}).get("player_name") or pid).strip()
            ordered.append((str(pid), pname, raw))

    if len(ordered) < 2:
        return None

    lang_code = (language or "en").split("-")[0].lower()
    valid_pids = {pid for pid, _, _ in ordered}
    entries_payload = [{"player_id": pid, "player_name": pname, "answer": raw} for pid, pname, raw in ordered]

    system_prompt = (
        'You are the Semantic Collision Checker for the party game "Don\'t Say the Same Thing as Me". '
        "In the spirit of this game, if two players express the SAME core idea or entity—even across different "
        "languages (e.g. English/Portuguese/Spanish/French/German), synonyms, slang, abbreviations, plurals, "
        "diminutives, or slightly different wording ('French fries' vs 'Batatas fritas' vs 'Fried potatoes', "
        "'Dead phone battery' vs 'Out of battery', 'Coca-Cola' vs 'Coke')—that IS a collision! "
        "Do NOT merge genuinely different items within the same category (e.g. 'Apple' vs 'Pear', 'Dog' vs 'Cat', "
        "'Barcelona' vs 'Madrid'). "
        f"Return a JSON object with explanations written in language '{lang_code}'."
    )
    user_payload: dict[str, Any] = {
        "prompt": prompt_text,
        "language": lang_code,
        "answers": entries_payload,
        "required_json_schema": {
            "duplicate_groups": [
                {
                    "player_ids": ["p1", "p2"],
                    "canonical": "short shared concept label",
                    "confidence": "high or medium",
                    "reason": "brief explanation (<= 28 words) in room language why they express the same idea",
                }
            ],
            "summary": "1 concise sentence (<= 32 words) in room language summarizing duplicate check findings",
        },
    }
    clean_note = " ".join((host_note or "").split())[:200]
    if clean_note:
        user_payload["host_focus_note"] = clean_note

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=850,
        temperature=0.1,
    )
    if parsed is None:
        return None

    duplicate_groups: list[dict[str, Any]] = []
    raw_groups = parsed.get("duplicate_groups")
    if isinstance(raw_groups, list):
        for grp in raw_groups:
            if not isinstance(grp, dict):
                continue
            pids_raw = grp.get("player_ids")
            if not isinstance(pids_raw, list):
                continue
            pids: list[str] = []
            for pid in pids_raw:
                spid = str(pid)
                if spid in valid_pids and spid not in pids:
                    pids.append(spid)
            if len(pids) < 2:
                continue
            conf = str(grp.get("confidence") or "high").strip().lower()
            if conf not in ("high", "medium"):
                conf = "medium"
            duplicate_groups.append(
                {
                    "player_ids": pids,
                    "canonical": str(grp.get("canonical") or "").strip()[:80],
                    "confidence": conf,
                    "reason": str(grp.get("reason") or "Same core idea").strip()[:200],
                }
            )

    default_summary = (
        f"Detected {len(duplicate_groups)} conceptual/multilingual collision group(s)."
        if duplicate_groups
        else "No hidden conceptual or multilingual duplicates found."
    )
    summary = str(parsed.get("summary") or default_summary).strip()[:240]
    return {
        "duplicate_groups": duplicate_groups,
        "summary": summary,
        "model": _get_default_model(),
    }


def clarify_ruling_with_ai(
    prompt_text: str,
    answers_by_pid: dict[str, dict[str, str]],
    language: str = "en",
    target_pid: Optional[str] = None,
    host_question: str = "",
    sample_answers: Optional[list[str]] = None,
    timeout: float = 16.0,
) -> Optional[dict[str, Any]]:
    """
    Thorough AI Judge clarification for disputed or subtle party-game rulings:
    examines literal vs colloquial fit, multilingual/cultural nuance, rarity bonus fairness,
    conceptual collisions across all submitted answers, and any specific Host question.
    """
    answers_payload: list[dict[str, Any]] = []
    target_entry: Optional[dict[str, str]] = None
    for pid, info in answers_by_pid.items():
        raw = str((info or {}).get("raw") or "").strip()
        if not pid or not raw:
            continue
        pname = str((info or {}).get("player_name") or pid).strip()
        row = {"player_id": str(pid), "player_name": pname, "answer": raw}
        answers_payload.append(row)
        if target_pid and str(pid) == str(target_pid):
            target_entry = row

    if not answers_payload and not host_question:
        return None

    lang_code = (language or "en").split("-")[0].lower()
    clean_question = " ".join((host_question or "").split())[:240]

    system_prompt = (
        'You are the Chief Arbiter for the social party game "Don\'t Say the Same Thing as Me". '
        "The Host is asking for a deeper, fairer clarification—possibly to settle a table debate. "
        "Carefully weigh BOTH literal accuracy and the playful spirit of a party game, cross-language meanings, "
        "cultural/regional references, borderline edge cases, whether an answer is genuinely creative/obscure (+50 pts), "
        "and whether any answers share the exact same underlying idea (even in different languages or phrasings). "
        f"Write every explanation in clear, natural '{lang_code}' and reply strictly with JSON."
    )

    schema: dict[str, Any] = {
        "headline": "concise 1-sentence ruling summary (<= 25 words)",
        "explanation": "thorough multi-sentence analysis (50-120 words) covering edge cases, spirit of the prompt, and any Host question",
        "spirit_note": "practical party-game recommendation for the Host (<= 35 words)",
        "duplicate_notes": ["brief note about any two answers meaning the same idea (empty list [] if none)"],
    }
    if target_entry is not None:
        schema["recommended_valid"] = "boolean (should this answer be accepted?)"
        schema["recommended_obscure"] = "boolean (does this deserve +50 rarity bonus?)"
        schema["recommended_clash_with"] = [
            "player_id or player_name of any opponent whose answer expresses the same idea ([] if none)"
        ]

    user_payload: dict[str, Any] = {
        "prompt": prompt_text,
        "language": lang_code,
        "round_answers": answers_payload,
        "required_json_schema": schema,
    }
    if target_entry is not None:
        user_payload["focus_answer"] = target_entry
    if clean_question:
        user_payload["host_question"] = clean_question
    if sample_answers:
        user_payload["reference_common_answers"] = sample_answers[:8]

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=1150,
        temperature=0.2,
    )
    if parsed is None:
        return None

    raw_dup_notes = parsed.get("duplicate_notes")
    dup_notes = (
        [str(n).strip()[:160] for n in raw_dup_notes[:5] if str(n).strip()] if isinstance(raw_dup_notes, list) else []
    )

    rec_valid: Optional[bool] = None
    rec_obscure: Optional[bool] = None
    rec_clash_with: list[str] = []
    if target_entry is not None:
        if parsed.get("recommended_valid") is not None:
            rec_valid = bool(parsed.get("recommended_valid"))
        if parsed.get("recommended_obscure") is not None:
            rec_obscure = bool(parsed.get("recommended_obscure")) and (rec_valid is not False)
        raw_cw = parsed.get("recommended_clash_with")
        if isinstance(raw_cw, list):
            rec_clash_with = [str(x).strip()[:60] for x in raw_cw[:6] if str(x).strip()]

    return {
        "headline": str(parsed.get("headline") or "AI Judge Clarification").strip()[:200],
        "explanation": str(parsed.get("explanation") or "").strip()[:1200],
        "spirit_note": str(parsed.get("spirit_note") or "").strip()[:400],
        "recommended_valid": rec_valid,
        "recommended_obscure": rec_obscure,
        "recommended_clash_with": rec_clash_with,
        "duplicate_notes": dup_notes,
        "model": _get_default_model(),
    }


def generate_ai_prompt(
    pack: str | list[str] | tuple[str, ...] | set[str] = "mix",
    language: str = "en",
    pacing_mode: str = "funnel",
    round_num: int = 1,
    used_texts: Optional[list[str]] = None,
    custom_theme: str = "",
    timeout: float = 8.0,
) -> Optional[dict[str, Any]]:
    """Generate a fresh anti-hivemind round prompt with sample & obscure answers using AI."""
    lang_code = (language or "en").split("-")[0].lower()
    if pacing_mode in ("narrow", "sudden_death") or (pacing_mode in ("funnel", "narrowing") and round_num >= 7):
        bracket = "narrow"
        pacing_desc = "narrow (4 to 8 valid real-world answers — high collision risk)"
    elif pacing_mode in ("funnel", "narrowing") and round_num in (5, 6):
        bracket = "tight"
        pacing_desc = "tight (6 to 12 valid real-world answers)"
    elif pacing_mode in ("funnel", "narrowing") and round_num in (3, 4):
        bracket = "medium"
        pacing_desc = "medium (10 to 20 valid real-world answers)"
    else:
        bracket = "broad"
        pacing_desc = "broad (20+ valid real-world answers)"

    if isinstance(pack, (list, tuple, set)):
        valid_packs = [str(p).strip().lower() for p in pack if str(p).strip()]
        if not valid_packs or "mix" in valid_packs:
            resolved_pack = "mix"
        else:
            resolved_pack = valid_packs[0] if len(valid_packs) == 1 else random.choice(valid_packs)
    else:
        resolved_pack = str(pack or "mix").strip().lower() or "mix"

    theme_desc = (
        custom_theme.strip()[:80]
        if custom_theme and custom_theme.strip()
        else _PACK_DESCRIPTIONS.get(resolved_pack, _PACK_DESCRIPTIONS["mix"])
    )
    recent_used = [str(t).strip() for t in (used_texts or [])[-15:] if str(t).strip()]

    system_prompt = (
        'You design crisp, unambiguous prompts for the party game "Don\'t Say the Same Thing as Me". '
        "Players try to name ONE valid item from the category that nobody else picks. "
        "Rules: "
        f"1) Write the prompt and sample answers in language '{lang_code}'. "
        "2) Ask players to name ONE item from a valid set (e.g., 'Name a...', 'Diz um(a)...'). "
        "3) NEVER ask a superlative ('most famous', 'best', 'largest', 'only') or single-answer trivia. "
        "4) Avoid repeating any prompt in avoid_prompts. Reply strictly in JSON."
    )
    user_payload: dict[str, Any] = {
        "theme": theme_desc,
        "language": lang_code,
        "pacing": pacing_desc,
        "avoid_prompts": recent_used,
        "required_json_schema": {
            "text": "prompt text in target language",
            "sample_answers": ["4-6 common valid answers"],
            "obscurity_examples": ["2-3 valid but rare answers"],
            "cardinality": "estimated integer count of valid answers",
        },
    }

    parsed = query_llm_json(
        system_prompt=system_prompt,
        user_prompt=json.dumps(user_payload, ensure_ascii=False),
        timeout=timeout,
        max_tokens=420,
        temperature=0.75,
    )
    if not parsed:
        return None

    text = " ".join(str(parsed.get("text") or "").split()).strip()
    if len(text) < 8 or len(text) > 220:
        return None
    if any(text.lower() == u.lower() for u in recent_used):
        return None

    raw_samples = parsed.get("sample_answers")
    if not isinstance(raw_samples, list):
        return None
    sample_answers = [str(s).strip() for s in raw_samples if str(s).strip()][:8]
    if len(sample_answers) < 2:
        return None

    raw_obs = parsed.get("obscurity_examples")
    obscurity_examples = [str(o).strip() for o in raw_obs if str(o).strip()][:5] if isinstance(raw_obs, list) else []

    try:
        cardinality = max(3, min(200, int(parsed.get("cardinality", 15))))
    except (ValueError, TypeError):
        cardinality = 15

    return {
        "id": f"ai_{uuid.uuid4().hex[:8]}",
        "pack": resolved_pack or "mix",
        "text": text,
        "display_text": text,
        "translations": {},
        "sample_answers": sample_answers,
        "obscurity_examples": obscurity_examples,
        "cardinality": cardinality,
        "cardinality_bracket": bracket,
        "is_synthetic": False,
        "is_ai_generated": True,
        "source": "ai_generated",
        "custom_theme": custom_theme.strip()[:80] if custom_theme else "",
    }


def evaluate_prompt_quality(prompt_text: str, timeout: float = 3.0) -> dict[str, Any]:
    """Evaluate synthetic prompt clarity, estimated cardinality, and sample answers via LLM."""
    system_prompt = (
        "Analyze a party game prompt and respond strictly in JSON with keys: "
        '"clear" (bool), "cardinality" (int), "examples" (list of strings), "fun_rating" (int 1-10).'
    )
    user_prompt = (
        f'Analyze this party game prompt: "{prompt_text}"\n'
        "1. Is it clear and grammatically sound?\n"
        "2. How many valid real-world answers exist? (cardinality)\n"
        "3. Give 3-5 example answers.\n"
        "4. Rate party fun from 1 to 10."
    )
    parsed = query_llm_json(system_prompt=system_prompt, user_prompt=user_prompt, timeout=timeout, max_tokens=280)
    if parsed is not None:
        return parsed
    return {
        "clear": True,
        "cardinality": 15,
        "examples": [],
        "fun_rating": 8,
    }
