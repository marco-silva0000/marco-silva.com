import pytest
from django.test import Client
from django.urls import reverse

from gamerooms.models import Room


@pytest.fixture
def client():
    return Client()


@pytest.fixture
def room(db):
    return Room.objects.create(title="Test Room", code="TESTROOM")


@pytest.fixture
def locked_room(db):
    return Room.objects.create(title="Locked Room", code="LOCKROOM", password="secret")


class TestRoomList:
    def test_returns_200(self, client, db):
        resp = client.get(reverse("gamerooms:room-list"))
        assert resp.status_code == 200

    def test_shows_rooms(self, client, room):
        resp = client.get(reverse("gamerooms:room-list"))
        assert room.title in resp.content.decode()

    def test_shows_create_link(self, client, db):
        resp = client.get(reverse("gamerooms:room-list"))
        html = resp.content.decode()
        assert "create room" in html
        # Guard Playwright strict-mode locator: only one element should match "create room"
        assert html.lower().count("create room") == 1

    def test_shows_pictionary_link(self, client, db):
        resp = client.get(reverse("gamerooms:room-list"))
        assert "pictionary" in resp.content.decode()


class TestPictionary:
    def test_page_returns_200(self, client, db):
        resp = client.get("/games/pictionary/")
        assert resp.status_code == 200

    def test_word_returns_200(self, client, db):
        resp = client.get("/games/pictionary/word/?d=easy&cat=noun&mode=word")
        assert resp.status_code == 200
        assert len(resp.content.decode()) > 0

    def test_sentence_mode(self, client, db):
        resp = client.get("/games/pictionary/word/?mode=sentence")
        assert resp.status_code == 200


class TestRoomCreate:
    def test_get_returns_200(self, client, db):
        resp = client.get(reverse("gamerooms:room-create"))
        assert resp.status_code == 200
        assert "captcha" in resp.content.decode().lower() or "+" in resp.content.decode()

    def test_create_with_correct_captcha(self, client, db):
        resp = client.post(
            reverse("gamerooms:room-create"),
            {"title": "My Room", "password": "", "captcha_answer": "15", "captcha_expected": "15"},
        )
        assert resp.status_code == 302
        assert Room.objects.filter(title="My Room").exists()

    def test_create_with_wrong_captcha(self, client, db):
        resp = client.post(
            reverse("gamerooms:room-create"),
            {"title": "My Room", "password": "", "captcha_answer": "99", "captcha_expected": "15"},
        )
        assert resp.status_code == 200
        assert "wrong captcha" in resp.content.decode()
        assert not Room.objects.filter(title="My Room").exists()

    def test_create_without_title(self, client, db):
        resp = client.post(
            reverse("gamerooms:room-create"),
            {"title": "", "captcha_answer": "15", "captcha_expected": "15"},
        )
        assert resp.status_code == 200
        assert "title is required" in resp.content.decode()


class TestRoomJoin:
    def test_open_room_asks_for_name(self, client, room):
        resp = client.get(reverse("gamerooms:room-join", args=[room.code]))
        assert resp.status_code == 200
        assert "your name" in resp.content.decode()

    def test_locked_room_asks_for_password(self, client, locked_room):
        resp = client.get(reverse("gamerooms:room-join", args=[locked_room.code]))
        assert resp.status_code == 200
        assert "password" in resp.content.decode()

    def test_locked_room_wrong_password(self, client, locked_room):
        resp = client.post(reverse("gamerooms:room-join", args=[locked_room.code]), {"password": "wrong"})
        assert "wrong password" in resp.content.decode()

    def test_join_with_name_redirects_to_game(self, client, room):
        resp = client.post(reverse("gamerooms:room-join", args=[room.code]), {"name": "Marco"})
        assert resp.status_code == 302
        assert "emojinary" in resp.url

    def test_nonexistent_room_404(self, client, db):
        resp = client.get(reverse("gamerooms:room-join", args=["NOPE1234"]))
        assert resp.status_code == 404


class TestRoomModel:
    def test_auto_generates_code(self, db):
        room = Room.objects.create(title="Auto Code")
        assert len(room.code) == 8

    def test_has_password(self, db):
        room = Room.objects.create(title="Open")
        assert not room.has_password
        room2 = Room.objects.create(title="Locked", password="abc")
        assert room2.has_password


