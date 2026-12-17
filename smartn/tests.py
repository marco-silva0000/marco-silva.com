import pytest
from asgiref.sync import async_to_sync
from channels.testing import WebsocketCommunicator
from django.test import Client
from django.urls import reverse

from gamerooms.models import Room
from smartn.game_state import (
    add_offline_player,
    add_player,
    change_player_color,
    create_game,
    delete_game,
    find_player_by_id,
    find_player_by_name,
    get_game,
    get_sanitized_player_view,
    host_arbitrate,
    kick_player,
    pass_turn,
    pick_capsule,
    process_chat_answer,
    reroll_card,
    save_game,
    start_game,
    update_settings,
)
from smartn.questions import SMARTN_QUESTIONS, get_deck
from website.asgi import application


@pytest.fixture(autouse=True)
def mock_smartn_ai_helpers(monkeypatch):
    monkeypatch.setattr(
        "gamerooms.prompt_engine.evaluator.get_ai_status",
        lambda force=False: {"available": False, "model": "qwen4:35b", "endpoint": ""},
    )
    monkeypatch.setattr(
        "smartn.game_state.get_ai_status",
        lambda force=False: {"available": False, "model": "qwen4:35b", "endpoint": ""},
    )
    monkeypatch.setattr("smartn.game_state.generate_smartn_ai_card", lambda **kwargs: None)
    monkeypatch.setattr("smartn.game_state.match_smartn_chat_with_ai", lambda **kwargs: None)
    monkeypatch.setattr("smartn.game_state.generate_smartn_round_commentary", lambda **kwargs: "")
    monkeypatch.setattr("smartn.game_state.clarify_smartn_capsule_with_ai", lambda **kwargs: None)


@pytest.mark.django_db
class TestSmartNQuestions:
    def test_question_bank_structure(self):
        assert len(SMARTN_QUESTIONS) == 757
        ids = [q["id"] for q in SMARTN_QUESTIONS]
        assert len(ids) == len(set(ids)), f"Duplicate question IDs found: {[x for x in ids if ids.count(x) > 1]}"

        valid_packs = {
            "geo",
            "science",
            "media",
            "food",
            "sports",
            "history",
            "historia",
            "internetkulture",
            "luonto",
            "sciencefi",
            "kysymykset",
        }
        valid_types = {"true_false", "order", "number", "match"}

        for q in SMARTN_QUESTIONS:
            assert q["id"], "Question ID cannot be empty"
            assert q["pack"] in valid_packs, f"Invalid pack {q.get('pack')} in {q['id']}"
            assert q["prompt"], f"Missing prompt in {q['id']}"
            assert q["type"] in valid_types, f"Invalid type {q.get('type')} in {q['id']}"
            assert isinstance(q["is_finnish_specific"], bool), f"Missing/invalid is_finnish_specific in {q['id']}"
            assert q["difficulty"] in {"easy", "medium", "hard", "very_hard"}, (
                f"Invalid difficulty {q.get('difficulty')} in {q['id']}"
            )
            if q["is_finnish_specific"]:
                assert q["difficulty"] == "very_hard", f"Finnish-specific card {q['id']} must be very_hard"
            assert "items" in q, f"Missing items in {q['id']}"
            assert len(q["items"]) == q.get("n", 10), f"Items count mismatch in {q['id']}"

            slots = [it["slot"] for it in q["items"]]
            assert slots == list(range(1, q.get("n", 10) + 1)), (
                f"Slots in {q['id']} must be 1..{q.get('n', 10)}, got {slots}"
            )

            for it in q["items"]:
                assert "slot" in it
                assert "label" in it and it["label"], f"Missing label in {q['id']} slot {it.get('slot')}"
                assert "value" in it and str(it["value"]).strip(), f"Missing value in {q['id']} slot {it.get('slot')}"
                assert isinstance(it["is_correct"], bool), f"is_correct must be bool in {q['id']} slot {it.get('slot')}"
                assert "explanation" in it and it["explanation"], (
                    f"Missing explanation in {q['id']} slot {it.get('slot')}"
                )
                assert isinstance(it.get("aliases", []), list)

    def test_deck_filtering(self):
        for pack in ["geo", "science", "media", "food", "sports", "history"]:
            pack_deck = get_deck(pack_filter=pack)
            assert len(pack_deck) >= 25, f"Pack {pack} has fewer than 25 questions: {len(pack_deck)}"
            assert all(q["pack"] == pack for q in pack_deck)

        exact_deck = get_deck(count_filter="exactly_10")
        assert len(exact_deck) == len([q for q in SMARTN_QUESTIONS if q.get("n", 10) == 10])
        assert all(q.get("n", 10) == 10 for q in exact_deck)

        easy_deck = get_deck(difficulty_filter="easy")
        assert easy_deck and all(q["difficulty"] == "easy" for q in easy_deck)

        intl_deck = get_deck(exclude_finnish_specific=True)
        assert intl_deck and all(not q["is_finnish_specific"] for q in intl_deck)

        localized_deck = get_deck(pack_filter="food", difficulty_filter="medium", lang="pt")
        assert localized_deck
        assert all("is_finnish_specific" in q and q["difficulty"] == "medium" for q in localized_deck)


def _deck_item(slot=1, label="Label", value="Value", is_correct=True, aliases=None, explanation="Why"):
    return {
        "slot": slot,
        "label": label,
        "value": value,
        "is_correct": is_correct,
        "aliases": aliases or [],
        "explanation": explanation,
    }


