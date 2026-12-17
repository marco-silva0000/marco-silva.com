"""Comprehensive tests for 'Rank It!' (ito cooperative party game).

Verifies game state lifecycle, distinct player color assignment, secret card drafting,
zero-spoiler view sanitization, ascending order validation, clash handling, lives subtraction,
and end-to-end WebSocket communication.
"""

import time

import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.urls import reverse

from gamerooms.models import Room
from gamerooms.player_colors import PLAYER_PALETTE, get_player_initials
from rankit.game_state import (
    add_player,
    approve_swap,
    change_player_color,
    create_game,
    deal_cards_to_player,
    get_game,
    get_sanitized_player_view,
    move_timeline_card,
    play_again,
    play_card,
    propose_swap,
    reject_swap,
    reroll_prompt,
    retract_card,
    reveal_timeline,
    set_card_clue,
    start_level,
    update_settings,
)
from website.asgi import application


@pytest.fixture(autouse=True)
def clean_redis_fallback(monkeypatch):
    from rankit import game_state

    monkeypatch.setattr(
        "gamerooms.prompt_engine.evaluator.get_ai_status",
        lambda force=False: {"available": False, "model": "qwen4:35b", "endpoint": ""},
    )
    monkeypatch.setattr(
        "rankit.game_state.get_ai_status",
        lambda force=False: {"available": False, "model": "qwen4:35b", "endpoint": ""},
    )
    monkeypatch.setattr("rankit.game_state.generate_rankit_ai_prompt", lambda **kwargs: None)
    monkeypatch.setattr("rankit.game_state.generate_rankit_reveal_commentary", lambda **kwargs: "")

    game_state._fallback_store.clear()
    yield
    game_state._fallback_store.clear()


def test_initials_extraction():
    assert get_player_initials("Marco Silva") == "MS"
    assert get_player_initials("Alice") == "A"
    assert get_player_initials("Bob John Dylan") == "BD"
    assert get_player_initials("p1") == "P"
    assert get_player_initials("") == "?"
    assert get_player_initials(None) == "?"


def test_create_and_get_game():
    state = create_game("TEST1", title="Rank It Room", language="en")
    assert state["code"] == "TEST1"
    assert state["phase"] == "lobby"
    assert state["level"] == 1
    assert state["lives"] == 3
    assert state["highest_played_number"] == 0
    assert len(state["players"]) == 0

    fetched = get_game("TEST1")
    assert fetched["title"] == "Rank It Room"


def test_distinct_color_assignment_and_admin_status():
    state = create_game("TEST2")
    state, p1, is_new1 = add_player(state, "Alice")
    assert is_new1 is True
    assert p1["is_admin"] is True  # First player becomes host
    assert p1["initials"] == "A"
    assert p1["color"] == PLAYER_PALETTE[0]["hex"]

    state, p2, is_new2 = add_player(state, "Bob")
    assert is_new2 is True
    assert p2["is_admin"] is False
    assert p2["initials"] == "B"
    assert p2["color"] == PLAYER_PALETTE[1]["hex"]
    assert p1["color"] != p2["color"]


def test_change_player_color_permissions():
    state = create_game("TEST3")
    state, p1, _ = add_player(state, "Host", is_admin=True)
    state, p2, _ = add_player(state, "Player2", is_admin=False)

    new_color = PLAYER_PALETTE[4]["hex"]

    # Player can change own color
    ok = change_player_color(
        state,
        target_player_id=p2["id"],
        new_color=new_color,
        requested_by_admin=False,
        requester_player_id=p2["id"],
    )
    assert ok is True
    assert state["players"][p2["id"]]["color"] == new_color

    # Non-admin cannot change another player's color
    denied = change_player_color(
        state,
        target_player_id=p1["id"],
        new_color="#ffffff",
        requested_by_admin=False,
        requester_player_id=p2["id"],
    )
    assert denied is False

    # Host/admin CAN change another player's color
    admin_ok = change_player_color(
        state,
        target_player_id=p2["id"],
        new_color=PLAYER_PALETTE[8]["hex"],
        requested_by_admin=True,
        requester_player_id=p1["id"],
    )
    assert admin_ok is True
    assert state["players"][p2["id"]]["color"] == PLAYER_PALETTE[8]["hex"]


