"""Tests for Stop! (Categories & Letter Speed Game): DB categories, web prompts, custom categories, speed+uniqueness scoring, zero-spoiler view, and views."""

import re
import shutil
import subprocess
import tempfile

import pytest
from django.test import Client
from django.urls import reverse

from gamerooms.models import Room

from .categories import (
    DB_CATEGORIES,
    WEB_PARTY_CATEGORIES,
    get_all_preset_categories,
    get_db_category_words,
    get_db_words_for_letter,
    get_sample_db_words,
    is_word_in_db,
    pick_category_and_letter,
    starts_with_letter,
)
from .game_state import (
    add_custom_category,
    add_player,
    ai_rejudge_round,
    call_stop,
    create_initial_state,
    delete_game,
    get_sanitized_player_view,
    start_round,
    submit_answer,
    toggle_answer_validity,
    update_settings,
)


@pytest.fixture(autouse=True)
def mock_stop_ai_helpers(monkeypatch):
    monkeypatch.setattr(
        "gamerooms.prompt_engine.evaluator.get_ai_status",
        lambda force=False: {"available": False, "model": "qwen4:35b", "endpoint": ""},
    )
    monkeypatch.setattr(
        "stop.game_state.get_ai_status", lambda force=False: {"available": False, "model": "qwen4:35b", "endpoint": ""}
    )
    monkeypatch.setattr("stop.game_state.evaluate_stop_round_with_ai", lambda **kwargs: None)
    monkeypatch.setattr("stop.game_state.generate_stop_ai_category", lambda **kwargs: None)
    monkeypatch.setattr("stop.game_state.check_semantic_duplicates_with_ai", lambda **kwargs: None)
    monkeypatch.setattr("stop.game_state.clarify_ruling_with_ai", lambda **kwargs: None)


class TestStopCategoriesAndWordDatabase:
    def test_db_categories_have_words_and_letter_coverage(self):
        assert len(DB_CATEGORIES) >= 20
        for cat in DB_CATEGORIES:
            words = get_db_category_words(cat["id"], lang_code="en")
            assert len(words) > 0, f"DB category {cat['id']} should have words from wordlists/lexicon"

        animals_b = get_db_words_for_letter("db_animal", "B", lang_code="en")
        assert len(animals_b) >= 5
        assert any(w.lower().startswith("b") for w in animals_b)

        samples = get_sample_db_words("db_food", "P", lang_code="en", limit=6)
        assert 1 <= len(samples) <= 6
        assert all(s[0].upper() == "P" for s in samples)

    def test_word_db_verification_and_localization(self):
        assert is_word_in_db("Bear", cat_id="db_animal", lang_code="en") is True
        assert is_word_in_db("Pizza", cat_id="db_food", lang_code="en") is True
        assert is_word_in_db("XyzzyNonexistentWord99", cat_id="db_animal", lang_code="en") is False

        # Localized DB lookup (Portuguese)
        pt_words = get_db_category_words("db_animal", lang_code="pt")
        assert len(pt_words) >= 400

    def test_web_party_and_custom_category_packs(self):
        assert len(WEB_PARTY_CATEGORIES) >= 50
        db_only = get_all_preset_categories("database")
        assert all(c["source"] == "database" for c in db_only)

        party_only = get_all_preset_categories("party")
        assert all(c["source"] == "party" and c["pack"] == "party" for c in party_only)

        spicy_all = get_all_preset_categories("spicy")
        assert any(c["pack"] == "spicy" for c in spicy_all)

        cat, letter = pick_category_and_letter(
            pack="database",
            lang_code="en",
            easy_letters_only=True,
            last_letter="A",
        )
        assert cat["source"] == "database"
        assert letter != "A"
        assert len(get_db_words_for_letter(cat["id"], letter, lang_code="en")) >= 1

    def test_starts_with_letter_handles_articles_and_accents(self):
        assert starts_with_letter("Bear", "B") is True
        assert starts_with_letter("The Matrix", "M") is True
        assert starts_with_letter("The Bear", "T") is True
        assert starts_with_letter("Éclair", "E") is True
        assert starts_with_letter("B", "B") is False  # single char rejected
        assert starts_with_letter("Cat", "B") is False