class TestGameroomsI18n:
    """Verify localization across all 9 supported languages on the game rooms pages."""

    @pytest.mark.parametrize(
        "lang,expected_title",
        [
            ("en", "Game Rooms"),
            ("pt", "Salas de Jogos"),
            ("it", "Sale Giochi"),
            ("es", "Salas de Juegos"),
            ("fr", "Salons de Jeux"),
            ("el", "Αίθουσες Παιχνιδιών"),
            ("ru", "Игровые комнаты"),
            ("hi", "गेम रूम"),
            ("kn", "ಆಟದ ಕೊಠಡಿಗಳು"),
        ],
    )
    def test_room_list_multilingual_titles(self, client, db, lang, expected_title):
        client.cookies["django_language"] = lang
        resp = client.get(reverse("gamerooms:room-list"))
        assert resp.status_code == 200
        content = resp.content.decode("utf-8")
        assert expected_title in content

    @pytest.mark.parametrize(
        "lang,expected_hub_title",
        [
            ("en", "Active Lupus Rooms"),
            ("pt", "Salas Ativas de Lupus"),
            ("it", "Stanze Lupus Attive"),
            ("es", "Salas Activas de Lupus"),
            ("fr", "Salons Lupus Actifs"),
            ("el", "Ενεργές Αίθουσες Lupus"),
            ("ru", "Активные комнаты Lupus"),
            ("hi", "सक्रिय लुपस कमरे"),
            ("kn", "ಸಕ್ರಿಯ ಲೂಪಸ್ ಕೊಠಡಿಗಳು"),
        ],
    )
    def test_lupus_hub_multilingual(self, client, db, lang, expected_hub_title):
        client.cookies["django_language"] = lang
        resp = client.get(reverse("gamerooms:lupus:hub"))
        assert resp.status_code == 200
        content = resp.content.decode("utf-8")
        assert expected_hub_title in content

    @pytest.mark.parametrize(
        "lang,expected_create_title",
        [
            ("en", "Create Lupus / Werewolf Room"),
            ("pt", "Criar Sala de Lupus / Lobisomem"),
            ("it", "Crea Stanza Lupus / Licantropo"),
            ("es", "Crear Sala de Lupus / Hombre Lobo"),
            ("fr", "Créer un Salon Lupus / Loup-Garou"),
            ("el", "Δημιουργία Αίθουσας Lupus / Λυκάνθρωπου"),
            ("ru", "Создать комнату Lupus / Оборотни"),
            ("hi", "लुपस / वेयरवोल्फ कमरा बनाएं"),
            ("kn", "ಲೂಪಸ್ / ತೋಳಮಾನವ ಕೊಠಡಿ ರಚಿಸಿ"),
        ],
    )
    def test_lupus_create_multilingual(self, client, db, lang, expected_create_title):
        client.cookies["django_language"] = lang
        resp = client.get(reverse("gamerooms:lupus:create"))
        assert resp.status_code == 200
        content = resp.content.decode("utf-8")
        assert expected_create_title in content

    def test_room_create_error_localized_pt(self, client, db):
        client.cookies["django_language"] = "pt"
        resp = client.post(
            reverse("gamerooms:room-create"),
            {"title": "Sala", "password": "", "captcha_answer": "99", "captcha_expected": "15"},
        )
        assert resp.status_code == 200
        content = resp.content.decode("utf-8")
        assert "captcha incorreto" in content


