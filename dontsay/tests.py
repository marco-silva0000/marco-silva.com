"""Unit and integration test suite for 'Don't Say the Same Thing as Me' party game and Prompt Engine."""

import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.test import Client, TestCase
from django.urls import reverse

from gamerooms.models import Room
from gamerooms.prompt_engine import (
    ALL_FRAMES,
    clean_answer_key,
    get_curated_deck,
    synthesize_prompt_from_frame,
    validate_player_answer,
)
from website.asgi import application

from .game_state import (
    add_player,
    advance_next_round,
    create_game,
    evaluate_and_reveal_round,
    get_sanitized_player_view,
    is_player_admin,
    reset_game,
    save_game,
    start_game,
    submit_answer,
    toggle_answer_validity,
    update_settings,
)


@pytest.fixture(autouse=True)
def mock_redis_and_channels(monkeypatch, settings):
    settings.CHANNEL_LAYERS = {
        "default": {
            "BACKEND": "channels.layers.InMemoryChannelLayer",
        }
    }

    # Fast test evaluator avoiding outbound Ollama timeouts during tests
    def _fast_eval(prompt_text, answer, sample_answers=None, obscurity_examples=None, use_ai=True, **kwargs):
        clean_ans = clean_answer_key(answer)
        if not clean_ans:
            return {"valid": False, "is_obscure": False, "source": "empty", "reason": "Empty"}
        is_obs = bool(obscurity_examples and any(clean_answer_key(o) == clean_ans for o in obscurity_examples))
        return {
            "valid": True,
            "is_obscure": is_obs,
            "source": "ai_evaluation" if use_ai else "fast_test_eval",
            "reason": "Test verified",
            "pending_host_review": False,
        }

    monkeypatch.setattr("dontsay.game_state.validate_player_answer", _fast_eval)
    monkeypatch.setattr("dontsay.game_state.evaluate_round_with_ai", lambda *a, **kw: None)
    monkeypatch.setattr("dontsay.game_state.check_semantic_duplicates_with_ai", lambda *a, **kw: None)
    monkeypatch.setattr("dontsay.game_state.clarify_ruling_with_ai", lambda *a, **kw: None)
    monkeypatch.setattr(
        "dontsay.game_state.get_ai_status",
        lambda force=False: {"available": True, "provider": "local", "model": "qwen4:35b", "models": ["qwen4:35b"]},
    )


@pytest.mark.django_db
class TestDontSayViewsAndRoomIntegration(TestCase):
    def test_create_and_join_dontsay_room(self):
        client = Client()
        resp = client.post(
            reverse("gamerooms:room-create"),
            {
                "title": "Anti-Hivemind Night",
                "password": "",
                "game_type": "dontsay",
                "language": "en",
                "captcha_answer": "10",
                "captcha_expected": "10",
            },
        )
        self.assertEqual(resp.status_code, 302)
        room = Room.objects.get(title="Anti-Hivemind Night")
        self.assertEqual(room.game_type, "dontsay")

        # Room list shows Don't Say card and active room
        list_resp = client.get(reverse("gamerooms:room-list"))
        self.assertEqual(list_resp.status_code, 200)
        content = list_resp.content.decode()
        self.assertIn("Don't Say", content.replace("&#x27;", "'").replace("&#39;", "'"))
        self.assertIn("Anti-Hivemind Night", content)

        # Join room redirects to clean game URL
        join_resp = client.post(reverse("gamerooms:room-join", args=[room.code]), {"name": "HostMarco"})
        self.assertEqual(join_resp.status_code, 302)
        self.assertIn(f"/games/dontsay/{room.code}/play/", join_resp["Location"])
        self.assertIn("name=HostMarco", join_resp["Location"])

        # Clean game page renders 200
        game_resp = client.get(join_resp["Location"])
        self.assertEqual(game_resp.status_code, 200)
        self.assertIn("HostMarco", game_resp.content.decode())

        # Legacy URL with name in path 302-redirects to clean URL
        legacy_resp = client.get(f"/games/dontsay/{room.code}/HostMarco/")
        self.assertEqual(legacy_resp.status_code, 302)
        self.assertIn(f"/games/dontsay/{room.code}/", legacy_resp["Location"])

    def test_seat_reclaim_prevents_ghost_clones(self):
        code = "TESTDS01"
        state = create_game(code, title="Seat Test")
        state, p1, is_new1 = add_player(state, name="Marco", is_admin=True)
        self.assertTrue(is_new1)
        self.assertEqual(p1["name"], "Marco")
        self.assertTrue(p1["is_admin"])

        # Second request with same name and same token reclaims seat
        state, p1_reconnected, is_new2 = add_player(state, name="Marco", token=p1["token"])
        self.assertFalse(is_new2)
        self.assertEqual(p1_reconnected["id"], p1["id"])
        self.assertEqual(p1_reconnected["name"], "Marco")

        # Session or host reconnecting without token in lobby reclaims seat without cloning "Marco 2"
        state, p1_host_reclaim, is_new3 = add_player(state, name="Marco", is_admin=True)
        self.assertFalse(is_new3)
        self.assertEqual(p1_host_reclaim["id"], p1["id"])
        self.assertEqual(p1_host_reclaim["name"], "Marco")


class TestPromptEngineAndFrames(TestCase):
    def test_semantic_frames_completeness(self):
        self.assertGreaterEqual(len(ALL_FRAMES), 6)
        for key, frame in ALL_FRAMES.items():
            self.assertTrue(len(frame.subjects) >= 4)
            self.assertTrue(len(frame.actions) >= 3)
            self.assertTrue(len(frame.targets) >= 4)
            self.assertTrue(len(frame.limiters) >= 3)

    def test_combinatorial_synthesis(self):
        for key, frame in ALL_FRAMES.items():
            synth = synthesize_prompt_from_frame(frame)
            self.assertTrue(bool(synth["text"]))
            self.assertTrue(synth["is_synthetic"])
            self.assertIn(synth["pack"], ALL_FRAMES)
            self.assertIn("pt", synth["translations"])
            self.assertIn("es", synth["translations"])

    def test_gold_prompt_deck_and_answer_cleaner(self):
        deck = get_curated_deck("mix")
        self.assertGreaterEqual(len(deck), 15)
        for p in deck:
            self.assertTrue(bool(p["text"]))
            self.assertGreaterEqual(len(p["sample_answers"]), 4)

        # Normalization and article stripping
        self.assertEqual(clean_answer_key("France"), "france")
        self.assertEqual(clean_answer_key("The France"), "france")
        self.assertEqual(clean_answer_key("  O Brasil  "), "brasil")
        self.assertEqual(clean_answer_key("A França"), "franca")
        self.assertEqual(clean_answer_key("El Salvador"), "salvador")

    def test_validate_player_answer_known_matches(self):
        prompt = "European country that borders at least 3 other countries"
        samples = ["France", "Germany", "Austria", "Switzerland", "Poland"]
        obscure = ["Liechtenstein", "Luxembourg"]

        # Sample match
        res_fr = validate_player_answer(prompt, "The France", samples, obscure, use_ai=False)
        self.assertTrue(res_fr["valid"])
        self.assertEqual(res_fr["source"], "curated_match")
        self.assertFalse(res_fr["is_obscure"])

        # Obscurity bonus match
        res_li = validate_player_answer(prompt, "liechtenstein", samples + obscure, obscure, use_ai=False)
        self.assertTrue(res_li["valid"])
        self.assertTrue(res_li["is_obscure"])

        # Empty answer
        res_empty = validate_player_answer(prompt, "   ", samples, obscure, use_ai=False)
        self.assertFalse(res_empty["valid"])