def test_update_settings():
    state = create_game("TEST4")
    update_settings(
        state,
        {
            "cards_per_player": "2",
            "starting_lives": 4,
            "target_levels": 5,
            "pack": "superpowers",
            "allow_nsfw": True,
        },
    )
    s = state["settings"]
    assert s["cards_per_player"] == "2"
    assert s["starting_lives"] == 4
    assert s["target_levels"] == 5
    assert s["pack"] == "superpowers"
    assert s["allow_nsfw"] is True
    assert state["lives"] == 4


def test_start_level_card_drafting_and_no_duplicates():
    state = create_game("TEST5")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)
    state, p3, _ = add_player(state, "Charlie", is_admin=False)

    # Set 2 cards each
    update_settings(state, {"cards_per_player": "2"})

    ok = start_level(state, from_level=1)
    assert ok is True
    assert state["phase"] == "playing"
    assert state["current_prompt"] is not None
    assert state["round_countdown_until"] is not None
    assert state["round_countdown_until"] > time.time()

    all_drafted = []
    for pid, p in state["players"].items():
        assert len(p["hand"]) == 2
        for card in p["hand"]:
            assert 1 <= card["number"] <= 100
            assert card["played"] is False
            all_drafted.append(card["number"])

    # Strictly no duplicate cards among players
    assert len(all_drafted) == 6
    assert len(set(all_drafted)) == 6


def test_start_level_idempotency_and_debounce():
    state = create_game("TEST6")
    state, p1, _ = add_player(state, "Alice", is_admin=True)

    ok1 = start_level(state, from_level=1)
    assert ok1 is True

    # Immediate second click for the same level within 2.0s should be dropped (debounced)
    ok2 = start_level(state, from_level=1)
    assert ok2 is False

    # Stale request from previous level should be dropped
    ok3 = start_level(state, from_level=0)
    assert ok3 is False


def test_set_card_clue():
    state = create_game("TEST7")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    start_level(state, from_level=1)

    card_id = p1["hand"][0]["card_id"]
    ok = set_card_clue(state, p1["id"], card_id, "A sleepy kitten")
    assert ok is True
    assert p1["hand"][0]["clue"] == "A sleepy kitten"


def test_zero_spoiler_sanitized_player_view():
    state = create_game("TEST8")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)
    start_level(state, from_level=1)

    p1_card_num = p1["hand"][0]["number"]
    p2_card_num = p2["hand"][0]["number"]

    # View as Alice (p1)
    view_p1 = get_sanitized_player_view(state, viewer_id=p1["id"])
    assert view_p1["viewer"]["id"] == p1["id"]

    alice_view_p1 = [p for p in view_p1["players"] if p["id"] == p1["id"]][0]
    alice_view_p2 = [p for p in view_p1["players"] if p["id"] == p2["id"]][0]

    # Alice can see her own secret number
    assert alice_view_p1["hand"][0]["number"] == p1_card_num

    # Alice CANNOT see Bob's secret number! Zero spoiler guarantee!
    assert alice_view_p2["hand"][0]["number"] is None

    # Bob can see his own secret number
    view_p2 = get_sanitized_player_view(state, viewer_id=p2["id"])
    bob_view_p2 = [p for p in view_p2["players"] if p["id"] == p2["id"]][0]
    assert bob_view_p2["hand"][0]["number"] == p2_card_num


def test_play_card_ascending_order_and_level_success():
    state = create_game("TEST9")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)

    update_settings(state, {"cards_per_player": "1", "target_levels": 3})
    start_level(state, from_level=1)

    # Manually configure hands for deterministic test
    p1["hand"][0]["number"] = 25
    p2["hand"][0]["number"] = 75

    # 1. Alice places 25 onto timeline (remains face down during discussion)
    ok1, msg1 = play_card(state, p1["id"], p1["hand"][0]["card_id"])
    assert ok1 is True
    assert len(state["timeline"]) == 1
    assert state["timeline"][0]["revealed"] is False
    assert state["phase"] == "playing"

    # 2. Bob places 75 onto timeline
    ok2, msg2 = play_card(state, p2["id"], p2["hand"][0]["card_id"])
    assert ok2 is True
    assert len(state["timeline"]) == 2
    assert state["timeline"][1]["revealed"] is False
    assert state["timeline_revealed"] is False

    # 3. Host reveals and verifies timeline (25 -> 75 is strictly ascending)
    ok_rev, msg_rev = reveal_timeline(state, p1["id"])
    assert ok_rev is True
    assert state["timeline_revealed"] is True
    assert state["timeline"][0]["is_clash"] is False
    assert state["timeline"][1]["is_clash"] is False
    assert state["lives"] == 3

    # All cards played and verified! Should transition to level_success
    assert state["phase"] == "level_success"
    assert state["level"] == 2
    assert len(state["level_history"]) == 1