@pytest.mark.django_db
class TestSmartNCardCatalog:
    """Unified database catalog, full admin management, sync command, and get_deck."""

    def _make_card(
        self, stem=None, deck_id="sn_historia_901", pack="historia", status="published", source="manual", n=10, **kw
    ):
        from smartn.models import SmartNCard

        card = SmartNCard.objects.create(
            stem=stem,
            deck_id=deck_id,
            pack=pack,
            source=source,
            prompt=kw.get("prompt", "Test prompt?"),
            type=kw.get("type", "true_false"),
            n=n,
            status=status,
        )
        for i in range(1, n + 1):
            card.items.create(
                slot=i,
                label=kw.get("label", f"Item {i}"),
                value=kw.get("value", "answer"),
                is_correct=(i == 1),
                aliases="alias a\nalias b" if i == 1 else "",
                explanation=kw.get("explanation", "Because."),
            )
        return card

    def test_migration_seeded_full_catalog(self):
        from smartn.models import SmartNCard

        assert SmartNCard.objects.count() == 757
        assert SmartNCard.objects.filter(source=SmartNCard.Source.CURATED).count() == 164
        assert SmartNCard.objects.filter(source=SmartNCard.Source.DIGITIZED).count() == 593
        assert SmartNCard.objects.filter(status=SmartNCard.Status.PUBLISHED).count() == 757
        assert len(get_deck()) == 757

    def test_draft_may_be_incomplete_while_published_validates(self):
        from django.core.exceptions import ValidationError

        from smartn.models import SmartNCard

        card = SmartNCard(
            stem=None,
            deck_id="sn_historia_902",
            pack="historia",
            prompt="q",
            type="true_false",
            n=1,
            status=SmartNCard.Status.DRAFT,
        )
        card.full_clean()  # no items yet: allowed for a draft
        card.save()
        card.items.create(slot=1, label="", value="", is_correct=False, aliases="", explanation="")
        card.full_clean()  # empty fields allowed while draft

        card.status = SmartNCard.Status.PUBLISHED
        with pytest.raises(ValidationError):
            card.full_clean()

    def test_card_id_validation_legacy_prefixes_and_auto_id(self):
        from django.core.exceptions import ValidationError

        from smartn.models import SmartNCard

        # Multiple cards without stems (curated/manual) do not collide on unique stem
        c1 = SmartNCard.objects.create(pack="geo", source="manual", prompt="Q1", type="match", n=1)
        c2 = SmartNCard.objects.create(pack="geo", source="manual", prompt="Q2", type="match", n=1)
        assert c1.stem is None and c2.stem is None
        assert c1.deck_id.startswith("sn_geo_") and c2.deck_id != c1.deck_id

        # Legacy seed prefixes (sn_sci_001, sn_hist_001, sn_sport_001) validate cleanly
        sci = SmartNCard.objects.get(deck_id="sn_sci_001")
        sci.full_clean()

        card = self._make_card(status=SmartNCard.Status.PUBLISHED)
        card.full_clean()

        card.deck_id = "sn_kysymykset_902"  # pack segment mismatch
        with pytest.raises(ValidationError, match="pack segment"):
            card.full_clean()

        card.deck_id = "not_an_id"
        with pytest.raises(ValidationError, match="sn_<pack>"):
            card.full_clean()

        # DB-level corruption + reload: a published card must not pass validation
        from smartn.models import SmartNCardItem

        SmartNCardItem.objects.filter(card=card, slot=1).update(label="")
        reloaded = SmartNCard.objects.get(pk=card.pk)
        with pytest.raises(ValidationError, match="empty label"):
            reloaded.full_clean()

    def test_db_is_single_source_of_truth_for_get_deck(self):
        from smartn.models import SmartNCard

        # Editing an existing card in DB updates get_deck immediately
        card = SmartNCard.objects.get(deck_id="sn_geo_001")
        card.prompt = "Updated DB prompt?"
        card.save(update_fields=["prompt"])
        assert next(c for c in get_deck(pack_filter="geo") if c["id"] == "sn_geo_001")["prompt"] == "Updated DB prompt?"

        # Moving a card to draft removes it from get_deck
        card.status = SmartNCard.Status.DRAFT
        card.save(update_fields=["status"])
        assert all(c["id"] != "sn_geo_001" for c in get_deck(pack_filter="geo"))
        assert len(get_deck()) == 756

        # Adding a new published manual card appears immediately in get_deck
        self._make_card(deck_id="sn_historia_901", status=SmartNCard.Status.PUBLISHED)
        deck = get_deck(pack_filter="historia")
        added = next(c for c in deck if c["id"] == "sn_historia_901")
        assert added["items"][0]["aliases"] == ["alias a", "alias b"]

    def test_sync_smartn_cards_command(self, tmp_path):
        import json

        from django.core.management import call_command

        from smartn.models import SmartNCard

        decks_dir = tmp_path / "decks"
        decks_dir.mkdir()
        seed_payload = [
            {
                "id": "sn_historia_950",
                "pack": "historia",
                "source": "digitized",
                "stem": "IMG_9950",
                "prompt": "Synced prompt?",
                "type": "match",
                "n": 2,
                "is_finnish_specific": True,
                "difficulty": "very_hard",
                "items": [
                    _deck_item(slot=1, label="L1", value="V1", aliases=["fi1"]),
                    _deck_item(slot=2, label="L2", value="V2", aliases=["fi2"]),
                ],
            },
            {
                "id": "sn_historia_951",
                "pack": "historia",
                "source": "digitized",
                "stem": "IMG_9951",
                "prompt": "Incomplete card?",
                "type": "match",
                "n": 2,
                "items": [
                    _deck_item(slot=1, label="L1", value="V1"),
                    _deck_item(slot=2, label="", value="", explanation=""),
                ],
            },
        ]
        (decks_dir / "historia.json").write_text(json.dumps(seed_payload))
        self._make_card(deck_id="sn_historia_952", source=SmartNCard.Source.MANUAL, prompt="Manual card", n=2)

        # Dry run writes nothing
        call_command("sync_smartn_cards", "--decks-dir", str(decks_dir), "--dry-run")
        assert not SmartNCard.objects.filter(deck_id="sn_historia_950").exists()

        # Real sync creates published for complete cards, draft for incomplete
        call_command("sync_smartn_cards", "--decks-dir", str(decks_dir))
        c950 = SmartNCard.objects.get(deck_id="sn_historia_950")
        c951 = SmartNCard.objects.get(deck_id="sn_historia_951")
        assert c950.status == SmartNCard.Status.PUBLISHED and c950.items.count() == 2
        assert c950.is_finnish_specific is True and c950.difficulty == SmartNCard.Difficulty.VERY_HARD
        assert c951.status == SmartNCard.Status.DRAFT

        # Manual cards untouched and overwrite updates existing digitized cards
        seed_payload[0]["prompt"] = "Updated synced prompt?"
        seed_payload[0]["is_finnish_specific"] = False
        seed_payload[0]["difficulty"] = "easy"
        (decks_dir / "historia.json").write_text(json.dumps(seed_payload))
        call_command("sync_smartn_cards", "--decks-dir", str(decks_dir), "--overwrite")
        c950.refresh_from_db()
        assert c950.prompt == "Updated synced prompt?"
        assert c950.is_finnish_specific is False and c950.difficulty == SmartNCard.Difficulty.EASY
        assert SmartNCard.objects.get(deck_id="sn_historia_952").prompt == "Manual card"

    def test_admin_publish_and_unpublish_actions(self):
        from django.contrib.admin.sites import AdminSite
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.test import RequestFactory

        from smartn.admin import SmartNCardAdmin
        from smartn.models import SmartNCard

        admin_obj = SmartNCardAdmin(SmartNCard, AdminSite())
        assert "difficulty" in admin_obj.list_display and "is_finnish_specific" in admin_obj.list_display
        assert "difficulty" in admin_obj.list_filter and "is_finnish_specific" in admin_obj.list_filter
        rf = RequestFactory()
        req = rf.post("/admin/smartn/smartncard/")
        req.session = {}
        req._messages = FallbackStorage(req)

        draft = self._make_card(deck_id="sn_historia_960", status=SmartNCard.Status.DRAFT, n=2)
        admin_obj.publish_cards(req, SmartNCard.objects.filter(pk=draft.pk))
        draft.refresh_from_db()
        assert draft.status == SmartNCard.Status.PUBLISHED

        admin_obj.mark_finnish_specific(req, SmartNCard.objects.filter(pk=draft.pk))
        draft.refresh_from_db()
        assert draft.is_finnish_specific is True and draft.difficulty == SmartNCard.Difficulty.VERY_HARD

        admin_obj.unmark_finnish_specific(req, SmartNCard.objects.filter(pk=draft.pk))
        draft.refresh_from_db()
        assert draft.is_finnish_specific is False

        admin_obj.unpublish_cards(req, SmartNCard.objects.filter(pk=draft.pk))
        draft.refresh_from_db()
        assert draft.status == SmartNCard.Status.DRAFT

    def test_structural_problems_helper(self):
        from smartn.models import SmartNCard, SmartNCardItem, structural_problems

        card = self._make_card(status=SmartNCard.Status.PUBLISHED)
        assert structural_problems(card) == []

        SmartNCardItem.objects.filter(card=card, slot=3).update(explanation="  ")
        reloaded = SmartNCard.objects.get(pk=card.pk)
        assert structural_problems(reloaded) == ["item 3 empty explanation"]

        SmartNCardItem.objects.filter(card=card, slot=3).update(explanation="ok")
        reloaded = SmartNCard.objects.get(pk=card.pk)
        reloaded.n = 11
        assert any("n=11" in p for p in structural_problems(reloaded))


