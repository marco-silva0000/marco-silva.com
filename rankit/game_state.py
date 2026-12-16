"""Redis-backed game state engine for 'Rank It!' (ito cooperative party game).

Mechanics:
- Players are dealt secret numbered cards from 1 to 100 without duplicates.
- The team is presented with a theme/spectrum from 1 (lowest) to 100 (highest).
- Players communicate clues/hints without saying numerical values.
- Players play cards into the central Timeline when they believe their number is next.
- Ascending plays succeed; if a played number is lower than a previous one, it clashes and loses a life!
- The goal is to survive and clear all levels together!
"""

import copy
import json
import os
import random
import time
import uuid
from typing import Any, Optional

import redis

from gamerooms.ai_helpers import generate_rankit_ai_prompt, generate_rankit_reveal_commentary
from gamerooms.language_support import normalize_language_code
from gamerooms.player_colors import (
    assign_distinct_player_color,
    get_player_initials,
    is_valid_color_hex,
)
from gamerooms.prompt_engine.evaluator import get_ai_status
from website.version import VERSION_COUNTER

from .prompts import ALL_PACK_IDS, SAFE_PACK_IDS, get_random_prompt

_redis = None
_fallback_store: dict[str, str] = {}

DEFAULT_SETTINGS: dict[str, Any] = {
    "cards_per_player": "level_based",  # "level_based" (1 card at lvl 1, 2 at lvl 2, etc.) or "1", "2", "3"
    "starting_lives": 3,
    "target_levels": 3,  # 0 = endless / until defeat
    "pack": "mix",  # Legacy single-pack key kept in sync with "packs"
    "packs": list(SAFE_PACK_IDS),  # Multi-pack selection across themed scales
    "allow_nsfw": False,  # Opt-in toggle for adult / spicy 18+ cards
    "round_timer": 0,  # 0 = untimed discussion, or 60, 90, 120s
    "ai_prompts": False,
    "custom_theme": "",
    "ai_commentary": True,
}


def normalize_packs(
    raw_packs: Any = None,
    fallback_pack: str = "mix",
    allow_nsfw: bool = False,
) -> list[str]:
    """Normalize multi-pack list or legacy pack string, respecting allow_nsfw."""
    if isinstance(raw_packs, (list, tuple, set)):
        cleaned = {str(p).strip().lower() for p in raw_packs if str(p).strip()}
        if "mix" in cleaned:
            base = list(SAFE_PACK_IDS)
            if allow_nsfw:
                base.append("nsfw")
            return base
        ordered = [pid for pid in ALL_PACK_IDS if pid in cleaned and (allow_nsfw or pid != "nsfw")]
        if ordered:
            return ordered
        return list(SAFE_PACK_IDS)

    fb = str(fallback_pack or "mix").strip().lower()
    if fb == "nsfw":
        return ["nsfw"] if allow_nsfw else list(SAFE_PACK_IDS)
    if fb in SAFE_PACK_IDS:
        return [fb]
    base = list(SAFE_PACK_IDS)
    if allow_nsfw:
        base.append("nsfw")
    return base


def get_redis_client():
    global _redis
    if _redis is None:
        redis_url = os.environ.get("REDIS_URL", "redis://localhost:6379/0")
        try:
            r = redis.from_url(redis_url, socket_connect_timeout=1.5, socket_timeout=1.5)
            r.ping()
            _redis = r
        except Exception:
            _redis = False
    return _redis if _redis is not False else None


def get_game(code: str) -> dict[str, Any]:
    code = code.upper()
    r = get_redis_client()
    raw = None
    if r:
        try:
            raw = r.get(f"rankit:{code}")
        except Exception:
            raw = None
    if raw is None:
        raw = _fallback_store.get(f"rankit:{code}")

    if raw:
        try:
            data = json.loads(raw if isinstance(raw, str) else raw.decode())
            data.setdefault("version_counter", VERSION_COUNTER)
            return data
        except Exception:
            pass
    return create_game(code)


def save_game(code: str, state: dict[str, Any]) -> None:
    code = code.upper()
    state["updated_at"] = time.time()
    state["version_counter"] = VERSION_COUNTER
    raw = json.dumps(state)
    r = get_redis_client()
    if r:
        try:
            r.set(f"rankit:{code}", raw, ex=86400 * 3)
        except Exception:
            pass
    _fallback_store[f"rankit:{code}"] = raw