def test_play_card_clash_and_game_over():
    state = create_game("TEST10")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)

    update_settings(state, {"cards_per_player": "1", "starting_lives": 1})
    start_level(state, from_level=1)

    p1["hand"][0]["number"] = 80
    p2["hand"][0]["number"] = 30

    # 1. Alice places 80
    play_card(state, p1["id"], p1["hand"][0]["card_id"])
    assert state["lives"] == 1

    # 2. Bob places 30 (out of order: 80 then 30)
    ok, msg = play_card(state, p2["id"], p2["hand"][0]["card_id"])
    assert ok is True
    assert len(state["timeline"]) == 2

    # 3. Host reveals: 30 < 80 => CLASH! Lives drop from 1 to 0 => GameOver
    ok_rev, msg_rev = reveal_timeline(state, p1["id"])
    assert ok_rev is True
    assert state["timeline"][1]["is_clash"] is True
    assert state["lives"] == 0
    assert state["phase"] == "gameover"

    # Reset
    play_again(state)
    assert state["phase"] == "lobby"
    assert state["level"] == 1
    assert state["lives"] == 1


def test_unrevealed_timeline_and_zero_spoilers():
    """Ensure players cannot inspect other players' secret numbers in unrevealed timeline."""
    state = create_game("TEST_SPOILER")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)

    update_settings(state, {"cards_per_player": "1"})
    start_level(state, from_level=1)

    p1["hand"][0]["number"] = 42
    p2["hand"][0]["number"] = 88

    play_card(state, p1["id"], p1["hand"][0]["card_id"])
    play_card(state, p2["id"], p2["hand"][0]["card_id"])

    # Alice's view: her card is visible (42), Bob's card number is None
    alice_view = get_sanitized_player_view(state, viewer_id=p1["id"])
    assert alice_view["timeline"][0]["number"] == 42
    assert alice_view["timeline"][1]["number"] is None

    # Bob's view: Alice's card is None, Bob's card is visible (88)
    bob_view = get_sanitized_player_view(state, viewer_id=p2["id"])
    assert bob_view["timeline"][0]["number"] is None
    assert bob_view["timeline"][1]["number"] == 88

    # After host reveals: everyone sees both numbers
    reveal_timeline(state, p1["id"])
    alice_revealed = get_sanitized_player_view(state, viewer_id=p1["id"])
    assert alice_revealed["timeline"][0]["number"] == 42
    assert alice_revealed["timeline"][1]["number"] == 88


def test_propose_swap_and_approve_by_host():
    """Players can discuss clues, propose swaps, and the host approves consensus."""
    state = create_game("TEST_SWAP")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)

    update_settings(state, {"cards_per_player": "1"})
    start_level(state, from_level=1)

    # Bob placed first (75), then Alice placed (25). In reverse order!
    p1["hand"][0]["number"] = 25
    p2["hand"][0]["number"] = 75

    play_card(state, p2["id"], p2["hand"][0]["card_id"])  # timeline[0] = 75
    play_card(state, p1["id"], p1["hand"][0]["card_id"])  # timeline[1] = 25

    # Bob proposes swap between #0 and #1
    ok_prop, msg_prop = propose_swap(state, p2["id"], 0, 1)
    assert ok_prop is True
    assert state["pending_swap"] is not None
    assert state["pending_swap"]["proposer_id"] == p2["id"]

    # Bob (non-admin) cannot approve
    ok_bad, _ = approve_swap(state, p2["id"])
    assert ok_bad is False

    # Alice (host) approves after team discussion
    ok_app, _ = approve_swap(state, p1["id"])
    assert ok_app is True
    assert state["pending_swap"] is None

    # Cards are now swapped: index 0 is 25, index 1 is 75
    assert state["timeline"][0]["number"] == 25
    assert state["timeline"][1]["number"] == 75

    # Reveal: flawless!
    reveal_timeline(state, p1["id"])
    assert state["lives"] == 3
    assert state["phase"] == "level_success"