class TestStopGameplayAndSpeedUniquenessScoring:
    def setup_method(self):
        self.code = "STOPTEST"
        delete_game(self.code)

    def teardown_method(self):
        delete_game(self.code)

    def test_speed_and_uniqueness_scoring_and_zero_spoiler_view(self):
        state = create_initial_state(self.code)
        state, p1, _ = add_player(state, "Alice", is_admin=True)
        state, p2, _ = add_player(state, "Bob")
        state, p3, _ = add_player(state, "Charlie")
        state, p4, _ = add_player(state, "Diana")
        state, p5, _ = add_player(state, "Eve")

        ok, _ = start_round(state, forced_category="db_animal", forced_letter="B")
        assert ok is True
        assert state["phase"] == "playing"
        assert state["current_letter"] == "B"
        assert state["current_category"]["id"] == "db_animal"

        # P1 submits unique 'Bear' first
        submit_answer(state, p1["id"], "Bear")
        state["submissions"][p1["id"]]["elapsed_ms"] = 1500

        # Zero-spoiler check during `playing`: Bob CANNOT see Alice's word "Bear"
        bob_view = get_sanitized_player_view(state, p2["id"])
        assert bob_view["my_submission"] is None
        assert len(bob_view["live_race"]) == 1
        assert bob_view["live_race"][0]["player_name"] == "Alice"
        assert "raw_text" not in bob_view["live_race"][0]
        assert "Bear" not in str(bob_view)

        # Alice CAN see her own locked-in word
        alice_view = get_sanitized_player_view(state, p1["id"])
        assert alice_view["my_submission"]["raw_text"] == "Bear"
        assert alice_view["my_submission"]["in_db"] is True

        # P2 submits unique 'Badger' second
        submit_answer(state, p2["id"], "Badger")
        state["submissions"][p2["id"]]["elapsed_ms"] = 2400

        # P3 & P4 both submit 'Buffalo' (duplicate clash!)
        submit_answer(state, p3["id"], "Buffalo")
        state["submissions"][p3["id"]]["elapsed_ms"] = 3100
        submit_answer(state, p4["id"], "buffalo")
        state["submissions"][p4["id"]]["elapsed_ms"] = 4200

        # P5 submits wrong letter 'Tiger' -> auto-finishes round because all 5 participants submitted!
        submit_answer(state, p5["id"], "Tiger")
        assert state["phase"] == "reveal"

        # Check scores in default 'shared' clash mode:
        # P1 (1st unique): 15 pts
        # P2 (2nd unique): 13 pts
        # P3 & P4 (duplicate clash): 5 pts each
        # P5 (wrong letter): 0 pts
        assert state["players"][p1["id"]]["score"] == 15
        assert state["players"][p2["id"]]["score"] == 13
        assert state["players"][p3["id"]]["score"] == 5
        assert state["players"][p4["id"]]["score"] == 5
        assert state["players"][p5["id"]]["score"] == 0
        assert len(state["sample_db_words"]) >= 1

        # Now test live Host override / validity toggle in Reveal:
        # Suppose Host rejects P1's answer -> P2 should immediately promote to 1st Unique (15 pts)!
        toggle_answer_validity(state, p1["id"], p1["id"])
        assert state["players"][p1["id"]]["score"] == 0
        assert state["players"][p2["id"]]["score"] == 15

    def test_first_steals_and_zero_clash_modes(self):
        state = create_initial_state(self.code)
        update_settings(state, {"clash_rule": "first_steals", "stop_mode": "instant_stop"})
        state, p1, _ = add_player(state, "Alice", is_admin=True)
        state, p2, _ = add_player(state, "Bob")
        state, p3, _ = add_player(state, "Charlie")

        start_round(state, forced_category="Pizza toppings", forced_letter="P")
        submit_answer(state, p1["id"], "Pepperoni")
        state["submissions"][p1["id"]]["elapsed_ms"] = 1200
        submit_answer(state, p2["id"], "Pepperoni")
        state["submissions"][p2["id"]]["elapsed_ms"] = 2800

        # Alice calls STOP before Charlie answers!
        ok, _ = call_stop(state, p1["id"])
        assert ok is True
        assert state["phase"] == "reveal"
        # In first_steals mode, Alice (faster duplicate) gets 10 pts, Bob gets 0 pts, Charlie gets 0 pts
        assert state["players"][p1["id"]]["score"] == 10
        assert state["players"][p2["id"]]["score"] == 0
        assert state["players"][p3["id"]]["score"] == 0

    def test_custom_categories_workflow(self):
        state = create_initial_state(self.code)
        state, p1, _ = add_player(state, "Marco", is_admin=True)
        ok, _ = add_custom_category(state, p1, "Portuguese Pastries")
        assert ok is True
        assert len(state["custom_categories"]) == 1

        update_settings(state, {"category_pack": "custom"})
        start_round(state)
        assert "Portuguese Pastries" in state["current_category"]["title"]

    def test_fuzzy_collision_typo_clustering_and_host_clash_toggle(self):
        from .game_state import toggle_submission_clash

        state = create_initial_state(self.code)
        state, p1, _ = add_player(state, "Alice", is_admin=True)
        state, p2, _ = add_player(state, "Bob")
        state, p3, _ = add_player(state, "Charlie")

        update_settings(state, {"fuzzy_clash": True, "clash_rule": "shared"})
        start_round(state, forced_category="Fruits", forced_letter="B")

        # Alice types "Banana", Bob types typo "Bananna", Charlie types "Blueberry"
        submit_answer(state, p1["id"], "Banana")
        submit_answer(state, p2["id"], "Bananna")
        submit_answer(state, p3["id"], "Blueberry")
        call_stop(state, p1["id"])

        assert state["phase"] == "reveal"
        # Alice and Bob should clash due to fuzzy clustering of "Banana" vs "Bananna"
        res_map = {r["player_id"]: r for r in state["round_results"]}
        assert "clash" in res_map[p1["id"]]["status"]
        assert "clash" in res_map[p2["id"]]["status"]
        assert res_map[p1["id"]]["points"] == 5
        assert res_map[p2["id"]]["points"] == 5

        # Charlie is unique
        assert "unique" in res_map[p3["id"]]["status"]

        # Host arbitrates: toggle Bob to force unique
        ok, msg = toggle_submission_clash(state, p1["id"], p2["id"])
        assert ok is True
        res_map2 = {r["player_id"]: r for r in state["round_results"]}
        assert "unique" in res_map2[p2["id"]]["status"]
        assert res_map2[p2["id"]]["points"] >= 10

    def test_clash_rule_none_and_infinite_rounds(self):
        state = create_initial_state(self.code)
        state, p1, _ = add_player(state, "Alice", is_admin=True)
        state, p2, _ = add_player(state, "Bob")

        # clash_rule == 'none': duplicate answers both get 10 pts!
        # max_rounds == 0: infinite rounds
        update_settings(state, {"clash_rule": "none", "max_rounds": 0})
        assert state["settings"]["max_rounds"] == 0
        assert state["settings"]["clash_rule"] == "none"

        start_round(state, forced_category="Animals", forced_letter="B")
        submit_answer(state, p1["id"], "Bear")
        submit_answer(state, p2["id"], "Bear")
        call_stop(state, p1["id"])

        assert state["phase"] == "reveal"
        res_map = {r["player_id"]: r for r in state["round_results"]}
        assert res_map[p1["id"]]["points"] == 10
        assert res_map[p2["id"]]["points"] == 10

    def test_start_round_idempotency_and_countdown(self):
        import time

        state = create_initial_state("STOPIDEMP")
        state, p1, _ = add_player(state, "Alice", is_admin=True)
        state, p2, _ = add_player(state, "Bob")

        # Round 1
        ok, msg = start_round(state, from_round=0)
        assert ok is True
        assert state["round_num"] == 1
        assert "round_countdown_until" in state
        assert state["round_countdown_until"] > time.time()

        # Spam duplicate click with from_round=0 is dropped
        ok2, msg2 = start_round(state, from_round=0)
        assert ok2 is False
        assert state["round_num"] == 1  # Did not advance to 2!

        # View contains server_time and countdown
        view = get_sanitized_player_view(state, p1["id"])
        assert "server_time" in view
        assert "round_countdown_until" in view
        assert "round_started_at" in view