def create_game(code: str, title: str = "", password: str = "", language: str = "en") -> dict[str, Any]:
    code = code.upper()
    norm_lang = normalize_language_code(language)
    state: dict[str, Any] = {
        "code": code,
        "title": title or f"Rank It! Room {code}",
        "password": password,
        "language": norm_lang,
        "creator": None,
        "creator_id": None,
        "phase": "lobby",  # "lobby", "staging", "playing", "level_success", "gameover"
        "level": 1,
        "lives": 3,
        "max_lives": 3,
        "highest_played_number": 0,
        "settings": copy.deepcopy(DEFAULT_SETTINGS),
        "players": {},
        "next_player_seq": 1,
        "current_prompt": None,
        "used_prompt_ids": [],
        "used_prompt_titles": [],
        "ai_commentary": "",
        "timeline": [],  # Chronological order of played cards
        "timeline_revealed": False,
        "pending_swap": None,
        "level_history": [],  # Archives of past levels
        "activity_log": [],
        "round_countdown_until": None,
        "round_started_at": None,
        "last_advanced_from_level": None,
        "last_advance_timestamp": 0.0,
        "version_counter": VERSION_COUNTER,
        "created_at": time.time(),
        "updated_at": time.time(),
    }
    save_game(code, state)
    return state


def append_event(state: dict[str, Any], author: str, text: str) -> None:
    events = state.setdefault("activity_log", [])
    events.append(
        {
            "id": uuid.uuid4().hex[:8],
            "author": author,
            "text": text,
            "timestamp": time.time(),
        }
    )
    if len(events) > 60:
        state["activity_log"] = events[-60:]


def find_player_by_token(state: dict[str, Any], token: Optional[str]) -> Optional[dict[str, Any]]:
    if not token:
        return None
    for p in state.get("players", {}).values():
        if p.get("token") == token:
            return p
    return None


def find_player_by_name(state: dict[str, Any], name: Optional[str]) -> Optional[dict[str, Any]]:
    if not name:
        return None
    lowered = name.strip().lower()
    for p in state.get("players", {}).values():
        if p.get("name", "").strip().lower() == lowered:
            return p
    return None


def _unique_name(state: dict[str, Any], raw_name: str, exclude_pid: Optional[str] = None) -> str:
    base = (raw_name or "Player").strip()[:28] or "Player"
    existing = {p["name"].lower() for pid, p in state.get("players", {}).items() if pid != exclude_pid}
    if base.lower() not in existing:
        return base
    i = 2
    while f"{base} {i}".lower() in existing:
        i += 1
    return f"{base} {i}"