class TestDontSayGameFlowAndScoring(TestCase):
    def setUp(self):
        self.code = "DSFLOW01"
        self.state = create_game(self.code, title="Flow Match")
        self.state, self.alice, _ = add_player(self.state, name="Alice", is_admin=True)
        self.state, self.bob, _ = add_player(self.state, name="Bob")
        self.state, self.charlie, _ = add_player(self.state, name="Charlie")

    def test_full_round_collision_and_zero_spoiler_view(self):
        # 1. Start game
        start_game(self.state)
        self.assertEqual(self.state["phase"], "answering")
        self.assertEqual(self.state["round_num"], 1)
        self.assertIsNotNone(self.state["current_prompt"])

        # Override prompt for deterministic testing
        self.state["current_prompt"] = {
            "id": "test_p1",
            "text": "European country that borders at least 3 other countries",
            "sample_answers": ["France", "Germany", "Austria", "Switzerland", "Liechtenstein"],
            "obscurity_examples": ["Liechtenstein"],
        }
        save_game(self.code, self.state)

        # 2. Secret Submissions
        submit_answer(self.state, self.alice["id"], "France")
        submit_answer(self.state, self.bob["id"], "The France")  # Intentionally collides with Alice!

        # Zero-spoiler check for Charlie who hasn't submitted yet
        view_charlie = get_sanitized_player_view(self.state, self.charlie["token"])
        self.assertEqual(view_charlie["phase"], "answering")
        # Charlie must NOT see Alice or Bob's answers!
        self.assertNotIn("round_answers", view_charlie)
        for p in view_charlie["players"]:
            if p["id"] in (self.alice["id"], self.bob["id"]):
                self.assertTrue(p["has_submitted"])
                self.assertNotIn("my_answer", p)
                self.assertNotIn("revealed_answer", p)

        # Charlie submits unique obscure answer
        submit_answer(self.state, self.charlie["id"], "Liechtenstein")

        # Since all active players submitted, game should automatically evaluate and reveal
        self.assertEqual(self.state["phase"], "reveal")
        rr = self.state["round_results"]
        self.assertIsNotNone(rr)
        self.assertEqual(rr["total_clashes"], 1)

        # Alice and Bob clashed -> 0 pts
        alice_res = rr["player_results"][self.alice["id"]]
        bob_res = rr["player_results"][self.bob["id"]]
        charlie_res = rr["player_results"][self.charlie["id"]]

        self.assertEqual(alice_res["status"], "clash")
        self.assertEqual(alice_res["points_awarded"], 0)
        self.assertEqual(self.state["players"][self.alice["id"]]["score"], 0)

        self.assertEqual(bob_res["status"], "clash")
        self.assertEqual(bob_res["points_awarded"], 0)
        self.assertEqual(self.state["players"][self.bob["id"]]["score"], 0)

        # Charlie was unique + obscure bonus -> 150 pts
        self.assertEqual(charlie_res["status"], "unique")
        self.assertEqual(charlie_res["points_awarded"], 150)
        self.assertEqual(self.state["players"][self.charlie["id"]]["score"], 150)

        # In reveal view, answers ARE visible
        view_reveal = get_sanitized_player_view(self.state, self.alice["token"])
        self.assertEqual(view_reveal["phase"], "reveal")
        p_charlie = next(p for p in view_reveal["players"] if p["id"] == self.charlie["id"])
        self.assertEqual(p_charlie["revealed_answer"], "Liechtenstein")

    def test_host_arbitration_toggle_validity(self):
        start_game(self.state)
        self.state["current_prompt"] = {
            "id": "test_p2",
            "text": "European country that borders at least 3 other countries",
            "sample_answers": ["France", "Germany"],
        }
        submit_answer(self.state, self.alice["id"], "Atlantis")  # Invalid fantasy answer
        submit_answer(self.state, self.bob["id"], "Germany")
        submit_answer(self.state, self.charlie["id"], "France")

        evaluate_and_reveal_round(self.state)

        # Mark Alice as Invalid
        toggle_answer_validity(self.state, self.alice["id"], False)
        self.assertEqual(self.state["players"][self.alice["id"]]["score"], 0)
        self.assertEqual(self.state["round_results"]["player_results"][self.alice["id"]]["status"], "invalid")

        # Now Host changes mind and marks Alice as Valid
        toggle_answer_validity(self.state, self.alice["id"], True)
        self.assertEqual(self.state["players"][self.alice["id"]]["score"], 100)
        self.assertEqual(self.state["round_results"]["player_results"][self.alice["id"]]["status"], "unique")

    def test_match_advancement_and_game_over(self):
        update_settings(self.state, {"max_rounds": 2})
        start_game(self.state)
        self.assertEqual(self.state["round_num"], 1)

        # Round 1
        submit_answer(self.state, self.alice["id"], "A")
        submit_answer(self.state, self.bob["id"], "B")
        submit_answer(self.state, self.charlie["id"], "C")
        self.assertEqual(self.state["phase"], "reveal")

        # Advance to round 2
        advance_next_round(self.state)
        self.assertEqual(self.state["round_num"], 2)
        self.assertEqual(self.state["phase"], "answering")

        # Round 2
        submit_answer(self.state, self.alice["id"], "X")
        submit_answer(self.state, self.bob["id"], "Y")
        submit_answer(self.state, self.charlie["id"], "Z")
        self.assertEqual(self.state["phase"], "reveal")

        # Advance reaches game over
        advance_next_round(self.state)
        self.assertEqual(self.state["phase"], "gameover")

        # Reset game brings back to lobby
        reset_game(self.state)
        self.assertEqual(self.state["phase"], "lobby")
        self.assertEqual(self.state["round_num"], 0)
        self.assertEqual(self.state["players"][self.alice["id"]]["score"], 0)


def test_websocket_dontsay_round(db):
    code = "WSCONNT1"
    create_game(code, title="WS Match")

    async def _run():
        communicator_host = WebsocketCommunicator(application, f"/ws/dontsay/{code}/")
        connected_h, _ = await communicator_host.connect()
        assert connected_h

        communicator_guest = WebsocketCommunicator(application, f"/ws/dontsay/{code}/")
        connected_g, _ = await communicator_guest.connect()
        assert connected_g

        async def _recv_until(comm, predicate):
            for _ in range(20):
                msg = await comm.receive_json_from(timeout=2)
                if predicate(msg):
                    return msg
            raise AssertionError("Timed out waiting for expected WebSocket state")

        # Host joins
        await communicator_host.send_json_to({"action": "join", "name": "HostUser"})
        msg_h = await _recv_until(communicator_host, lambda m: m.get("viewer", {}).get("name") == "HostUser")
        assert msg_h["phase"] == "lobby"
        assert msg_h["viewer"]["is_admin"]

        # Guest joins
        await communicator_guest.send_json_to({"action": "join", "name": "GuestUser"})
        msg_g = await _recv_until(communicator_guest, lambda m: m.get("viewer", {}).get("name") == "GuestUser")
        assert msg_g["phase"] == "lobby"
        assert not msg_g["viewer"]["is_admin"]

        # Host starts game
        await communicator_host.send_json_to({"action": "start_game"})
        msg_started = await _recv_until(communicator_host, lambda m: m.get("phase") == "answering")
        assert msg_started["phase"] == "answering"

        # Both submit answers
        await communicator_host.send_json_to({"action": "submit_answer", "answer": "Paris"})
        await communicator_guest.send_json_to({"action": "submit_answer", "answer": "Paris"})

        # Since all active connected players submitted, game should reveal
        msg_rev = await _recv_until(
            communicator_host, lambda m: m.get("phase") == "reveal" and bool(m.get("round_results"))
        )
        assert msg_rev["phase"] == "reveal"
        assert msg_rev["round_results"]["total_clashes"] == 1

        await communicator_host.disconnect()
        await communicator_guest.disconnect()

    async_to_sync(_run)()