class TestSiteWideI18n:
    """Verify site-wide template internationalization and tooling."""

    @pytest.mark.parametrize(
        "lang,expected_phrase",
        [
            ("en", "I code, take pics and many other things"),
            ("pt", "Eu programo, tiro fotos e muitas outras coisas"),
            ("es", "Programo, saco fotos y muchas otras cosas"),
            ("fr", "Je code, je prends des photos et bien plus encore"),
            ("it", "Sviluppo software, scatto foto e molto altro"),
        ],
    )
    def test_homepage_multilingual(self, client, db, lang, expected_phrase):
        client.cookies["django_language"] = lang
        resp = client.get("/")
        assert resp.status_code == 200
        content = resp.content.decode("utf-8")
        assert expected_phrase in content

    @pytest.mark.parametrize(
        "lang,expected_phrase",
        [
            ("en", "Hobbies"),
            ("pt", "Passatempos"),
            ("es", "Aficiones"),
            ("fr", "Loisirs"),
            ("it", "Hobby"),
            ("ar", "الهوايات"),
            ("fa", "سرگرمی‌ها"),
            ("ur", "مشاغل"),
        ],
    )
    def test_cv_multilingual(self, client, db, lang, expected_phrase):
        client.cookies["django_language"] = lang
        resp = client.get("/cv")
        assert resp.status_code == 200
        content = resp.content.decode("utf-8")
        assert expected_phrase in content

    @pytest.mark.parametrize(
        "lang,expected_dir",
        [
            ("en", "ltr"),
            ("pt", "ltr"),
            ("es", "ltr"),
            ("fr", "ltr"),
            ("it", "ltr"),
            ("el", "ltr"),
            ("ru", "ltr"),
            ("hi", "ltr"),
            ("kn", "ltr"),
            ("ar", "rtl"),
            ("fa", "rtl"),
            ("ur", "rtl"),
        ],
    )
    def test_bidi_directionality(self, client, db, lang, expected_dir):
        """Test root html tag dir attribute respects Django LANGUAGE_BIDI."""
        client.cookies["django_language"] = lang
        for path in ["/", "/cv", "/games/lupus/"]:
            resp = client.get(path)
            assert resp.status_code == 200
            content = resp.content.decode("utf-8")
            assert f'dir="{expected_dir}"' in content
            assert f'lang="{lang}"' in content

    def test_lupus_rtl_translations(self):
        """Test Lupus translation dictionaries for Arabic, Persian, and Urdu."""
        from lupus.translations import (
            get_localized_faction,
            get_localized_phase,
            get_localized_status,
            get_localized_ui_strings,
        )

        # Arabic
        assert get_localized_status("alive", "ar") == "حي"
        assert get_localized_faction("wolves", "ar") == "المستذئبون / المافيا"
        assert get_localized_phase("night", "ar") == "الليل"
        ar_ui = get_localized_ui_strings("ar")
        assert ar_ui["chat_title"] == "رسالة خاصة إلى راوي اللعبة"

        # Persian / Farsi
        assert get_localized_status("alive", "fa") == "زنده"
        assert get_localized_faction("town", "fa") == "اهالی روستا / شهر"
        assert get_localized_phase("day", "fa") == "روز"
        fa_ui = get_localized_ui_strings("fa")
        assert fa_ui["chat_title"] == "پیام خصوصی به مدیر بازی"

        # Urdu
        assert get_localized_status("alive", "ur") == "زندہ"
        assert get_localized_faction("neutral", "ur") == "غیر جانبدار"
        assert get_localized_phase("lobby", "ur") == "انتظار گاہ"
        ur_ui = get_localized_ui_strings("ur")
        assert ur_ui["chat_title"] == "گیم ماسٹر کو براہ راست پیغام"

    def test_pictionary_multilingual(self, client, db):
        client.cookies["django_language"] = "pt"
        resp = client.get(reverse("gamerooms:pictionary"))
        assert resp.status_code == 200
        content = resp.content.decode("utf-8")
        assert "escolha as opções, clique no botão e desenhe!" in content
        assert "dificuldade" in content

    def test_translations_tool_discovery_and_export(self, tmp_path):
        import argparse

        from scripts.translations_tool import cmd_export_csv, extract_translatable_strings

        extracted = extract_translatable_strings()
        assert len(extracted) >= 300
        assert "I code, take pics and many other things" in extracted
        assert "Hobbies" in extracted

        out_csv = tmp_path / "test_export.csv"
        args = argparse.Namespace(lang="pt", output=str(out_csv), untranslated_only=False)
        cmd_export_csv(args)
        assert out_csv.exists()
        csv_text = out_csv.read_text(encoding="utf-8-sig")
        assert "msgid,context,en,pt" in csv_text
        assert "Eu programo, tiro fotos e muitas outras coisas" in csv_text

    def test_oritano_locale_activation(self, client, db):
        from django.utils import translation

        info = translation.get_language_info("it-or")
        assert info["name"] == "Oritano"
        assert info["name_local"] == "Oritanu"
        try:
            translation.activate("it-or")
            assert translation.get_language() == "it-or"
        finally:
            translation.deactivate()

        client.cookies["django_language"] = "it-or"
        resp = client.get("/")
        assert resp.status_code == 200
        html = resp.content.decode("utf-8")
        assert "it-or" in html
        assert "Oritano" in html


