"""SmartN Game State Engine.

Redis-backed state machine and game logic:
- Zero-spoiler sanitization for secret answers
- Dual mode: Multi-Device WebSocket and Single-Device Pass & Play
- Push-your-luck mechanics: Answer vs Pass & Bank
- Yes/No scoring flexibility (standard find-true vs prediction scoring)
- Chat answer parsing and host arbitration
"""

import copy
import json
import logging
import random
import re
import time
import uuid
from typing import Any

from django.core.cache import cache

from gamerooms.ai_helpers import (
    clarify_smartn_capsule_with_ai,
    generate_smartn_ai_card,
    generate_smartn_round_commentary,
    match_smartn_chat_with_ai,
)
from gamerooms.player_colors import assign_distinct_player_color, get_player_initials
from gamerooms.prompt_engine.evaluator import get_ai_status
from gamerooms.question_heat import pick_weighted_question
from smartn.questions import SMARTN_QUESTIONS, get_deck

logger = logging.getLogger(__name__)

REDIS_PREFIX = "smartn:game:"
ROOM_EXPIRY_SECONDS = 86400  # 24 hours

CURATED_PACK_IDS = ("geo", "media", "science", "history", "food", "sports")
SMART10_FI_PACK_IDS = ("historia", "internetkulture", "luonto", "sciencefi", "kysymykset")
ALL_PACK_IDS = CURATED_PACK_IDS + SMART10_FI_PACK_IDS

DEFAULT_SETTINGS = {
    "mode": "multi_device",  # "multi_device" | "single_device"
    "pack": "mix",  # Legacy single-pack key kept in sync with "packs"
    "packs": list(ALL_PACK_IDS),  # Multi-pack selection across curated + digitized Smart10 FI decks
    "type_filter": "all",  # "all" | "order" | "true_false" | "number" | "match"
    "yes_no_scoring": "standard",  # "standard" (true only) | "prediction" (predict true/false)
    "count_filter": "all",  # "all" | "exactly_10"
    "target_score": 20,  # points to win match
    "turn_timer": 0,  # 0 = untimed, or 30/45/60s
    "ai_cards": False,
    "custom_theme": "",
    "ai_chat_matching": True,
    "ai_commentary": True,
}


def normalize_packs(raw_packs: Any = None, fallback_pack: str = "mix") -> list[str]:
    """Normalize a pack selection (list or legacy single pack string) to canonical pack IDs."""
    if isinstance(raw_packs, (list, tuple, set)):
        cleaned = {str(p).strip().lower() for p in raw_packs if str(p).strip()}
        if "mix" in cleaned:
            return list(ALL_PACK_IDS)
        ordered = [pid for pid in ALL_PACK_IDS if pid in cleaned]
        if ordered:
            return ordered
        return list(ALL_PACK_IDS)

    fb = str(fallback_pack or "mix").strip().lower()
    if fb in ALL_PACK_IDS:
        return [fb]
    return list(ALL_PACK_IDS)


PACK_CHOICES = [
    ("mix", "🎲 All Topics (Mixed)"),
    ("geo", "🌍 World Geography"),
    ("media", "🎬 Cinema, Movies & Pop Culture"),
    ("science", "🔬 Science, Nature & Space"),
    ("history", "🏛️ History & World Civilizations"),
    ("food", "🍕 Food, Cooking & Culinary"),
    ("sports", "⚽ Sports, Rules & Players"),
    ("historia", "📜 Historia (Finnish History Pack)"),
    ("internetkulture", "💻 Internet-kulture (Finnish Pack)"),
    ("luonto", "🌿 Luonto (Finnish Nature Pack)"),
    ("sciencefi", "🔬 Science FI (Finnish Science Pack)"),
    ("kysymykset", "❓ Kysymykset (Finnish Questions Pack)"),
]


def _get_cache_key(code: str) -> str:
    return f"{REDIS_PREFIX}{code.upper()}"


def get_game(code: str) -> dict[str, Any] | None:
    data = cache.get(_get_cache_key(code))
    if not data:
        return None
    if isinstance(data, str):
        try:
            return json.loads(data)
        except Exception:
            return None
    return data


def save_game(code: str, state: dict[str, Any]) -> None:
    cache.set(_get_cache_key(code), json.dumps(state), timeout=ROOM_EXPIRY_SECONDS)


def delete_game(code: str) -> None:
    cache.delete(_get_cache_key(code))


def append_event(
    state: dict[str, Any],
    sender: str,
    text: str,
    kind: str = "system",
    player_id: str | None = None,
    color: str | None = None,
    initials: str | None = None,
) -> dict[str, Any]:
    chat_log = state.setdefault("chat_log", [])
    entry = {
        "id": f"msg_{int(time.time() * 1000)}_{random.randint(100, 999)}",
        "sender": sender,
        "text": text,
        "kind": kind,
        "player_id": player_id,
        "color": color,
        "initials": initials,
        "ts": time.time(),
    }
    chat_log.append(entry)
    if len(chat_log) > 80:
        state["chat_log"] = chat_log[-80:]
    return entry


def find_player_by_token(state: dict[str, Any], token: str | None) -> dict[str, Any] | None:
    if not token or not state:
        return None
    for p in state.get("players", []):
        if p.get("token") == token:
            return p
    return None


def find_player_by_name(state: dict[str, Any], name: str | None) -> dict[str, Any] | None:
    if not name or not state:
        return None
    lowered = name.strip().lower()
    for p in state.get("players", []):
        if p.get("name", "").strip().lower() == lowered:
            return p
    return None


def find_player_by_id(state: dict[str, Any], pid: str | None) -> dict[str, Any] | None:
    if not pid or not state:
        return None
    for p in state.get("players", []):
        if p.get("id") == pid:
            return p
    return None