@pytest.mark.django_db
class TestTheMeAndOralModesAndHostTransfer:
    """Tests for 'The ME' (Genius Host) mode, Living Room Oral mode, and Host Transfer."""

    def test_the_me_mode_full_flow_and_trapping(self):
        from dontsay.game_state import submit_the_me_answer

        state = create_game("THEME1")
        _, p1, _ = add_player(state, "Alice", is_admin=True)
        _, p2, _ = add_player(state, "Bob")
        _, p3, _ = add_player(state, "Charlie")

        # Configure game_mode to 'the_me' with host as 'The ME'
        update_settings(
            state,
            {
                "game_mode": "the_me",
                "the_me_rotation": "host_fixed",
                "ai_validation": False,
            },
        )
        start_game(state)

        assert state["phase"] == "the_me_answering"
        assert state["the_me_player_id"] == p1["id"]

        # Non-ME player cannot submit in the_me_answering phase
        assert submit_the_me_answer(state, p2["id"], "Rome") is False

        # Zero-spoiler check during the_me_answering
        bob_view = get_sanitized_player_view(state, p2["token"])
        assert bob_view["the_me_player_id"] == p1["id"]
        assert bob_view.get("the_me_answer") is None

        # The ME (Alice) locks in forbidden secret word "Paris"
        assert submit_the_me_answer(state, p1["id"], "Paris") is True
        assert state["phase"] == "answering"
        assert state["the_me_answer"]["raw"] == "Paris"

        # During answering phase, Alice's secret word is STILL hidden from Bob and Charlie!
        bob_view_answering = get_sanitized_player_view(state, p2["token"])
        assert bob_view_answering.get("the_me_answer") is None
        assert bob_view_answering["the_me_has_submitted"] is True

        # Alice (The ME) can see her own answer in her private view
        alice_view = get_sanitized_player_view(state, p1["token"])
        assert alice_view["my_answer"] == "Paris"

        # Bob submits "Paris" (MATCHES The ME -> trapped!)
        submit_answer(state, p2["id"], "Paris")
        # Charlie submits "Berlin" (AVOIDS The ME -> escaped!)
        submit_answer(state, p3["id"], "Berlin")

        # All players submitted -> auto-revealed
        assert state["phase"] == "reveal"
        rr = state["round_results"]
        assert rr is not None

        # Bob was caught by The ME
        bob_res = rr["player_results"][p2["id"]]
        assert bob_res["status"] == "caught_by_me"
        assert bob_res["points_awarded"] == 0

        # Charlie escaped The ME
        charlie_res = rr["player_results"][p3["id"]]
        assert charlie_res["status"] == "escaped_me"
        assert charlie_res["points_awarded"] == 100

        # Alice (The ME) scores +100 for catching Bob
        alice_res = rr["player_results"][p1["id"]]
        assert alice_res["status"] == "the_me_mastermind"
        assert alice_res["points_awarded"] == 100
        assert p1["score"] == 100

        # In reveal view, The ME's answer is exposed to everyone
        revealed_view = get_sanitized_player_view(state, p2["token"])
        assert revealed_view["the_me_answer"]["raw"] == "Paris"

    def test_oral_table_mode_adjudication_and_scoring(self):
        state = create_game("ORAL01")
        _, p1, _ = add_player(state, "HostUser", is_admin=True)
        _, p2, _ = add_player(state, "PlayerTwo")
        _, p3, _ = add_player(state, "PlayerThree")

        update_settings(state, {"game_mode": "oral_table"})
        start_game(state)

        assert state["phase"] == "oral_speaking"

        # Host adjudicates living room answers:
        # Player 2 is unique (+100), Player 3 gave an obscure gem (+150), Host clashed (0)
        from dontsay.game_state import adjudicate_oral_round

        verdicts = {
            p1["id"]: {"status": "clash", "answer": "Apple"},
            p2["id"]: {"status": "valid", "answer": "Banana"},
            p3["id"]: {"status": "obscure", "answer": "Dragonfruit"},
        }
        rr = adjudicate_oral_round(state, verdicts)
        assert state["phase"] == "reveal"
        assert rr["player_results"][p1["id"]]["status"] == "clash"
        assert rr["player_results"][p1["id"]]["points_awarded"] == 0
        assert rr["player_results"][p2["id"]]["status"] == "unique"
        assert rr["player_results"][p2["id"]]["points_awarded"] == 100
        assert rr["player_results"][p3["id"]]["status"] == "obscure"
        assert rr["player_results"][p3["id"]]["is_obscure"] is True
        assert rr["player_results"][p3["id"]]["points_awarded"] == 150

    def test_transfer_host_in_dontsay(self):
        state = create_game("TRANS1")
        _, p1, _ = add_player(state, "OriginalHost", is_admin=True)
        _, p2, _ = add_player(state, "NewHostCandidate")

        assert state["creator_id"] == p1["id"]
        assert is_player_admin(state, p1) is True
        assert is_player_admin(state, p2) is False

        from dontsay.game_state import transfer_host

        state["admin_token"] = "orig_tok"
        old_admin_token = state["admin_token"]
        assert transfer_host(state, p2["id"]) is True
        assert state["creator_id"] == p2["id"]
        assert state["creator"] == "NewHostCandidate"
        assert is_player_admin(state, p2) is True
        assert is_player_admin(state, p1) is False
        assert p1["is_admin"] is False
        assert state["admin_token"] != old_admin_token

        # Reconnecting the demoted host with stale is_admin=True must NOT restore host powers
        _, p1_re, _ = add_player(state, "OriginalHost", token=p1["token"], is_admin=True)
        assert is_player_admin(state, p1_re) is False

    def test_the_me_elimination_mode_regular_players_no_clash(self):
        from dontsay.game_state import submit_the_me_answer

        state = create_game("NOCLASH1")
        _, p1, _ = add_player(state, "TheHost", is_admin=True)
        _, p2, _ = add_player(state, "PlayerTwo")
        _, p3, _ = add_player(state, "PlayerThree")
        _, p4, _ = add_player(state, "PlayerFour")

        update_settings(
            state,
            {
                "game_mode": "the_me",
                "the_me_rotation": "host_fixed",
                "ai_validation": False,
            },
        )
        start_game(state)

        # Host sets forbidden word "Pizza"
        submit_the_me_answer(state, p1["id"], "Pizza")

        # PlayerTwo and PlayerThree BOTH answer "Burger" (same word among regular players)
        # PlayerFour answers "Pizza" (matches The ME -> eliminated)
        submit_answer(state, p2["id"], "Burger")
        submit_answer(state, p3["id"], "Burger")
        submit_answer(state, p4["id"], "Pizza")

        assert state["phase"] == "reveal"
        rr = state["round_results"]

        # Regular players who gave the same word do NOT clash with each other!
        assert rr["player_results"][p2["id"]]["status"] == "escaped_me"
        assert rr["player_results"][p2["id"]]["points_awarded"] == 100
        assert p2["eliminated"] is False

        assert rr["player_results"][p3["id"]]["status"] == "escaped_me"
        assert rr["player_results"][p3["id"]]["points_awarded"] == 100
        assert p3["eliminated"] is False

        # PlayerFour matched The ME and is eliminated!
        assert rr["player_results"][p4["id"]]["status"] == "caught_by_me"
        assert p4["eliminated"] is True

        # Advance to round 2
        advance_next_round(state)
        assert state["phase"] == "the_me_answering"
        assert state["round_num"] == 2

        # Eliminated player (p4) cannot submit an answer
        submit_the_me_answer(state, p1["id"], "Sushi")
        assert submit_answer(state, p4["id"], "Ramen") is False

    def test_the_me_all_eliminated_me_wins(self):
        from dontsay.game_state import submit_the_me_answer

        state = create_game("MEWINS1")
        _, p1, _ = add_player(state, "Mastermind", is_admin=True)
        _, p2, _ = add_player(state, "Victim1")
        _, p3, _ = add_player(state, "Victim2")

        update_settings(
            state,
            {
                "game_mode": "the_me",
                "the_me_rotation": "host_fixed",
                "ai_validation": False,
            },
        )
        start_game(state)

        submit_the_me_answer(state, p1["id"], "Trap")
        submit_answer(state, p2["id"], "Trap")
        submit_answer(state, p3["id"], "Trap")

        assert state["phase"] == "reveal"
        assert state["the_me_gameover"] is True
        assert state["the_me_winner"] == "the_me"
        assert p2["eliminated"] is True
        assert p3["eliminated"] is True

        # Advance triggers game over podium
        advance_next_round(state)
        assert state["phase"] == "gameover"

    def test_dontsay_player_qr_endpoint(self):
        client = Client()
        room = Room.objects.create(code="QRTEST1", title="QR Test", game_type="dontsay", is_active=True)
        state = create_game(room.code)
        _, p1, _ = add_player(state, "Alice", is_admin=True)

        resp = client.get(f"/games/dontsay/{room.code}/qr/{p1['id']}/")
        assert resp.status_code == 200
        data = resp.json()
        assert "qr" in data
        assert "url" in data
        assert p1["token"] in data["url"]
        assert data["player_name"] == "Alice"

    def test_fuzzy_clash_and_the_me_typo_elimination(self):
        from dontsay.game_state import end_game, submit_the_me_answer, toggle_answer_clash

        state = create_game("FUZZYDS1")
        _, p1, _ = add_player(state, "Host", is_admin=True)
        _, p2, _ = add_player(state, "Player2")
        _, p3, _ = add_player(state, "Player3")

        update_settings(
            state,
            {
                "game_mode": "the_me",
                "the_me_rotation": "host_fixed",
                "fuzzy_clash": True,
                "ai_validation": False,
            },
        )
        start_game(state)

        # The ME answers "Tokyo", Player2 types typo "Tokio", Player3 types "Kyoto"
        submit_the_me_answer(state, p1["id"], "Tokyo")
        submit_answer(state, p2["id"], "Tokio")
        submit_answer(state, p3["id"], "Kyoto")

        assert state["phase"] == "reveal"
        rr = state["round_results"]

        # Player2's "Tokio" fuzzy-matched The ME's "Tokyo" and is eliminated
        assert rr["player_results"][p2["id"]]["status"] == "caught_by_me"
        assert p2["eliminated"] is True

        # Player3 survived
        assert rr["player_results"][p3["id"]]["status"] == "escaped_me"
        assert p3["eliminated"] is False

        # Host arbitrates: toggle p2's clash override
        toggled = toggle_answer_clash(state, p2["id"])
        assert toggled is True
        assert state["round_results"]["player_results"][p2["id"]]["status"] == "unique"

        # End game manually
        end_game(state, by_name="Host")
        assert state["phase"] == "gameover"

    def test_infinite_rounds_and_pacing_funnel(self):
        from gamerooms.prompt_engine.generator import get_next_prompt

        state = create_game("INFDS1")
        _, p1, _ = add_player(state, "Host", is_admin=True)
        _, p2, _ = add_player(state, "Player2")

        update_settings(
            state,
            {
                "game_mode": "classic",
                "max_rounds": 0,  # Infinite
                "pacing_mode": "funnel",
                "ai_validation": False,
            },
        )
        start_game(state)
        assert state["settings"]["max_rounds"] == 0

        # Round 1 (Funnel mode): prompt has wide/unrestricted cardinality
        p_early = get_next_prompt(pack="mix", round_num=1, pacing_mode="funnel")
        assert p_early is not None

        # Round 8 (Funnel mode late round): sudden-death narrow prompt
        p_late = get_next_prompt(pack="mix", round_num=8, pacing_mode="funnel")
        assert p_late is not None
        assert p_late.get("cardinality_bracket") in ("tight", "narrow")

        submit_answer(state, p1["id"], "AnswerA")
        submit_answer(state, p2["id"], "AnswerB")
        assert state["phase"] == "reveal"

        # Advance to round 2: because max_rounds == 0, it does NOT end at round 1
        res = advance_next_round(state)
        assert res is True
        assert state["round_num"] == 2
        assert state["phase"] == "answering"

    def test_ai_arbitrate_answer_action(self):
        from dontsay.game_state import ai_arbitrate_answer

        state = create_game("AIARB1")
        _, p1, _ = add_player(state, "Host", is_admin=True)
        _, p2, _ = add_player(state, "Player2")

        start_game(state)
        submit_answer(state, p1["id"], "Rome")
        submit_answer(state, p2["id"], "Venice")
        assert state["phase"] == "reveal"

        # Manually arbitrate p2's answer with AI
        ok = ai_arbitrate_answer(state, p2["id"])
        assert ok is True
        p2_res = state["round_results"]["player_results"][p2["id"]]
        assert p2_res["source"] == "ai_evaluation"
        assert "Test verified" in p2_res["reason"]

    def test_advance_next_round_idempotency_and_countdown(self):
        import time

        from dontsay.game_state import advance_next_round, get_sanitized_player_view

        state = create_game("IDEMP1")
        _, p1, _ = add_player(state, "Host", is_admin=True)
        _, p2, _ = add_player(state, "Player2")

        start_game(state)
        submit_answer(state, p1["id"], "Rome")
        submit_answer(state, p2["id"], "Venice")
        assert state["phase"] == "reveal"
        assert state["round_num"] == 1

        # First click: from_round=1 advances to round 2
        ok = advance_next_round(state, from_round=1)
        assert ok is True
        assert state["round_num"] == 2
        assert "round_countdown_until" in state
        assert state["round_countdown_until"] > time.time()

        # Duplicate spam click with from_round=1 is dropped
        ok2 = advance_next_round(state, from_round=1)
        assert ok2 is False
        assert state["round_num"] == 2  # Has not advanced to 3!

        # View includes synchronized server_time and countdown
        view = get_sanitized_player_view(state, p1["token"])
        assert "server_time" in view
        assert "round_countdown_until" in view