class TestRoomLanguageAndImpostorRouting:
    def test_language_support_classification(self):
        from gamerooms.language_support import get_game_language_support

        # English & Wiktionary-covered languages get Full Content + UI for Impostor/Emojinary
        pt_imp = get_game_language_support("impostor", "pt")
        assert pt_imp["content_supported"] is True
        assert pt_imp["mode"] == "full_content"
        assert pt_imp["entry_count"] >= 2000

        el_emoji = get_game_language_support("emojinary", "el")
        assert el_emoji["content_supported"] is True
        assert el_emoji["mode"] == "full_content"

        # Serbian lacks bulk Wiktionary word entries -> UI Only with English fallback words
        sr_imp = get_game_language_support("impostor", "sr")
        assert sr_imp["content_supported"] is False
        assert sr_imp["mode"] == "ui_only"

        # Lupus full content vs UI-only
        assert get_game_language_support("lupus", "pt")["mode"] == "full_content"
        assert get_game_language_support("lupus", "fi")["mode"] == "ui_only"

        # Oritano (Northern Salentino dialect) normalization & full content support
        from gamerooms.language_support import normalize_language_code

        assert normalize_language_code("oritano") == "it-or"
        assert normalize_language_code("it_OR") == "it-or"
        for gtype in ("lupus", "impostor", "emojinary", "codenames"):
            sup = get_game_language_support(gtype, "it-or")
            assert sup["content_supported"] is True
            assert sup["mode"] == "full_content"
            assert sup["ui_supported"] is True

    def test_create_impostor_room_with_language(self, client, db):
        resp = client.post(
            reverse("gamerooms:room-create"),
            {
                "title": "Lisbon Secret Agents",
                "password": "",
                "game_type": "impostor",
                "language": "pt",
                "captcha_answer": "9",
                "captcha_expected": "9",
            },
        )
        assert resp.status_code == 302
        room = Room.objects.get(title="Lisbon Secret Agents")
        assert room.game_type == "impostor"
        assert room.language == "pt"

        # Joining with player name routes directly into impostor clean play URL
        join_resp = client.post(
            reverse("gamerooms:room-join", args=[room.code]),
            {"name": "Marco"},
        )
        assert join_resp.status_code == 302
        assert f"/games/impostor/{room.code}/play/" in join_resp["Location"]
        assert "name=Marco" in join_resp["Location"]

    def test_room_list_shows_impostor_card_and_language_badge(self, client, db):
        Room.objects.create(title="Athens Undercover", code="ATHENS01", game_type="impostor", language="el")
        resp = client.get(reverse("gamerooms:room-list"))
        assert resp.status_code == 200
        html = resp.content.decode()
        assert "Word Impostor" in html
        assert "Athens Undercover" in html
        assert "Greek" in html or "🇬🇷" in html

    def test_room_list_shows_rankit_and_smartn_cards_and_badges(self, client, db):
        Room.objects.create(title="Coop Spectrum", code="RANKIT01", game_type="rankit", language="en")
        Room.objects.create(title="Trivia Wheel Night", code="SMARTN01", game_type="smartn", language="pt")
        resp = client.get(reverse("gamerooms:room-list"))
        assert resp.status_code == 200
        html = resp.content.decode()
        assert "Rank It!" in html
        assert "ito" in html
        assert "SmartN" in html
        assert "game=rankit" in html
        assert "game=smartn" in html
        assert "Coop Spectrum" in html
        assert "Trivia Wheel Night" in html
        assert "🔢 Rank It!" in html
        assert "💡 SmartN" in html

    def test_translation_optimizer_prefill_and_compact_batching(self, tmp_path):
        from scripts.translate_chunks_agy import (
            DEFAULT_EFFORT,
            DEFAULT_MODEL,
            FALLBACK_MODELS,
            TIER_CORE_LANGS,
            build_multi_lang_prompt,
            build_translation_prompt,
            get_clean_language_name,
            is_untranslated,
        )
        from scripts.translations_tool import prefill_catalogs_locally

        assert DEFAULT_MODEL == "gemini-3.8-flash-low"
        assert DEFAULT_EFFORT == "low"
        assert TIER_CORE_LANGS[0] == "it-or"
        assert "Oria" in get_clean_language_name("it-or")
        assert not any(
            bad in model for model in FALLBACK_MODELS for bad in ("claude-", "gpt-oss", "gemini-4-argon-high")
        )

        items = [
            {"id": 1, "en": "Create Room", "context": "templates/gamerooms/room_list.html"},
            {"id": 2, "en": "Join Game", "context": "templates/gamerooms/room_list.html"},
        ]
        single_prompt = build_translation_prompt(items, "fr", "French")
        multi_prompt = build_multi_lang_prompt(items, [("fr", "French"), ("de", "German")])
        assert "templates/gamerooms/room_list.html" not in single_prompt
        assert "templates/gamerooms/room_list.html" not in multi_prompt
        assert '{"1":"Create Room","2":"Join Game"}' in single_prompt
        assert '{"1":"Create Room","2":"Join Game"}' in multi_prompt

        assert is_untranslated("🧩 Codenames", "🧩 Codenames", "de") is False
        assert is_untranslated("Lobby", "Lobby", "it", cognates={"it": {"Lobby"}}) is False
        assert is_untranslated("Lobby", "Lobby", "it", cognates={}) is True

        catalogs = {
            "fr": {
                "Lobby": "Salon",
                "Custom Lobby": "Salon personnalisé",
                "+ Custom Lobby": "",
                "+ Create Room": "",
                "password": "",
                "🧩 Codenames": "",
                "⏳ Lobby": "",
            }
        }
        extracted = {msgid: ["templates/gamerooms/room_list.html"] for msgid in catalogs["fr"]}
        stats = prefill_catalogs_locally(
            catalogs,
            extracted,
            cleanup_placeholders=True,
            master_csv_path=tmp_path / "missing_master.csv",
            cognates_path=tmp_path / "cognates.json",
        )
        assert isinstance(stats, dict)
        assert catalogs["fr"]["+ Custom Lobby"] == "+ Salon personnalisé"
        assert catalogs["fr"]["+ Create Room"].startswith("+ ")
        assert catalogs["fr"]["password"] != ""
        assert catalogs["fr"]["🧩 Codenames"] == "🧩 Codenames"
        assert catalogs["fr"]["⏳ Lobby"] == "⏳ Salon"