def create_game(code: str, host_name: str = "Host", settings: dict[str, Any] | None = None) -> dict[str, Any]:
    cfg = copy.deepcopy(DEFAULT_SETTINGS)
    if settings:
        cfg.update(settings)
        if "packs" in settings and isinstance(settings["packs"], (list, tuple, set)):
            cfg["packs"] = normalize_packs(settings["packs"])
            cfg["pack"] = cfg["packs"][0] if len(cfg["packs"]) == 1 else "mix"
        elif "pack" in settings:
            cfg["packs"] = normalize_packs(None, str(settings["pack"]))

    state: dict[str, Any] = {
        "code": code.upper(),
        "language": "en",
        "phase": "lobby",  # lobby, playing, round_summary, gameover
        "settings": cfg,
        "round_num": 0,
        "players": [],
        "current_player_id": None,
        "turn_order": [],
        "player_statuses": {},  # pid -> "active" | "passed" | "busted"
        "round_baskets": {},  # pid -> int unbanked round points
        "card": None,
        "revealed_capsules": {},  # slot_str -> revealed dict
        "used_question_ids": [],
        "used_prompt_texts": [],
        "ai_commentary": "",
        "ai_clarifications": [],
        "winner_id": None,
        "winner_name": None,
        "winner_reason": None,
        "chat_log": [],
        "created_at": time.time(),
        "updated_at": time.time(),
    }
    save_game(code, state)
    return state


def add_player(
    code_or_state: str | dict[str, Any],
    name: str,
    player_id: str | None = None,
    token: str | None = None,
    is_admin: bool = False,
    color: str | None = None,
    channel_name: str = "",
) -> tuple[dict[str, Any], dict[str, Any], bool]:
    if isinstance(code_or_state, dict):
        state = code_or_state
        code = state["code"]
    else:
        code = code_or_state.upper()
        state = get_game(code)
        if not state:
            state = create_game(code, host_name=name)

    players = state.setdefault("players", [])

    # 1. Check existing by token
    if token:
        existing = find_player_by_token(state, token)
        if existing:
            existing["connected"] = True
            if channel_name:
                existing["channel_name"] = channel_name
            if is_admin:
                existing["is_admin"] = True
            save_game(code, state)
            return state, existing, False

    # 2. Check existing by ID
    if player_id:
        existing = find_player_by_id(state, player_id)
        if existing:
            existing["connected"] = True
            existing["name"] = name
            if channel_name:
                existing["channel_name"] = channel_name
            if is_admin:
                existing["is_admin"] = True
            save_game(code, state)
            return state, existing, False

    # 3. Check existing by name (reconnect if disconnected or lobby)
    by_name = find_player_by_name(state, name)
    if by_name and (not by_name.get("connected", False) or state.get("phase") == "lobby"):
        by_name["connected"] = True
        if channel_name:
            by_name["channel_name"] = channel_name
        if is_admin:
            by_name["is_admin"] = True
        save_game(code, state)
        return state, by_name, False

    # 4. Create new player
    p_color = color or assign_distinct_player_color(players)
    new_pid = player_id or f"p{len(players) + 1}_{uuid.uuid4().hex[:6]}"
    p_token = token or uuid.uuid4().hex[:12]

    player = {
        "id": new_pid,
        "token": p_token,
        "name": name,
        "is_admin": is_admin or len(players) == 0,
        "color": p_color,
        "initials": get_player_initials(name),
        "score": 0,
        "connected": True,
        "is_spectator": False,
        "channel_name": channel_name,
    }
    players.append(player)
    append_event(
        state,
        "System",
        f"👋 {name} joined the Smartbox.",
        player_id=new_pid,
        color=p_color,
        initials=player["initials"],
    )
    save_game(code, state)
    return state, player, True


def add_offline_player(code: str, name: str, color: str | None = None) -> tuple[bool, str, dict[str, Any] | None]:
    """Add an offline player to the room roster for Single Device / Couch Pass & Play mode."""
    state = get_game(code)
    if not state:
        return False, "Room not found.", None

    clean_name = " ".join(str(name or "").strip().split())[:30]
    if not clean_name:
        return False, "Please enter a valid player name.", state

    players = state.setdefault("players", [])
    if len(players) >= 20:
        return False, "Room is full (maximum 20 players).", state

    if any(p["name"].strip().lower() == clean_name.lower() for p in players):
        return False, f"A player named '{clean_name}' is already in the game.", state

    p_color = color or assign_distinct_player_color(players)
    new_pid = f"offline_{len(players) + 1}_{uuid.uuid4().hex[:6]}"
    p_token = f"tok_off_{uuid.uuid4().hex[:10]}"

    player = {
        "id": new_pid,
        "token": p_token,
        "name": clean_name,
        "is_admin": False,
        "is_offline": True,
        "color": p_color,
        "initials": get_player_initials(clean_name),
        "score": 0,
        "connected": True,
        "is_spectator": False,
        "channel_name": None,
    }
    players.append(player)

    # If the match is already playing, seamlessly slot the new offline player into turn order
    if state.get("phase") == "playing":
        turn_order = state.setdefault("turn_order", [])
        if new_pid not in turn_order:
            turn_order.append(new_pid)
        state.setdefault("player_statuses", {})[new_pid] = "active"
        state.setdefault("round_baskets", {})[new_pid] = 0

    append_event(
        state,
        "System",
        f"🛋️ {clean_name} added as an offline couch player.",
        player_id=new_pid,
        color=p_color,
        initials=player["initials"],
    )
    save_game(code, state)
    return True, f"Added {clean_name}.", state