def test_propose_swap_reject():
    """Dismissing a pending swap leaves order unchanged."""
    state = create_game("TEST_REJECT")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)

    start_level(state, from_level=1)
    play_card(state, p1["id"], p1["hand"][0]["card_id"])
    play_card(state, p2["id"], p2["hand"][0]["card_id"])

    propose_swap(state, p2["id"], 0, 1)
    assert state["pending_swap"] is not None

    # Bob (proposer) cancels it
    ok_rej, _ = reject_swap(state, p2["id"])
    assert ok_rej is True
    assert state["pending_swap"] is None


def test_move_timeline_card_host():
    """Host can directly reorder the timeline."""
    state = create_game("TEST_MOVE")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)

    start_level(state, from_level=1)
    p1["hand"][0]["number"] = 10
    p2["hand"][0]["number"] = 90
    play_card(state, p1["id"], p1["hand"][0]["card_id"])
    play_card(state, p2["id"], p2["hand"][0]["card_id"])

    # Shift card 1 to position 0
    ok_move, _ = move_timeline_card(state, p1["id"], 1, 0)
    assert ok_move is True
    assert state["timeline"][0]["number"] == 90
    assert state["timeline"][1]["number"] == 10


def test_retract_card_to_hand():
    """Player can retract their unrevealed card back to hand."""
    state = create_game("TEST_RETRACT")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)

    start_level(state, from_level=1)
    card_id = p2["hand"][0]["card_id"]

    play_card(state, p2["id"], card_id)
    assert len(state["timeline"]) == 1
    assert p2["hand"][0]["played"] is True

    # Alice (different player) cannot retract Bob's card unless admin
    # Bob retracts his own card:
    ok_ret, _ = retract_card(state, p2["id"], card_id)
    assert ok_ret is True
    assert len(state["timeline"]) == 0
    assert p2["hand"][0]["played"] is False


def test_websocket_rankit_end_to_end(db):
    room = Room.objects.create(code="WSIT01", title="WebSocket Ito Test", game_type="rankit")

    async def _run():
        communicator = WebsocketCommunicator(
            application,
            f"/ws/rankit/{room.code}/",
        )
        connected, _ = await communicator.connect()
        assert connected

        # 1. Join room as host
        await communicator.send_json_to(
            {
                "action": "join",
                "name": "HostPlayer",
                "is_admin": True,
            }
        )
        res1 = await communicator.receive_json_from(timeout=3)
        assert res1["type"] == "state"
        assert res1["state"]["code"] == "WSIT01"
        assert len(res1["state"]["players"]) == 1
        p1 = res1["state"]["players"][0]
        assert p1["name"] == "HostPlayer"
        assert p1["is_admin"] is True
        assert p1["color"] == PLAYER_PALETTE[0]["hex"]

        # 2. Change color
        new_color = PLAYER_PALETTE[3]["hex"]
        await communicator.send_json_to(
            {
                "action": "change_color",
                "player_id": p1["id"],
                "color": new_color,
            }
        )
        res2 = await communicator.receive_json_from(timeout=3)
        assert res2["state"]["players"][0]["color"] == new_color

        # 3. Chat
        await communicator.send_json_to(
            {
                "action": "chat",
                "msg": "Hello team, let's rank!",
            }
        )
        res3 = await communicator.receive_json_from(timeout=3)
        assert any("Hello team" in e["text"] for e in res3["state"]["activity_log"])

        # 4. Suggest prompt
        await communicator.send_json_to(
            {
                "action": "suggest_prompt",
                "text": "Best Superheroes by Muscle",
                "low_desc": "Ant-Man without suit",
                "high_desc": "Incredible Hulk with cosmic rage",
                "pack": "superpowers",
            }
        )
        res4 = await communicator.receive_json_from(timeout=3)
        assert res4["type"] == "prompt_suggestion_ack"
        assert res4["success"] is True

        # 5. Start level 1
        await communicator.send_json_to(
            {
                "action": "start_level",
                "from_level": 1,
            }
        )
        res5 = await communicator.receive_json_from(timeout=3)
        assert res5["state"]["phase"] == "playing"
        assert res5["state"]["round_countdown_until"] is not None
        assert len(res5["state"]["viewer"]["hand"]) >= 1

        await communicator.disconnect()

    async_to_sync(_run)()