@pytest.mark.django_db
class TestStopViewsAndRoomIntegration:
    def test_create_and_join_stop_room(self):
        client = Client()
        resp = client.post(
            reverse("gamerooms:room-create"),
            {
                "title": "Friday Stop Race",
                "password": "",
                "game_type": "stop",
                "language": "en",
                "captcha_answer": "10",
                "captcha_expected": "10",
            },
        )
        assert resp.status_code == 302
        room = Room.objects.get(title="Friday Stop Race")
        assert room.game_type == "stop"

        # Room list shows Stop! card and active Stop! room
        list_resp = client.get(reverse("gamerooms:room-list"))
        assert list_resp.status_code == 200
        html = list_resp.content.decode()
        assert "Stop!" in html
        assert "Friday Stop Race" in html

        # Join room redirects to clean game URL
        join_resp = client.post(reverse("gamerooms:room-join", args=[room.code]), {"name": "Marco"})
        assert join_resp.status_code == 302
        assert f"/games/stop/{room.code}/play/" in join_resp["Location"]
        assert "name=Marco" in join_resp["Location"]

        # Legacy URL with name in path 302-redirects to clean URL
        legacy_resp = client.get(f"/games/stop/{room.code}/Marco/")
        assert legacy_resp.status_code == 302
        assert f"/games/stop/{room.code}/" in legacy_resp["Location"]

        # Game page renders 200 and valid JS
        game_resp = client.get(join_resp["Location"])
        assert game_resp.status_code == 200
        game_html = game_resp.content.decode()
        assert "Stop! — Category & Letter Speed Race" in game_html

        if shutil.which("node"):
            scripts = re.findall(r"<script[^>]*>(.*?)</script>", game_html, flags=re.S)
            assert len(scripts) >= 1
            for s in scripts:
                if not s.strip():
                    continue
                with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                    tf.write(s)
                    tf_path = tf.name
                proc = subprocess.run(["node", "--check", tf_path], capture_output=True, text=True)
                assert proc.returncode == 0, f"JS syntax error in stop/game.html: {proc.stderr}"