def kick_player(code: str, player_id: str) -> tuple[bool, str, dict[str, Any] | None]:
    state = get_game(code)
    if not state:
        return False, "Room not found.", None
    players = state.setdefault("players", [])
    target = find_player_by_id(state, player_id)
    if not target:
        return False, "Player not found.", state
    if target.get("is_admin"):
        return False, "Cannot kick the room host.", state

    players.remove(target)
    # Remove from turn order if present
    turn_order = state.get("turn_order", [])
    if player_id in turn_order:
        turn_order.remove(player_id)
        if state.get("current_player_id") == player_id:
            _advance_turn(state)

    append_event(state, "System", f"👢 {target['name']} was removed from the room.")
    save_game(code, state)
    return True, f"{target['name']} removed.", state


def transfer_host(code: str, new_host_id: str) -> tuple[bool, str, dict[str, Any] | None]:
    state = get_game(code)
    if not state:
        return False, "Room not found.", None
    target = find_player_by_id(state, new_host_id)
    if not target:
        return False, "Target player not found.", state

    for p in state.get("players", []):
        p["is_admin"] = p["id"] == new_host_id

    append_event(state, "System", f"👑 Room host transferred to {target['name']}.")
    save_game(code, state)
    return True, f"Host transferred to {target['name']}.", state


def set_player_connection(code: str, player_id: str, connected: bool) -> dict[str, Any] | None:
    state = get_game(code)
    if not state:
        return None
    for p in state.get("players", []):
        if p["id"] == player_id:
            p["connected"] = connected
            break
    save_game(code, state)
    return state


def update_settings(code: str, new_settings: dict[str, Any]) -> tuple[bool, str, dict[str, Any] | None]:
    state = get_game(code)
    if not state:
        return False, "Room not found.", None
    cfg = state.setdefault("settings", {})
    # Mode (single-device vs multi-device) and AI flags can be changed at any time during match
    if "mode" in new_settings and new_settings["mode"] in ("multi_device", "single_device"):
        if cfg.get("mode") != new_settings["mode"]:
            cfg["mode"] = new_settings["mode"]
            desc = "Single Device Couch Mode (Pass & Play)" if cfg["mode"] == "single_device" else "Multi-Device Mode"
            append_event(state, "System", f"📱 Play mode switched to {desc}.")

    if "ai_cards" in new_settings:
        cfg["ai_cards"] = bool(new_settings["ai_cards"])
    if "ai_chat_matching" in new_settings:
        cfg["ai_chat_matching"] = bool(new_settings["ai_chat_matching"])
    if "ai_commentary" in new_settings:
        cfg["ai_commentary"] = bool(new_settings["ai_commentary"])
    if "custom_theme" in new_settings:
        cfg["custom_theme"] = str(new_settings["custom_theme"] or "").strip()[:80]

    if state["phase"] != "lobby":
        save_game(code, state)
        return True, "Settings updated.", state
    if "packs" in new_settings and isinstance(new_settings["packs"], (list, tuple, set)):
        resolved = normalize_packs(new_settings["packs"])
        cfg["packs"] = resolved
        cfg["pack"] = resolved[0] if len(resolved) == 1 else "mix"
    elif "pack" in new_settings:
        cfg["pack"] = str(new_settings["pack"])
        cfg["packs"] = normalize_packs(None, cfg["pack"])
    if "yes_no_scoring" in new_settings and new_settings["yes_no_scoring"] in ("standard", "prediction"):
        cfg["yes_no_scoring"] = new_settings["yes_no_scoring"]
    if "count_filter" in new_settings and new_settings["count_filter"] in ("all", "exactly_10"):
        cfg["count_filter"] = new_settings["count_filter"]
    if "type_filter" in new_settings and new_settings["type_filter"] in (
        "all",
        "order",
        "true_false",
        "number",
        "match",
    ):
        cfg["type_filter"] = new_settings["type_filter"]
    if "target_score" in new_settings:
        try:
            cfg["target_score"] = max(5, min(100, int(new_settings["target_score"])))
        except (ValueError, TypeError):
            pass
    if "turn_timer" in new_settings:
        try:
            cfg["turn_timer"] = max(0, min(120, int(new_settings["turn_timer"])))
        except (ValueError, TypeError):
            pass

    append_event(state, "System", "⚙️ Game settings updated.")
    save_game(code, state)
    return True, "Settings updated.", state


def change_player_color(code: str, player_id: str, new_hex: str) -> bool:
    state = get_game(code)
    if not state:
        return False
    for p in state.get("players", []):
        if p["id"] == player_id:
            p["color"] = new_hex
            save_game(code, state)
            return True
    return False


def _deal_next_card(state: dict[str, Any], prefer_ai: bool = False) -> dict[str, Any] | None:
    cfg = state.get("settings", {})
    packs = normalize_packs(cfg.get("packs"), cfg.get("pack", "mix"))
    count_filter = cfg.get("count_filter", "all")
    type_filter = cfg.get("type_filter", "all")
    custom_theme = str(cfg.get("custom_theme", "") or "").strip()
    use_ai = bool(prefer_ai or cfg.get("ai_cards") or custom_theme)

    selected: dict[str, Any] | None = None
    if use_ai:
        ai_card = generate_smartn_ai_card(
            pack=packs,
            type_filter=type_filter,
            custom_theme=custom_theme,
            language=state.get("language", "en") or "en",
            used_prompts=state.get("used_prompt_texts", []),
        )
        if ai_card and ai_card.get("items"):
            selected = copy.deepcopy(ai_card)

    if selected is None:
        deck = get_deck(
            pack_filter=packs,
            count_filter=count_filter,
            type_filter=type_filter,
            lang=state.get("language", "en") or "en",
        )

        used = set(state.get("used_question_ids", []))
        available = [q for q in deck if q["id"] not in used]
        if not available:
            # Reset queue if all questions used
            available = deck
            state["used_question_ids"] = []

        if not available:
            available = SMARTN_QUESTIONS

        selected = copy.deepcopy(pick_weighted_question("smartn", available, lambda q: str(q.get("id", ""))))

    # Universal item shuffling for ALL cards so slot numbers 1..N never leak sequence or authored order
    items = selected.get("items", [])
    if items:
        random.shuffle(items)
        for idx, item in enumerate(items, 1):
            item["slot"] = idx

    state.setdefault("used_question_ids", []).append(selected["id"])
    prompt_txt = str(selected.get("prompt") or "").strip()
    if prompt_txt:
        used_prompts = state.setdefault("used_prompt_texts", [])
        if prompt_txt not in used_prompts:
            used_prompts.append(prompt_txt)
            if len(used_prompts) > 20:
                del used_prompts[:-20]
    return selected