def test_start_level_deals_cards_to_disconnected_non_spectator_players():
    state = create_game("TEST_DISCONN")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)
    state, p3, _ = add_player(state, "Spec", is_admin=False)
    p2["connected"] = False
    p3["is_spectator"] = True

    update_settings(state, {"cards_per_player": "2"})
    assert start_level(state, from_level=1) is True

    assert len(p1["hand"]) == 2
    assert len(p2["hand"]) == 2
    assert len(p3["hand"]) == 0
    all_nums = [c["number"] for c in p1["hand"] + p2["hand"]]
    assert len(set(all_nums)) == 4


def test_late_joiner_and_empty_hand_reconnect_receive_cards_mid_level():
    state = create_game("TEST_LATE")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    update_settings(state, {"cards_per_player": "2"})
    assert start_level(state, from_level=1) is True

    # Late joiner receives cards with unused numbers
    state, p2, is_new = add_player(state, "Bob", is_admin=False)
    assert is_new is True
    assert len(p2["hand"]) == 2

    # Existing player reconnecting with an empty hand receives cards mid-level
    state, p3, _ = add_player(state, "Charlie", token="tok_charlie", is_admin=False)
    assert len(p3["hand"]) == 2
    p3["hand"] = []
    state, p3_re, _ = add_player(state, "Charlie", token="tok_charlie", is_admin=False)
    assert len(p3_re["hand"]) == 2

    all_nums = [c["number"] for c in p1["hand"] + p2["hand"] + p3_re["hand"]]
    assert len(all_nums) == 6
    assert len(set(all_nums)) == 6

    # Spectators never receive cards
    spec = {"id": "pspec", "name": "Watcher", "is_spectator": True, "hand": []}
    assert deal_cards_to_player(state, spec) is False
    assert spec["hand"] == []

    # After timeline is revealed, no new cards are dealt mid-level
    play_card(state, p1["id"], p1["hand"][0]["card_id"])
    reveal_timeline(state, p1["id"])
    state, p4, _ = add_player(state, "LateAfterReveal", is_admin=False)
    assert p4["hand"] == []


def test_play_card_at_specific_positions_and_atomic_clue():
    state = create_game("TEST_POS")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)
    state, p3, _ = add_player(state, "Charlie", is_admin=False)
    state, p4, _ = add_player(state, "Dana", is_admin=False)

    update_settings(state, {"cards_per_player": "1"})
    start_level(state, from_level=1)

    p1["hand"][0]["number"] = 50
    p2["hand"][0]["number"] = 10
    p3["hand"][0]["number"] = 30
    p4["hand"][0]["number"] = 90

    # Place 50 at end
    assert play_card(state, p1["id"], p1["hand"][0]["card_id"], clue="  Middle   ish ")[0] is True
    assert p1["hand"][0]["clue"] == "Middle ish"

    # Set up pending swap, then insert before end (position=0) and verify pending_swap clears
    state["pending_swap"] = {"idx_a": 0, "idx_b": 0, "proposer_id": p1["id"]}
    assert play_card(state, p2["id"], p2["hand"][0]["card_id"], position=-5, clue="Tiny")[0] is True
    assert state["pending_swap"] is None

    # Insert 30 at index 1 (between 10 and 50)
    assert play_card(state, p3["id"], p3["hand"][0]["card_id"], position=1)[0] is True

    # Insert 90 clamped past end (position=99)
    assert play_card(state, p4["id"], p4["hand"][0]["card_id"], position=99)[0] is True

    assert [c["number"] for c in state["timeline"]] == [10, 30, 50, 90]