@pytest.mark.django_db
class TestDontSayAIIntegration:
    """Tests for batched AI round judging, semantic collisions, AI prompts, and WS events."""

    def test_openai_primary_think_stripping_and_ollama_fallback(self, monkeypatch):
        from gamerooms.prompt_engine import evaluator

        calls = []

        def _fake_openai(system_prompt, user_prompt, model=None, timeout=8.0, max_tokens=700, temperature=0.1):
            calls.append(("openai", model))
            return '<think>reasoning trace</think>```json\n{"valid": true, "is_obscure": true, "reason": "Rare island"}\n```'

        monkeypatch.setattr(evaluator, "_query_openai_chat", _fake_openai)
        monkeypatch.setattr(
            evaluator, "query_ollama", lambda *a, **kw: (_ for _ in ()).throw(AssertionError("unexpected"))
        )

        parsed = evaluator.query_llm_json("sys", "usr")
        assert parsed == {"valid": True, "is_obscure": True, "reason": "Rare island"}
        assert calls[0][0] == "openai"

        # Fallback to Ollama when OpenAI endpoint returns None
        monkeypatch.setattr(evaluator, "_query_openai_chat", lambda *a, **kw: None)
        monkeypatch.setattr(
            evaluator,
            "query_ollama",
            lambda prompt, model=None, timeout=5.5: '{"valid": false, "is_obscure": false, "reason": "Fictional"}',
        )
        parsed_fb = evaluator.query_llm_json("sys", "usr")
        assert parsed_fb["valid"] is False
        assert parsed_fb["reason"] == "Fictional"

    def test_batched_round_eval_semantic_clash_obscure_invalid_commentary(self, monkeypatch):
        import json

        from gamerooms.prompt_engine import evaluator

        evaluator._ANSWER_VERDICT_CACHE.clear()
        llm_calls = []

        def _fake_batch_llm(system_prompt, user_prompt, **kwargs):
            llm_calls.append(user_prompt)
            payload = json.loads(user_prompt)
            text_to_id = {item["text"]: item["id"] for item in payload["answers"]}
            return {
                "evaluations": {
                    text_to_id["Germany"]: {"valid": True, "is_obscure": False, "reason": "European country."},
                    text_to_id["Alemanha"]: {"valid": True, "is_obscure": False, "reason": "Portuguese for Germany."},
                    text_to_id["UK"]: {"valid": True, "is_obscure": False, "reason": "Abbreviation for UK."},
                    text_to_id["United Kingdom"]: {"valid": True, "is_obscure": False, "reason": "European country."},
                    text_to_id["San Marino"]: {"valid": True, "is_obscure": True, "reason": "Rare microstate."},
                    text_to_id["Narnia"]: {"valid": False, "is_obscure": False, "reason": "Fictional world."},
                },
                "semantic_clusters": [
                    {
                        "ids": [text_to_id["Germany"], text_to_id["Alemanha"]],
                        "canonical": "Germany",
                        "reason": "Cross-language translation of Germany.",
                    },
                    {
                        "ids": [text_to_id["UK"], text_to_id["United Kingdom"]],
                        "canonical": "United Kingdom",
                        "reason": "Abbreviation and full country name.",
                    },
                ],
                "commentary": "Narnia is not in the Schengen Area!",
            }

        monkeypatch.setattr(evaluator, "query_llm_json", _fake_batch_llm)
        monkeypatch.setattr("dontsay.game_state.evaluate_round_with_ai", evaluator.evaluate_round_with_ai)
        monkeypatch.setattr("dontsay.game_state.validate_player_answer", evaluator.validate_player_answer)

        state = create_game("AIBATCH1")
        players = []
        for idx, name in enumerate(["Alice", "Bob", "Carol", "Dave", "Eve", "Frank"]):
            _, p, _ = add_player(state, name, is_admin=(idx == 0))
            players.append(p)

        start_game(state)
        state["current_prompt"] = {
            "id": "geo_eu",
            "text": "Name a country in Europe",
            "sample_answers": ["France", "Spain"],
            "obscurity_examples": [],
        }
        submitted_words = ["Germany", "Alemanha", "UK", "United Kingdom", "San Marino", "Narnia"]
        for p, word in zip(players, submitted_words):
            submit_answer(state, p["id"], word)

        assert len(llm_calls) == 1
        assert state["phase"] == "reveal"
        rr = state["round_results"]
        assert rr["ai_commentary"] == "Narnia is not in the Schengen Area!"
        assert rr["total_clashes"] == 2
        assert rr["semantic_clash_count"] == 2

        res = rr["player_results"]
        assert res[players[0]["id"]]["status"] == "clash"
        assert res[players[1]["id"]]["status"] == "clash"
        assert res[players[2]["id"]]["status"] == "clash"
        assert res[players[3]["id"]]["status"] == "clash"
        assert res[players[4]["id"]]["status"] == "unique"
        assert res[players[4]["id"]]["is_obscure"] is True
        assert res[players[4]["id"]]["points_awarded"] == 150
        assert res[players[5]["id"]]["status"] == "invalid"
        assert res[players[5]["id"]]["points_awarded"] == 0

    def test_the_me_semantic_collision_eliminates_guesser(self, monkeypatch):
        import json

        from dontsay.game_state import submit_the_me_answer
        from gamerooms.prompt_engine import evaluator

        def _fake_me_llm(system_prompt, user_prompt, **kwargs):
            payload = json.loads(user_prompt)
            text_to_id = {item["text"]: item["id"] for item in payload["answers"]}
            return {
                "evaluations": {
                    text_to_id["United States"]: {"valid": True, "is_obscure": False, "reason": "Valid country."},
                    text_to_id["USA"]: {"valid": True, "is_obscure": False, "reason": "Abbreviation for US."},
                    text_to_id["Canada"]: {"valid": True, "is_obscure": False, "reason": "Valid country."},
                },
                "semantic_clusters": [
                    {
                        "ids": [text_to_id["United States"], text_to_id["USA"]],
                        "canonical": "United States",
                        "reason": "Abbreviation and full name.",
                    }
                ],
                "commentary": "USA and United States are the same trap!",
            }

        monkeypatch.setattr(evaluator, "query_llm_json", _fake_me_llm)
        monkeypatch.setattr("dontsay.game_state.evaluate_round_with_ai", evaluator.evaluate_round_with_ai)
        monkeypatch.setattr("dontsay.game_state.validate_player_answer", evaluator.validate_player_answer)

        state = create_game("AIMEME1")
        _, p_me, _ = add_player(state, "HostME", is_admin=True)
        _, p_trap, _ = add_player(state, "Bob")
        _, p_safe, _ = add_player(state, "Carol")

        update_settings(state, {"game_mode": "the_me", "the_me_rotation": "host_fixed", "ai_semantic_clash": True})
        start_game(state)
        state["current_prompt"] = {"id": "c1", "text": "Name a country", "sample_answers": []}

        submit_the_me_answer(state, p_me["id"], "United States")
        submit_answer(state, p_trap["id"], "USA")
        submit_answer(state, p_safe["id"], "Canada")

        assert state["phase"] == "reveal"
        rr = state["round_results"]
        assert rr["player_results"][p_trap["id"]]["status"] == "caught_by_me"
        assert p_trap["eliminated"] is True
        assert rr["player_results"][p_safe["id"]]["status"] == "escaped_me"
        assert p_safe["eliminated"] is False

    def test_ai_arbitrate_forces_ai_respects_obscurity_and_honest_offline(self, monkeypatch):
        from dontsay.game_state import ai_arbitrate_answer
        from gamerooms.prompt_engine import evaluator

        evaluator._ANSWER_VERDICT_CACHE.clear()
        monkeypatch.setattr("dontsay.game_state.validate_player_answer", evaluator.validate_player_answer)

        state = create_game("AIARB2")
        _, p1, _ = add_player(state, "Host", is_admin=True)
        _, p2, _ = add_player(state, "Guest")
        update_settings(state, {"obscurity_bonus": False, "ai_validation": False})
        start_game(state)
        state["current_prompt"] = {"id": "p1", "text": "Name a European country", "sample_answers": ["France"]}

        submit_answer(state, p1["id"], "France")
        submit_answer(state, p2["id"], "Portugal")
        assert state["phase"] == "reveal"

        # 1. Offline AI should honestly set source='unverified_fallback', not 'ai_evaluation'
        monkeypatch.setattr(evaluator, "query_llm_json", lambda *a, **kw: None)
        assert ai_arbitrate_answer(state, p2["id"]) is True
        assert state["round_results"]["player_results"][p2["id"]]["source"] == "unverified_fallback"

        # 2. Online AI overrides even curated sample when force_ai=True, and honors obscurity_bonus=False
        monkeypatch.setattr(
            evaluator,
            "query_llm_json",
            lambda *a, **kw: {"valid": True, "is_obscure": True, "reason": "Nice pick"},
        )
        assert ai_arbitrate_answer(state, p1["id"]) is True
        p1_res = state["round_results"]["player_results"][p1["id"]]
        assert p1_res["source"] == "ai_evaluation"
        assert p1_res["is_obscure"] is False
        assert p1_res["points_awarded"] == 100

    def test_ai_rejudge_round_rollback_and_offline_noop(self, monkeypatch):
        from dontsay.game_state import ai_rejudge_round

        state = create_game("REJUDGE1")
        _, p1, _ = add_player(state, "Alice", is_admin=True)
        _, p2, _ = add_player(state, "Bob")
        update_settings(state, {"ai_validation": False})
        start_game(state)
        state["current_prompt"] = {"id": "p1", "text": "Name a European country", "sample_answers": ["Germany"]}

        submit_answer(state, p1["id"], "Germany")
        submit_answer(state, p2["id"], "Alemanha")
        assert state["phase"] == "reveal"
        assert p1["score"] == 100
        assert p2["score"] == 100

        # Offline returns False without mutating scores
        monkeypatch.setattr("dontsay.game_state.evaluate_round_with_ai", lambda *a, **kw: None)
        assert ai_rejudge_round(state) is False
        assert p1["score"] == 100
        assert p2["score"] == 100

        # Online AI detects semantic clash & rolls back pre-round scores cleanly
        monkeypatch.setattr(
            "dontsay.game_state.evaluate_round_with_ai",
            lambda *a, **kw: {
                "evaluations": {
                    "germany": {"valid": True, "is_obscure": False, "reason": "Valid"},
                    "alemanha": {"valid": True, "is_obscure": False, "reason": "Valid"},
                },
                "semantic_merges": [
                    {"keys": ["germany", "alemanha"], "canonical": "Germany", "reason": "Same country"}
                ],
                "commentary": "Same country in two languages!",
                "model": "qwen4:35b",
            },
        )
        assert ai_rejudge_round(state) is True
        assert p1["score"] == 0
        assert p2["score"] == 0
        assert state["round_results"]["total_clashes"] == 1
        assert state["round_results"]["ai_commentary"] == "Same country in two languages!"

    def test_ai_prompt_generation_fallback_and_reroll(self, monkeypatch):
        from dontsay.game_state import reroll_prompt
        from gamerooms.prompt_engine import evaluator

        monkeypatch.setattr(
            evaluator,
            "query_llm_json",
            lambda *a, **kw: {
                "text": "Name a classic 90s sci-fi movie",
                "sample_answers": ["The Matrix", "Jurassic Park", "Terminator 2", "Men in Black"],
                "obscurity_examples": ["Dark City", "Gattaca"],
                "cardinality": 25,
            },
        )

        state = create_game("AIPROMPT1", language="en")
        _, p1, _ = add_player(state, "Host", is_admin=True)
        _, p2, _ = add_player(state, "Guest")
        update_settings(state, {"ai_prompts": True, "custom_theme": "90s Movies"})
        start_game(state)

        assert state["current_prompt"]["is_ai_generated"] is True
        assert state["current_prompt"]["text"] == "Name a classic 90s sci-fi movie"
        assert state["current_prompt"]["custom_theme"] == "90s Movies"

        # Submit one answer, then host rerolls prompt -> resets round_answers & draws new prompt
        submit_answer(state, p1["id"], "The Matrix")
        assert p1["id"] in state["round_answers"]

        monkeypatch.setattr(
            evaluator,
            "query_llm_json",
            lambda *a, **kw: {
                "text": "Name a famous animated Pixar film",
                "sample_answers": ["Toy Story", "Finding Nemo", "Up", "Coco"],
                "obscurity_examples": ["Luca"],
                "cardinality": 20,
            },
        )
        assert reroll_prompt(state, prefer_ai=True) is True
        assert state["round_answers"] == {}
        assert state["current_prompt"]["text"] == "Name a famous animated Pixar film"

        # Fallback cleanly to curated deck if AI returns None
        monkeypatch.setattr(evaluator, "query_llm_json", lambda *a, **kw: None)
        assert reroll_prompt(state, prefer_ai=True) is True
        assert bool(state["current_prompt"]["text"])

    def test_websocket_ai_actions_and_thinking_events(self, db, monkeypatch):
        code = "WSAI001"
        create_game(code, title="WS AI Match")

        monkeypatch.setattr(
            "dontsay.game_state.evaluate_round_with_ai",
            lambda *a, **kw: {
                "evaluations": {
                    "germany": {"valid": True, "is_obscure": False, "reason": "Valid"},
                    "alemanha": {"valid": True, "is_obscure": False, "reason": "Valid"},
                },
                "semantic_merges": [
                    {"keys": ["germany", "alemanha"], "canonical": "Germany", "reason": "Same country"}
                ],
                "commentary": "Double Germany trouble!",
                "model": "qwen4:35b",
            },
        )
        monkeypatch.setattr(
            "gamerooms.prompt_engine.evaluator.query_llm_json",
            lambda *a, **kw: {
                "text": "Name a European capital city",
                "sample_answers": ["Paris", "Lisbon", "Madrid", "Rome"],
                "obscurity_examples": ["Vaduz"],
                "cardinality": 40,
            },
        )

        async def _run():
            comm_h = WebsocketCommunicator(application, f"/ws/dontsay/{code}/")
            ok_h, _ = await comm_h.connect()
            assert ok_h
            comm_g = WebsocketCommunicator(application, f"/ws/dontsay/{code}/")
            ok_g, _ = await comm_g.connect()
            assert ok_g

            async def _recv_until(comm, predicate):
                for _ in range(25):
                    msg = await comm.receive_json_from(timeout=2)
                    if predicate(msg):
                        return msg
                raise AssertionError("Timed out waiting for expected WebSocket message")

            await comm_h.send_json_to({"action": "join", "name": "Host"})
            await _recv_until(comm_h, lambda m: m.get("viewer", {}).get("name") == "Host")
            await comm_g.send_json_to({"action": "join", "name": "Guest"})
            await _recv_until(comm_g, lambda m: m.get("viewer", {}).get("name") == "Guest")

            await comm_h.send_json_to({"action": "start_game"})
            await _recv_until(comm_h, lambda m: m.get("phase") == "answering")

            # Host rerolls prompt via WS -> emits ai_thinking then updated prompt
            await comm_h.send_json_to({"action": "reroll_prompt", "prefer_ai": True})
            ev = await _recv_until(
                comm_h, lambda m: m.get("type") == "game.event" and m.get("event_type") == "ai_thinking"
            )
            assert "prompt" in ev["message"].lower()
            rerolled = await _recv_until(
                comm_h, lambda m: m.get("current_prompt", {}).get("text") == "Name a European capital city"
            )
            assert rerolled["current_prompt"]["is_ai_generated"] is True

            # Players submit -> reveals with AI commentary
            await comm_h.send_json_to({"action": "submit_answer", "answer": "Germany"})
            await comm_g.send_json_to({"action": "submit_answer", "answer": "Alemanha"})
            rev = await _recv_until(comm_h, lambda m: m.get("phase") == "reveal" and bool(m.get("round_results")))
            assert rev["round_results"]["ai_commentary"] == "Double Germany trouble!"

            # Host invokes ai_rejudge_round via WS
            await comm_h.send_json_to({"action": "ai_rejudge_round"})
            rejudged = await _recv_until(
                comm_h,
                lambda m: any("AI Re-Judge" in e.get("text", "") for e in m.get("activity_log", [])),
            )
            assert rejudged["round_results"]["total_clashes"] == 1

            # Host switches to oral_table and checks spoken words via WS
            await comm_h.send_json_to({"action": "update_settings", "settings": {"game_mode": "oral_table"}})
            await comm_h.send_json_to({"action": "start_game"})
            oral_state = await _recv_until(comm_h, lambda m: m.get("phase") == "oral_speaking")
            pids = [p["id"] for p in oral_state["players"]]
            await comm_h.send_json_to({"action": "ai_check_oral", "answers": {pids[0]: "Germany", pids[1]: "Alemanha"}})
            sugg = await _recv_until(comm_h, lambda m: m.get("type") == "oral_ai_suggestions")
            assert sugg["ai_used"] is True
            assert sugg["verdicts"][pids[0]]["status"] == "clash"
            assert sugg["verdicts"][pids[1]]["status"] == "clash"

            await comm_h.disconnect()
            await comm_g.disconnect()

        async_to_sync(_run)()