def start_game(code: str) -> tuple[bool, str, dict[str, Any] | None]:
    state = get_game(code)
    if not state:
        return False, "Room not found.", None

    players = [p for p in state.get("players", []) if not p.get("is_spectator")]
    if len(players) < 1:
        return False, "At least 1 player is required to play.", state

    state["phase"] = "playing"
    state["round_num"] = 1
    state["winner_id"] = None
    state["winner_name"] = None
    state["winner_reason"] = None
    state["ai_commentary"] = ""
    state["ai_clarifications"] = []

    # Reset scores
    for p in state["players"]:
        p["score"] = 0

    card = _deal_next_card(state)
    if not card:
        return False, "No questions available.", state

    state["card"] = card
    state["revealed_capsules"] = {}

    # Initialize turn order & round statuses
    turn_order = [p["id"] for p in players]
    random.shuffle(turn_order)
    state["turn_order"] = turn_order
    state["current_player_id"] = turn_order[0]
    state["player_statuses"] = {pid: "active" for pid in turn_order}
    state["round_baskets"] = {pid: 0 for pid in turn_order}

    append_event(state, "System", f"🎬 Match started! Card #{state['round_num']}: {card['prompt']}", kind="start")
    save_game(code, state)
    return True, "Match started.", state


def _advance_turn(state: dict[str, Any]) -> None:
    """Advance turn to the next player whose status is 'active'."""
    turn_order = state.get("turn_order", [])
    cur_id = state.get("current_player_id")
    statuses = state.get("player_statuses", {})

    active_players = [pid for pid in turn_order if statuses.get(pid) == "active"]
    if not active_players:
        _finish_round(state)
        return

    if cur_id in turn_order:
        start_idx = (turn_order.index(cur_id) + 1) % len(turn_order)
    else:
        start_idx = 0

    for i in range(len(turn_order)):
        candidate = turn_order[(start_idx + i) % len(turn_order)]
        if statuses.get(candidate) == "active":
            state["current_player_id"] = candidate
            player = next((p for p in state.get("players", []) if p["id"] == candidate), None)
            p_name = player["name"] if player else "Player"
            append_event(state, "System", f"👉 {p_name}'s turn to pick or pass.")
            return

    _finish_round(state)


def _finish_round(state: dict[str, Any]) -> None:
    """Conclude active card, bank remaining active baskets, and reveal all caps."""
    card = state.get("card") or {}
    items = card.get("items", [])
    revealed = state.setdefault("revealed_capsules", {})

    # 1. Any player who remained 'active' safely banks their round basket points
    statuses = state.get("player_statuses", {})
    baskets = state.setdefault("round_baskets", {})
    players = state.get("players", [])

    for p in players:
        pid = p["id"]
        if statuses.get(pid) == "active":
            pts = baskets.get(pid, 0)
            if pts > 0:
                p["score"] += pts
                append_event(state, "System", f"🔒 {p['name']} banked +{pts} unbanked points at round end.")
            baskets[pid] = 0
            statuses[pid] = "passed"

    # 2. Auto-reveal all remaining unpicked capsules
    for it in items:
        s_str = str(it["slot"])
        if s_str not in revealed:
            it_val = it["value"]
            if card.get("type") == "order" and not str(it_val).startswith("#"):
                it_val = f"#{it_val}"
            revealed[s_str] = {
                "slot": it["slot"],
                "label": it["label"],
                "value": it_val,
                "is_correct": it["is_correct"],
                "revealed_by": "Board",
                "revealed_result": "unpicked",
                "explanation": it.get("explanation", ""),
                "guessed_value": None,
            }

    # 3. Generate post-round AI commentary if enabled
    if state.get("settings", {}).get("ai_commentary", True):
        state["ai_commentary"] = generate_smartn_round_commentary(
            prompt_text=card.get("prompt", "") if card else "",
            players=players,
            revealed_capsules=state.get("revealed_capsules", {}),
            language=state.get("language", "en") or "en",
        )
    else:
        state["ai_commentary"] = ""

    # 4. Check for victory
    target_score = state.get("settings", {}).get("target_score", 20)
    top_player = max(players, key=lambda p: p.get("score", 0), default=None)
    if top_player and top_player.get("score", 0) >= target_score:
        state["phase"] = "gameover"
        state["winner_id"] = top_player["id"]
        state["winner_name"] = top_player["name"]
        state["winner_reason"] = f"Reached target of {target_score} points with {top_player['score']} pts!"
        append_event(
            state,
            "System",
            f"🏆 {top_player['name']} WINS THE MATCH with {top_player['score']} points!",
            kind="gameover",
        )
    else:
        state["phase"] = "round_summary"
        append_event(
            state, "System", f"🏁 Card #{state['round_num']} completed! Review answers and advance.", kind="summary"
        )