class TestGamePromptModelAndSeeding:
    def test_seed_command_and_model_fields(self, db):
        from django.core.management import call_command

        from gamerooms.models import GamePrompt

        call_command("seed_prompt_deck")
        assert GamePrompt.objects.filter(status=GamePrompt.STATUS_APPROVED).count() > 0
        smartn_qs = GamePrompt.objects.filter(source=GamePrompt.SOURCE_SMARTN, game_type="dontsay")
        assert smartn_qs.count() >= 80
        assert smartn_qs.filter(difficulty__in=["hard", "very_hard"]).exists()
        assert any(bool(p.invalid_answers) for p in smartn_qs[:50])

        prompt = GamePrompt.objects.first()
        assert prompt.cardinality_bracket in (
            GamePrompt.CARDINALITY_BROAD,
            GamePrompt.CARDINALITY_MEDIUM,
            GamePrompt.CARDINALITY_TIGHT,
            GamePrompt.CARDINALITY_NARROW,
        )

        d_en = prompt.to_dict(language="en")
        assert d_en["id"] == prompt.prompt_id
        assert d_en["display_text"] == prompt.text

        if "pt" in prompt.translations:
            d_pt = prompt.to_dict(language="pt")
            assert d_pt["display_text"] == prompt.translations["pt"]

        # Usage recording
        prev_used = prompt.times_used
        prompt.record_usage()
        prompt.refresh_from_db()
        assert prompt.times_used == prev_used + 1
        assert prompt.last_used_at is not None

    def test_create_user_prompt_suggestion(self, db):
        from gamerooms.models import GamePrompt, create_user_prompt_suggestion

        # Too short prompt fails
        ok, msg, obj = create_user_prompt_suggestion("abc")
        assert ok is False
        assert obj is None

        # Valid suggestion succeeds and is pending review
        ok, msg, obj = create_user_prompt_suggestion(
            text="Name a movie that features a talking animal",
            domain="media",
            game_type="dontsay",
            sample_answers=["Babe", "Stuart Little", "Paddington"],
            submitter_name="PlayerOne",
            submitter_room="ABCD1234",
        )
        assert ok is True
        assert obj is not None
        assert obj.status == GamePrompt.STATUS_PENDING
        assert obj.source == GamePrompt.SOURCE_USER
        assert "Babe" in obj.sample_answers
        assert obj.submitter_name == "PlayerOne"