def test_zero_spoiler_played_card_hidden_in_other_player_hand():
    state = create_game("TEST_HAND_HIDE")
    state, p1, _ = add_player(state, "Alice", is_admin=True)
    state, p2, _ = add_player(state, "Bob", is_admin=False)
    start_level(state, from_level=1)

    p2["hand"][0]["number"] = 77
    play_card(state, p2["id"], p2["hand"][0]["card_id"])

    alice_view = get_sanitized_player_view(state, viewer_id=p1["id"])
    bob_in_alice_view = [p for p in alice_view["players"] if p["id"] == p2["id"]][0]
    assert bob_in_alice_view["hand"][0]["number"] is None
    assert alice_view["timeline"][0]["number"] is None

    reveal_timeline(state, p1["id"])
    alice_revealed = get_sanitized_player_view(state, viewer_id=p1["id"])
    bob_revealed = [p for p in alice_revealed["players"] if p["id"] == p2["id"]][0]
    assert bob_revealed["hand"][0]["number"] == 77
    assert alice_revealed["timeline"][0]["number"] == 77


def test_websocket_disconnect_race_and_positional_play_and_late_join(db):
    room = Room.objects.create(code="WSRACE", title="Race & Position Test", game_type="rankit")

    async def _run():
        host1 = WebsocketCommunicator(application, f"/ws/games/rankit/{room.code}/")
        assert (await host1.connect())[0]
        await host1.send_json_to({"action": "join", "name": "HostUser", "token": "tok_host", "is_admin": True})
        res1 = await host1.receive_json_from(timeout=3)
        assert res1["state"]["viewer"]["is_admin"] is True

        # Start level
        await host1.send_json_to({"action": "start_level", "from_level": 1})
        started = await host1.receive_json_from(timeout=3)
        host_card_id = started["state"]["viewer"]["hand"][0]["card_id"]

        # Reconnect host on a second socket, then disconnect old socket -> must stay connected=True
        host2 = WebsocketCommunicator(application, f"/ws/games/rankit/{room.code}/")
        assert (await host2.connect())[0]
        await host2.send_json_to({"action": "join", "name": "HostUser", "token": "tok_host", "is_admin": True})
        _ = await host2.receive_json_from(timeout=3)  # host2 join
        _ = await host1.receive_json_from(timeout=3)  # host1 sync from host2 join
        await host1.disconnect()

        live_state = get_game(room.code)
        host_player = [p for p in live_state["players"].values() if p["token"] == "tok_host"][0]
        assert host_player["connected"] is True

        # Late joiner gets a card immediately during active level
        late = WebsocketCommunicator(application, f"/ws/games/rankit/{room.code}/")
        assert (await late.connect())[0]
        await late.send_json_to({"action": "join", "name": "LateBob", "token": "tok_bob", "is_admin": False})
        late_res = await late.receive_json_from(timeout=3)
        _ = await host2.receive_json_from(timeout=3)
        assert len(late_res["state"]["viewer"]["hand"]) == 1
        bob_card_id = late_res["state"]["viewer"]["hand"][0]["card_id"]

        # Host plays card first, then LateBob plays at position 0 with clue via 'index' / 'position'
        await host2.send_json_to({"action": "play_card", "card_id": host_card_id, "position": 0, "clue": "First"})
        _ = await host2.receive_json_from(timeout=3)
        _ = await late.receive_json_from(timeout=3)

        await late.send_json_to({"action": "play_card", "card_id": bob_card_id, "index": 0, "clue": "Even lower"})
        bob_after = await late.receive_json_from(timeout=3)
        _ = await host2.receive_json_from(timeout=3)

        tl = bob_after["state"]["timeline"]
        assert len(tl) == 2
        assert tl[0]["player_name"] == "LateBob"
        assert tl[0]["clue"] == "Even lower"
        assert tl[1]["player_name"] == "HostUser"

        await host2.disconnect()
        await late.disconnect()

    async_to_sync(_run)()