def pick_capsule(
    code: str,
    player_id: str,
    slot: int,
    prediction: str | None = None,
) -> tuple[bool, str, dict[str, Any] | None]:
    state = get_game(code)
    if not state:
        return False, "Room not found.", None

    if state.get("phase") != "playing":
        return False, "Game is not currently active.", state

    cur_pid = state.get("current_player_id")
    is_single_device = state.get("settings", {}).get("mode") == "single_device"

    # In single device mode, current device holder can act; in multi-device mode, only active player or admin
    player = next((p for p in state.get("players", []) if p["id"] == player_id), None)
    if not player:
        return False, "Player not found.", state

    if not is_single_device and cur_pid != player_id and not player.get("is_admin"):
        return False, "It is not your turn!", state

    active_turn_player = next((p for p in state.get("players", []) if p["id"] == cur_pid), player)
    turn_pid = active_turn_player["id"]

    if state.get("player_statuses", {}).get(turn_pid) != "active":
        return False, f"{active_turn_player['name']} has already passed or busted this round.", state

    card = state.get("card") or {}
    items = card.get("items", [])
    target_item = next((it for it in items if it["slot"] == slot), None)
    if not target_item:
        return False, f"Capsule #{slot} not found on this card.", state

    s_str = str(slot)
    revealed = state.setdefault("revealed_capsules", {})
    if s_str in revealed:
        return False, f"Capsule #{slot} is already revealed!", state

    # Evaluate answer correctness
    yes_no_scoring = state.get("settings", {}).get("yes_no_scoring", "standard")
    card_type = card.get("type")
    is_true_false = card_type == "true_false"
    is_order = card_type == "order"
    item_is_correct = bool(target_item.get("is_correct"))

    if is_order:
        pred_clean = str(prediction or "").strip().lstrip("#")
        actual_val = str(target_item.get("value") or "").strip().lstrip("#")
        is_guess_correct = bool(pred_clean and pred_clean == actual_val)
    elif is_true_false and yes_no_scoring == "prediction":
        # Player made an explicit prediction (Yes/True or No/False)
        pred_normalized = (prediction or "yes").strip().lower()
        pred_bool = pred_normalized in ("yes", "true", "y", "1")
        is_guess_correct = pred_bool == item_is_correct
    else:
        # Standard SmartN rules: capsule is evaluated by its intrinsic correctness
        is_guess_correct = item_is_correct

    baskets = state.setdefault("round_baskets", {})
    statuses = state.setdefault("player_statuses", {})

    target_val = target_item["value"]
    if is_order and not str(target_val).startswith("#"):
        disp_val = f"#{target_val}"
    else:
        disp_val = target_val

    if is_guess_correct:
        revealed[s_str] = {
            "slot": slot,
            "label": target_item["label"],
            "value": disp_val,
            "is_correct": True,
            "revealed_by": active_turn_player["name"],
            "revealed_result": "correct",
            "explanation": target_item.get("explanation", ""),
            "guessed_value": prediction,
        }
        baskets[turn_pid] = baskets.get(turn_pid, 0) + 1
        rank_detail = f" as {disp_val}" if is_order else ""
        append_event(
            state,
            "System",
            f"✅ {active_turn_player['name']} opened #{slot} ({target_item['label']}){rank_detail}: CORRECT! (+1 round pt, basket: {baskets[turn_pid]})",
            kind="correct",
        )
    else:
        revealed[s_str] = {
            "slot": slot,
            "label": target_item["label"],
            "value": disp_val,
            "is_correct": False,
            "revealed_by": active_turn_player["name"],
            "revealed_result": "wrong",
            "explanation": target_item.get("explanation", ""),
            "guessed_value": prediction,
        }
        lost_pts = baskets.get(turn_pid, 0)
        baskets[turn_pid] = 0
        statuses[turn_pid] = "busted"
        if is_order and prediction:
            pred_disp = f"#{str(prediction).lstrip('#')}"
            detail = f"guessed {pred_disp}, actual is {disp_val}"
        else:
            detail = f"actual is {disp_val}"
        append_event(
            state,
            "System",
            f"💥 BUST! {active_turn_player['name']} opened #{slot} ({target_item['label']}): WRONG ({detail})! Lost {lost_pts} round pts and is OUT for this card.",
            kind="bust",
        )

    # Check if all items revealed
    if len(revealed) >= len(items):
        _finish_round(state)
    else:
        _advance_turn(state)

    save_game(code, state)
    return True, "Capsule picked.", state


def pass_turn(code: str, player_id: str) -> tuple[bool, str, dict[str, Any] | None]:
    state = get_game(code)
    if not state:
        return False, "Room not found.", None

    if state.get("phase") != "playing":
        return False, "Game is not currently active.", state

    cur_pid = state.get("current_player_id")
    is_single_device = state.get("settings", {}).get("mode") == "single_device"

    player = next((p for p in state.get("players", []) if p["id"] == player_id), None)
    if not player:
        return False, "Player not found.", state

    if not is_single_device and cur_pid != player_id and not player.get("is_admin"):
        return False, "It is not your turn to pass!", state

    active_turn_player = next((p for p in state.get("players", []) if p["id"] == cur_pid), player)
    turn_pid = active_turn_player["id"]

    statuses = state.setdefault("player_statuses", {})
    if statuses.get(turn_pid) != "active":
        return False, f"{active_turn_player['name']} is already passed or busted.", state

    baskets = state.setdefault("round_baskets", {})
    pts = baskets.get(turn_pid, 0)
    active_turn_player["score"] += pts
    baskets[turn_pid] = 0
    statuses[turn_pid] = "passed"

    append_event(
        state,
        "System",
        f"🔒 {active_turn_player['name']} passed and banked +{pts} points! (Total: {active_turn_player['score']} pts)",
        kind="pass",
    )

    _advance_turn(state)
    save_game(code, state)
    return True, "Turn passed.", state