class TestPromptDeckVarietyEngine:
    def test_db_selection_and_variety_sprinkling(self, db):
        from gamerooms.models import GamePrompt
        from gamerooms.prompt_engine.generator import get_next_prompt

        # Create two prompts: one heavily used, one fresh
        p_frequent = GamePrompt.objects.create(
            prompt_id="test_geo_frequent",
            text="Frequent European country",
            domain="geo",
            cardinality_bracket="broad",
            estimated_cardinality=25,
            status=GamePrompt.STATUS_APPROVED,
            source=GamePrompt.SOURCE_CURATED,
            times_used=50,
        )
        p_rare = GamePrompt.objects.create(
            prompt_id="test_geo_rare",
            text="Rare European country question",
            domain="geo",
            cardinality_bracket="broad",
            estimated_cardinality=25,
            status=GamePrompt.STATUS_APPROVED,
            source=GamePrompt.SOURCE_CURATED,
            times_used=0,
        )

        # get_next_prompt should select the least used prompt for maximum variety
        picked = get_next_prompt(pack="geo", round_num=1, pacing_mode="funnel")
        assert picked["id"] == p_rare.prompt_id

        p_rare.refresh_from_db()
        assert p_rare.times_used == 1

        # Test room used_ids exclusion: when p_rare is used, it should not repeat
        picked_2 = get_next_prompt(
            pack="geo",
            used_ids={p_rare.prompt_id},
            round_num=1,
            pacing_mode="funnel",
        )
        assert picked_2["id"] == p_frequent.prompt_id

    def test_db_selection_ignores_rankit_and_ramps_difficulty(self, db):
        from gamerooms.models import GamePrompt
        from gamerooms.prompt_engine.generator import get_next_prompt

        # A zero-usage Rank It prompt in the same domain must never be dealt to Don't Say
        GamePrompt.objects.create(
            prompt_id="rankit_scale_leak_test",
            text="Spiciest peppers 1 to 100",
            game_type="rankit",
            domain="food",
            cardinality_bracket="broad",
            estimated_cardinality=100,
            difficulty=GamePrompt.DIFFICULTY_EASY,
            status=GamePrompt.STATUS_APPROVED,
            times_used=0,
        )
        GamePrompt.objects.create(
            prompt_id="ds_food_easy_early",
            text="Common pizza toppings",
            game_type="dontsay",
            domain="food",
            cardinality_bracket="broad",
            estimated_cardinality=30,
            difficulty=GamePrompt.DIFFICULTY_EASY,
            status=GamePrompt.STATUS_APPROVED,
            times_used=1,
        )
        GamePrompt.objects.create(
            prompt_id="ds_food_hard_late",
            text="Mother sauces of French cuisine",
            game_type="dontsay",
            domain="food",
            cardinality_bracket="narrow",
            estimated_cardinality=5,
            difficulty=GamePrompt.DIFFICULTY_HARD,
            invalid_answers=[{"answer": "Béarnaise", "reason": "Derived daughter sauce, not a Mother Sauce"}],
            status=GamePrompt.STATUS_APPROVED,
            times_used=1,
        )

        early = get_next_prompt(pack="food", round_num=1, pacing_mode="funnel")
        assert early["id"] == "ds_food_easy_early"
        assert early["difficulty"] == "easy"

        late = get_next_prompt(pack="food", round_num=8, pacing_mode="funnel")
        assert late["id"] == "ds_food_hard_late"
        assert late["difficulty"] == "hard"
        assert late["invalid_answers"][0]["answer"] == "Béarnaise"


class TestGamePromptAdmin:
    def test_admin_curation_actions(self, db):
        from django.contrib.admin.sites import site
        from django.test import RequestFactory

        from gamerooms.admin import GamePromptAdmin
        from gamerooms.models import GamePrompt

        p = GamePrompt.objects.create(
            prompt_id="user_test_admin",
            text="User suggested challenge prompt",
            status=GamePrompt.STATUS_PENDING,
            source=GamePrompt.SOURCE_USER,
            times_used=5,
        )

        admin = GamePromptAdmin(GamePrompt, site)
        rf = RequestFactory()
        req = rf.get("/admin/gamerooms/gameprompt/")
        from django.contrib.messages.storage.fallback import FallbackStorage

        setattr(req, "session", {})
        setattr(req, "_messages", FallbackStorage(req))

        # 1. Approve prompt into active rotation
        admin.approve_prompts(req, GamePrompt.objects.filter(pk=p.pk))
        p.refresh_from_db()
        assert p.status == GamePrompt.STATUS_APPROVED
        assert p.is_active is True

        # 2. Reset usage statistics
        admin.reset_usage_statistics(req, GamePrompt.objects.filter(pk=p.pk))
        p.refresh_from_db()
        assert p.times_used == 0
        assert p.last_used_at is None

        # 3. Reject prompt
        admin.reject_prompts(req, GamePrompt.objects.filter(pk=p.pk))
        p.refresh_from_db()
        assert p.status == GamePrompt.STATUS_REJECTED
        assert p.is_active is False