@pytest.mark.django_db
class TestDontSayGameplayFixes:
    """Tests for timer auto-end, answer_ack/lag grace, single-host transfer, bonus toggle, and UI controls."""

    def test_round_timeout_expiry_and_client_game_time_grace(self):
        import time

        from dontsay.game_state import expire_round_if_timed_out, get_round_deadline

        state = create_game("TIME01")
        update_settings(state, {"ai_validation": False, "round_timer": 30})
        _, p1, _ = add_player(state, "Alice", is_admin=True)
        _, p2, _ = add_player(state, "Bob")
        start_game(state)

        deadline = get_round_deadline(state)
        assert deadline is not None
        # Cannot expire prematurely
        assert expire_round_if_timed_out(state, expected_round=1) is False

        # Backdate deadline to 0.5s ago -> late submission rejected, in-flight client_game_time accepted
        now = time.time()
        expired_deadline = now - 0.5
        state["round_timer_ends_at"] = expired_deadline
        state["round_timer_started_at"] = expired_deadline - 30

        assert submit_answer(state, p1["id"], "LateNoTimestamp") is False
        assert submit_answer(state, p2["id"], "LateTimestamp", client_game_time=now) is False
        assert (
            submit_answer(
                state,
                p1["id"],
                "ValidInFlight",
                client_game_time=expired_deadline - 0.1,
                round_num=1,
            )
            is True
        )
        assert state["round_answers"][p1["id"]]["raw"] == "ValidInFlight"

        # Wrong round_num rejected even while active
        assert submit_answer(state, p2["id"], "WrongRound", round_num=99) is False

        # Timeout expiry reveals round cleanly
        assert expire_round_if_timed_out(state, expected_round=1) is True
        assert state["phase"] == "reveal"
        assert state["round_results"]["player_results"][p1["id"]]["raw_answer"] == "ValidInFlight"

    def test_obscurity_bonus_toggle_and_ws_actions(self, monkeypatch):
        import time

        from dontsay.game_state import get_game, toggle_answer_obscure

        state = create_game("OBSTOG1")
        update_settings(state, {"ai_validation": False, "obscurity_bonus": True})
        _, host, _ = add_player(state, "Host", is_admin=True)
        _, bob, _ = add_player(state, "Bob")
        start_game(state)

        prompt_samples = state["current_prompt"].get("sample_answers") or ["common"]
        obs_examples = state["current_prompt"].get("obscurity_examples") or []
        submit_answer(state, host["id"], prompt_samples[0])
        submit_answer(state, bob["id"], obs_examples[0] if obs_examples else "RareUniqueAnswer99")
        assert state["phase"] == "reveal"

        # Add +50 bonus to a non-obscure unique answer
        host_res = state["round_results"]["player_results"][host["id"]]
        was_obs = host_res["is_obscure"]
        base_pts = host_res["points_awarded"]
        assert toggle_answer_obscure(state, host["id"]) is True
        host_res = state["round_results"]["player_results"][host["id"]]
        assert host_res["is_obscure"] is (not was_obs)
        assert host_res["points_awarded"] == (base_pts - 50 if was_obs else base_pts + 50)
        assert host["score"] == host_res["points_awarded"]

        # Flip back
        assert toggle_answer_obscure(state, host["id"]) is True
        assert state["round_results"]["player_results"][host["id"]]["points_awarded"] == base_pts

        # Reject invalid answer bonus toggle
        toggle_answer_validity(state, bob["id"], False)
        assert toggle_answer_obscure(state, bob["id"]) is False

        # WebSocket test: single-host transfer revokes old host, answer_ack arrives, round_timeout auto-reveals, toggle_obscure updates score
        room = Room.objects.create(code="DSFIXWS", title="DS Fixes WS", game_type="dontsay")
        ws_state = create_game(room.code)
        ws_state["admin_token"] = "tok_admin_init"
        save_game(room.code, ws_state)

        async def _run():
            h = WebsocketCommunicator(application, f"/ws/dontsay/{room.code}/")
            g = WebsocketCommunicator(application, f"/ws/dontsay/{room.code}/")
            assert (await h.connect())[0]
            assert (await g.connect())[0]

            async def _recv_until(comm, predicate):
                for _ in range(25):
                    msg = await comm.receive_json_from(timeout=2)
                    if predicate(msg):
                        return msg
                raise AssertionError("Timed out waiting for WS message")

            await h.send_json_to({"action": "join", "name": "HostOne", "admin_token": "tok_admin_init"})
            await _recv_until(h, lambda m: m.get("viewer", {}).get("name") == "HostOne")
            await g.send_json_to({"action": "join", "name": "HostTwo"})
            g_join = await _recv_until(g, lambda m: m.get("viewer", {}).get("name") == "HostTwo")
            g_id = g_join["viewer"]["id"]

            # Transfer host -> HostOne loses is_admin immediately
            await h.send_json_to({"action": "transfer_host", "target_id": g_id})
            h_after = await _recv_until(h, lambda m: m.get("creator_id") == g_id)
            assert h_after["viewer"]["is_admin"] is False
            g_after = await _recv_until(g, lambda m: m.get("creator_id") == g_id)
            assert g_after["viewer"]["is_admin"] is True

            # Old host cannot start_game; new host can
            await h.send_json_to({"action": "start_game"})
            err = await _recv_until(h, lambda m: m.get("type") == "error")
            assert "only the host" in err["msg"].lower()

            await g.send_json_to({"action": "start_game"})
            started = await _recv_until(h, lambda m: m.get("phase") == "answering")
            rnum = started["round_num"]

            # Player submits answer -> receives explicit answer_ack
            await h.send_json_to(
                {
                    "action": "submit_answer",
                    "answer": "Switzerland",
                    "client_game_time": time.time(),
                    "round_num": rnum,
                    "seq": 7,
                }
            )
            ack = await _recv_until(h, lambda m: m.get("type") == "answer_ack")
            assert ack["ok"] is True
            assert ack["seq"] == 7
            assert ack["answer"] == "Switzerland"

            # Expire deadline on server state and trigger round_timeout from non-host client
            cur = get_game(room.code)
            cur["round_timer_ends_at"] = time.time() - 1.0
            cur["round_timer_started_at"] = cur["round_timer_ends_at"] - 45
            save_game(room.code, cur)

            await h.send_json_to({"action": "round_timeout", "round_num": rnum})
            rev = await _recv_until(g, lambda m: m.get("phase") == "reveal" and bool(m.get("round_results")))
            h_pid = h_after["viewer"]["id"]
            assert rev["round_results"]["player_results"][h_pid]["raw_answer"] == "Switzerland"

            # New host marks Switzerland valid if invalid, then toggles +50 bonus
            await g.send_json_to({"action": "toggle_validity", "player_id": h_pid, "is_valid": True})
            v_state = await _recv_until(g, lambda m: m["round_results"]["player_results"][h_pid]["is_valid"] is True)
            pts_before = v_state["round_results"]["player_results"][h_pid]["points_awarded"]
            await g.send_json_to({"action": "toggle_obscure", "player_id": h_pid})
            obs_state = await _recv_until(
                g,
                lambda m: m["round_results"]["player_results"][h_pid]["points_awarded"] != pts_before,
            )
            assert abs(obs_state["round_results"]["player_results"][h_pid]["points_awarded"] - pts_before) == 50

            await h.disconnect()
            await g.disconnect()

        async_to_sync(_run)()

    def test_dontsay_template_js_syntax_and_textarea_controls(self, client, db):
        import re
        import shutil
        import subprocess
        import tempfile

        room = Room.objects.create(code="DSJS01", title="Don't Say JS", game_type="dontsay")
        resp = client.get(reverse("gamerooms:dontsay:play", kwargs={"code": room.code}) + "?name=Marco")
        assert resp.status_code == 200
        html = resp.content.decode("utf-8")
        assert '<textarea id="input-answer"' in html
        assert "toggleObscure(" in html
        assert "handleAnswerAck(" in html
        assert "round_timeout" in html
        assert "aiCheckDuplicates(" in html
        assert "openClarifyModal(" in html
        assert 'id="modal-ai-clarify"' in html

        if shutil.which("node"):
            for s in re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.S):
                if not s.strip():
                    continue
                with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                    tf.write(s)
                    tf_path = tf.name
                proc = subprocess.run(["node", "--check", tf_path], capture_output=True, text=True)
                assert proc.returncode == 0, f"JS syntax error in dontsay/game.html: {proc.stderr}"

    def test_ai_check_duplicates_and_clarify_ruling(self, monkeypatch):
        from dontsay.game_state import ai_check_duplicates, ai_clarify_ruling, evaluate_and_reveal_round

        state = create_game("AIDUPE1")
        update_settings(state, {"ai_validation": False, "collision_mode": "classic", "obscurity_bonus": False})
        _, alice, _ = add_player(state, "Alice", is_admin=True)
        _, bob, _ = add_player(state, "Bob")
        _, carol, _ = add_player(state, "Carol")
        start_game(state)

        submit_answer(state, alice["id"], "French fries")
        submit_answer(state, bob["id"], "Batatas fritas")
        submit_answer(state, carol["id"], "Pizza")
        assert state["phase"] == "reveal"
        assert state["players"][alice["id"]]["score"] == 100
        assert state["players"][bob["id"]]["score"] == 100
        assert state["players"][carol["id"]]["score"] == 100

        # Offline fallback returns (False, ...) cleanly
        ok_off, _ = ai_check_duplicates(state)
        assert ok_off is False
        ok_clar_off, _ = ai_clarify_ruling(state, alice["id"], "Does translation count?")
        assert ok_clar_off is False

        # Mock multilingual / conceptual duplicate detection
        monkeypatch.setattr(
            "dontsay.game_state.check_semantic_duplicates_with_ai",
            lambda **kwargs: {
                "duplicate_groups": [
                    {
                        "player_ids": [alice["id"], bob["id"]],
                        "canonical": "French fries",
                        "confidence": "high",
                        "reason": "Same fried potato dish in English and Portuguese",
                    }
                ],
                "summary": "Alice and Bob gave the same answer in English and Portuguese.",
                "model": "qwen4:35b",
            },
        )
        ok_dup, summary = ai_check_duplicates(state, apply_merges=True)
        assert ok_dup is True
        assert "English and Portuguese" in summary
        rr = state["round_results"]
        assert rr["total_clashes"] == 1
        assert rr["semantic_clash_count"] == 1
        assert state["players"][alice["id"]]["score"] == 0
        assert state["players"][bob["id"]]["score"] == 0
        assert state["players"][carol["id"]]["score"] == 100
        assert rr["ai_duplicate_report"]["applied"] is True

        # Re-running duplicate check updates clash group cleanly without duplicating clash_groups
        ok_dup2, _ = ai_check_duplicates(state, apply_merges=True)
        assert ok_dup2 is True
        assert len(rr["clash_groups"]) == 1

        # Clarification adds rich explanation without altering scores
        monkeypatch.setattr(
            "dontsay.game_state.clarify_ruling_with_ai",
            lambda **kwargs: {
                "headline": "Both translations refer to French fries and collide.",
                "explanation": "In the spirit of the game, answering the exact same dish in another language expresses the same idea and triggers a clash.",
                "spirit_note": "Keep both players clashed cleanly.",
                "recommended_valid": True,
                "recommended_obscure": False,
                "recommended_clash_with": [bob["id"]],
                "duplicate_notes": ["Alice & Bob both wrote fried potatoes."],
                "model": "qwen4:35b",
            },
        )
        ok_clar, headline = ai_clarify_ruling(state, alice["id"], "Portuguese translation fair clash?")
        assert ok_clar is True
        assert "French fries" in headline
        assert len(rr["ai_clarifications"]) == 1
        assert (
            rr["player_results"][alice["id"]]["ai_clarification"]["spirit_note"] == "Keep both players clashed cleanly."
        )
        assert state["players"][alice["id"]]["score"] == 0
        assert state["players"][carol["id"]]["score"] == 100

        # The ME mode respects only groups containing The ME
        me_state = create_game("AIDUPEME")
        update_settings(me_state, {"game_mode": "the_me", "the_me_rotation": "host_fixed", "ai_validation": False})
        _, me_h, _ = add_player(me_state, "HostME", is_admin=True)
        _, p2, _ = add_player(me_state, "P2")
        _, p3, _ = add_player(me_state, "P3")
        start_game(me_state)
        from dontsay.game_state import submit_the_me_answer

        submit_the_me_answer(me_state, me_h["id"], "Dead phone")
        submit_answer(me_state, p2["id"], "Out of battery")
        submit_answer(me_state, p3["id"], "Broken screen")
        if me_state["phase"] != "reveal":
            evaluate_and_reveal_round(me_state)
        assert me_state["players"][p2["id"]]["eliminated"] is False

        monkeypatch.setattr(
            "dontsay.game_state.check_semantic_duplicates_with_ai",
            lambda **kwargs: {
                "duplicate_groups": [
                    {
                        "player_ids": [me_h["id"], p2["id"]],
                        "canonical": "Dead phone",
                        "confidence": "high",
                        "reason": "Both mean phone has zero battery power",
                    }
                ],
                "summary": "P2 expressed the exact same idea as The ME.",
                "model": "qwen4:35b",
            },
        )
        assert ai_check_duplicates(me_state, apply_merges=True)[0] is True
        assert me_state["players"][p2["id"]]["eliminated"] is True
        assert me_state["players"][p2["id"]]["score"] == 0
        assert me_state["players"][me_h["id"]]["score"] == 100

    def test_ws_ai_check_duplicates_and_clarify(self, db, monkeypatch):
        room = Room.objects.create(code="DSDUPEWS", title="DS Dupe WS", game_type="dontsay")
        monkeypatch.setattr(
            "dontsay.game_state.check_semantic_duplicates_with_ai",
            lambda **kwargs: {
                "duplicate_groups": [
                    {
                        "player_ids": list(kwargs["answers_by_pid"].keys())[:2],
                        "canonical": "Water",
                        "confidence": "high",
                        "reason": "Same beverage in English and Portuguese",
                    }
                ],
                "summary": "Caught Água vs Water!",
                "model": "qwen4:35b",
            },
        )
        monkeypatch.setattr(
            "dontsay.game_state.clarify_ruling_with_ai",
            lambda **kwargs: {
                "headline": "Translated synonyms count as the same idea.",
                "explanation": "Água is Portuguese for Water, so the two players thought of the exact same concept.",
                "spirit_note": "Treat translations as a collision.",
                "recommended_valid": True,
                "recommended_obscure": False,
                "recommended_clash_with": [],
                "duplicate_notes": [],
                "model": "qwen4:35b",
            },
        )

        async def _run():
            h = WebsocketCommunicator(application, f"/ws/dontsay/{room.code}/")
            g = WebsocketCommunicator(application, f"/ws/dontsay/{room.code}/")
            assert (await h.connect())[0]
            assert (await g.connect())[0]

            async def _recv_until(comm, predicate):
                for _ in range(25):
                    msg = await comm.receive_json_from(timeout=2)
                    if predicate(msg):
                        return msg
                raise AssertionError("Timed out waiting for WS message")

            await h.send_json_to({"action": "join", "name": "Host"})
            await _recv_until(h, lambda m: m.get("viewer", {}).get("name") == "Host")
            await g.send_json_to({"action": "join", "name": "Guest"})
            await _recv_until(g, lambda m: m.get("viewer", {}).get("name") == "Guest")

            await h.send_json_to({"action": "start_game"})
            await _recv_until(h, lambda m: m.get("phase") == "answering")
            await h.send_json_to({"action": "submit_answer", "answer": "Water"})
            await g.send_json_to({"action": "submit_answer", "answer": "Água"})
            await _recv_until(h, lambda m: m.get("phase") == "reveal" and bool(m.get("round_results")))

            await h.send_json_to({"action": "ai_check_duplicates"})
            s_dup = await _recv_until(h, lambda m: bool((m.get("round_results") or {}).get("ai_duplicate_report")))
            assert s_dup["round_results"]["total_clashes"] == 1

            await h.send_json_to({"action": "ai_clarify", "question": "Does PT match EN?"})
            s_clar = await _recv_until(h, lambda m: bool((m.get("round_results") or {}).get("ai_clarifications")))
            assert "Water" in s_clar["round_results"]["ai_clarifications"][0]["explanation"]

            await h.disconnect()
            await g.disconnect()

        async_to_sync(_run)()