def host_arbitrate(
    code: str,
    slot: int,
    mark_correct: bool,
    target_player_id: str | None = None,
) -> tuple[bool, str, dict[str, Any] | None]:
    """Host manually overrides capsule outcome or validates an answer."""
    state = get_game(code)
    if not state:
        return False, "Room not found.", None

    card = state.get("card") or {}
    items = card.get("items", [])
    target_item = next((it for it in items if it["slot"] == slot), None)
    if not target_item:
        return False, f"Capsule #{slot} not found.", state

    revealed = state.setdefault("revealed_capsules", {})
    s_str = str(slot)
    is_already_revealed = s_str in revealed
    prior = revealed.get(s_str)
    prior_correct = bool(prior.get("is_correct")) if prior else None

    # Resolve target player
    target_player = None
    if target_player_id:
        target_player = next((p for p in state.get("players", []) if p["id"] == target_player_id), None)
    elif prior and prior.get("revealed_by"):
        target_player = next((p for p in state.get("players", []) if p["name"] == prior.get("revealed_by")), None)
    if not target_player:
        cur_pid = state.get("current_player_id")
        target_player = next((p for p in state.get("players", []) if p["id"] == cur_pid), None)

    revealed_by_name = (
        target_player["name"] if target_player else (prior.get("revealed_by") if prior else "Host Override")
    )

    if card.get("type") == "order" and not str(target_item["value"]).startswith("#"):
        disp_val = f"#{target_item['value']}"
    else:
        disp_val = target_item["value"]

    revealed[s_str] = {
        "slot": slot,
        "label": target_item["label"],
        "value": disp_val,
        "is_correct": mark_correct,
        "revealed_by": revealed_by_name,
        "revealed_result": "correct" if mark_correct else "wrong",
        "explanation": target_item.get("explanation", ""),
        "guessed_value": prior.get("guessed_value") if prior else None,
    }

    baskets = state.setdefault("round_baskets", {})
    statuses = state.setdefault("player_statuses", {})
    phase = state.get("phase")

    if target_player:
        pid = target_player["id"]
        if is_already_revealed:
            # Case: overriding an already revealed capsule
            if mark_correct and not prior_correct:
                # Flipped from WRONG -> CORRECT
                statuses[pid] = "active"
                if phase == "round_summary":
                    target_player["score"] = target_player.get("score", 0) + 1
                else:
                    baskets[pid] = baskets.get(pid, 0) + 1
                append_event(
                    state,
                    "Host",
                    f"👑 Host overrode #{slot} ({target_item['label']}) for {target_player['name']} as CORRECT (+1 pt).",
                    kind="correct",
                )
            elif not mark_correct and prior_correct:
                # Flipped from CORRECT -> WRONG
                statuses[pid] = "busted"
                if phase == "round_summary":
                    target_player["score"] = max(0, target_player.get("score", 0) - 1)
                else:
                    baskets[pid] = 0
                append_event(
                    state,
                    "Host",
                    f"👑 Host overrode #{slot} ({target_item['label']}) for {target_player['name']} as WRONG (Bust).",
                    kind="wrong",
                )
        else:
            # Case: revealing an unrevealed capsule directly via host arbitration
            if mark_correct:
                baskets[pid] = baskets.get(pid, 0) + 1
                statuses[pid] = "active"
                append_event(
                    state,
                    "Host",
                    f"👑 Host validated #{slot} ({target_item['label']}) for {target_player['name']} as CORRECT (+1 pt).",
                    kind="correct",
                )
            else:
                baskets[pid] = 0
                statuses[pid] = "busted"
                append_event(
                    state,
                    "Host",
                    f"👑 Host marked #{slot} ({target_item['label']}) for {target_player['name']} as WRONG (Bust).",
                    kind="wrong",
                )

    # Check phase progression
    if not is_already_revealed:
        if len(revealed) >= len(items):
            _finish_round(state)
        else:
            _advance_turn(state)
    else:
        # If already revealed, only advance turn if the active player was just busted
        cur_pid = state.get("current_player_id")
        if phase == "playing":
            active_pids = [p_id for p_id, st in statuses.items() if st == "active"]
            if not active_pids:
                _finish_round(state)
            elif cur_pid and statuses.get(cur_pid) != "active":
                _advance_turn(state)

    save_game(code, state)
    return True, f"Capsule #{slot} outcome updated.", state