def test_game_play_view_renders_hide_numbers_and_place_modal(client, db):
    Room.objects.create(code="VIEW01", title="View Test", game_type="rankit")
    url = reverse("gamerooms:rankit:play", kwargs={"code": "VIEW01"}) + "?name=Alice"
    resp = client.get(url)
    assert resp.status_code == 200
    html = resp.content.decode("utf-8")
    assert "btn-toggle-hide-numbers" in html
    assert "modal-place-card" in html
    assert "toggleHideAllNumbers" in html
    assert "confirmPlaceCardAt" in html


class TestRankItAIIntegration:
    def test_ai_prompt_generation_nsfw_guard_reroll_and_zero_spoiler_commentary(self, monkeypatch):
        captured_calls = []

        def _fake_prompt(**kwargs):
            captured_calls.append(kwargs)
            return {
                "id": "ai_rk_1",
                "title": "Things to pack on Mars (from Toothbrush to Nuclear Reactor)",
                "low": "Toothbrush",
                "high": "Nuclear Reactor",
                "is_ai_generated": True,
                "custom_theme": kwargs.get("custom_theme", ""),
            }

        monkeypatch.setattr("rankit.game_state.generate_rankit_ai_prompt", _fake_prompt)
        monkeypatch.setattr(
            "rankit.game_state.generate_rankit_reveal_commentary",
            lambda **kwargs: "Surprisingly bold placement for card #50!",
        )

        state = create_game("RKAIT1")
        state, host, _ = add_player(state, "Alice", is_admin=True)
        state, bob, _ = add_player(state, "Bob")
        update_settings(
            state,
            {"ai_prompts": True, "custom_theme": "Mars Colony", "allow_nsfw": False, "ai_commentary": True},
        )

        assert start_level(state) is True
        assert captured_calls and captured_calls[-1]["allow_nsfw"] is False
        assert state["current_prompt"]["is_ai_generated"] is True

        # Play one card each onto timeline
        host_card = state["players"][host["id"]]["hand"][0]
        bob_card = state["players"][bob["id"]]["hand"][0]
        assert play_card(state, host["id"], host_card["card_id"], position=0)[0] is True
        assert play_card(state, bob["id"], bob_card["card_id"], position=1)[0] is True
        assert len(state["timeline"]) == 2

        # Zero-spoiler check: commentary must NOT appear before timeline reveal
        view_pre = get_sanitized_player_view(state, viewer_id=bob["id"])
        assert view_pre["ai_commentary"] == ""

        # Reroll prompt mid-level returns cards to hands
        monkeypatch.setattr(
            "rankit.game_state.generate_rankit_ai_prompt",
            lambda **kwargs: {
                "id": "ai_rk_2",
                "title": "Movie villains from mildly annoying to pure evil",
                "low": "School bully",
                "high": "Planet destroyer",
                "is_ai_generated": True,
                "custom_theme": "",
            },
        )
        ok_reroll, _ = reroll_prompt(state, prefer_ai=True)
        assert ok_reroll is True
        assert state["timeline"] == []
        assert state["players"][host["id"]]["hand"][0]["played"] is False
        assert "villains" in state["current_prompt"]["title"].lower()

        # Re-play and reveal -> commentary becomes visible post-reveal
        assert play_card(state, host["id"], host_card["card_id"], position=0)[0] is True
        ok_rev, _ = reveal_timeline(state, host["id"])
        assert ok_rev is True
        view_post = get_sanitized_player_view(state, viewer_id=bob["id"])
        assert "bold placement" in view_post["ai_commentary"]

    def test_rankit_ws_reroll_prompt_and_js_syntax(self, db, client, monkeypatch):
        import re
        import shutil
        import subprocess
        import tempfile

        room = Room.objects.create(code="RKWSAI", title="RankIt AI WS", game_type="rankit")
        monkeypatch.setattr(
            "rankit.game_state.generate_rankit_ai_prompt",
            lambda **kwargs: {
                "id": "ai_rk_ws",
                "title": "AI Spectrum from tiny pebble to giant planet",
                "low": "Pebble",
                "high": "Planet",
                "is_ai_generated": True,
                "custom_theme": "",
            },
        )

        async def _run():
            host = WebsocketCommunicator(application, f"/ws/games/rankit/{room.code}/")
            assert (await host.connect())[0]
            await host.send_json_to({"action": "join", "name": "Host", "token": "t1", "is_admin": True})
            await host.receive_json_from(timeout=3)

            await host.send_json_to({"action": "start_game"})
            s1 = await host.receive_json_from(timeout=3)
            while s1.get("type") != "state":
                s1 = await host.receive_json_from(timeout=3)
            assert s1["state"]["phase"] == "playing"

            await host.send_json_to({"action": "reroll_prompt"})
            events = []
            got_state = None
            for _ in range(10):
                msg = await host.receive_json_from(timeout=3)
                events.append(msg.get("event") or msg.get("type"))
                if msg.get("type") == "state":
                    got_state = msg
                    break
            assert got_state is not None
            assert "AI Spectrum" in got_state["state"]["current_prompt"]["title"]
            await host.disconnect()

        async_to_sync(_run)()

        if shutil.which("node"):
            resp = client.get(reverse("gamerooms:rankit:play", kwargs={"code": "RKWSAI"}) + "?name=Host")
            assert resp.status_code == 200
            for s in re.findall(r"<script[^>]*>(.*?)</script>", resp.content.decode("utf-8"), flags=re.S):
                if not s.strip():
                    continue
                with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                    tf.write(s)
                    tf_path = tf.name
                proc = subprocess.run(["node", "--check", tf_path], capture_output=True, text=True)
                assert proc.returncode == 0, f"JS syntax error in rankit/game.html: {proc.stderr}"