class TestStopAIIntegration:
    def test_stop_ai_batched_judge_semantic_clash_and_override(self, monkeypatch):
        code = "STOPAI1"
        state = create_initial_state(code)
        update_settings(
            state,
            {"clash_rule": "shared", "stop_mode": "instant_stop", "ai_validation": True, "ai_semantic_clash": True},
        )
        state, p1, _ = add_player(state, "Alice", is_admin=True)
        state, p2, _ = add_player(state, "Bob")
        state, p3, _ = add_player(state, "Charlie")

        start_round(state, forced_category="Countries", forced_letter="U")
        submit_answer(state, p1["id"], "UK")
        submit_answer(state, p2["id"], "United Kingdom")
        submit_answer(state, p3["id"], "UglyShoe")

        nk_uk = state["submissions"][p1["id"]]["norm_key"]
        nk_full = state["submissions"][p2["id"]]["norm_key"]
        nk_bogus = state["submissions"][p3["id"]]["norm_key"]

        monkeypatch.setattr(
            "stop.game_state.evaluate_stop_round_with_ai",
            lambda **kwargs: {
                "evaluations": {
                    nk_uk: {"valid": True, "reason": "Valid country", "source": "ai_evaluation"},
                    nk_full: {"valid": True, "reason": "Valid country", "source": "ai_evaluation"},
                    nk_bogus: {"valid": False, "reason": "Not a country", "source": "ai_evaluation"},
                },
                "semantic_merges": [
                    {"keys": [nk_uk, nk_full], "reason": "Abbreviation and full name"},
                ],
                "commentary": "Both players named the same nation with different words!",
            },
        )

        # Trigger round finish cleanly (all 3 submitted -> auto-finish? Actually all_submitted finished on p3!)
        # Wait: submit_answer above already ran finish_round when p3 submitted while mock returned None!
        # Test ai_rejudge_round re-running AI judge on the reveal state:
        ok, msg = ai_rejudge_round(state)
        assert ok is True
        assert state["phase"] == "reveal"
        assert state["ai_commentary"] == "Both players named the same nation with different words!"

        # Semantic clash under clash_rule='shared' awards 5 pts each to Alice & Bob; Charlie rejected (0 pts)
        assert state["players"][p1["id"]]["score"] == 5
        assert state["players"][p2["id"]]["score"] == 5
        assert state["players"][p3["id"]]["score"] == 0

        res_map = {r["player_id"]: r for r in state["round_results"]}
        assert "Abbreviation" in res_map[p1["id"]]["semantic_reason"]
        assert res_map[p3["id"]]["effective_valid"] is False
        assert res_map[p3["id"]]["ai_valid"] is False

        # Host override beats AI rejection
        ok_ov, _ = toggle_answer_validity(state, p1["id"], p3["id"])
        assert ok_ov is True
        assert state["players"][p3["id"]]["score"] >= 10
        delete_game(code)

    def test_stop_ai_category_generation_and_fallback(self, monkeypatch):
        code = "STOPAI2"
        state = create_initial_state(code)
        state, _, _ = add_player(state, "Host", is_admin=True)
        update_settings(state, {"ai_categories": True, "custom_theme": "Space Sci-Fi"})

        monkeypatch.setattr(
            "stop.game_state.generate_stop_ai_category",
            lambda **kwargs: {
                "id": "ai_cat_1",
                "title": "✨ Spacecraft & Probes",
                "raw_title": "Spacecraft & Probes",
                "source": "ai_generated",
                "pack": "mix",
            },
        )
        ok, _ = start_round(state)
        assert ok is True
        assert state["current_category"]["raw_title"] == "Spacecraft & Probes"

        # Offline / None fallback still deals a valid curated category
        monkeypatch.setattr("stop.game_state.generate_stop_ai_category", lambda **kwargs: None)
        state["last_round_advance_at"] = 0
        ok2, _ = start_round(state, is_redraw=True)
        assert ok2 is True
        assert state["current_category"]["title"]

        # ai_rejudge_round returns False cleanly when AI returns None
        state["phase"] = "reveal"
        ok_re, _ = ai_rejudge_round(state)
        assert ok_re is False
        delete_game(code)

    def test_stop_ai_check_duplicates_clarify_and_ws(self, db, client, monkeypatch):
        from asgiref.sync import async_to_sync
        from channels.testing import WebsocketCommunicator

        from website.asgi import application

        from .game_state import ai_check_duplicates, ai_clarify_ruling, save_game

        code = "STOPAI3"
        state = create_initial_state(code)
        update_settings(state, {"clash_rule": "shared", "stop_mode": "instant_stop", "ai_validation": False})
        state, p1, _ = add_player(state, "Alice", is_admin=True)
        state, p2, _ = add_player(state, "Bob")
        state, p3, _ = add_player(state, "Charlie")
        start_round(state, forced_category="Countries", forced_letter="U")
        submit_answer(state, p1["id"], "UK")
        submit_answer(state, p2["id"], "United Kingdom")
        submit_answer(state, p3["id"], "Uruguay")
        assert state["phase"] == "reveal"
        assert state["players"][p1["id"]]["score"] > 5

        monkeypatch.setattr(
            "stop.game_state.check_semantic_duplicates_with_ai",
            lambda **kwargs: {
                "duplicate_groups": [
                    {
                        "player_ids": [p1["id"], p2["id"]],
                        "canonical": "United Kingdom",
                        "confidence": "high",
                        "reason": "UK is an abbreviation for United Kingdom",
                    }
                ],
                "summary": "Merged UK and United Kingdom as the same country.",
                "model": "qwen4:35b",
            },
        )
        ok_d, summary = ai_check_duplicates(state)
        assert ok_d is True
        assert "United Kingdom" in summary
        assert state["players"][p1["id"]]["score"] == 5
        assert state["players"][p2["id"]]["score"] == 5
        assert state["players"][p3["id"]]["score"] >= 10

        monkeypatch.setattr(
            "stop.game_state.clarify_ruling_with_ai",
            lambda **kwargs: {
                "headline": "Both answers refer to the United Kingdom and count as a clash.",
                "explanation": "In Stop!, abbreviations for the identical sovereign state share the same concept.",
                "spirit_note": "Keep both marked as a collision under shared clash scoring.",
                "recommended_valid": True,
                "recommended_clash_with": [p2["id"]],
                "duplicate_notes": ["UK == United Kingdom"],
                "model": "qwen4:35b",
            },
        )
        ok_c, headline = ai_clarify_ruling(
            state, player_id=p1["id"], host_question="Does UK clash with United Kingdom?"
        )
        assert ok_c is True
        assert "United Kingdom" in headline
        view = get_sanitized_player_view(state, p1["id"])
        assert view["ai_duplicate_report"]["groups"][0]["canonical"] == "United Kingdom"
        assert len(view["ai_clarifications"]) == 1
        assert state["players"][p1["id"]]["score"] == 5
        delete_game(code)

        # WebSocket round-trip & HTML check
        room = Room.objects.create(code="STOPWS3", title="Stop AI WS", game_type="stop")
        ws_state = create_initial_state(room.code)
        save_game(room.code, ws_state)

        async def _run():
            c1 = WebsocketCommunicator(application, f"/ws/stop/{room.code}/")
            c2 = WebsocketCommunicator(application, f"/ws/stop/{room.code}/")
            assert (await c1.connect())[0]
            assert (await c2.connect())[0]

            async def _recv_until(comm, predicate):
                for _ in range(25):
                    m = await comm.receive_json_from(timeout=2)
                    if predicate(m):
                        return m
                raise AssertionError("Timed out waiting for WS state")

            await c1.send_json_to({"action": "join", "name": "Host"})
            await _recv_until(c1, lambda m: m.get("me", {}).get("name") == "Host")
            await c2.send_json_to({"action": "join", "name": "Bob"})
            await _recv_until(c2, lambda m: m.get("me", {}).get("name") == "Bob")

            await c1.send_json_to({"action": "update_settings", "settings": {"ai_validation": False}})
            await c1.send_json_to({"action": "next_round", "forced_category": "Countries", "forced_letter": "U"})
            await _recv_until(c1, lambda m: m.get("phase") == "playing")

            await c1.send_json_to({"action": "submit_answer", "answer": "UK"})
            await c2.send_json_to({"action": "submit_answer", "answer": "United Kingdom"})
            rev = await _recv_until(c1, lambda m: m.get("phase") == "reveal")
            pids = [p["id"] for p in rev["players"]]

            monkeypatch.setattr(
                "stop.game_state.check_semantic_duplicates_with_ai",
                lambda **kwargs: {
                    "duplicate_groups": [
                        {
                            "player_ids": pids[:2],
                            "canonical": "United Kingdom",
                            "confidence": "high",
                            "reason": "Abbreviation and full name",
                        }
                    ],
                    "summary": "UK & United Kingdom collided!",
                    "model": "qwen4:35b",
                },
            )
            await c1.send_json_to({"action": "ai_check_duplicates"})
            d_state = await _recv_until(c1, lambda m: bool(m.get("ai_duplicate_report")))
            assert "collided" in d_state["ai_duplicate_report"]["summary"]

            monkeypatch.setattr(
                "stop.game_state.clarify_ruling_with_ai",
                lambda **kwargs: {
                    "headline": "Abbreviation collision verified.",
                    "explanation": "UK stands for United Kingdom.",
                    "spirit_note": "Keep merged.",
                    "recommended_valid": True,
                    "recommended_clash_with": [],
                    "duplicate_notes": [],
                    "model": "qwen4:35b",
                },
            )
            await c1.send_json_to({"action": "ai_clarify", "question": "Confirm?"})
            clar_state = await _recv_until(c1, lambda m: bool(m.get("ai_clarifications")))
            assert clar_state["ai_clarifications"][0]["headline"] == "Abbreviation collision verified."

            await c1.disconnect()
            await c2.disconnect()

        async_to_sync(_run)()

        resp = client.get(reverse("gamerooms:stop:play", kwargs={"code": room.code}) + "?name=Host")
        assert resp.status_code == 200
        html = resp.content.decode("utf-8")
        assert "aiCheckStopDuplicates(" in html
        assert "openStopClarifyModal(" in html
        assert 'id="modal-ai-clarify"' in html
        if shutil.which("node"):
            for s in re.findall(r"<script[^>]*>(.*?)</script>", html, flags=re.S):
                if not s.strip():
                    continue
                with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                    tf.write(s)
                    tf_path = tf.name
                proc = subprocess.run(["node", "--check", tf_path], capture_output=True, text=True)
                assert proc.returncode == 0, f"JS syntax error in stop/game.html: {proc.stderr}"
        delete_game(room.code)