def process_chat_answer(code: str, player_id: str, text: str) -> tuple[bool, str, dict[str, Any] | None]:
    """Inspects chat input for matching covered capsule labels or aliases."""
    state = get_game(code)
    if not state or state.get("phase") != "playing":
        return False, "Not in playing phase.", state

    clean = text.strip().lower()
    if not clean or len(clean) < 2:
        return False, "Text too short.", state

    card = state.get("card") or {}
    items = card.get("items", [])
    revealed = state.get("revealed_capsules", {})
    is_order = card.get("type") == "order"

    unrevealed_items = [it for it in items if str(it["slot"]) not in revealed]
    matched_item = None
    prediction = None

    clean_to_match = clean
    if is_order:
        # Extract rank number 1..20 (e.g. '#1', '1', 'rank 2')
        rank_match = re.search(r"(?:^|\s|#|rank\s*)([1-9]|1[0-9]|20)(?:$|\s)", clean)
        if rank_match:
            prediction = rank_match.group(1)
            # Remove the matched rank token so remaining text can be matched to slot or label
            clean_to_match = re.sub(r"(?:^|\s|#|rank\s*)" + re.escape(prediction) + r"(?:$|\s)", " ", clean).strip()

    for it in unrevealed_items:
        slot_str = str(it["slot"])
        slot_patterns = (slot_str, f"#{slot_str}", f"slot {slot_str}")

        if clean_to_match in slot_patterns or clean in slot_patterns:
            matched_item = it
            break

        label_lower = it["label"].strip().lower()
        if (
            clean_to_match == label_lower
            or (clean_to_match and clean_to_match in label_lower)
            or clean == label_lower
            or clean in label_lower
        ):
            matched_item = it
            break

        aliases = [a.lower() for a in it.get("aliases", [])]
        if is_order:
            aliases = [a for a in aliases if not a.isdigit()]
        if clean_to_match in aliases or clean in aliases:
            matched_item = it
            break

    if not matched_item and state.get("settings", {}).get("ai_chat_matching", True) and len(clean) >= 3:
        ai_candidates = [{"slot": it["slot"], "label": it["label"]} for it in unrevealed_items]
        ai_res = match_smartn_chat_with_ai(
            chat_text=clean,
            prompt_text=card.get("prompt", ""),
            unrevealed_items=ai_candidates,
            card_type=card.get("type", "true_false"),
            language=state.get("language", "en") or "en",
        )
        if ai_res:
            slot_map = {it["slot"]: it for it in unrevealed_items}
            matched_item = slot_map.get(ai_res["slot"])
            if matched_item:
                if is_order and not prediction and ai_res.get("prediction"):
                    prediction = str(ai_res["prediction"])
                elif (
                    not is_order
                    and "no" not in clean
                    and "false" not in clean
                    and ai_res.get("prediction") in ("yes", "no")
                ):
                    prediction = str(ai_res["prediction"])

    if not matched_item:
        return False, "No matching unrevealed capsule found.", state

    if is_order:
        if not prediction:
            return False, "Please specify a rank position (e.g. 'nile 1')", state
    else:
        if "no" in clean or "false" in clean:
            prediction = "no"
        elif prediction not in ("yes", "no"):
            prediction = "yes"

    return pick_capsule(code, player_id, matched_item["slot"], prediction=prediction)


def next_round(code: str) -> tuple[bool, str, dict[str, Any] | None]:
    state = get_game(code)
    if not state:
        return False, "Room not found.", None

    if state.get("phase") not in ("round_summary", "playing"):
        return False, "Cannot advance to next round from current phase.", state

    card = _deal_next_card(state)
    if not card:
        return False, "No questions available in deck.", state

    state["phase"] = "playing"
    state["round_num"] = state.get("round_num", 0) + 1
    state["card"] = card
    state["revealed_capsules"] = {}
    state["ai_commentary"] = ""
    state["ai_clarifications"] = []

    players = [p for p in state.get("players", []) if not p.get("is_spectator")]
    # Rotate starting player each round
    turn_order = state.get("turn_order", [])
    if turn_order:
        turn_order = turn_order[1:] + turn_order[:1]
    else:
        turn_order = [p["id"] for p in players]
    state["turn_order"] = turn_order
    state["current_player_id"] = turn_order[0] if turn_order else None
    state["player_statuses"] = {pid: "active" for pid in turn_order}
    state["round_baskets"] = {pid: 0 for pid in turn_order}

    append_event(state, "System", f"➡️ Next Card #{state['round_num']}: {card['prompt']}", kind="start")
    save_game(code, state)
    return True, "Advanced to next card.", state


def reroll_card(code: str, prefer_ai: bool = True) -> tuple[bool, str, dict[str, Any] | None]:
    """Replace the current card with a newly dealt (optionally AI-generated) card."""
    state = get_game(code)
    if not state:
        return False, "Room not found.", None

    if state.get("phase") not in ("playing", "round_summary"):
        return False, "Cannot reroll card from current phase.", state

    card = _deal_next_card(state, prefer_ai=prefer_ai)
    if not card:
        return False, "No questions available in deck.", state

    state["phase"] = "playing"
    state["card"] = card
    state["revealed_capsules"] = {}
    state["ai_commentary"] = ""
    state["ai_clarifications"] = []

    turn_order = state.get("turn_order") or [p["id"] for p in state.get("players", []) if not p.get("is_spectator")]
    state["turn_order"] = turn_order
    state["current_player_id"] = turn_order[0] if turn_order else None
    state["player_statuses"] = {pid: "active" for pid in turn_order}
    state["round_baskets"] = {pid: 0 for pid in turn_order}

    ai_tag = "✨ " if card.get("is_ai_generated") else ""
    append_event(state, "System", f"🎲 {ai_tag}New Card #{state.get('round_num', 1)}: {card['prompt']}", kind="start")
    save_game(code, state)
    return True, "Rerolled card.", state


def reset_game(code: str) -> tuple[bool, str, dict[str, Any] | None]:
    state = get_game(code)
    if not state:
        return False, "Room not found.", None

    state["phase"] = "lobby"
    state["round_num"] = 0
    state["card"] = None
    state["revealed_capsules"] = {}
    state["used_prompt_texts"] = []
    state["ai_commentary"] = ""
    state["ai_clarifications"] = []
    state["current_player_id"] = None
    state["turn_order"] = []
    state["player_statuses"] = {}
    state["round_baskets"] = {}
    state["winner_id"] = None
    state["winner_name"] = None
    state["winner_reason"] = None

    for p in state.get("players", []):
        p["score"] = 0

    append_event(state, "System", "🔄 Room returned to lobby for a new match.")
    save_game(code, state)
    return True, "Reset to lobby.", state