@pytest.mark.django_db
def test_rankit_multi_pack_selection_and_nsfw_guard(client):
    from rankit.prompts import get_prompt_pool

    combo = get_prompt_pool(pack=["food", "scary"], allow_nsfw=False)
    assert combo
    assert {p["pack"] for p in combo}.issubset({"food", "scary"})
    assert all(not p.get("is_nsfw") for p in combo)

    # Mixed with nsfw strips NSFW unless allow_nsfw=True
    guarded = get_prompt_pool(pack=["classic", "nsfw"], allow_nsfw=False)
    assert guarded
    assert all(not p.get("is_nsfw") for p in guarded)

    state = create_game("RKMULTI1")
    update_settings(state, {"packs": ["food", "deep"], "allow_nsfw": False})
    assert state["settings"]["packs"] == ["food", "deep"]
    assert state["settings"]["pack"] == "mix"

    update_settings(state, {"packs": ["food", "nsfw"]})
    assert state["settings"]["allow_nsfw"] is True
    assert state["settings"]["packs"] == ["food", "nsfw"]

    room = Room.objects.create(code="RKMULUI", title="RankIt Multi", game_type="rankit")
    html = client.get(reverse("gamerooms:rankit:play", kwargs={"code": room.code}) + "?name=Host").content.decode()
    assert 'name="cfg-packs"' in html
    assert "selectRankitPackPreset(" in html


def test_rankit_external_prompt_i18n_and_fallback(tmp_path, monkeypatch):
    """External rankit prompt_i18n catalog overrides embedded/English text with graceful fallback."""
    import json

    from rankit import prompt_i18n
    from rankit.prompts import RANKIT_PROMPTS, get_random_prompt

    target_id = RANKIT_PROMPTS[0]["id"]
    (tmp_path / "nl.json").write_text(
        json.dumps(
            {
                target_id: {
                    "title": "Superkrachten van zwak naar sterk",
                    "low_desc": "1 (Zwakst): Bijna niets",
                    "high_desc": "100 (Sterkst): Onverslaanbaar",
                }
            }
        ),
        encoding="utf-8",
    )
    monkeypatch.setattr(prompt_i18n, "_I18N_DIR", tmp_path)
    prompt_i18n.clear_caches()
    try:
        others = [p["id"] for p in RANKIT_PROMPTS if p["id"] != target_id]
        picked_nl = get_random_prompt(pack="mix", allow_nsfw=False, used_ids=others, language="nl")
        assert picked_nl["id"] == target_id
        assert picked_nl["title"] == "Superkrachten van zwak naar sterk"
        assert picked_nl["low_desc"] == "1 (Zwakst): Bijna niets"

        picked_en = get_random_prompt(pack="mix", allow_nsfw=False, used_ids=others, language="en")
        assert picked_en["title"] == RANKIT_PROMPTS[0]["title"]
    finally:
        prompt_i18n.clear_caches()