@pytest.mark.django_db
def test_stop_multi_category_pack_selection_and_ui(client):
    from stop.categories import get_all_preset_categories, pick_category_and_letter
    from stop.game_state import get_sanitized_player_view, update_settings

    combined = get_all_preset_categories(["database", "spicy"])
    assert any(c["pack"] == "database" for c in combined)
    assert any(c["pack"] == "spicy" for c in combined)
    assert not any(c["pack"] == "party" for c in combined)

    cat, _letter = pick_category_and_letter(pack=["party", "spicy"], lang_code="en")
    assert cat["pack"] in ("party", "spicy")

    state = create_initial_state(code="STPMULTI")
    update_settings(state, {"category_packs": ["database", "spicy"]})
    assert state["settings"]["category_packs"] == ["database", "spicy"]
    assert state["settings"]["category_pack"] == "mix"

    update_settings(state, {"category_pack": "party"})
    assert state["settings"]["category_packs"] == ["party"]
    view = get_sanitized_player_view(state, viewer_id=None)
    assert view["settings"]["category_packs"] == ["party"]

    room = Room.objects.create(code="STPMULUI", title="Stop Multi", game_type="stop")
    html = client.get(reverse("gamerooms:stop:play", kwargs={"code": room.code}) + "?name=Host").content.decode()
    assert 'name="set-category-packs"' in html
    assert "selectStopPackPreset(" in html
    delete_game("STPMULTI")
    delete_game(room.code)


def test_stop_external_category_i18n(tmp_path, monkeypatch):
    """External stop category_i18n catalog localizes preset category titles without altering id or source."""
    import json

    from stop import category_i18n
    from stop.categories import WEB_PARTY_CATEGORIES, pick_category_and_letter

    target = WEB_PARTY_CATEGORIES[0]
    (tmp_path / "es.json").write_text(
        json.dumps({target["id"]: "🎬 Título ES"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(category_i18n, "_I18N_DIR", tmp_path)
    category_i18n.clear_caches()
    try:
        used_other = [c["id"] for c in WEB_PARTY_CATEGORIES if c["id"] != target["id"]]
        cat, _letter = pick_category_and_letter(pack=target["pack"], lang_code="es", used_categories=used_other)
        assert cat["id"] == target["id"]
        assert cat["source"] == target["source"]
        assert cat["title"] == "🎬 Título ES"
    finally:
        category_i18n.clear_caches()