@pytest.mark.django_db
class TestSmartNGameState:
    def setup_method(self):
        self.code = "TESTSN1"
        delete_game(self.code)

    def teardown_method(self):
        delete_game(self.code)

    def test_create_and_add_players(self):
        state = create_game(self.code, host_name="Alice")
        assert state["phase"] == "lobby"
        assert state["settings"]["mode"] == "multi_device"

        state, p1, is_new1 = add_player(self.code, name="Alice", is_admin=True)
        assert is_new1 is True
        assert p1["name"] == "Alice"
        assert p1["is_admin"] is True
        assert p1["token"] is not None
        assert p1["color"] is not None

        state, p2, is_new2 = add_player(self.code, name="Bob")
        assert is_new2 is True
        assert p2["name"] == "Bob"
        assert p2["is_admin"] is False
        assert p2["color"] != p1["color"]

        # Reconnect test with same token
        state, p1_rec, is_new_rec = add_player(self.code, name="Alice", token=p1["token"])
        assert is_new_rec is False
        assert p1_rec["id"] == p1["id"]

    def test_update_settings_and_color(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)

        ok, msg, state = update_settings(
            self.code,
            {
                "mode": "single_device",
                "pack": "geo",
                "yes_no_scoring": "prediction",
                "target_score": 30,
            },
        )
        assert ok is True
        assert state["settings"]["mode"] == "single_device"
        assert state["settings"]["pack"] == "geo"
        assert state["settings"]["yes_no_scoring"] == "prediction"
        assert state["settings"]["target_score"] == 30

        ok_col = change_player_color(self.code, p1["id"], "#ef4444")
        assert ok_col is True
        state = get_game(self.code)
        assert state["players"][0]["color"] == "#ef4444"

    def test_add_offline_player_and_single_device_pass_turn(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)

        # Toggle single device mode
        ok, msg, state = update_settings(self.code, {"mode": "single_device"})
        assert ok is True
        assert state["settings"]["mode"] == "single_device"

        # Add offline player Bob
        ok_bob, msg_bob, state = add_offline_player(self.code, "Bob")
        assert ok_bob is True
        bob = find_player_by_name(state, "Bob")
        assert bob is not None
        assert bob["is_offline"] is True
        assert bob["connected"] is True
        assert bob["color"] != p1["color"]

        # Duplicate name rejected
        ok_dup, msg_dup, _ = add_offline_player(self.code, "bob")
        assert ok_dup is False
        assert "already in the game" in msg_dup

        # Add offline player Charlie
        ok_char, _, state = add_offline_player(self.code, "Charlie")
        assert ok_char is True
        assert len(state["players"]) == 3

        # Start match
        ok_start, _, state = start_game(self.code)
        assert ok_start is True
        assert len(state["turn_order"]) == 3

        # In single device mode, current device holder can act on behalf of whichever player's turn it is
        cur_pid = state["current_player_id"]
        # Pass turn for current player
        ok_pass, _, state = pass_turn(self.code, p1["id"])
        assert ok_pass is True
        assert state["player_statuses"][cur_pid] == "passed"
        assert state["current_player_id"] != cur_pid

        # Kick / remove offline player Charlie
        charlie = find_player_by_name(state, "Charlie")
        ok_kick, _, state = kick_player(self.code, charlie["id"])
        assert ok_kick is True
        assert find_player_by_name(state, "Charlie") is None
        assert charlie["id"] not in state["turn_order"]

    def test_start_game_and_turn_rotation(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        state, p2, _ = add_player(self.code, name="Bob")

        ok, msg, state = start_game(self.code)
        assert ok is True
        assert state["phase"] == "playing"
        assert state["round_num"] == 1
        assert state["card"] is not None
        assert len(state["turn_order"]) == 2
        assert state["current_player_id"] in (p1["id"], p2["id"])

    def test_push_your_luck_correct_bust_and_pass(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        state, p2, _ = add_player(self.code, name="Bob")

        # Set known question
        known_card = {
            "id": "test_q",
            "pack": "geo",
            "prompt": "Test Card",
            "type": "true_false",
            "n": 3,
            "items": [
                {
                    "slot": 1,
                    "label": "Item 1",
                    "value": "Yes",
                    "is_correct": True,
                    "aliases": ["item1"],
                    "explanation": "Fact 1",
                },
                {
                    "slot": 2,
                    "label": "Item 2",
                    "value": "No",
                    "is_correct": False,
                    "aliases": ["item2"],
                    "explanation": "Fact 2",
                },
                {
                    "slot": 3,
                    "label": "Item 3",
                    "value": "Yes",
                    "is_correct": True,
                    "aliases": ["item3"],
                    "explanation": "Fact 3",
                },
            ],
        }
        state["phase"] = "playing"
        state["card"] = known_card
        state["round_num"] = 1
        state["turn_order"] = [p1["id"], p2["id"]]
        state["current_player_id"] = p1["id"]
        state["player_statuses"] = {p1["id"]: "active", p2["id"]: "active"}
        state["round_baskets"] = {p1["id"]: 0, p2["id"]: 0}
        save_game(self.code, state)

        # 1. P1 picks Slot 1 (Correct) -> +1 basket pt, turn goes to P2
        ok, msg, state = pick_capsule(self.code, p1["id"], slot=1)
        assert ok is True
        assert state["round_baskets"][p1["id"]] == 1
        assert state["player_statuses"][p1["id"]] == "active"
        assert state["current_player_id"] == p2["id"]

        # 2. P2 picks Slot 2 (Wrong / Bust) -> loses round basket, status "busted"
        ok, msg, state = pick_capsule(self.code, p2["id"], slot=2)
        assert ok is True
        assert state["round_baskets"][p2["id"]] == 0
        assert state["player_statuses"][p2["id"]] == "busted"
        assert state["current_player_id"] == p1["id"]

        # 3. P1 decides to Pass & Bank -> locks in 1 pt to permanent score, status "passed"
        ok, msg, state = pass_turn(self.code, p1["id"])
        assert ok is True
        p1_fresh = find_player_by_id(state, p1["id"])
        assert p1_fresh["score"] == 1
        assert state["player_statuses"][p1["id"]] == "passed"
        # Since both players are now passed or busted, round finishes!
        assert state["phase"] == "round_summary"
        # All items revealed
        assert len(state["revealed_capsules"]) == 3

    def test_prediction_scoring_mode(self):
        state = create_game(self.code, host_name="Alice", settings={"yes_no_scoring": "prediction"})
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        known_card = {
            "id": "test_pred",
            "pack": "science",
            "prompt": "Test Prediction",
            "type": "true_false",
            "n": 2,
            "items": [
                {
                    "slot": 1,
                    "label": "Slot 1 (False)",
                    "value": "No",
                    "is_correct": False,
                    "aliases": [],
                    "explanation": "",
                },
                {
                    "slot": 2,
                    "label": "Slot 2 (True)",
                    "value": "Yes",
                    "is_correct": True,
                    "aliases": [],
                    "explanation": "",
                },
            ],
        }
        state["phase"] = "playing"
        state["card"] = known_card
        state["turn_order"] = [p1["id"]]
        state["current_player_id"] = p1["id"]
        state["player_statuses"] = {p1["id"]: "active"}
        state["round_baskets"] = {p1["id"]: 0}
        save_game(self.code, state)

        # Player predicts "no" for Slot 1 which is False -> Correct prediction! (+1 pt)
        ok, msg, state = pick_capsule(self.code, p1["id"], slot=1, prediction="no")
        assert ok is True
        assert state["round_baskets"][p1["id"]] == 1

    def test_chat_answer_matching(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        known_card = {
            "id": "test_chat",
            "pack": "geo",
            "prompt": "Chat Test",
            "type": "true_false",
            "n": 2,
            "items": [
                {
                    "slot": 1,
                    "label": "Madagascar",
                    "value": "Yes",
                    "is_correct": True,
                    "aliases": ["ilha de madagascar"],
                    "explanation": "",
                },
                {
                    "slot": 2,
                    "label": "Greenland",
                    "value": "No",
                    "is_correct": False,
                    "aliases": ["groenlandia"],
                    "explanation": "",
                },
            ],
        }
        state["phase"] = "playing"
        state["card"] = known_card
        state["turn_order"] = [p1["id"]]
        state["current_player_id"] = p1["id"]
        state["player_statuses"] = {p1["id"]: "active"}
        state["round_baskets"] = {p1["id"]: 0}
        save_game(self.code, state)

        # Player types "Madagascar" in chat
        ok, msg, state = process_chat_answer(self.code, p1["id"], "madagascar")
        assert ok is True
        assert "1" in state["revealed_capsules"]
        assert state["round_baskets"][p1["id"]] == 1

    def test_host_arbitration(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        state, p2, _ = add_player(self.code, name="Bob")

        known_card = {
            "id": "test_arb",
            "pack": "food",
            "prompt": "Food Test",
            "type": "true_false",
            "n": 2,
            "items": [
                {"slot": 1, "label": "Guanciale", "value": "Yes", "is_correct": True, "aliases": [], "explanation": ""},
                {"slot": 2, "label": "Cream", "value": "No", "is_correct": False, "aliases": [], "explanation": ""},
            ],
        }
        state["phase"] = "playing"
        state["card"] = known_card
        state["turn_order"] = [p1["id"], p2["id"]]
        state["current_player_id"] = p1["id"]
        state["player_statuses"] = {p1["id"]: "active", p2["id"]: "active"}
        state["round_baskets"] = {p1["id"]: 0, p2["id"]: 0}
        save_game(self.code, state)

        # Host arbitrates slot 1 for Bob
        ok, msg, state = host_arbitrate(self.code, slot=1, mark_correct=True, target_player_id=p2["id"])
        assert ok is True
        assert state["round_baskets"][p2["id"]] == 1
        assert "1" in state["revealed_capsules"]

    def test_zero_spoiler_sanitization(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        state, p2, _ = add_player(self.code, name="Bob")

        known_card = {
            "id": "secret_q",
            "pack": "geo",
            "prompt": "Zero Spoiler Test",
            "type": "true_false",
            "n": 2,
            "items": [
                {
                    "slot": 1,
                    "label": "Covered Item",
                    "value": "Secret Answer",
                    "is_correct": True,
                    "aliases": [],
                    "explanation": "Top secret",
                },
                {
                    "slot": 2,
                    "label": "Revealed Item",
                    "value": "Known Answer",
                    "is_correct": True,
                    "aliases": [],
                    "explanation": "Public fact",
                },
            ],
        }
        state["phase"] = "playing"
        state["card"] = known_card
        state["revealed_capsules"] = {
            "2": {
                "slot": 2,
                "label": "Revealed Item",
                "value": "Known Answer",
                "is_correct": True,
                "revealed_by": "Alice",
                "revealed_result": "correct",
                "explanation": "Public fact",
            }
        }
        save_game(self.code, state)

        # Inspect Bob's sanitized view
        view = get_sanitized_player_view(state, viewer_id=p2["id"])
        capsules = view["capsules"]

        # Slot 1 is unrevealed -> secret answer, is_correct, explanation MUST be None
        cap1 = next(c for c in capsules if c["slot"] == 1)
        assert cap1["revealed"] is False
        assert cap1["value"] is None
        assert cap1["is_correct"] is None
        assert cap1["explanation"] is None

        # Slot 2 is revealed -> public details visible
        cap2 = next(c for c in capsules if c["slot"] == 2)
        assert cap2["revealed"] is True
        assert cap2["value"] == "Known Answer"
        assert cap2["is_correct"] is True
        assert cap2["explanation"] == "Public fact"

    def test_order_mode_rank_prediction(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        state, p2, _ = add_player(self.code, name="Bob")

        known_card = {
            "id": "test_order",
            "pack": "geo",
            "prompt": "Rivers by Length (1 = Longest)",
            "type": "order",
            "n": 3,
            "items": [
                {
                    "slot": 1,
                    "label": "Amazon River",
                    "value": "2",
                    "is_correct": True,
                    "aliases": ["amazon"],
                    "explanation": "#2 longest",
                },
                {
                    "slot": 2,
                    "label": "Nile River",
                    "value": "1",
                    "is_correct": True,
                    "aliases": ["nile"],
                    "explanation": "#1 longest",
                },
                {
                    "slot": 3,
                    "label": "Yangtze River",
                    "value": "3",
                    "is_correct": True,
                    "aliases": ["yangtze"],
                    "explanation": "#3 longest",
                },
            ],
        }
        state["phase"] = "playing"
        state["card"] = known_card
        state["turn_order"] = [p1["id"], p2["id"]]
        state["current_player_id"] = p1["id"]
        state["player_statuses"] = {p1["id"]: "active", p2["id"]: "active"}
        state["round_baskets"] = {p1["id"]: 0, p2["id"]: 0}
        save_game(self.code, state)

        # 1. P1 picks Slot 2 (Nile) with prediction "1" -> Correct rank!
        ok, msg, state = pick_capsule(self.code, p1["id"], slot=2, prediction="1")
        assert ok is True
        assert state["round_baskets"][p1["id"]] == 1
        assert state["player_statuses"][p1["id"]] == "active"
        assert state["revealed_capsules"]["2"]["value"] == "#1"
        assert state["revealed_capsules"]["2"]["is_correct"] is True
        assert state["current_player_id"] == p2["id"]

        # 2. P2 picks Slot 1 (Amazon, actual is 2) with wrong prediction "3" -> BUST!
        ok, msg, state = pick_capsule(self.code, p2["id"], slot=1, prediction="3")
        assert ok is True
        assert state["round_baskets"][p2["id"]] == 0
        assert state["player_statuses"][p2["id"]] == "busted"
        assert state["revealed_capsules"]["1"]["value"] == "#2"
        assert state["revealed_capsules"]["1"]["is_correct"] is False
        assert state["revealed_capsules"]["1"]["guessed_value"] == "3"

        # 3. Duplicate pick on already revealed slot returns False (handled idempotently by consumer)
        ok_dup, msg_dup, _ = pick_capsule(self.code, p1["id"], slot=1, prediction="2")
        assert ok_dup is False
        assert "already revealed" in msg_dup.lower()

    def test_order_mode_chat_matching(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)

        known_card = {
            "id": "test_order_chat",
            "pack": "geo",
            "prompt": "Rivers by Length",
            "type": "order",
            "n": 2,
            "items": [
                {
                    "slot": 1,
                    "label": "Amazon River",
                    "value": "2",
                    "is_correct": True,
                    "aliases": ["amazon"],
                    "explanation": "",
                },
                {
                    "slot": 2,
                    "label": "Nile River",
                    "value": "1",
                    "is_correct": True,
                    "aliases": ["nile"],
                    "explanation": "",
                },
            ],
        }
        state["phase"] = "playing"
        state["card"] = known_card
        state["turn_order"] = [p1["id"]]
        state["current_player_id"] = p1["id"]
        state["player_statuses"] = {p1["id"]: "active"}
        state["round_baskets"] = {p1["id"]: 0}
        save_game(self.code, state)

        # Player types "nile 1" in chat
        ok, msg, state = process_chat_answer(self.code, p1["id"], "nile 1")
        assert ok is True
        assert "2" in state["revealed_capsules"]
        assert state["revealed_capsules"]["2"]["is_correct"] is True
        assert state["round_baskets"][p1["id"]] == 1

        # Player types "amazon" without rank -> rejected with helpful prompt
        ok_no_rank, msg_no_rank, _ = process_chat_answer(self.code, p1["id"], "amazon")
        assert ok_no_rank is False
        assert "specify a rank" in msg_no_rank.lower()

    def test_match_victory_condition(self):
        state = create_game(self.code, host_name="Alice", settings={"target_score": 10})
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        p1["score"] = 9
        save_game(self.code, state)

        known_card = {
            "id": "q_win",
            "pack": "geo",
            "prompt": "Win Card",
            "type": "true_false",
            "n": 1,
            "items": [
                {
                    "slot": 1,
                    "label": "Winning Item",
                    "value": "Yes",
                    "is_correct": True,
                    "aliases": [],
                    "explanation": "",
                },
            ],
        }
        state["phase"] = "playing"
        state["card"] = known_card
        state["turn_order"] = [p1["id"]]
        state["current_player_id"] = p1["id"]
        state["player_statuses"] = {p1["id"]: "active"}
        state["round_baskets"] = {p1["id"]: 0}
        save_game(self.code, state)

        # Alice picks slot 1 -> finishes card, banks 1 pt -> score = 10 -> Gameover!
        ok, msg, state = pick_capsule(self.code, p1["id"], slot=1)
        assert ok is True
        assert state["phase"] == "gameover"
        assert state["winner_id"] == p1["id"]

    def test_host_arbitrate_revealed_capsule_override_to_wrong(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        state, p2, _ = add_player(self.code, name="Bob")

        card = {
            "id": "q_override_1",
            "pack": "history",
            "prompt": "Landmark Dates",
            "type": "number",
            "n": 2,
            "items": [
                {
                    "slot": 1,
                    "label": "Norman Conquest",
                    "value": "1066",
                    "is_correct": True,
                    "aliases": [],
                    "explanation": "",
                },
                {
                    "slot": 2,
                    "label": "Magna Carta",
                    "value": "1215",
                    "is_correct": True,
                    "aliases": [],
                    "explanation": "",
                },
            ],
        }
        state["phase"] = "playing"
        state["card"] = card
        state["turn_order"] = [p1["id"], p2["id"]]
        state["current_player_id"] = p1["id"]
        state["player_statuses"] = {p1["id"]: "active", p2["id"]: "active"}
        state["round_baskets"] = {p1["id"]: 0, p2["id"]: 0}
        save_game(self.code, state)

        # Alice picks slot 1 -> marked correct (+1 basket pt)
        ok, msg, state = pick_capsule(self.code, p1["id"], slot=1)
        assert ok is True
        assert state["round_baskets"][p1["id"]] == 1
        assert state["revealed_capsules"]["1"]["is_correct"] is True

        # Alice turns out to have guessed wrong year out loud: Host overrides slot 1 to WRONG!
        ok_ov, msg_ov, state = host_arbitrate(self.code, slot=1, mark_correct=False, target_player_id=p1["id"])
        assert ok_ov is True
        assert state["revealed_capsules"]["1"]["is_correct"] is False
        assert state["revealed_capsules"]["1"]["revealed_result"] == "wrong"
        assert state["round_baskets"][p1["id"]] == 0
        assert state["player_statuses"][p1["id"]] == "busted"

    def test_host_arbitrate_revealed_capsule_override_to_correct(self):
        state = create_game(self.code, host_name="Alice")
        state, p1, _ = add_player(self.code, name="Alice", is_admin=True)
        state, p2, _ = add_player(self.code, name="Bob")

        card = {
            "id": "q_override_2",
            "pack": "science",
            "prompt": "Chemistry",
            "type": "true_false",
            "n": 2,
            "items": [
                {
                    "slot": 1,
                    "label": "Helium is lighter than air",
                    "value": "Yes",
                    "is_correct": True,
                    "aliases": [],
                    "explanation": "",
                },
                {
                    "slot": 2,
                    "label": "Gold rusts in air",
                    "value": "No",
                    "is_correct": False,
                    "aliases": [],
                    "explanation": "",
                },
            ],
        }
        state["phase"] = "playing"
        state["card"] = card
        state["turn_order"] = [p1["id"], p2["id"]]
        state["current_player_id"] = p1["id"]
        state["player_statuses"] = {p1["id"]: "active", p2["id"]: "active"}
        state["round_baskets"] = {p1["id"]: 0, p2["id"]: 0}
        save_game(self.code, state)

        # Alice opens slot 2 (Gold rusts) -> busts!
        ok, msg, state = pick_capsule(self.code, p1["id"], slot=2)
        assert ok is True
        assert state["player_statuses"][p1["id"]] == "busted"
        assert state["revealed_capsules"]["2"]["is_correct"] is False

        # Host arbitrates: Alice's point is accepted as valid override!
        ok_ov, msg_ov, state = host_arbitrate(self.code, slot=2, mark_correct=True, target_player_id=p1["id"])
        assert ok_ov is True
        assert state["revealed_capsules"]["2"]["is_correct"] is True
        assert state["player_statuses"][p1["id"]] == "active"
        assert state["round_baskets"][p1["id"]] == 1

    def test_universal_item_shuffling_across_card_types(self):
        from smartn.game_state import _deal_next_card

        state = create_game(self.code, host_name="Alice")
        card = _deal_next_card(state)
        assert card is not None
        items = card["items"]
        assert len(items) == 10
        # Check slots are indexed 1..10
        slots = [it["slot"] for it in items]
        assert slots == list(range(1, 11))


@pytest.mark.django_db
class TestSmartNViewsAndUrls:
    def setup_method(self):
        self.client = Client()
        self.room = Room.objects.create(title="SmartN Test Room", game_type="smartn", language="en")
        self.code = self.room.code
        delete_game(self.code)

    def teardown_method(self):
        delete_game(self.code)
        self.room.delete()

    def test_game_view_and_join(self):
        # Clean URL access with name parameter
        play_url = reverse("gamerooms:smartn:play", kwargs={"code": self.code})
        response = self.client.get(f"{play_url}?name=Charlie")
        assert response.status_code == 200
        assert b"SmartN" in response.content

        # Legacy URL with name in path redirects to clean URL
        legacy_url = reverse("gamerooms:smartn:game", kwargs={"code": self.code, "name": "Charlie"})
        legacy_resp = self.client.get(legacy_url)
        assert legacy_resp.status_code == 302
        assert f"/{self.code}/" in legacy_resp["Location"]

        # Verify state exists
        state = get_game(self.code)
        assert state is not None
        charlie = find_player_by_name(state, "Charlie")
        assert charlie is not None

    def test_qr_and_reconnect_view(self):
        # Create player in state
        state = create_game(self.code, host_name="Dave")
        state, player, _ = add_player(self.code, name="Dave")

        qr_url = reverse("gamerooms:smartn:player-qr", kwargs={"code": self.code, "token": player["token"]})
        res = self.client.get(qr_url)
        assert res.status_code == 200
        data = res.json()
        assert "qr" in data
        assert data["player_name"] == "Dave"

        rec_url = reverse("gamerooms:smartn:reconnect", kwargs={"code": self.code, "token": player["token"]})
        res_rec = self.client.get(rec_url)
        assert res_rec.status_code == 302
        assert f"/{self.code}/" in res_rec.url
        assert f"token={player['token']}" in res_rec.url


def test_websocket_join_and_chat(db):
    room = Room.objects.create(title="WS Room", game_type="smartn", language="en")
    code = room.code

    async def _run():
        communicator = WebsocketCommunicator(
            application,
            f"/ws/smartn/{code}/",
        )
        connected, _ = await communicator.connect()
        assert connected is True

        # Join room
        await communicator.send_json_to(
            {
                "action": "join",
                "name": "Eve",
                "is_admin": True,
            }
        )
        response = await communicator.receive_json_from()
        assert response["type"] == "state"
        assert response["state"]["code"] == code

        # Send chat message
        await communicator.send_json_to(
            {
                "action": "chat",
                "msg": "Hello SmartN team!",
            }
        )
        resp_chat = await communicator.receive_json_from()
        assert resp_chat["type"] == "state"
        chat_entries = resp_chat["state"]["chat_log"]
        assert any("Hello SmartN team!" in e["text"] for e in chat_entries)

        await communicator.disconnect()
        delete_game(code)

    async_to_sync(_run)()


@pytest.mark.django_db
class TestSmartNAIIntegration:
    def _sample_ai_card(self, suffix="1"):
        return {
            "id": f"ai_card_{suffix}",
            "pack": "science",
            "prompt": f"Which space missions launched before 2000? ({suffix})",
            "type": "true_false",
            "n": 10,
            "is_ai_generated": True,
            "custom_theme": "Space Exploration",
            "items": [
                {
                    "slot": idx,
                    "label": f"Mission {suffix}-{idx}",
                    "value": "Yes" if idx <= 6 else "No",
                    "is_correct": idx <= 6,
                    "aliases": [f"mission {idx}"],
                    "explanation": f"Launched in {'1970s' if idx <= 6 else '2010s'}.",
                }
                for idx in range(1, 11)
            ],
        }

    def test_ai_card_shuffling_zero_spoiler_reroll_and_commentary(self, monkeypatch):
        code = "SMAI01"
        state = create_game(code)
        state, host, _ = add_player(state, "Alice", is_admin=True)
        state, bob, _ = add_player(state, "Bob")
        update_settings(code, {"ai_cards": True, "custom_theme": "Space Exploration", "yes_no_scoring": "prediction"})

        monkeypatch.setattr("smartn.game_state.generate_smartn_ai_card", lambda **kwargs: self._sample_ai_card("A"))
        monkeypatch.setattr(
            "smartn.game_state.generate_smartn_round_commentary", lambda **kwargs: "Alice crushed the orbital trivia!"
        )

        ok, _ = start_game(code)[:2]
        assert ok is True
        cur = get_game(code)
        assert cur["card"]["is_ai_generated"] is True
        slots = [it["slot"] for it in cur["card"]["items"]]
        assert slots == list(range(1, 11))

        # Unrevealed items stay masked; ai_commentary stays masked while playing
        view = get_sanitized_player_view(cur, viewer_id=bob["id"])
        assert view["card"]["is_ai_generated"] is True
        assert view["ai_commentary"] == ""
        assert all(
            c["value"] is None and c["is_correct"] is None and c["explanation"] is None for c in view["capsules"]
        )

        # Reroll card replaces board cleanly
        monkeypatch.setattr("smartn.game_state.generate_smartn_ai_card", lambda **kwargs: self._sample_ai_card("B"))
        ok_rr, _, rr_state = reroll_card(code, prefer_ai=True)
        assert ok_rr is True
        assert "(B)" in rr_state["card"]["prompt"]
        assert rr_state["revealed_capsules"] == {}

        # AI chat semantic matching preserves inferred 'no' prediction
        active_pid = rr_state["current_player_id"]
        target_false_item = next(it for it in rr_state["card"]["items"] if not it["is_correct"])
        monkeypatch.setattr(
            "smartn.game_state.match_smartn_chat_with_ai",
            lambda **kwargs: {"slot": target_false_item["slot"], "prediction": "no"},
        )
        ok_chat, _, after_chat = process_chat_answer(code, active_pid, "that newest probe definitely wasn't pre-2000")
        assert ok_chat is True
        assert after_chat["revealed_capsules"][str(target_false_item["slot"])]["revealed_result"] == "correct"

        # Finish round by passing all players -> commentary appears in round_summary
        while get_game(code)["phase"] == "playing":
            s = get_game(code)
            pass_turn(code, s["current_player_id"])
        fin = get_game(code)
        assert fin["phase"] in ("round_summary", "gameover")
        fin_view = get_sanitized_player_view(fin, viewer_id=host["id"])
        assert "orbital trivia" in fin_view["ai_commentary"]
        delete_game(code)

    def test_smartn_ws_reroll_and_js_syntax(self, db, client, monkeypatch):
        import re
        import shutil
        import subprocess
        import tempfile

        room = Room.objects.create(title="SmartN AI WS", game_type="smartn", language="en")
        monkeypatch.setattr("smartn.game_state.generate_smartn_ai_card", lambda **kwargs: self._sample_ai_card("WS"))

        async def _run():
            comm = WebsocketCommunicator(application, f"/ws/smartn/{room.code}/")
            assert (await comm.connect())[0]
            await comm.send_json_to({"action": "join", "name": "Host", "is_admin": True})
            await comm.receive_json_from(timeout=3)

            await comm.send_json_to({"action": "start_game"})
            s = await comm.receive_json_from(timeout=3)
            while s.get("type") != "state":
                s = await comm.receive_json_from(timeout=3)
            assert s["state"]["phase"] == "playing"

            await comm.send_json_to({"action": "reroll_card"})
            state_msg = None
            for _ in range(10):
                msg = await comm.receive_json_from(timeout=3)
                if msg.get("type") == "state":
                    state_msg = msg
                    break
            assert state_msg is not None
            assert state_msg["state"]["card"]["is_ai_generated"] is True
            await comm.disconnect()
            delete_game(room.code)

        async_to_sync(_run)()

        if shutil.which("node"):
            resp = client.get(reverse("gamerooms:smartn:play", kwargs={"code": room.code}) + "?name=Host")
            assert resp.status_code == 200
            for s in re.findall(r"<script[^>]*>(.*?)</script>", resp.content.decode("utf-8"), flags=re.S):
                if not s.strip():
                    continue
                with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as tf:
                    tf.write(s)
                    tf_path = tf.name
                proc = subprocess.run(["node", "--check", tf_path], capture_output=True, text=True)
                assert proc.returncode == 0, f"JS syntax error in smartn/game.html: {proc.stderr}"

    def test_smartn_ai_clarify_capsule_zero_spoiler_and_ws(self, db, client, monkeypatch):
        from smartn.game_state import ai_clarify_capsule

        code = "SMCLAR1"
        state = create_game(code)
        state, host, _ = add_player(state, "Alice", is_admin=True)
        state, bob, _ = add_player(state, "Bob")
        update_settings(code, {"ai_cards": True})
        monkeypatch.setattr("smartn.game_state.generate_smartn_ai_card", lambda **kwargs: self._sample_ai_card("C"))
        start_game(code)

        # Unrevealed capsule MUST be rejected during playing (Zero-Spoiler!)
        ok_unrev, msg_unrev, _ = ai_clarify_capsule(code, 2, "Spoiler attempt?")
        assert ok_unrev is False
        assert "revealed" in msg_unrev.lower()

        # Reveal slot 1 via active player
        cur = get_game(code)
        active_pid = cur["current_player_id"]
        pick_capsule(code, active_pid, 1, prediction="yes")

        monkeypatch.setattr(
            "smartn.game_state.clarify_smartn_capsule_with_ai",
            lambda **kwargs: {
                "headline": "Confirmed launched in the 1970s.",
                "explanation": "This mission lifted off before 2000, matching the prompt.",
                "verdict_note": "Keep the +1 point outcome.",
                "confidence": "high",
                "model": "qwen4:35b",
            },
        )
        ok_rev, headline, _ = ai_clarify_capsule(code, 1, "Exact launch decade?")
        assert ok_rev is True
        assert "1970s" in headline
        view = get_sanitized_player_view(get_game(code), viewer_id=bob["id"])
        assert len(view["ai_clarifications"]) == 1
        assert view["ai_clarifications"][0]["slot"] == 1

        # WebSocket round-trip for ai_clarify_capsule + template HTML assertions
        room = Room.objects.create(title="SmartN Clarify WS", game_type="smartn", language="en")

        async def _run():
            comm = WebsocketCommunicator(application, f"/ws/smartn/{room.code}/")
            assert (await comm.connect())[0]
            await comm.send_json_to({"action": "join", "name": "Host", "is_admin": True})
            await comm.receive_json_from(timeout=3)

            await comm.send_json_to({"action": "start_game"})
            s = await comm.receive_json_from(timeout=3)
            while s.get("type") != "state":
                s = await comm.receive_json_from(timeout=3)

            await comm.send_json_to({"action": "pick_capsule", "slot": 1, "prediction": "yes"})
            p_res = await comm.receive_json_from(timeout=3)
            while p_res.get("type") != "state":
                p_res = await comm.receive_json_from(timeout=3)

            await comm.send_json_to({"action": "ai_clarify_capsule", "slot": 1, "question": "Explain why?"})
            c_res = await comm.receive_json_from(timeout=3)
            while c_res.get("type") != "state":
                c_res = await comm.receive_json_from(timeout=3)
            assert len(c_res["state"]["ai_clarifications"]) == 1
            assert c_res["state"]["ai_clarifications"][0]["host_question"] == "Explain why?"
            await comm.disconnect()

        async_to_sync(_run)()
        resp = client.get(reverse("gamerooms:smartn:play", kwargs={"code": room.code}) + "?name=Host")
        assert resp.status_code == 200
        html = resp.content.decode("utf-8")
        assert "submitOverrideClarify(" in html
        assert 'id="smartn-clarifications-box"' in html
        delete_game(code)
        delete_game(room.code)


@pytest.mark.django_db
def test_smartn_multi_pack_selection_and_ui(client):
    from smartn.game_state import (
        _deal_next_card,
        add_player,
        create_game,
        delete_game,
        get_sanitized_player_view,
        update_settings,
    )
    from smartn.questions import get_deck

    deck = get_deck(pack_filter=["geo", "historia"])
    assert deck
    assert {c["pack"] for c in deck}.issubset({"geo", "historia"})
    assert "geo" in {c["pack"] for c in deck}
    assert "historia" in {c["pack"] for c in deck}

    code = "SNMULTI1"
    delete_game(code)
    state = create_game(code, host_name="Alice")
    add_player(code, name="Alice", is_admin=True)
    ok, _, state = update_settings(code, {"packs": ["historia", "luonto"]})
    assert ok is True
    assert state["settings"]["packs"] == ["historia", "luonto"]
    assert state["settings"]["pack"] == "mix"

    dealt = _deal_next_card(state)
    assert dealt is not None
    assert dealt["pack"] in ("historia", "luonto")

    # Legacy single pack compatibility
    ok, _, state = update_settings(code, {"pack": "sciencefi"})
    assert ok is True
    assert state["settings"]["packs"] == ["sciencefi"]
    view = get_sanitized_player_view(state)
    assert view["settings"]["packs"] == ["sciencefi"]

    room = Room.objects.create(title="SmartN MultiPack", game_type="smartn")
    html = client.get(reverse("gamerooms:smartn:play", kwargs={"code": room.code}) + "?name=Host").content.decode()
    assert 'name="cfg-packs"' in html
    assert "selectSmartnPackPreset('fi')" in html
    delete_game(code)
    delete_game(room.code)


def test_smartn_deck_i18n_normalization_and_validator(tmp_path, monkeypatch):
    """Verify deck_i18n locale normalization, partial fallback, and SmartN translator chunk validation."""
    import json

    from django.conf import settings

    from scripts.translate_smartn_decks import ALL_ORDERED_LANGS, validate_chunk
    from smartn import deck_i18n

    assert len(ALL_ORDERED_LANGS) == 64
    assert set(ALL_ORDERED_LANGS) == {c for c, _ in settings.LANGUAGES if c != "en"}

    (tmp_path / "pt.json").write_text(
        json.dumps(
            {
                "sn_test_1": {
                    "prompt": "Pergunta PT",
                    "items": {"1": {"label": "Um", "value": "Sim", "explanation": ""}},
                }
            }
        ),
        encoding="utf-8",
    )
    (tmp_path / "zh-cn.json").write_text(json.dumps({"sn_test_1": {"prompt": "中文题"}}), encoding="utf-8")
    (tmp_path / "it-or.json").write_text(json.dumps({"sn_test_1": {"prompt": "Dimanda"}}), encoding="utf-8")

    monkeypatch.setattr(deck_i18n, "_I18N_DIR", tmp_path)
    deck_i18n.clear_caches()
    try:
        card = {
            "id": "sn_test_1",
            "prompt": "EN Prompt",
            "items": [
                {"slot": 1, "label": "One", "value": "Yes", "explanation": "EN expl"},
                {"slot": 2, "label": "Two", "value": "No", "explanation": "EN expl 2"},
            ],
        }
        loc_pt = deck_i18n.localize_card(card, "pt-br")
        assert loc_pt["prompt"] == "Pergunta PT"
        assert loc_pt["items"][0]["label"] == "Um"
        assert loc_pt["items"][0]["explanation"] == "EN expl"
        assert loc_pt["items"][1]["label"] == "Two"

        assert deck_i18n.localize_card(card, "zh_CN")["prompt"] == "中文题"
        assert deck_i18n.localize_card(card, "it_OR")["prompt"] == "Dimanda"
    finally:
        deck_i18n.clear_caches()

    # Validate both dict-keyed and list-of-slot outputs plus numeric/bool value coercion
    sample_chunk = [
        {
            "id": "c_dict",
            "items": [{"slot": 1, "label": "A", "value": "1999", "explanation": "Year"}],
        },
        {
            "id": "c_list",
            "items": [{"slot": 1, "label": "B", "value": "Yes", "explanation": ""}],
        },
    ]
    llm_res = {
        "c_dict": {
            "prompt": "Pergunta",
            "items": {"1": {"label": "A pt", "value": 1999, "explanation": ""}},
        },
        "c_list": {
            "prompt": "Pergunta 2",
            "items": [{"slot": 1, "label": "B pt", "value": True}],
        },
    }
    valid = validate_chunk(llm_res, sample_chunk)
    assert set(valid.keys()) == {"c_dict", "c_list"}
    assert valid["c_dict"]["items"]["1"]["value"] == "1999"
    assert valid["c_dict"]["items"]["1"]["explanation"] == "Year"
    assert valid["c_list"]["items"]["1"]["value"] == "Yes"