def add_player(
    state: dict[str, Any],
    name: str,
    token: Optional[str] = None,
    is_admin: bool = False,
    channel_name: str = "",
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    """Add or reconnect a player; assigns distinct badge color and initials."""
    existing = find_player_by_token(state, token)
    if existing:
        existing["connected"] = True
        if channel_name:
            existing["channel_name"] = channel_name
        if is_admin:
            existing["is_admin"] = True
        # Ensure color and initials are set
        if not existing.get("color"):
            existing["color"] = assign_distinct_player_color(state.get("players", {}))
        if not existing.get("initials"):
            existing["initials"] = get_player_initials(existing.get("name"))
        deal_cards_to_player(state, existing)
        save_game(state["code"], state)
        return state, existing, False

    by_name = find_player_by_name(state, name)
    if by_name:
        is_host_reconnect = is_admin and (by_name.get("is_admin") or by_name.get("id") == state.get("creator_id"))
        if is_host_reconnect or not by_name.get("connected", False) or state.get("phase") in ("lobby", "waiting", None):
            by_name["connected"] = True
            if channel_name:
                by_name["channel_name"] = channel_name
            if is_admin:
                by_name["is_admin"] = True
            if not by_name.get("color"):
                by_name["color"] = assign_distinct_player_color(state.get("players", {}))
            if not by_name.get("initials"):
                by_name["initials"] = get_player_initials(by_name.get("name"))
            deal_cards_to_player(state, by_name)
            save_game(state["code"], state)
            return state, by_name, False

    seq = state.get("next_player_seq", 1)
    pid = f"p{seq}"
    state["next_player_seq"] = seq + 1

    clean_name = _unique_name(state, name)
    has_any_admin = any(p.get("is_admin") for p in state.get("players", {}).values())
    grant_admin = bool(is_admin or not has_any_admin)

    assigned_color = assign_distinct_player_color(state.get("players", {}))
    player = {
        "id": pid,
        "name": clean_name,
        "token": token or uuid.uuid4().hex[:20],
        "color": assigned_color,
        "initials": get_player_initials(clean_name),
        "is_admin": grant_admin,
        "is_spectator": False,
        "connected": True,
        "channel_name": channel_name or None,
        "hand": [],  # Cards dealt for current level
    }
    state.setdefault("players", {})[pid] = player

    if grant_admin and not state.get("creator_id"):
        state["creator_id"] = pid
        state["creator"] = clean_name

    append_event(state, "System", f"👋 {clean_name} joined the room.")
    deal_cards_to_player(state, player)
    save_game(state["code"], state)
    return state, player, True


def is_player_admin(state: dict[str, Any], player: Optional[dict[str, Any]]) -> bool:
    if not player:
        return False
    return bool(player.get("is_admin") or player.get("id") == state.get("creator_id"))


def update_settings(state: dict[str, Any], new_settings: dict[str, Any]) -> None:
    settings = state.setdefault("settings", copy.deepcopy(DEFAULT_SETTINGS))
    for k in (
        "cards_per_player",
        "starting_lives",
        "target_levels",
        "allow_nsfw",
        "round_timer",
        "ai_prompts",
        "ai_commentary",
    ):
        if k in new_settings:
            settings[k] = (
                bool(new_settings[k]) if k in ("allow_nsfw", "ai_prompts", "ai_commentary") else new_settings[k]
            )

    allow_nsfw = bool(settings.get("allow_nsfw", False))
    if "packs" in new_settings and isinstance(new_settings["packs"], (list, tuple, set)):
        raw_list = [str(p).strip().lower() for p in new_settings["packs"] if str(p).strip()]
        if "nsfw" in raw_list and "allow_nsfw" not in new_settings:
            allow_nsfw = True
            settings["allow_nsfw"] = True
        resolved = normalize_packs(raw_list, allow_nsfw=allow_nsfw)
        settings["packs"] = resolved
        settings["pack"] = resolved[0] if len(resolved) == 1 else "mix"
    elif "pack" in new_settings:
        settings["pack"] = str(new_settings["pack"])
        if settings["pack"] == "nsfw" and "allow_nsfw" not in new_settings:
            allow_nsfw = True
            settings["allow_nsfw"] = True
        settings["packs"] = normalize_packs(None, settings["pack"], allow_nsfw=allow_nsfw)
    else:
        existing_packs = settings.get("packs")
        settings["packs"] = normalize_packs(existing_packs, settings.get("pack", "mix"), allow_nsfw=allow_nsfw)

    if "custom_theme" in new_settings:
        settings["custom_theme"] = str(new_settings["custom_theme"] or "").strip()[:80]

    # If starting lives changed in lobby, sync state lives
    if state.get("phase") == "lobby":
        try:
            lives = int(settings.get("starting_lives", 3))
            state["lives"] = max(1, min(lives, 5))
            state["max_lives"] = state["lives"]
        except Exception:
            pass

    save_game(state["code"], state)


def change_player_color(
    state: dict[str, Any],
    target_player_id: str,
    new_color: str,
    requested_by_admin: bool = False,
    requester_player_id: str = "",
) -> bool:
    """Allow player to pick their badge color, or host to reassign any player's color."""
    if not is_valid_color_hex(new_color):
        return False

    player = state.get("players", {}).get(target_player_id)
    if not player:
        return False

    # Check permission: self or admin
    if target_player_id != requester_player_id and not requested_by_admin:
        return False

    player["color"] = new_color.strip()
    save_game(state["code"], state)
    return True


def _compute_cards_for_player(state: dict[str, Any]) -> int:
    cfg = state.get("settings", {}).get("cards_per_player", "level_based")
    if cfg == "level_based":
        return max(1, min(state.get("level", 1), 5))
    try:
        return max(1, min(int(cfg), 4))
    except Exception:
        return 1


def deal_cards_to_player(state: dict[str, Any], player: dict[str, Any]) -> bool:
    """Deal cards to a non-spectator player mid-level if they currently have an empty hand."""
    if (
        state.get("phase") != "playing"
        or state.get("timeline_revealed", False)
        or player.get("is_spectator", False)
        or player.get("hand")
    ):
        return False

    used_numbers = set()
    for p in state.get("players", {}).values():
        for c in p.get("hand", []):
            num = c.get("number")
            if isinstance(num, int):
                used_numbers.add(num)
    for entry in state.get("timeline", []):
        num = entry.get("number")
        if isinstance(num, int):
            used_numbers.add(num)

    available = [n for n in range(1, 101) if n not in used_numbers]
    needed = min(_compute_cards_for_player(state), len(available))
    if needed <= 0:
        return False

    p_numbers = sorted(random.sample(available, needed))
    player["hand"] = [
        {
            "card_id": f"c_{uuid.uuid4().hex[:8]}",
            "number": num,
            "clue": "",
            "played": False,
        }
        for num in p_numbers
    ]
    append_event(state, "System", f"🃏 {player['name']} was dealt {needed} card(s) for the current level.")
    return True


def _select_level_prompt(state: dict[str, Any], prefer_ai: bool = False) -> dict[str, Any]:
    """Select next spectrum prompt, using AI when enabled or themed, with curated fallback."""
    settings = state.get("settings", {})
    allow_nsfw = bool(settings.get("allow_nsfw", False))
    packs = normalize_packs(settings.get("packs"), settings.get("pack", "mix"), allow_nsfw=allow_nsfw)
    language = state.get("language", "en")
    custom_theme = str(settings.get("custom_theme") or "").strip()
    used_ids = state.get("used_prompt_ids", [])
    used_titles = list(state.get("used_prompt_titles", []))

    prompt: Optional[dict[str, Any]] = None
    if prefer_ai or settings.get("ai_prompts") or custom_theme:
        prompt = generate_rankit_ai_prompt(
            pack=packs,
            language=language,
            allow_nsfw=allow_nsfw,
            used_titles=used_titles,
            custom_theme=custom_theme,
        )

    if prompt is None:
        prompt = get_random_prompt(
            pack=packs,
            allow_nsfw=allow_nsfw,
            used_ids=used_ids,
            language=language,
        )

    title = str(prompt.get("title") or "").strip()
    if title:
        titles = state.setdefault("used_prompt_titles", [])
        titles.append(title)
        if len(titles) > 25:
            state["used_prompt_titles"] = titles[-25:]
    return prompt


def start_level(state: dict[str, Any], from_level: Optional[int] = None) -> bool:
    """Deal drafted cards and schedule a synchronized 4-second round countdown."""
    now = time.time()
    cur_level = state.get("level", 1)

    # Idempotency check: drop stale clicks from previously advanced levels
    if from_level is not None and from_level < cur_level:
        return False

    # Debounce spam clicks within 2.0s for the exact same level
    if state.get("last_advanced_from_level") == cur_level and (now - state.get("last_advance_timestamp", 0.0)) < 2.0:
        return False

    state["last_advanced_from_level"] = cur_level
    state["last_advance_timestamp"] = now

    # Reset level runtime
    state["highest_played_number"] = 0
    state["timeline"] = []
    state["timeline_revealed"] = False
    state["pending_swap"] = None

    # Every non-spectator player in the room receives cards, even if briefly reconnecting
    eligible_players = [p for p in state.get("players", {}).values() if not p.get("is_spectator", False)]
    if not eligible_players:
        return False

    cards_per_player = min(_compute_cards_for_player(state), max(1, 100 // len(eligible_players)))
    total_cards = min(len(eligible_players) * cards_per_player, 100)

    # Draft unique random numbers without replacement from 1 to 100
    drafted_numbers = random.sample(range(1, 101), total_cards)
    random.shuffle(drafted_numbers)

    # Distribute cards to players
    for p in state.get("players", {}).values():
        p["hand"] = []

    for idx, p in enumerate(eligible_players):
        slice_start = idx * cards_per_player
        slice_end = slice_start + cards_per_player
        p_numbers = drafted_numbers[slice_start:slice_end]
        # Sort internally for smooth player readability
        p_numbers.sort()

        p["hand"] = [
            {
                "card_id": f"c_{uuid.uuid4().hex[:8]}",
                "number": num,
                "clue": "",
                "played": False,
            }
            for num in p_numbers
        ]

    # Pick prompt for this level
    prompt = _select_level_prompt(state)
    state["current_prompt"] = prompt
    state["ai_commentary"] = ""
    state.setdefault("used_prompt_ids", []).append(prompt["id"])

    # Scheduled Synchronized Countdown: 4 seconds staging
    state["round_countdown_until"] = now + 4.0
    state["round_started_at"] = now + 4.0
    state["phase"] = "playing"

    append_event(
        state,
        "System",
        f"🚀 Level {cur_level} started! Theme: '{prompt['title']}'. (Each player has {cards_per_player} cards).",
    )
    save_game(state["code"], state)
    return True


def reroll_prompt(state: dict[str, Any], prefer_ai: bool = True) -> tuple[bool, str]:
    """Draw a fresh spectrum theme mid-level and return unrevealed timeline cards to players' hands."""
    if state.get("phase") != "playing" or state.get("timeline_revealed", False):
        return False, "Theme can only be changed before the timeline is revealed."

    for item in state.get("timeline", []):
        p = state.get("players", {}).get(item.get("player_id", ""))
        if p:
            for c in p.get("hand", []):
                if c.get("card_id") == item.get("card_id"):
                    c["played"] = False

    state["timeline"] = []
    state["pending_swap"] = None
    state["ai_commentary"] = ""
    prompt = _select_level_prompt(state, prefer_ai=prefer_ai)
    state["current_prompt"] = prompt
    state.setdefault("used_prompt_ids", []).append(prompt["id"])

    append_event(state, "Host", f"🎲 Host drew a new theme: '{prompt['title']}'.")
    save_game(state["code"], state)
    return True, "Theme updated!"


def set_card_clue(state: dict[str, Any], player_id: str, card_id: str, clue_text: str) -> bool:
    """Player sets or updates an optional hint/clue for their secret card."""
    player = state.get("players", {}).get(player_id)
    if not player:
        return False

    clean_clue = " ".join((clue_text or "").split()).strip()[:100]
    for c in player.get("hand", []):
        if c.get("card_id") == card_id:
            c["clue"] = clean_clue
            save_game(state["code"], state)
            return True
    return False


def play_card(
    state: dict[str, Any],
    player_id: str,
    card_id: str,
    position: Optional[int] = None,
    clue: Optional[str] = None,
) -> tuple[bool, str]:
    """Place a card onto the central timeline at a specific position (face-down during discussion)."""
    if state.get("phase") != "playing":
        return False, "Not currently in playing phase."

    if state.get("timeline_revealed", False):
        return False, "Timeline already revealed for this level."

    player = state.get("players", {}).get(player_id)
    if not player:
        return False, "Player not found."

    target_card = None
    for c in player.get("hand", []):
        if c.get("card_id") == card_id and not c.get("played", False):
            target_card = c
            break

    if not target_card:
        return False, "Card not found or already played."

    if clue is not None:
        target_card["clue"] = " ".join(clue.split()).strip()[:100]

    # Mark as played in hand
    target_card["played"] = True
    number = target_card["number"]
    card_clue = target_card.get("clue", "")

    timeline_entry = {
        "card_id": card_id,
        "number": number,
        "player_id": player["id"],
        "player_name": player["name"],
        "player_color": player.get("color", "#3b82f6"),
        "player_initials": player.get("initials") or get_player_initials(player["name"]),
        "clue": card_clue,
        "revealed": False,
        "is_clash": False,
        "played_at": time.time(),
    }
    timeline = state.setdefault("timeline", [])
    if position is None:
        insert_idx = len(timeline)
    else:
        insert_idx = max(0, min(int(position), len(timeline)))
    timeline.insert(insert_idx, timeline_entry)

    if insert_idx < len(timeline) - 1 and state.get("pending_swap"):
        state["pending_swap"] = None

    # Log placement event without revealing the secret number!
    clue_suffix = f' (Clue: "{card_clue}")' if card_clue else ""
    append_event(
        state,
        "System",
        f"🃏 {player['name']} placed a card at position #{insert_idx + 1}{clue_suffix}.",
    )
    save_game(state["code"], state)
    return True, "Card placed on timeline."


def retract_card(state: dict[str, Any], player_id: str, card_id: str) -> tuple[bool, str]:
    """Take a placed card back into the player's hand before reveal."""
    if state.get("timeline_revealed", False):
        return False, "Cannot retract card after timeline is revealed."

    player = state.get("players", {}).get(player_id)
    if not player:
        return False, "Player not found."

    is_admin = is_player_admin(state, player)

    # Find in timeline
    timeline = state.get("timeline", [])
    entry_idx = None
    target_entry = None
    for idx, entry in enumerate(timeline):
        if entry.get("card_id") == card_id:
            if entry.get("player_id") == player_id or is_admin:
                entry_idx = idx
                target_entry = entry
                break
            else:
                return False, "You can only retract your own cards."

    if entry_idx is None or target_entry is None:
        return False, "Card not found in timeline."

    # Remove from timeline
    timeline.pop(entry_idx)

    # Mark unplayed in player hand
    target_player = state.get("players", {}).get(target_entry["player_id"])
    if target_player:
        for c in target_player.get("hand", []):
            if c.get("card_id") == card_id:
                c["played"] = False
                break

    # Clear any pending swap because removing a card shifts subsequent indices
    if state.get("pending_swap"):
        state["pending_swap"] = None

    append_event(state, "System", f"↩️ {player['name']} took their card back into their hand.")
    save_game(state["code"], state)
    return True, "Card retracted."


def propose_swap(state: dict[str, Any], player_id: str, idx_a: int, idx_b: int) -> tuple[bool, str]:
    """Propose swapping two cards in the timeline during group discussion."""
    if state.get("phase") != "playing":
        return False, "Not currently in playing phase."

    if state.get("timeline_revealed", False):
        return False, "Cannot swap cards after timeline is revealed."

    player = state.get("players", {}).get(player_id)
    if not player:
        return False, "Player not found."

    timeline = state.get("timeline", [])
    if len(timeline) < 2:
        return False, "At least two cards must be on the timeline to swap."

    if not (0 <= idx_a < len(timeline) and 0 <= idx_b < len(timeline)):
        return False, "Invalid card indices."

    if idx_a == idx_b:
        return False, "Cannot swap a card with itself."

    card_a = timeline[idx_a]
    card_b = timeline[idx_b]

    state["pending_swap"] = {
        "swap_id": str(uuid.uuid4())[:8],
        "proposer_id": player_id,
        "proposer_name": player["name"],
        "idx_a": idx_a,
        "idx_b": idx_b,
        "card_a_player": card_a["player_name"],
        "card_a_clue": card_a.get("clue", ""),
        "card_b_player": card_b["player_name"],
        "card_b_clue": card_b.get("clue", ""),
        "proposed_at": time.time(),
    }

    clue_a_str = f': "{card_a["clue"]}"' if card_a.get("clue") else ""
    clue_b_str = f': "{card_b["clue"]}"' if card_b.get("clue") else ""
    desc_a = f"#{idx_a + 1} ({card_a['player_name']}{clue_a_str})"
    desc_b = f"#{idx_b + 1} ({card_b['player_name']}{clue_b_str})"
    append_event(
        state,
        "System",
        f"🔄 {player['name']} proposed swapping {desc_a} ⇄ {desc_b}. Moderator/Host may approve based on consensus.",
    )
    save_game(state["code"], state)
    return True, "Swap proposed."


def approve_swap(state: dict[str, Any], player_id: str) -> tuple[bool, str]:
    """Host/moderator approves the pending swap proposal based on discussion and consensus."""
    player = state.get("players", {}).get(player_id)
    if not player or not is_player_admin(state, player):
        return False, "Only the host/moderator can approve swap proposals."

    pending = state.get("pending_swap")
    if not pending:
        return False, "No pending swap proposal to approve."

    if state.get("timeline_revealed", False):
        return False, "Timeline already revealed."

    timeline = state.get("timeline", [])
    idx_a = pending.get("idx_a", -1)
    idx_b = pending.get("idx_b", -1)

    if not (0 <= idx_a < len(timeline) and 0 <= idx_b < len(timeline)):
        state["pending_swap"] = None
        save_game(state["code"], state)
        return False, "Indices are no longer valid."

    timeline[idx_a], timeline[idx_b] = timeline[idx_b], timeline[idx_a]
    state["pending_swap"] = None

    append_event(
        state,
        "System",
        f"👑 Host approved swap: #{idx_a + 1} and #{idx_b + 1} have exchanged places!",
    )
    save_game(state["code"], state)
    return True, "Swap approved."


def reject_swap(state: dict[str, Any], player_id: str) -> tuple[bool, str]:
    """Host/moderator or the original proposer dismisses the pending swap."""
    player = state.get("players", {}).get(player_id)
    if not player:
        return False, "Player not found."

    pending = state.get("pending_swap")
    if not pending:
        return False, "No pending swap to dismiss."

    is_admin = is_player_admin(state, player)
    is_proposer = pending.get("proposer_id") == player_id

    if not (is_admin or is_proposer):
        return False, "Only the host or proposer can dismiss this swap."

    idx_a = pending.get("idx_a", 0)
    idx_b = pending.get("idx_b", 0)
    state["pending_swap"] = None
    append_event(
        state,
        "System",
        f"❌ Proposed swap between #{idx_a + 1} and #{idx_b + 1} was dismissed.",
    )
    save_game(state["code"], state)
    return True, "Swap dismissed."


def move_timeline_card(state: dict[str, Any], player_id: str, from_idx: int, to_idx: int) -> tuple[bool, str]:
    """Host/moderator directly moves a card from one position to another in the timeline."""
    player = state.get("players", {}).get(player_id)
    if not player or not is_player_admin(state, player):
        return False, "Only the host/moderator can reorder the timeline."

    if state.get("timeline_revealed", False):
        return False, "Timeline already revealed."

    timeline = state.get("timeline", [])
    if not (0 <= from_idx < len(timeline) and 0 <= to_idx < len(timeline)):
        return False, "Invalid positions."

    if from_idx == to_idx:
        return True, "No change."

    item = timeline.pop(from_idx)
    timeline.insert(to_idx, item)
    state["pending_swap"] = None  # Clear any pending swap to prevent stale indices

    append_event(
        state,
        "System",
        f"👑 Host reordered timeline: shifted #{from_idx + 1} ({item['player_name']}) to position #{to_idx + 1}.",
    )
    save_game(state["code"], state)
    return True, "Timeline reordered."


def reveal_timeline(state: dict[str, Any], player_id: str) -> tuple[bool, str]:
    """Host/moderator reveals all cards and validates strictly ascending order."""
    player = state.get("players", {}).get(player_id)
    if not player or not is_player_admin(state, player):
        return False, "Only the host/moderator can reveal the timeline."

    if state.get("phase") != "playing":
        return False, "Not in playing phase."

    if state.get("timeline_revealed", False):
        return False, "Timeline already revealed."

    timeline = state.get("timeline", [])
    if not timeline:
        return False, "No cards on timeline to reveal."

    state["timeline_revealed"] = True
    state["pending_swap"] = None

    prev_num = -1
    clashes = 0

    for card in timeline:
        card["revealed"] = True
        num = card["number"]
        if num < prev_num:
            card["is_clash"] = True
            clashes += 1
            state["lives"] = max(0, state.get("lives", 1) - 1)
        else:
            card["is_clash"] = False
            prev_num = num

    if clashes == 0:
        append_event(
            state,
            "System",
            f"✨ Flawless Reveal! All {len(timeline)} cards placed in strictly ascending order!",
        )
    else:
        remaining_lives = state.get("lives", 0)
        append_event(
            state,
            "System",
            f"💥 Reveal complete: {clashes} clash(es) detected! Lost {clashes} life/lives (❤️ {remaining_lives} left).",
        )

    if state.get("settings", {}).get("ai_commentary", True):
        prompt_title = str((state.get("current_prompt") or {}).get("title") or "")
        state["ai_commentary"] = generate_rankit_reveal_commentary(
            prompt_title=prompt_title,
            timeline_entries=timeline,
            clashes=clashes,
            lives_left=state.get("lives", 0),
            language=state.get("language", "en"),
        )
    else:
        state["ai_commentary"] = ""

    # Check game over vs level cleared
    if state.get("lives", 0) <= 0:
        state["phase"] = "gameover"
        append_event(state, "System", "💀 Game Over! The group ran out of lives.")
        save_game(state["code"], state)
        return True, "Game Over."

    cur_level = state.get("level", 1)
    target = state.get("settings", {}).get("target_levels", 3)
    state.setdefault("level_history", []).append(
        {
            "level": cur_level,
            "prompt": state.get("current_prompt"),
            "timeline": copy.deepcopy(timeline),
            "lives_left": state["lives"],
        }
    )

    if target and cur_level >= target:
        state["phase"] = "victory"
        append_event(
            state,
            "System",
            f"🏆 GRAND VICTORY! The team cleared all {target} levels with {state['lives']} lives remaining!",
        )
    else:
        state["phase"] = "level_success"
        state["cleared_level"] = cur_level
        state["level"] = cur_level + 1
        append_event(
            state,
            "System",
            f"🎉 LEVEL {cur_level} CLEARED! Ready for Level {cur_level + 1}!",
        )

    save_game(state["code"], state)
    return True, "Timeline revealed and validated."


def play_again(state: dict[str, Any]) -> None:
    """Reset match back to Level 1 in the lobby."""
    state["phase"] = "lobby"
    state["level"] = 1
    starting_lives = state.get("settings", {}).get("starting_lives", 3)
    state["lives"] = starting_lives
    state["max_lives"] = starting_lives
    state["highest_played_number"] = 0
    state["timeline"] = []
    state["timeline_revealed"] = False
    state["pending_swap"] = None
    state["level_history"] = []
    state["current_prompt"] = None
    state["used_prompt_titles"] = []
    state["ai_commentary"] = ""
    state["round_countdown_until"] = None
    state["round_started_at"] = None
    state["last_advanced_from_level"] = None
    for p in state.get("players", {}).values():
        p["hand"] = []
    append_event(state, "System", "🔄 Match reset. Host returned room to lobby.")
    save_game(state["code"], state)


def kick_player(state: dict[str, Any], player_id: str) -> None:
    if player_id in state.get("players", {}):
        pname = state["players"][player_id].get("name", "Player")
        del state["players"][player_id]
        append_event(state, "System", f"👢 {pname} was removed from the room.")
        save_game(state["code"], state)


def transfer_host(state: dict[str, Any], new_host_id: str) -> None:
    if new_host_id in state.get("players", {}):
        for pid, p in state["players"].items():
            p["is_admin"] = pid == new_host_id
        state["creator_id"] = new_host_id
        state["creator"] = state["players"][new_host_id]["name"]
        append_event(state, "System", f"👑 Room host transferred to {state['creator']}.")
        save_game(state["code"], state)


def get_sanitized_player_view(state: dict[str, Any], viewer_id: Optional[str] = None) -> dict[str, Any]:
    """Return player state, masking other players' unplayed cards for zero spoilers!"""
    view = copy.deepcopy(state)
    view["server_time"] = time.time()

    viewer = None
    sanitized_players = []

    # Phase determines spoiler rules: in 'gameover' or 'victory', all numbers reveal!
    reveal_all = view.get("phase") in ("gameover", "victory")
    timeline_revealed = bool(view.get("timeline_revealed", False)) or reveal_all

    for pid, p in view.get("players", {}).items():
        is_viewer = pid == viewer_id
        sanitized_hand = []

        for card in p.get("hand", []):
            card_copy = copy.deepcopy(card)
            # If not viewer's own hand and timeline is not revealed: hide number!
            if not is_viewer and not timeline_revealed:
                card_copy["number"] = None
            sanitized_hand.append(card_copy)

        p_copy = {
            "id": p["id"],
            "name": p["name"],
            "color": p.get("color", "#3b82f6"),
            "initials": p.get("initials") or get_player_initials(p["name"]),
            "is_admin": bool(p.get("is_admin")),
            "is_spectator": bool(p.get("is_spectator")),
            "connected": bool(p.get("connected", True)),
            "cards_count": len([c for c in p.get("hand", []) if not c.get("played", False)]),
            "hand": sanitized_hand,
        }

        if is_viewer:
            viewer = p_copy
        sanitized_players.append(p_copy)

    # Sanitize timeline: mask numbers if timeline is not yet revealed and not owner
    sanitized_timeline = []
    for item in view.get("timeline", []):
        c_item = copy.deepcopy(item)
        is_owner = c_item.get("player_id") == viewer_id
        if not timeline_revealed and not is_owner:
            c_item["number"] = None
        sanitized_timeline.append(c_item)

    view["timeline"] = sanitized_timeline
    view["timeline_revealed"] = timeline_revealed
    view["ai_commentary"] = state.get("ai_commentary", "") if timeline_revealed else ""
    view["ai_status"] = get_ai_status()
    view["cleared_level"] = state.get("cleared_level")
    view["pending_swap"] = view.get("pending_swap")
    view["players"] = sanitized_players
    view["viewer"] = viewer
    if isinstance(view.get("settings"), dict):
        s_cfg = view["settings"]
        s_cfg["packs"] = normalize_packs(
            s_cfg.get("packs"),
            s_cfg.get("pack", "mix"),
            allow_nsfw=bool(s_cfg.get("allow_nsfw", False)),
        )
    return view