class TestSuggestPromptAPI:
    def test_suggest_prompt_endpoint(self, client, db):
        from gamerooms.models import GamePrompt

        url = reverse("gamerooms:suggest-prompt")

        # Invalid short text returns 400
        resp = client.post(url, {"text": "hi"}, content_type="application/json")
        assert resp.status_code == 400
        data = resp.json()
        assert data["success"] is False

        # Valid payload returns 200 and creates pending prompt
        resp = client.post(
            url,
            {
                "text": "Name a vegetable that is naturally purple",
                "domain": "food",
                "sample_answers": "Eggplant, Red Cabbage, Purple Carrot",
                "submitter_name": "GourmetChef",
                "room_code": "FOOD99",
            },
            content_type="application/json",
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["success"] is True
        assert "prompt_id" in data

        created = GamePrompt.objects.get(prompt_id=data["prompt_id"])
        assert created.status == GamePrompt.STATUS_PENDING
        assert created.domain == "food"
        assert created.submitter_name == "GourmetChef"
        assert "Eggplant" in created.sample_answers


class TestQuestionHeatEngine:
    def test_exponential_decay_and_weight_floor(self):
        from datetime import timedelta

        from django.utils import timezone

        from gamerooms.question_heat import MIN_WEIGHT, effective_heat, heat_weight

        now = timezone.now()
        # 14-day half-life halves heat cleanly after 14 days
        assert effective_heat(8.0, now - timedelta(days=14), now=now) == pytest.approx(4.0, rel=1e-3)
        assert effective_heat(8.0, now - timedelta(days=28), now=now) == pytest.approx(2.0, rel=1e-3)
        assert effective_heat(0.0, now, now=now) == 0.0

        # Cold items have weight 1.0; hot items drop monotonically above floor
        assert heat_weight(0.0) == pytest.approx(1.0)
        assert heat_weight(1.0) < heat_weight(0.0)
        assert heat_weight(10.0) >= MIN_WEIGHT
        assert heat_weight(1000.0) == MIN_WEIGHT

    def test_pick_weighted_question_prefers_cold_items_and_records_usage(self, db):
        from collections import Counter

        from django.utils import timezone

        from gamerooms.models import QuestionUsage
        from gamerooms.question_heat import pick_weighted_question

        now = timezone.now()
        QuestionUsage.objects.create(
            game_type="smartn",
            question_id="q_hot",
            times_used=20,
            heat=20.0,
            last_used_at=now,
        )

        candidates = [{"id": "q_hot"}, {"id": "q_cold"}]
        picks = Counter(
            pick_weighted_question("smartn", candidates, lambda q: q["id"], record=False)["id"] for _ in range(300)
        )
        assert picks["q_cold"] > picks["q_hot"] * 5

        chosen = pick_weighted_question("smartn", [{"id": "q_recorded"}], lambda q: q["id"], record=True)
        assert chosen["id"] == "q_recorded"
        rec = QuestionUsage.objects.get(game_type="smartn", question_id="q_recorded")
        assert rec.times_used == 1
        assert rec.heat == pytest.approx(1.0)
        assert rec.last_used_at is not None


class TestQuestionFeedbackSecurityAndAdmin:
    def test_feedback_validation_sanitization_rate_limit_and_zero_pii(self, client, db):
        from django.contrib.messages.storage.fallback import FallbackStorage
        from django.core.cache import cache
        from django.test import Client, RequestFactory

        from gamerooms.admin import QuestionFeedbackAdmin, QuestionUsageAdmin
        from gamerooms.models import QuestionFeedback, QuestionUsage

        cache.clear()
        url = reverse("gamerooms:submit-feedback")

        # 1. CSRF check rejects tokenless POST when CSRF enforcement is enabled
        csrf_client = Client(enforce_csrf_checks=True)
        resp_nocsrf = csrf_client.post(
            url,
            {"game_type": "smartn", "question_id": "sn_geo_001", "reason": "wrong_answer"},
            content_type="application/json",
        )
        assert resp_nocsrf.status_code == 403

        # 2. Allowlisted game_type & reason validation
        resp_bad_game = client.post(
            url,
            {"game_type": "hacked_game", "question_id": "x", "reason": "wrong_answer"},
            content_type="application/json",
        )
        assert resp_bad_game.status_code == 400

        resp_bad_reason = client.post(
            url,
            {"game_type": "smartn", "question_id": "sn_geo_001", "reason": "sql_inject"},
            content_type="application/json",
        )
        assert resp_bad_reason.status_code == 400

        # 3. 'other' requires explanation comment
        resp_other_empty = client.post(
            url,
            {"game_type": "smartn", "question_id": "sn_geo_001", "reason": "other", "comment": ""},
            content_type="application/json",
        )
        assert resp_other_empty.status_code == 400

        # 4. Valid POST strips control chars, ignores status/admin_notes mass-assignment, stores zero PII
        resp_ok = client.post(
            url,
            {
                "game_type": "smartn",
                "question_id": "sn_geo_001",
                "question_snapshot": "<b>Capitals\n\x00of Europe</b>",
                "reason": "typo_translation",
                "comment": "Spelling typo\r\nin label",
                "language": "pt",
                "status": "resolved",
                "admin_notes": "forged",
            },
            content_type="application/json",
        )
        assert resp_ok.status_code == 201
        fb = QuestionFeedback.objects.get(question_id="sn_geo_001")
        assert fb.status == QuestionFeedback.STATUS_OPEN
        assert fb.admin_notes == ""
        assert fb.question_snapshot == "<b>Capitals of Europe</b>"
        assert fb.comment == "Spelling typo in label"
        assert fb.language == "pt"
        field_names = {f.name for f in QuestionFeedback._meta.fields}
        assert not (field_names & {"ip_address", "user_agent", "submitter_name", "email", "session_key"})

        # 5. Duplicate suppression within 120s returns 200 without inserting duplicate row
        resp_dup = client.post(
            url,
            {
                "game_type": "smartn",
                "question_id": "sn_geo_001",
                "question_snapshot": "<b>Capitals of Europe</b>",
                "reason": "typo_translation",
                "comment": "Spelling typo in label",
                "language": "pt",
            },
            content_type="application/json",
        )
        assert resp_dup.status_code == 200
        assert resp_dup.json()["duplicate"] is True
        assert QuestionFeedback.objects.count() == 1

        # 6. Rate limiting (5/min) triggers 429 on 6th attempt
        cache.clear()
        for idx in range(5):
            r = client.post(
                url,
                {"game_type": "rankit", "question_id": f"rk_{idx}", "reason": "great_question"},
                content_type="application/json",
            )
            assert r.status_code == 201
        r_limited = client.post(
            url,
            {"game_type": "rankit", "question_id": "rk_overflow", "reason": "great_question"},
            content_type="application/json",
        )
        assert r_limited.status_code == 429

        # 7. Admin moderation & heat reset actions work cleanly
        rf = RequestFactory()
        req = rf.post("/admin/gamerooms/questionfeedback/")
        setattr(req, "session", {})
        setattr(req, "_messages", FallbackStorage(req))

        fb_admin = QuestionFeedbackAdmin(QuestionFeedback, None)
        fb_admin.mark_reviewed(req, QuestionFeedback.objects.filter(pk=fb.pk))
        fb.refresh_from_db()
        assert fb.status == QuestionFeedback.STATUS_REVIEWED
        fb_admin.mark_resolved(req, QuestionFeedback.objects.filter(pk=fb.pk))
        fb.refresh_from_db()
        assert fb.status == QuestionFeedback.STATUS_RESOLVED

        usage = QuestionUsage.objects.create(game_type="smartn", question_id="sn_geo_001", times_used=5, heat=4.2)
        u_admin = QuestionUsageAdmin(QuestionUsage, None)
        u_admin.reset_heat(req, QuestionUsage.objects.filter(pk=usage.pk))
        usage.refresh_from_db()
        assert usage.times_used == 0
        assert usage.heat == 0.0

        # 8. Privacy policy route renders party game & anonymous feedback notice
        priv_resp = client.get(reverse("privacy-policy"))
        assert priv_resp.status_code == 200
        assert "Anonymous Question Feedback" in priv_resp.content.decode("utf-8")


@pytest.mark.django_db
def test_gamerooms_dontsay_prompt_i18n_override_and_fallback(tmp_path, monkeypatch):
    """External dontsay_i18n catalog overrides GamePrompt.to_dict and static deck fallback cleanly."""
    import json

    from gamerooms import prompt_i18n
    from gamerooms.models import GamePrompt
    from gamerooms.prompt_engine.deck import GOLD_PROMPTS, get_curated_deck
    from gamerooms.prompt_engine.generator import get_next_prompt

    target_id = GOLD_PROMPTS[0]["id"]
    (tmp_path / "nl.json").write_text(
        json.dumps({target_id: "Europees land dat grenst aan minstens 3 andere landen"}),
        encoding="utf-8",
    )
    monkeypatch.setattr(prompt_i18n, "_I18N_DIR", tmp_path)
    prompt_i18n.clear_caches()
    try:
        gp = GamePrompt.objects.create(
            prompt_id=target_id,
            text=GOLD_PROMPTS[0]["text"],
            translations=GOLD_PROMPTS[0].get("translations", {}),
            game_type="dontsay",
            domain=GOLD_PROMPTS[0]["pack"],
            status=GamePrompt.STATUS_APPROVED,
            is_active=True,
        )
        assert gp.to_dict(language="nl")["display_text"] == "Europees land dat grenst aan minstens 3 andere landen"
        assert gp.to_dict(language="en")["display_text"] == GOLD_PROMPTS[0]["text"]

        # Static fallback path when DB rows are absent/excluded
        GamePrompt.objects.all().delete()
        all_other_ids = {p["id"] for p in get_curated_deck("mix") if p["id"] != target_id}
        picked = get_next_prompt(
            pack=GOLD_PROMPTS[0]["pack"],
            language="nl",
            used_ids=all_other_ids,
            allow_generative=False,
        )
        assert picked["id"] == target_id
        assert picked["display_text"] == "Europees land dat grenst aan minstens 3 andere landen"
    finally:
        prompt_i18n.clear_caches()