def ai_clarify_capsule(
    code: str,
    slot: int,
    host_question: str = "",
) -> tuple[bool, str, dict[str, Any] | None]:
    """Request an AI factual clarification on an already-revealed SmartN capsule (zero-spoiler safe)."""
    state = get_game(code)
    if not state:
        return False, "Room not found.", None

    phase = state.get("phase", "lobby")
    card = state.get("card")
    if phase not in ("playing", "round_summary", "gameover") or not card:
        return False, "No active trivia card to fact-check.", state

    revealed_caps = state.get("revealed_capsules", {})
    s_str = str(slot)
    if s_str not in revealed_caps and phase not in ("round_summary", "gameover"):
        return False, "Only revealed capsules can be fact-checked.", state

    item = next((it for it in card.get("items", []) if int(it["slot"]) == int(slot)), None)
    if not item:
        return False, f"Capsule #{slot} not found.", state

    rev = revealed_caps.get(s_str) or {}
    val = rev.get("value", item.get("value"))
    if card.get("type") == "order" and val is not None and not str(val).startswith("#"):
        val = f"#{val}"

    capsule_ctx = {
        "slot": item["slot"],
        "label": item["label"],
        "value": val,
        "is_correct": rev.get("is_correct", item.get("is_correct")),
        "explanation": rev.get("explanation", item.get("explanation", "")),
        "guessed_value": rev.get("guessed_value"),
    }
    clean_question = " ".join((host_question or "").split())[:240]
    ai_res = clarify_smartn_capsule_with_ai(
        prompt_text=card.get("prompt", ""),
        card_type=card.get("type", "true_false"),
        capsule=capsule_ctx,
        host_question=clean_question,
        language=state.get("language", "en") or "en",
    )
    if ai_res is None:
        return False, "AI Fact-Checker is currently unavailable.", state

    entry = {
        "id": uuid.uuid4().hex[:8],
        "slot": item["slot"],
        "label": item["label"],
        "value": val,
        "is_correct": capsule_ctx["is_correct"],
        "host_question": clean_question,
        "headline": ai_res["headline"],
        "explanation": ai_res["explanation"],
        "verdict_note": ai_res["verdict_note"],
        "confidence": ai_res["confidence"],
        "model": ai_res.get("model", ""),
        "timestamp": time.time(),
    }

    clar_list = state.setdefault("ai_clarifications", [])
    clar_list.insert(0, entry)
    if len(clar_list) > 5:
        del clar_list[5:]

    append_event(state, "Host", f"🔍 AI Fact-Check [Capsule #{item['slot']}]: {entry['headline']}")
    save_game(code, state)
    return True, entry["headline"], state


def get_sanitized_player_view(state: dict[str, Any], viewer_id: str | None = None) -> dict[str, Any]:
    """Sanitizes game state to prevent cheating via DevTools inspection."""
    cfg = dict(state.get("settings", {}))
    cfg["packs"] = normalize_packs(cfg.get("packs"), cfg.get("pack", "mix"))
    view = {
        "code": state.get("code"),
        "phase": state.get("phase"),
        "settings": cfg,
        "round_num": state.get("round_num", 0),
        "players": state.get("players", []),
        "current_player_id": state.get("current_player_id"),
        "turn_order": state.get("turn_order", []),
        "player_statuses": state.get("player_statuses", {}),
        "round_baskets": state.get("round_baskets", {}),
        "winner_id": state.get("winner_id"),
        "winner_name": state.get("winner_name"),
        "winner_reason": state.get("winner_reason"),
        "chat_log": state.get("chat_log", []),
    }

    viewer = next((p for p in state.get("players", []) if p["id"] == viewer_id), None)
    view["viewer"] = viewer
    view["is_admin"] = bool(viewer and viewer.get("is_admin"))

    card = state.get("card")
    phase = state.get("phase", "lobby")
    revealed_caps = state.get("revealed_capsules", {})

    view["ai_status"] = get_ai_status()
    view["ai_commentary"] = state.get("ai_commentary", "") if phase in ("round_summary", "gameover") else ""
    raw_clars = state.get("ai_clarifications") or []
    view["ai_clarifications"] = [
        c for c in raw_clars if phase in ("round_summary", "gameover") or str(c.get("slot")) in revealed_caps
    ]

    if not card:
        view["card"] = None
        view["capsules"] = []
        view["ai_clarifications"] = []
        return view

    # In lobby or playing phase, conceal secret answer details of unrevealed items
    is_revealed_all = phase in ("round_summary", "gameover")

    sanitized_capsules = []
    for it in card.get("items", []):
        s_str = str(it["slot"])
        rev = revealed_caps.get(s_str)
        if rev:
            sanitized_capsules.append(
                {
                    "slot": it["slot"],
                    "label": it["label"],
                    "value": rev.get("value", it["value"]),
                    "is_correct": rev["is_correct"],
                    "revealed": True,
                    "revealed_by": rev.get("revealed_by"),
                    "revealed_result": rev.get("revealed_result"),
                    "explanation": rev.get("explanation", ""),
                    "guessed_value": rev.get("guessed_value"),
                }
            )
        elif is_revealed_all:
            val = it["value"]
            if card.get("type") == "order" and not str(val).startswith("#"):
                val = f"#{val}"
            sanitized_capsules.append(
                {
                    "slot": it["slot"],
                    "label": it["label"],
                    "value": val,
                    "is_correct": it["is_correct"],
                    "revealed": True,
                    "revealed_by": "Board",
                    "revealed_result": "unpicked",
                    "explanation": it.get("explanation", ""),
                    "guessed_value": None,
                }
            )
        else:
            # Masked unpicked capsule
            sanitized_capsules.append(
                {
                    "slot": it["slot"],
                    "label": it["label"],
                    "value": None,
                    "is_correct": None,
                    "revealed": False,
                    "revealed_by": None,
                    "revealed_result": None,
                    "explanation": None,
                    "guessed_value": None,
                }
            )

    view["card"] = {
        "id": card.get("id"),
        "pack": card.get("pack"),
        "prompt": card.get("prompt"),
        "type": card.get("type"),
        "n": card.get("n", len(sanitized_capsules)),
        "is_ai_generated": bool(card.get("is_ai_generated")),
        "custom_theme": card.get("custom_theme", ""),
    }
    view["capsules"] = sanitized_capsules
    return view