@pytest.mark.django_db
def test_dontsay_multi_pack_selection_and_ui(client):
    from gamerooms.prompt_engine import get_curated_deck, get_next_prompt

    deck = get_curated_deck(["geo", "food"])
    assert deck
    assert {p["pack"] for p in deck}.issubset({"geo", "food"})

    prompt = get_next_prompt(pack=["history", "weird"], language="en")
    assert prompt["pack"] in ("history", "weird")

    state = create_game("DSMULTI1")
    update_settings(state, {"packs": ["geo", "nature"]})
    assert state["settings"]["packs"] == ["geo", "nature"]
    assert state["settings"]["pack"] == "mix"

    update_settings(state, {"pack": "media"})
    assert state["settings"]["packs"] == ["media"]
    view = get_sanitized_player_view(state)
    assert view["settings"]["packs"] == ["media"]

    room = Room.objects.create(code="DSMULUI", title="DontSay Multi", game_type="dontsay")
    html = client.get(reverse("gamerooms:dontsay:play", kwargs={"code": room.code}) + "?name=Host").content.decode()
    assert 'name="cfg-packs"' in html
    assert "selectDontsayPackPreset(" in html


@pytest.mark.django_db
def test_smartn_converted_prompts_and_trap_rejection(monkeypatch):
    from gamerooms.prompt_engine import (
        clean_answer_key,
        get_next_prompt,
        load_smartn_dontsay_prompts,
        validate_player_answer,
    )
    from smartn.models import VALID_CARD_DIFFICULTIES

    monkeypatch.setattr("dontsay.game_state.validate_player_answer", validate_player_answer)

    prompts = load_smartn_dontsay_prompts()
    assert len(prompts) >= 80
    seen_ids = set()
    for p in prompts:
        assert p["id"].startswith("sn_ds_") and p["id"] not in seen_ids
        seen_ids.add(p["id"])
        assert p["pack"] in ("geo", "media", "food", "nature", "history", "weird")
        assert p["difficulty"] in VALID_CARD_DIFFICULTIES
        assert p["cardinality_bracket"] in ("broad", "medium", "tight", "narrow")
        assert len(p["sample_answers"]) >= 4
        low = p["text"].lower()
        assert "which of these" not in low and "true or false" not in low
        valid_keys = {clean_answer_key(s) for s in p["sample_answers"]}
        for inv in p.get("invalid_answers", []):
            assert isinstance(inv, dict) and inv.get("answer") and inv.get("reason")
            assert clean_answer_key(inv["answer"]) not in valid_keys

    # Verified invalid trap answer is deterministically rejected without AI
    prompt_with_trap = next(p for p in prompts if p.get("invalid_answers"))
    trap = prompt_with_trap["invalid_answers"][0]
    res_trap = validate_player_answer(
        prompt_text=prompt_with_trap["text"],
        answer=trap["answer"],
        sample_answers=prompt_with_trap["sample_answers"],
        obscurity_examples=prompt_with_trap.get("obscurity_examples", []),
        invalid_answers=prompt_with_trap["invalid_answers"],
        use_ai=False,
    )
    assert res_trap["valid"] is False
    assert res_trap["source"] == "curated_reject"
    assert res_trap["pending_host_review"] is False
    assert trap["reason"] in res_trap["reason"]

    # End-to-end round evaluation rejects verified trap without AI
    state = create_game("DSTRAP1")
    update_settings(state, {"ai_validation": False})
    _, host, _ = add_player(state, "Host", is_admin=True)
    _, guest, _ = add_player(state, "Guest")
    state["phase"] = "answering"
    state["current_prompt"] = prompt_with_trap
    state["round_answers"] = {
        host["id"]: {"raw": prompt_with_trap["sample_answers"][0], "submitted_at": 1.0},
        guest["id"]: {"raw": trap["answer"], "submitted_at": 1.0},
    }
    rr = evaluate_and_reveal_round(state)
    assert rr["player_results"][host["id"]]["is_valid"] is True
    assert rr["player_results"][guest["id"]]["is_valid"] is False
    assert rr["player_results"][guest["id"]]["source"] == "curated_reject"
    assert rr["player_results"][guest["id"]]["points_awarded"] == 0
    reset_game(state)

    # Late funnel round prefers hard/very_hard tight/narrow prompts
    p_late = get_next_prompt(pack="mix", round_num=8, pacing_mode="funnel")
    assert p_late.get("cardinality_bracket") in ("tight", "narrow")
    assert p_late.get("difficulty") in ("hard", "very_hard")
