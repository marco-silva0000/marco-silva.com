# Changelog

All notable changes to `marco-silva.com` will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).

## [v196] - 2026-12-23

### Removed
- **Decoupled `secops/` from public website**: Migrated the private security & operations dashboard out of `marco-silva.com` into a standalone service so operational visibility remains fully independent of the public web cluster.

## [v195] - 2026-12-23

### Changed
- **Native `cryptography` Cloudflare Access RS256 JWT Verification (`secops/auth.py`)**:
  - Replaced optional `pyjwt` import with direct `cryptography` RS256 verification (zero new dependencies), adding `CF_Authorization` cookie fallback, single forced JWKS refresh on key rotation, and strict `iss`/`aud`/`exp`/`nbf` validation.
  - Added RS256 unit tests using an ephemeral in-test RSA-2048 keypair covering header/cookie verification, invalid audience/issuer/expiry/tampering, and JWKS rotation refresh.

## [v194] - 2026-12-23

### Added
- **Private Security & Operations Dashboard (`secops/`)**:
  - Zero-trust push telemetry app mounted at `/security/` with fail-closed `404` stealth gating (`@superuser_or_404`), optional edge JWT verification (`SECOPS_CF_ACCESS_TEAM_DOMAIN` / `SECOPS_CF_ACCESS_AUD`), strict `no-store`/`noindex`/`default-src 'self'` headers, and stealth conditional navigation link in `templates/base.html`.
  - Internal-only `POST /security/api/ingest/` endpoint enforcing HMAC-SHA256 signature verification, `±120s` replay protection, `2 MiB` body cap, and automatic `404` rejection when public CDN proxy headers (`CF-Connecting-IP`, `CF-Ray`) are present.
  - Models (`TelemetrySnapshot`, `MonitoredNode`, `SecurityAlert`, `DFIROperation`, `ServiceProbe`, `SecurityRisk`, `TopologyNodePosition`), Pydantic v2 validation, atomic deduplicated ingestion, Channels live broadcast (`ws/security/live/` closing unauthorized sockets with `4404`), and Celery retention pruning task (`secops.tasks.prune_old_telemetry`).
  - Self-hosted zero-CDN UI views (`overview`, `nodes`, `alerts`, `dfir`, `runbooks`, `topology`) including an **Interactive Infinite HTML5 Canvas Topology Explorer** with pan/zoom, minimap, `/` search/jump, camera presets, 5 independently togglable layers (`compute`, `network`, `security`, `storage`, `ingress`), pulsing alert halos, drag-to-reposition layout persistence, and click-to-inspect side drawer.
  - Offline RFC 5737 demo seeder (`manage.py seed_secops_demo`), Diátaxis documentation (`secops/README.md`, `secops/AGENTS.md`), and pytest suite covering stealth auth, HMAC/replay guards, ingest deduplication, pruning, WebSocket rejection, and view/API rendering.

## [v193] - 2026-12-17

### Added
- **SmartN Localized Question-Card Catalogs (`es`, `zh-cn`, `hi`, `ar`, `pt`, `fr`)**:
  - Generated localized question prompts, answer labels, values, and explanations via the CT 104 local LLM (`qwen4:35b`, zero cloud tokens) in `smartn/data/deck_i18n/`: `es` (**757/757** cards), `pt` (**757/757**), `fr` (**757/757**), `hi` (**756/757**), `ar` (**756/757**), and `zh-cn` (**731/757**).
  - Enhanced `smartn/deck_i18n.py` with locale normalization (`zh-CN` -> `zh-cn`, `pt-br` -> `pt`, `it_OR` -> `it-or`), `clear_caches()`, and per-field English fallback.
- **External Question-Content i18n Loaders Across Rank It!, Don't Say & Stop!**:
  - Added `rankit/prompt_i18n.py` (`rankit/data/prompt_i18n/<lang>.json`), `gamerooms/prompt_i18n.py` (`gamerooms/data/dontsay_i18n/<lang>.json`), and `stop/category_i18n.py` (`stop/data/category_i18n/<lang>.json`) with locale normalization and graceful fallback.
  - Wired external catalog resolution into `rankit/prompts.py::get_random_prompt`, `gamerooms/models.py::GamePrompt.to_dict`, `gamerooms/prompt_engine/generator.py`, `stop/categories.py::pick_category_and_letter`, and `gamerooms/language_support.py`.
- **Upgraded Local-LLM Question Translation Pipeline (`scripts/translate_smartn_decks.py`, `scripts/translate_question_content.py`)**:
  - Fixed SmartN input/output dict schema mismatch, added partial-chunk atomic salvage, singleton 1-by-1 retry fallback, and prioritized 64-locale ordering (`Major` 15 -> `Secondary` 25 -> `Minor` 24) across SmartN, Rank It!, Don't Say, and Stop!.

## [v192] - 2026-12-17

### Added
- **Global Probabilistic Question Heat Engine (`gamerooms/question_heat.py`, `QuestionUsage`)**:
  - Added per-`(game_type, question_id)` usage and exponentially decaying heat telemetry (`14-day` half-life, inverse weight $w = \max(0.02, 1 / (1 + \text{heat})^{1.5})$) so recently dealt questions are substantially less likely to repeat across games while remaining possible and cooling down naturally over time.
  - Wired `pick_weighted_question()` into all 6 question/prompt/word-based party games: **SmartN**, **Rank It!**, **Don't Say**, **Stop!**, **Word Impostor**, and **Emojinary** (with safe `database_sync_to_async` wrapping in Emojinary async handlers and Django Admin heat-reset actions).
- **Anonymous Question Feedback System & Privacy Notice (`QuestionFeedback`, `/games/feedback/`)**:
  - Added anonymous `QuestionFeedback` model (`gamerooms/migrations/0007_questionusage_and_feedback.py`), Django Admin moderation queue (`mark_reviewed`, `mark_resolved`, `mark_dismissed`), and hardened `POST /games/feedback/` endpoint with CSRF protection, dual-window rate limiting (`5/min`, `20/hr`), strict enum allowlisting, control-char stripping, duplicate suppression, and zero PII storage.
  - Added shared `templates/gamerooms/components/question_feedback_modal.html` and compact zero-spoiler `🚩 Feedback` triggers across **SmartN**, **Rank It!**, **Don't Say**, **Stop!**, **Word Impostor**, and **Emojinary**, plus a GDPR/privacy section on `/privacy-policy/` (`templates/bot_privacy.html`).

## [v191] - 2026-12-16

### Changed
- **Multi-Pack / Multi-Category Checkbox Selection Across Party Games**:
  - Replaced single-select pack/category dropdowns with multi-select checkbox pill grids, live count badges, and quick preset controls (`All`, `Clear`, plus game-specific presets) across 6 games while keeping full backwards compatibility with legacy single-string `pack`/`category`/`category_pack` settings:
    - **SmartN (`smartn/`)**: Grouped **Curated Topic Packs** (6 decks) and **Smart10 Physical Packs (FI)** (5 decks) with live per-pack card counts, quick presets (`All`, `Curated`, `Smart10 FI`, `Clear`), `smartn.questions.get_deck(pack_filter=[...])`, and `settings["packs"]` syncing.
    - **Rank It! (`rankit/`)**: Multi-pack checkboxes across all 7 spectrum packs with prompt counts, `All Safe` / `Clear` presets, and bidirectional sync with `allow_nsfw`.
    - **Don't Say (`dontsay/` + `gamerooms/prompt_engine/`)**: Multi-pack checkboxes across all 6 packs (`geo`, `media`, `food`, `nature`, `history`, `weird`) with curated deck, DB `GamePrompt`, generative frame, and AI prompt support.
    - **Stop! (`stop/`)**: Multi-pack checkboxes across `database`, `party`, `spicy`, and `custom` sources with category counts and `Safe Mix` / `All` / `Clear` presets.
    - **Word Impostor (`impostor/`)**: Multi-theme checkboxes across all 8 theme categories with pair counts, decoupled cleanly from `show_category`.
    - **Emojinary (`emojinary/`)**: Replaced the single-value category dropdown with multi-select checkboxes across all 10 categories wired directly into existing `settings.categories` filtering.
  - Updated shared AI helpers (`gamerooms/ai_helpers.py`, `gamerooms/prompt_engine/evaluator.py`) to accept single packs or lists across all 5 AI-enabled deck generators (including Finnish Smart10 pack descriptions).
- **Don't Say & GamePrompt Engine: 243 SmartN-Converted Prompts, Verified Trap Rejection & Dual-Axis Difficulty Ramping**:
  - Added `scripts/convert_smartn_to_dontsay.py` using CT 104 local LLM (`qwen4:35b`, zero cloud tokens) to convert verified international SmartN cards (`is_finnish_specific=False`) into standalone multilingual (`en`, `pt`, `es`, `it`, `fr`, `de`) Don't Say prompts saved in `gamerooms/data/smartn_dontsay_prompts.json`: **243 prompts** (`media`: 63, `history`: 57, `geo`: 42, `nature`: 36, `weird`: 26, `food`: 19) carrying **1,514 verified valid answers** and **668 verified trap/invalid answers** across `52 easy / 128 medium / 60 hard / 3 very_hard` (`91 broad / 78 medium / 36 tight / 38 narrow`).
  - Added `difficulty`, `invalid_answers`, `obscurity_examples`, `source_smartn_id`, and `SOURCE_SMARTN = "smartn_converted"` to `GamePrompt` (`gamerooms/models.py`, migration `0006_gameprompt_difficulty_and_verified_answers`), exposed them in `GamePromptAdmin`, and seeded them via `manage.py seed_prompt_deck` + `load_smartn_dontsay_prompts()`.
  - Added deterministic trap rejection (`source="curated_reject"`) in `validate_player_answer()`, `evaluate_round_with_ai()`, and `dontsay/game_state.py` so known false items from SmartN's `is_correct=False` pool are immediately rejected with factual explanations.
  - Upgraded `funnel` and `narrow` pacing in `gamerooms/prompt_engine/generator.py` to escalate jointly across **cardinality** (`broad` -> `medium` -> `tight` -> `narrow`) and **knowledge difficulty** (`easy`/`medium` -> `hard`/`very_hard` in late rounds `round_num >= 7`).
  - Fixed `_pick_from_db()` in `gamerooms/prompt_engine/generator.py` to filter `game_type=game_type` (`"dontsay"`), preventing `game_type="rankit"` `GamePrompt` rows from being dealt into Don't Say rooms.

## [v190] - 2026-12-16

### Added
- **SmartN: Two-Pass Local LLM Cultural QA & Difficulty Categorization (All 757 Cards)**:
  - Added `scripts/classify_smartn_decks.py` using CT 104 local LLM (`qwen4:35b`, zero cloud tokens):
    - **Pass 1 (`is_finnish_specific`)**: Evaluated all 757 cards without pack-name or alias leakage, flagging **136/757** (`18.0%`) cards requiring Finland-specific domestic knowledge (`0/164` curated; `72/198` `kysymykset`, `32/92` `luonto`, `16/102` `internetkulture`, `14/100` `sciencefi`, `2/101` `historia`) and **621/757** (`82.0%`) international cards.
    - **Pass 2 (`difficulty`)**: Categorized all 757 cards for an international trivia audience across **107 easy**, **306 medium**, **194 hard**, and **150 very_hard** (with all 136 Finnish-specific cards kept in the deck and deterministically set to `very_hard`).
  - Added `is_finnish_specific` and `difficulty` (`Difficulty`: `easy`, `medium`, `hard`, `very_hard`) fields to `SmartNCard` (`smartn/models.py`), schema migration `0004_card_difficulty_and_finnish_flag`, and backfill migration `0005_backfill_difficulty_and_finnish_flag`.
  - Exposed `difficulty` and `is_finnish_specific` in `SmartNCardAdmin` (`list_display`, `list_filter`, `"Classification"` fieldset, plus `mark_finnish_specific` / `unmark_finnish_specific` bulk actions), `sync_smartn_cards`, and `get_deck(difficulty_filter=..., exclude_finnish_specific=...)`.

## [v189] - 2026-12-16

### Changed
- **SmartN: Unified Database-Backed Card Catalog (757 Cards) & Full Django Admin**:
  - Migrated all SmartN decks to canonical JSON seed files (`smartn/data/decks/*.json`: 164 curated + 593 newly regenerated digitized cards from `card_processor` @ `54bd0ea` with 0 quarantined/review-gated cards) and seeded them directly into `SmartNCard` / `SmartNCardItem` (`0002_unified_card_catalog`, `0003_seed_all_smartn_cards`, cleanly resetting legacy v186–v188 broken/auto-fixed digitized rows).
  - Updated `smartn.questions.get_deck()` to read `SmartNCard` (`status=published`) as the single source of truth, with offline fallback to `smartn/data/decks/*.json` when the database is unavailable or unseeded.
  - Upgraded `SmartNCardAdmin` (`smartn/admin.py`) to manage the entire 757-card catalog (pack/source/status/type filters, search across prompts/items/aliases, nullable `stem`, auto-assigned `sn_<pack>_NNN` IDs, and validated publish/unpublish bulk actions).
  - Replaced `smartn/decks/*.py` static modules and `import_broken_cards` with `manage.py sync_smartn_cards` (`--pack`, `--overwrite`, `--reset-digitized`, `--dry-run`).

## [v188] - 2026-12-12

### Changed
- **SmartN: Digitized Smart10 Decks Regenerated with the Audited `card_processor` Pipeline** (`smartn/decks/digitized_*.py`; card_processor branch `audit-fixes` @ `1068781`):
  - Printed check/cross symbols are now the answer key: 64 previously missed marks recovered (thin red crosses on the historia deck, checks hidden behind card doodles), and stage 2 forces `is_correct` / Yes-No to the print instead of the LLM's world knowledge.
  - Answer-ball colours measured in CIE Lab (HSV misread orange as red, yellow as orange, black/navy as blue/purple). Slot geometry is fitted to the regular spoke grid, so stray strokes no longer misassign slots. Order-card ranks, grey-deck answers and truncated or garbled choices are re-read from tight label crops.
  - No-fabrication policy end to end: empty answers are no longer filled in by the LLM; such cards stay out of the static decks.
  - Static digitized cards: 478 (historia 92, internetkulture 86, kysymykset 150, luonto 67, sciencefi 83; was 521). The 67 cards already managed in the database are excluded from the static modules and their ids are never reused. Cards held back by the QA gate or structural checks are imported as `broken` drafts for the admin; the existing broken cards receive the regenerated content via `import_broken_cards --update-manifest`.
- `website/version.py` `VERSION_COUNTER` brought in line with `VERSION` (it was left at 186 in v187).

## [v187] - 2026-12-11

### Added
- **SmartN: Broken-Card Update Mode (`import_broken_cards --update-manifest`)**:
  - When `card_processor` re-runs stage 2 + QA on the held-back cards with the deterministic ball-colour pipeline (printed answer-ball pixels are the ground truth for colour answers), the regenerated deck JSONs and a `{stem, pack, file, qa_ok}` manifest can be pushed back into the database: `--update-manifest` overwrites each row's content and promotes the card to `fixed` only when the QA gate passed *and* the saved row is structurally clean — otherwise it stays `broken` for the admin. Operator-fixed cards are protected unless `--force`.

## [v186] - 2026-12-11

### Added
- **SmartN: Database-Backed Broken-Card Fixing Workflow (`smartn/models.py`, `smartn/admin.py`, `smartn/management/commands/import_broken_cards.py`)**:
  - New `SmartNCard` / `SmartNCardItem` models hold cards that the `card_processor` ingest bridge could not trust (QA review gate `card_makes_sense=False`, or structural failures). `manage.py import_broken_cards` loads the `_review_gated.json` / `_quarantine.json` backlog plus the stage-2 deck JSON, assigns the next free `sn_<pack>_NNN` id, and stores each card as an editable `broken` draft (re-runs are idempotent).
  - Django admin: item inlines, a collapsed *Source* section explaining why each card was held back, and a validated **mark fixed** bulk action. `status=fixed` enforces the playability contract (`structural_problems()`); a card saved as fixed that fails validation is reverted to broken automatically.
  - `get_deck()` now overlays `fixed` database cards onto the static decks — replacing the static card with the same `deck_id` or appending when new. Broken cards stay out of rotation. Static decks are unchanged; the database is additive.

### Changed
- `card_processor` ingest bridge: held-back `_review_gated.json` / `_quarantine.json` entries now record the resolved `pack` (from the ground-truth map) so broken cards can be re-homed by the website import command.

## [v185] - 2026-12-11

### Changed
- **SmartN: Digitized Batch Re-Mapped onto Physical Smart10 Packs (`smartn/`)**:
  - **Ground-Truth Pack Mapping**: Replaced the stage-2 LLM-guessed pack assignments with the operator-provided physical pack labels (verified against stage-1 corner-number reads HS/NET/NT/sc/1–200). The five physical packs now mirror 1:1 as site packs: `historia` (96 cards), `internetkulture` (91), `luonto` (76), `sciencefi` (89 — avoids colliding with the curated `science` pack), `kysymykset` (169). Ids remain in the reserved `sn_<pack>_201+` range.
  - **Module Re-Cut**: Removed the dedicated `smart10` pack and the seven LLM-assigned `digitized_*.py` modules; added five ground-truth modules (`smartn/decks/digitized_{historia,internetkulture,luonto,sciencefi,kysymykset}.py`, generated via `card_processor` `scripts/ingest_to_smartn.py --pack-map scripts/pack_ground_truth.yaml`). `PACK_CHOICES`, the question-bank structure test, and the SmartN docs updated (`SMARTN_QUESTIONS` now 685 cards; curated banks untouched).
  - **Exclusions**: 8 pack-box photos skipped at ingest; 59 QA-gated (`card_makes_sense=False`) and 9 structurally quarantined cards held back on the card_processor side (lists in `output/smartn_staging/_review_gated.json` / `_quarantine.json`).

## [v184] - 2026-12-11

### Added & Improved
- **SmartN: Digitized Smart10 Card Batch + Question-Content Localization (`smartn/`)**:
  - **520 New Cards from the Smart10 Photo Batch**: Added `smartn/decks/digitized_{geo,science,media,food,sports,history,smart10}.py` (generated by the `card_processor` OCR→LLM pipeline from 614 physical-card photos, QA-reviewed; 346 cards in the new dedicated `smart10` pack `sn_smart10_201..546`, 174 distributed across the six topic packs `sn_<pack>_201+`), registered in `smartn/questions.py` (`SMARTN_QUESTIONS` now 686 cards). New pack choice `🇫🇮 Smart10 (Digitized Finnish Cards)` in `PACK_CHOICES`.
  - **Per-Language Question-Card Catalogs (`smartn/deck_i18n.py`, `smartn/data/deck_i18n/`)**: New loader merges translated `prompt`/`label`/`value`/`explanation` into `get_deck(..., lang=...)` at deal time with per-field English fallback; `aliases` keep the original Finnish/English print forms. `_deal_next_card` now passes the room language.
  - **Zero-Cloud-Token Deck Translator (`scripts/translate_smartn_decks.py`)**: stdlib CT 104 `qwen4:35b` runner (same endpoint/conventions as `translate_with_local_llm.py`) translating cards in chunks with slot/count validation, per-chunk catalog persistence, and resume-on-rerun; `--langs all|pt,es|…`, `--packs`, `--limit`, `--dry-run`, `--force`.
  - **Language Support Registry (`gamerooms/language_support.py`)**: SmartN content support is now catalog-driven (`deck_i18n.available_languages()`) instead of Wiktionary word counts, with a dedicated "Question cards, prompts, and interface are localized" badge message.
  - **Docs**: `smartn/AGENTS.md` key-files map and README updated; catalog format documented in `smartn/data/deck_i18n/README.md`; homelab Action Log entry added.

## [v183] - 2026-12-08

### Added & Improved
- **Full-Codebase i18n Audit & Local LLM Translation Pipeline (CT 104 `qwen4:35b`, 0 Cloud Tokens)**:
  - **Codebase-Wide Translation Hooks (`2,768` strings)**: Audited all HTML templates and Python modules across `blog/`, `photos/`, `tools/`, `docs_portal/`, `website/`, `gamerooms/`, `lupus/`, `emojinary/`, `codenames/`, `impostor/`, `stop/`, `dontsay/`, `rankit/`, `smartn/`, and `secretsanta/`. Migrated `<script>` UI strings to safe `{% trans "..." as ... %}` + `{{ var|escapejs }}` `const I18N` bindings across game templates so apostrophes and quotes never break JS syntax.
  - **Upgraded Extraction & Compilation (`scripts/translations_tool.py`)**: Replaced naive regex extraction with quote-aware template (`trans`/`translate`/`blocktrans`) + Python `ast.parse` extraction, added `zh_CN`/`zh_TW`/`it_OR` `.po`/`.mo` alias mirroring, and wired `get_locale_dir()` into `import-csv`.
  - **Zero-Cloud-Token Translator (`scripts/translate_with_local_llm.py`)**: Built a stdlib OpenAI-compatible localization runner targeting CT 104 `qwen4:35b` (`reasoning_effort="none"`, strict `json_object`, placeholder validation, recursive half-chunk split retry, and immediate per-chunk `.po`/`.mo`/CSV persistence); documented usage in `locale/TRANSLATION_RESUME.md`.
  - **23 Priority Languages Localized (99.7%–100.0%)**: Translated and compiled `.po`/`.mo` catalogs across all 23 priority languages (`ar`, `az`, `de`, `el`, `es`, `fa`, `fi`, `fr`, `hi`, `it`, `it-or`, `ja`, `kn`, `ko`, `nl`, `pl`, `pt`, `ru`, `sv`, `sw`, `ur`, `zh-cn`, `zh-tw`).

## [v182] - 2026-12-08

### Added & Improved
- **Stop! (`stop/`) & SmartN (`smartn/`) Explicit Host AI Actions (`gamerooms/ai_helpers.py`)**:
  - **Stop! (`stop/`)**: Added Host Reveal-phase `ai_check_duplicates` (`🧠 AI Check Duplicates`) for scanning valid answers for multilingual, abbreviated, and same-idea collisions (recomputing clash scores live via `ai_semantic_merges` + `#ai-duplicate-report-box`), and `ai_clarify` (`🔍 Ask AI to Clarify` + per-answer `🔍 Clarify` modal `#modal-ai-clarify`) for deeper rule/edge-case explanations (`#ai-clarifications-container`).
  - **SmartN (`smartn/`)**: Added `clarify_smartn_capsule_with_ai()` (`gamerooms/ai_helpers.py`), `ai_clarify_capsule()` (`smartn/game_state.py`), WebSocket action `ai_clarify_capsule` (`smartn/consumers.py`), and `🔍 AI Fact-Check / Explain` inside `#modal-override-outcome` + `#smartn-clarifications-box` (`templates/smartn/game.html`), strictly guarded to already-revealed capsules so unrevealed items can never be spoiled.
  - **Tests & Docs**: Added unit, WebSocket, zero-spoiler, and `node --check` JS syntax tests in `stop/tests.py` and `smartn/tests.py`, and updated `stop/AGENTS.md`, `smartn/AGENTS.md`, `docs/reference/reference-websocket-actions-and-url-routes.md`, and the homelab Action Log.

## [v181] - 2026-12-08

### Added & Improved
- **Don't Say (`dontsay/`) Deep AI Clarification & Multilingual Same-Idea Duplicate Checker**:
  - **Multilingual & Conceptual AI Duplicate Checker (`check_semantic_duplicates_with_ai`, `ai_check_duplicates`)**: Added a dedicated semantic duplicate scanner that detects when two players express the same core idea across different languages (e.g., `"French fries"` ↔ `"Batatas fritas"`, `"Water"` ↔ `"Água"`), phrasings, slang, or slight variations (e.g., `"Dead phone"` ↔ `"Out of battery"`), automatically merging clash groups and recalculating scores (with `the_me` mode support) via the `🧠 AI Check Duplicates` Reveal control.
  - **Host Deep AI Clarification (`clarify_ruling_with_ai`, `ai_clarify_ruling`)**: Added `🔍 Clarify` buttons on both individual player result cards and the full-round Reveal bar, backed by `#modal-ai-clarify` with optional Host question/context input. Returns structured multi-sentence reasoning, spirit-of-the-game edge-case analysis, rarity/validity/clash recommendations, and cross-round duplicate notes (`#ai-clarifications-container`) without silently overriding Host score authority.
  - **Upgraded Automatic Batch Judge (`evaluate_round_with_ai`)**: Strengthened semantic clustering prompt instructions toward the spirit of the game ("same core idea across any language or slight phrasing variation = collision").
  - **Tests & Docs**: Added mocked unit/WS/template tests (`dontsay/tests.py`), live CT 104 (`qwen4:35b`) verification, and updated `dontsay/AGENTS.md`, `docs/reference/reference-websocket-actions-and-url-routes.md`, and the homelab Action Log.

## [v180] - 2026-12-08

### Fixed & Improved
- **Don't Say the Same Thing as Me (`dontsay/`) Gameplay, Timer Sync, Host Transfer & UI Polish**:
  - **Synchronized Round Timer, Auto-End & Input Locking (`dontsay/game_state.py`, `dontsay/consumers.py`, `templates/dontsay/game.html`)**:
    - Added authoritative `round_timer_ends_at` deadline tracking (`get_round_deadline()`, `expire_round_if_timed_out()`), server-side per-room async timeout scheduling (`_schedule_round_timeout`), and idempotent client `round_timeout` fallback synced against `server_time` (`serverClockOffset`) so timed rounds always end and reveal automatically without waiting on the Host.
    - Extended `submit_answer` with `client_game_time` and `round_num` validation, permitting a `1.2s` in-flight lag grace window when `client_game_time` precedes the deadline while rejecting late edits, and immediately locking `#input-answer` / `#btn-submit-answer` at `0s`.
  - **Explicit Answer Save/Update Feedback & Lag Resilience (`dontsay/consumers.py`, `templates/dontsay/game.html`)**:
    - Added direct `answer_ack` WebSocket packets (`ok`, `seq`, `answer`, `round_num`, `phase`, `server_time`), dirty-edit protection so background state syncs never clobber in-progress typing, 3-state feedback banners (saved vs. unsaved edit vs. in-flight/slow-connection warning), and automatic reconnect retry within the active round.
  - **Exclusive Single-Host Transfer (`dontsay/game_state.py`, `dontsay/views.py`)**:
    - Updated `transfer_host()` to revoke `is_admin` from all non-target players and rotate `state["admin_token"]`, and hardened `add_player()` and `game_play()` so a demoted host cannot regain host powers via reconnect or stale session flags.
  - **Host Uniqueness Bonus Toggle (`dontsay/game_state.py`, `dontsay/consumers.py`, `templates/dontsay/game.html`)**:
    - Added `toggle_answer_obscure()` and WebSocket action `toggle_obscure`, letting Hosts award or cancel `+50` rarity bonus points directly on valid unique reveal cards (`🌟 +50` / `🌟 -50`), and preserved `is_obscure` across `toggle_answer_clash`.
  - **UI Focus Stability & Compact Multi-Line Answer Cards (`templates/dontsay/game.html`)**:
    - Prevented background WS state syncs from resetting untouched `<select>` controls or collapsing stages while unchanged, tightened card padding, and replaced the cramped single-line answer `<input>` (plus `#the-me-host-input`) with a full-width auto-growing multi-line `<textarea>` (120-char limit) so medium-length answers remain easy to read and edit.

## [v179] - 2026-12-07

### Added & Improved
- **Multi-Game AI Integration Across `stop/`, `rankit/`, `impostor/`, and `smartn/` (`gamerooms/ai_helpers.py`)**:
  - **Shared AI Orchestration Layer (`gamerooms/ai_helpers.py`)**: Created unified per-event-loop/per-room `asyncio.Lock` synchronization (`get_room_lock()`) and structured LLM helpers built on CT 104 `qwen4:35b` (`query_llm_json` + deterministic offline fallbacks):
  - **Stop! (`stop/`)**: Single-call batched AI Judge (`evaluate_stop_round_with_ai`), cross-language/abbreviation semantic clash merging (`ai_semantic_clash`), round commentary (`ai_commentary`), AI category generation (`ai_categories`, `custom_theme`), Host `ai_rejudge_round` action, non-blocking `StopConsumer` (`ai_thinking` / `ai_thinking_done`), and lobby/reveal UI updates.
  - **Rank It! (`rankit/`)**: AI spectrum theme generation (`generate_rankit_ai_prompt`, enforcing `allow_nsfw` guard), mid-level `reroll_prompt` (returning unrevealed cards to hand), strictly post-reveal AI commentary (`generate_rankit_reveal_commentary`), non-blocking `RankitConsumer`, and UI controls (`🎲 New AI Theme`, `#ai-status-pill`, `#ai-commentary-box`).
  - **Word Impostor (`impostor/`)**: AI secret word triplet generation (`generate_impostor_ai_pair`, preserving `custom_deck` priority), AI semantic Last-Chance Steal verification (`verify_impostor_steal_with_ai`), strictly post-reveal detective commentary (`generate_impostor_round_commentary`), non-blocking `ImpostorConsumer`, and UI updates (`🤖 AI Verified Steal`, `#reveal-ai-commentary`).
  - **SmartN (`smartn/`)**: AI 10-capsule card generation (`generate_smartn_ai_card`) with universal slot shuffling (`1..N`) and zero-spoiler masking, AI semantic chat answer matching (`match_smartn_chat_with_ai`), mid-round `reroll_card`, post-round AI commentary (`generate_smartn_round_commentary`), non-blocking `SmartNConsumer`, and Smartbox/GM UI controls.
  - **Tests & Documentation**: Added isolated AI mocks and comprehensive unit/WebSocket/JS tests across all four games, updated per-game `AGENTS.md`, `docs/reference/reference-websocket-actions-and-url-routes.md`, and the homelab Action Log.

## [v178] - 2026-12-07

### Added & Improved
- **Don't Say the Same Thing as Me (`dontsay/`) & Prompt Engine AI Integration Upgrade**:
  - **CT 104 `qwen4:35b` OpenAI-Compatible Primary Path (`gamerooms/prompt_engine/evaluator.py`)**: Upgraded inference from legacy Ollama `qwen3:30b` to CT 104's Gufo/llama-swap `/v1/chat/completions` endpoint (`qwen4:35b`, `reasoning_effort="none"`, `response_format={"type": "json_object"}`), stripping `<think>` blocks and code fences, with fallback to Ollama `/api/generate` (`think: false`) and optional Gemini (`GEMINI_API_KEY`). Added cached `get_ai_status()` (30s TTL) and in-memory verdict caching (`_ANSWER_VERDICT_CACHE`).
  - **Single-Call Batched Round Adjudication (`evaluate_round_with_ai`)**: Replaced per-answer `ThreadPoolExecutor` bursts with a single batched AI Judge call that evaluates validity and obscurity across all submitted answers in the room's language, detects **semantic collisions** (synonyms, abbreviations, full vs. short names, cross-language equivalents such as `"France"` ↔ `"França"` and `"UK"` ↔ `"United Kingdom"`), and generates a 1-sentence witty AI Judge round commentary.
  - **AI Prompt Generation & Mid-Round Reroll (`generate_ai_prompt`, `reroll_prompt`)**: Added optional AI-generated fresh prompts (`ai_prompts`) and custom themes (`custom_theme`), Goldilocks cardinality targeting, non-repeating history tracking, graceful fallback to curated decks, and Host `🎲 New Prompt` mid-round reroll.
  - **Host AI Re-Judge & Oral Table AI Check (`ai_rejudge_round`, `ai_check_oral_answers`)**: Added full-round AI re-evaluation with clean `pre_round_scores` / `pre_round_eliminated` rollback (and no-op safety when AI is offline), Oral Table `🤖 AI Check Spoken Words` suggestions, and fixed `ai_arbitrate_answer` to force live AI verification, respect `obscurity_bonus`, and accurately report `unverified_fallback` when offline.
  - **Non-Blocking Async Consumer & Live UI (`dontsay/consumers.py`, `templates/dontsay/game.html`)**: Offloaded all AI calls via `asyncio.to_thread()` behind per-event-loop/per-room `asyncio.Lock` synchronization, added `ai_thinking` / `ai_thinking_done` WebSocket events and loading banners, live lobby AI status pill, semantic clash reason pills, AI Judge commentary card, and click-locked Host AI controls.
  - **K8s Config & Test Coverage**: Added `OLLAMA_URL` and `OLLAMA_MODEL` defaults to `k8s/base/django/configmap.yaml`, added comprehensive unit and WebSocket integration tests in `dontsay/tests.py`, and updated `dontsay/AGENTS.md` and `docs/reference/reference-websocket-actions-and-url-routes.md`.

## [v177] - 2026-12-04

### Fixed & Improved
- **Rank It! (*ito*) Guarantee Cards for Every Player, Positional Placement & Secret Number Privacy**:
  - Updated `rankit/game_state.py` (`start_level`, `add_player`, added `deal_cards_to_player`) and `rankit/views.py` so every non-spectator player is dealt cards at level start regardless of transient WebSocket reconnection state, and late joiners or players reconnecting with empty hands during an active unrevealed level immediately receive unique cards from the remaining 1–100 pool.
  - Guarded `RankitConsumer.disconnect()` in `rankit/consumers.py` by active `channel_name` to avoid false disconnects during fast page refreshes, skipped anonymous `sync_state` broadcasts, and closed a pre-reveal spoiler leak in `get_sanitized_player_view()` so played card numbers remain masked inside `players[*].hand` until reveal.
  - Extended `play_card()` and `RankitConsumer` to accept optional `position` (`index`) and `clue` parameters for inserting cards at any specific timeline slot (auto-clearing stale swap proposals when indices shift).
  - Updated `templates/rankit/game.html` with a global `🙈 Hide Numbers` / `👁️ Show Numbers` toggle (persisted per room in `sessionStorage`) plus per-card tap-to-peek controls (`••` placeholder in DOM, also masking the player's own placed card on the timeline while hidden), a `#modal-place-card` insertion slot picker modal with 3s click lock, and roster connection status dots.
  - Added comprehensive tests in `rankit/tests.py` and updated `rankit/AGENTS.md` and `docs/reference/reference-websocket-actions-and-url-routes.md`.

## [v176] - 2026-12-03

### Added
- **`/visuals/` Tab & Decoupled Static Hosting Architecture**:
  - Added the `visuals` navigation link (`/visuals/`) to `templates/base.html` with responsive flex-wrapping navbar styling.
  - Added `k8s/base/visuals/` manifests (`configmap.yaml`, `deployment.yaml`, `service.yaml`, `ingress.yaml`) deploying an `nginx:1.27-alpine` static pod with `application/wasm`, `model/gltf-binary`, and `text/plain` (`.wgsl`) MIME types, gzip compression, `/visuals` -> `/visuals/` redirect, and Traefik Ingress routing ahead of Django, keeping closed-source WebAssembly artifacts out of the open-source repository.
  - Added `VISUALS_WEB_DIR` setting (`website/settings.py`), `website/visuals_views.py` (`visuals_serve`), `templates/visuals_unavailable.html`, and URL routes in `website/urls.py` for local development serving and clean open-source fallback behavior.
  - Added pytest coverage in `website/tests_visuals.py` and wired it into `.github/workflows/ci.yml`.

## [v174] - 2026-11-23

### Refactored
- **Universal Modern Clean URL Architecture Across All Party Games**:
  - Migrated all legacy party games (`emojinary`, `impostor`, `codenames`, `stop`, `dontsay`, `rankit`, `smartn`, `secretsanta`) to the Lupus Generation 3 clean-URL standard (`/games/<slug>/<CODE>/play/`), eliminating player names from URLs.
  - Retained backwards-compatible 302 redirections for all legacy `/games/<slug>/<CODE>/<name>/` URLs so active bookmarks and external links resolve seamlessly.
- **Removed Duplicate and Stale Code**:
  - Unified room redirect logic across `gamerooms/views.py`: removed 30 lines of redundant game-specific `if/elif` branches in `room_join` in favor of dynamic route resolution.
  - Eliminated 8 duplicate session-key setting lines in `room_create` by using generic room game-type session attributes.
  - Built centralized `get_room_share_urls` helper in `gamerooms/qr.py` and `legacy_game_redirect` in `gamerooms/views.py`, eliminating duplicate per-game share and redirect boilerplate across all views.
  - Removed stale third-party QR API calls (`api.qrserver.com`) from `rankit/game.html` and private reconnect token leakage from `smartn/game.html` QR modals, replacing them with server-side local base64 PNG QR generation.

## [v173] - 2026-11-23

### Fixed
- **Channels Redis Socket Timeout Disconnect Loop (`website/settings.py`)**:
  - Resolved Daphne WebSocket disconnection loop where connections cycled every 5–6 seconds (`redis.exceptions.TimeoutError: Timeout reading from redis:6379`).
  - Configured `CHANNEL_LAYERS["default"]["CONFIG"]["hosts"]` with `socket_timeout: 30` and `socket_connect_timeout: 10`, eliminating the race condition between `redis-py 8.1.0`'s 5s socket timeout default and `channels_redis`'s 5s blocking `bzpopmin` queue poll.
- **Room Share QR Code & URL Leak Prevention (`secretsanta/`, `templates/secretsanta/game.html`)**:
  - Switched room share modal to directly render the true public room join QR code (`join_qr`) and canonical invite link (`/games/<CODE>/` or with embedded `?pwd=`), preventing accidental sharing of personal session tokens.
  - Added dedicated, collapsable "My Personal Reconnect Secret Link (Private to You)" box with prominent warning to keep secret links private.
- **Clean URL Architecture for Secret Santa (`secretsanta/urls.py`, `secretsanta/views.py`, `gamerooms/views.py`)**:
  - Modernized Secret Santa to adopt clean, name-free session URLs (`/games/secretsanta/<CODE>/play/`) matching the Lupus Generation 3 architecture.
  - Implemented backwards-compatible redirection for legacy `/games/secretsanta/<CODE>/<name>/` paths to avoid breaking active bookmarks.

## [v172] - 2026-11-23

### Added
- **Secret Santa & Target Matcher Engine (`secretsanta/`, `templates/secretsanta/`)**:
  - Implemented new real-time party and gift-exchange matching game on Django Channels and WebSockets.
  - **Zero-Spoiler Projection**: Client payloads never contain the global matching mapping or other players' target IDs.
  - **Derangement / Hamiltonian Cycle Engine (`solve_matching`)**: Prioritizes unified directed Hamiltonian cycles ($p_1 \to p_2 \to \dots \to p_n \to p_1$) guaranteeing zero self-assignments and eliminating 2-cycles ($N \ge 3$); falls back to randomized MRV backtracking for complex exclusion graphs.
  - **Pairing Exclusions**: Interactive modal for organizers or participants to set forbidden pairings (e.g., partners, spouses, siblings).
  - **Versatile Theme Presets**: Secret Santa 🎁, Secret Assassin 🎯, Secret Buddy / Angel 🤝, and Custom Match 🎲 with dynamic branding and guidance.
  - **"Tap & Hold to Peek" Privacy Shield**: Tactile curtain preventing screen snooping on shared devices or group viewing.
  - **Real-Time Wishlists & Notes**: Live bidirectional wishlist synchronization between recipient and giver.
  - **Offline / Couch Mode**: Full pass-and-play support for participants without individual phones (`is_offline: true`).
  - **Knowledge Base & Documentation**: Created Diátaxis-compliant `secretsanta/README.md` and `secretsanta/AGENTS.md`.

## [v171] - 2026-11-23

### Added
- **Dedicated Agent Knowledge Manuals (`<game>/AGENTS.md`)**:
  - Authored dedicated, structured `AGENTS.md` operational guidelines across all 8 party games (`smartn/`, `rankit/`, `dontsay/`, `impostor/`, `lupus/`, `stop/`, `codenames/`, `emojinary/`) and the shared core (`gamerooms/`).
  - Documents WebSocket action protocols, state payloads, zero-spoiler projection invariants, concurrency locks, and localized test commands.
- **Diátaxis-Aligned Human & Developer Documentation (`<game>/README.md`)**:
  - Authored comprehensive `README.md` files for every game module strictly separated into Reference (game rules, scoring schemas, deck packs, settings dictionary), Explanation (design philosophy, push-your-luck vs consensus, anti-hivemind dynamics), and How-To guides.
- **Master Repository Orchestrator (`AGENTS.md`)**:
  - Restructured top-level `AGENTS.md` as the unified directory and index linking all per-game agent manuals and universal development standards.

## [v167] - 2026-11-17

### Added & Changed
- **Stop! Party Game UI Redesign (`templates/stop/game.html`)**:
  - Integrated answer input form, submission status, and Big STOP! button directly inside the Question/Category Hero Card (`#hero-banner`), keeping the entire playing flow unified in one visible card.
  - Formatted the Category / Question title as a dedicated full row spanning the complete card width without horizontal splits or letter tile cramping.
  - Positioned the starting letter tile token (`stp-letter-tile`) immediately before the answer text input (`#answer-input`), creating a seamless `[ Letter ] [ Input Box ] [ ⚡ Lock In ]` answering flow with mobile-responsive flex layout.

## [v166] - 2026-11-16

### Added & Changed
- **"Don't Say the Same Thing as Me" - 'The ME' & Oral Table Game Modes (`dontsay/`, `templates/dontsay/`)**:
  - Implemented **"The ME" / Genius Host Mode (`the_me`)**: Secret forbidden word is picked first by a designated or rotating player ("The ME"). Other players answer to evade The ME. Evasion scores +100 standard / +150 obscure points; clashing players score 0 and award +100 points to The ME. Complete zero-spoiler masking hides The ME's answer until reveal.
  - Implemented **Oral / Say Out Loud Table Mode (`oral_table`)**: Screen-guided living room table play without phone typing. Supports round-robin or synchronized 3-2-1 shout countdown with audio-visual screen buzzer, host live clash/validity adjudication panel, and dynamic scoring.
- **Construction Grammar (CxG) Synthesizer Expansion (`gamerooms/prompt_engine/`)**:
  - Expanded linguistic synthesizer with diverse Construction Grammar syntactic frames: direct imperative, negative exclusion/taboo, interrogative, superlative, and situational/associative across English, Portuguese, Spanish, Italian, and French.
  - Added new curated gold prompts spanning negative exclusions, imperatives, and situational constructions with high cardinality.
- **Transfer GM / Narrator & Room Host Across All Games & Lobbies**:
  - **Lupus / Werewolf (`lupus/`)**: Added GM role transfer action and dashboard control with safety confirmation; promoted player receives an instant golden banner linking directly to `/games/lupus/<code>/gm/?gm_token=<token>`.
  - **Universal Host Controls (`dontsay`, `stop`, `impostor`, `codenames`, `emojinary`)**: Added `👑 Make Host` and `× Kick` actions with JavaScript `confirm(...)` dialogs across all game lobbies and rosters.

## [v165] - 2026-11-16

### Added & Changed
- **New Party Game: "Don't Say the Same Thing as Me" (`dontsay/`, `templates/dontsay/`, `templates/gamerooms/`)**:
  - Implemented real-time multiplayer anti-hivemind collision party game based on secret submissions and collision scoring.
  - Secret answering phase with zero-spoiler guarantees: other players' answers remain hidden until reveal.
  - Automatic clash detection: identical/synonymous answers collide and score 0 points (or -50 penalty in harsh mode).
  - Obscurity / rarity bonus (+50 points) for rare, creative valid answers.
  - Interactive Host review with one-tap validity overrides (✅ / ❌) and instant score recalculation.
  - Final podium with confetti, funny awards ("Twin Souls / Mind Readers", "Lone Wolf"), and match replay.
- **Reusable Linguistic Semantic Frame & Prompt Generation Engine (`gamerooms/prompt_engine/`)**:
  - Implemented Fillmore Frame Semantics engine: `[<mod1>] <thing> that <action> [<article>] [<mod2>] <target> [<limiters>]`.
  - 6 typed semantic domains: Geography (`geo`), Media & Pop Culture (`media`), Culinary (`food`), Nature & Wildlife (`nature`), History & Inventions (`history`), and Quirky Everyday (`weird`).
  - Multilingual support: prompts generated and localized across English, Portuguese, Spanish, Italian, and French.
  - Curated gold deck of 25+ hand-crafted, verified prompts with high cardinality ($5 \le N \le 35$) and pre-verified answers for instant zero-latency offline play.
  - Local AI answer arbitration via Ollama `qwen3:30b` on CT 104 (`192.168.1.104:11434`) with strict timeouts and safe fallback.
- **Fixed Mobile Prefetch Ghost Clone Bug (`MS`, `MS 2`, `MS 3`, `MS 4`) Across All Game Rooms**:
  - Root caused duplicate player clones on mobile browsers (Safari/Chrome iOS) due to prefetching and WebSocket re-registration.
  - Added seat reclamation by name for hosts and existing sessions, avoiding unwanted `_unique_name` spawns.
  - Replaced server-side 302 redirects on bare GETs with non-intrusive client-side `history.replaceState` pinning `?token=...` into the address bar.

## [v164] - 2026-11-16

### Added & Changed
- **New Party Game: Stop! (Categories & Letter Speed Race) (`stop/`, `templates/stop/`, `templates/gamerooms/`)**:
  - Implemented real-time multiplayer WebSocket party game based on classic Stop! / Scattergories.
  - Powered by 21 Word-Database categories (9 primary Emojinary categories + 12 Wiktionary semantic topic clusters) with automatic starting letter dictionary verification and live Word DB badges.
  - Added 54 curated web party prompts (Funny & Chaotic, Pop Culture, Food, Travel, and 18+ Spicy packs) plus interactive in-room custom categories deck.
  - Speed + Uniqueness scoring engine (1st Unique = 15 pts, 2nd = 13 pts, 3rd = 11 pts, 4th+ = 10 pts; configurable clash rules: Shared 5 pts, First Steals 10 vs 0 pts, or Zero Clash).
  - Zero-spoiler WebSocket state masking, big STOP! button, live lock-in order feed, and live Host validity/veto recalculations in the Reveal phase.
- **Lupus / Werewolf Director & Voting Enhancements (`lupus/`, `templates/lupus/`)**:
  - Watson Intro (`watson_intro`) now always shows and highlights the Detective on the GM screen and table view even when Hide Roles is active.
  - Final Execution Vote (`final_vote` / `revote`) supports simultaneous hidden secret ballot with GM live voter readiness tracker and 1-tap `🔓 Lock & Reveal Who Voted for Who`, plus table-order nominee inquiry.
- **Word Impostor Deductive Consensus Voting (`impostor/`)**:
  - Added Consensus Point-and-Reveal voting (`accuse_suspect`, `resolve_oral_steal`), default `no_theme` mode, and laterally distanced word pairs.

## [v163] - 2026-11-16

### Added & Updated
- **Completed Remaining 35 Site Locales & Added High-Priority Oritano Dialect (`it-or`, `🇮🇹 Oritano`)**:
  - Finished all remaining `--tier all` translation batches (`16,171` cells across `ca`, `cs`, `iw`, `no`, `tr`, `uk`, `gl`, `hu`, `id`, `ro`, `vi`, `bg`, `hr`, `eo`, `is`, `ms`, `sk`, `sl`, `th`, `et`, `ga`, `lv`, `lt`, `cy`, `tl`, `ka`, `mk`, `yi`, `la`, `ta`, `ht`, `te`, `mt`, `gu`, `sr`), reaching `100.0%` (`578/578`) across all 64 prior locales.
  - Registered **Oritano (`it-or`, `🇮🇹 Oritano`, *Oritanu* — Northern Salentino dialect of Oria, Brindisi, Puglia, Italy)** in `website/settings.py` (`EXTRA_LANG_INFO`, `LANGUAGES`), prioritized it first in `TIER_CORE_LANGS` (`scripts/translate_chunks_agy.py`), added `locale/it-or` ↔ `locale/it_OR` sync in `scripts/translations_tool.py` & `scripts/generate_all_64_locales.py`, and mapped Oritano to Italian lexicon/role packs in `gamerooms/language_support.py` & `lupus/translations.py`.
  - Translated all `578` UI/game strings into authentic Oritano (`559` newly translated via `gemini-3.8-flash-low` + `19` invariants pre-filled), bringing all `65` site languages (`64` non-English + `en`) to `100.0%` coverage (`578/578`).
  - Added automated test coverage in `gamerooms/tests.py` verifying Oritano locale activation, dialect normalization, full-content game support, and `TIER_CORE_LANGS` priority.

## [v162] - 2026-11-15

### Updated
- **Completed Priority-Tier & Extended Multilingual Catalogs (`locale/`, `locale/translations_master.csv`, `locale/.translated_cognates.json`)**:
  - Executed the credit-optimized translation pipeline (`gemini-3.8-flash-low`, 6 languages/call, compact JSON) with 1-minute quota monitoring until `gemini-4-argon` reached `49%` remaining (`51%` used; `gemini-3.8-flash-low` remained at `90%`).
  - Brought all 22 priority languages plus `af`, `be`, `bn`, `da`, `eu`, and `sq` (28 non-English locales total, 29 including `en`) to `100.0%` coverage (`578/578` strings) and `ca`, `cs`, `iw`, `no`, `tr`, and `uk` to `89.4%` coverage (`517/578`), compiling updated `.po` and `.mo` catalogs across `locale/`.

## [v161] - 2026-11-15

### Changed
- **Translation Pipeline Credit & Token Optimization (`scripts/translate_chunks_agy.py`, `scripts/translations_tool.py`, `scripts/generate_all_64_locales.py`)**:
  - Updated `scripts/translate_chunks_agy.py` to default to `gemini-3.8-flash-low` (`--effort low`), prioritizing the short-window rolling quota pool (`gemini-3.8-flash-*`, `gemini-4-hydrogen-*`) and capping fallbacks at `gemini-4-argon-low` (excluding `claude-*`, `gpt-oss-120b-medium`, and `gemini-4-argon-high`).
  - Stripped verbose template file-path `"context"` bloat from prompts, switched payload serialization to compact JSON, invoked `agy` with `--disable-slash-commands` from `/tmp` without unneeded tool permissions, and added multi-language batching (`--langs-per-call`, default `6`) with `--tier priority` filtering.
  - Added `scripts/translations_tool.py prefill` and cognate tracking (`locale/.translated_cognates.json`) to deterministically fill invariants, emoji/punctuation variants, and curated Wiktionary/repo dictionary terms before any LLM call, and stopped `scripts/generate_all_64_locales.py` from writing English placeholder strings into `.po` files.
  - Added unit coverage in `gamerooms/tests.py` verifying model defaults, compact prompt serialization, cognate detection, and local catalog prefill.

## [v160] - 2026-11-14

### Added & Changed
- **Codenames Team Roster Board & Direct Table Player Assignment (`codenames/game_state.py`, `codenames/consumers.py`, `templates/codenames/game.html`)**:
  - Replaced ambiguous lobby buttons with a visual Two-Team Roster Grid displaying Red and Blue team boxes, dedicated Spymaster (1 max) and Operative slots, and live member chips.
  - Added explicit Team (`Red` / `Blue` / `Unassigned`) and Role (`Operative` / `Spymaster`) dropdowns to the "Add Oral / Table Player" form so Hosts can add couch players directly to a team and role.
  - Enforced strictly 1 Spymaster per team across `add_table_player()` and `join_team()`, demoting previous Spymasters to Operative automatically upon new Spymaster assignment.
  - Enhanced `_ensure_teams_ready()` to preserve manual team allocations without overwriting existing assignments.
- **Codenames Game Master Mod Lock & Round-by-Round Input Visibility (`codenames/game_state.py`, `templates/codenames/game.html`)**:
  - Added the Game Master Mod Lock toggle (`👑 GM Oral Mode`) to the Host toolbar, with persisted local state (`localStorage`) and automatic capability gating.
  - Implemented round-by-round input visibility: during Spymaster clue phase, clue inputs are strictly restricted to the active Spymaster (or unlocked GM Mod); Operatives, opposing teams, and spectators see a clear guidance status banner instead of input fields.
  - During the Operative guessing phase, board card clicking and the `⏭️ End Guessing Turn` button are restricted to active team Operatives (or unlocked GM Mod); Spymasters and opposing teams cannot tap cards or pass turns.
  - Added `#round-status-banner` above the board providing phase and role guidance across all round states.

## [v159] - 2026-11-14

### Added & Changed
- **Official 400-Word Codenames Dataset & Wikisaurus Semantic Graph (`emojinary/`, `scripts/enrich_wiktionary.py`, `emojinary/management/commands/seed_emojinary.py`)**:
  - Integrated the official 400 Codenames words (`wordlist-eng.txt`) and inappropriate-filtered Wikisaurus semantic graph (`wikisaurus_edges.txt`, `inappropriate.txt`) from `Gullesnuffs/Codenames` into `emojinary/data/wordlists.json` (`codenames` and `codenames_wikisaurus`) and documented MIT licensing in `emojinary/data/LICENSES.md`.
  - Extended `EmojinaryWord` (`emojinary/models.py`, migration `0004_emojinaryword_is_codenames_and_more.py`) with `is_codenames` and `related_words` fields, and updated `seed_emojinary` to seed/backfill all 400 Codenames words and Wikisaurus neighbor lists.
  - Extended `scripts/enrich_wiktionary.py` (`--extend-codenames`) to parse `{{place|en|...}}` templates and populate `emojinary/data/wiktionary_lexicon.json` with definitions and translations for all 400 Codenames words plus Wikisaurus edges.
- **Codenames Real-Time Multiplayer App (`codenames/`, `templates/codenames/game.html`, `gamerooms/`, `website/`)**:
  - Built a full real-time Django Channels + Redis Codenames room engine with 5×5 boards (`9`/`8`/`7`/`1` affiliation split), `classic` vs `extended` packs + custom words, localized Wiktionary word display & inline definitions, and automatic Spymaster rotation.
  - Implemented zero-spoiler server sanitization for Operatives (`can_see_keycard`, unrevealed `affiliation` hidden until revealed or `gameover`), default-hidden client-side `👁️ Show Spymaster Keycard` overlay (`keycardVisible = false`), and `💡 Wikisaurus AI Clue Suggestions` for active Spymasters.
  - Added full Moderator/oral couch play support (`add_table_player`, `by_mod` Spymaster clues and Operative card taps/turn passes), untimed default (`0`) + optional turn timers, individual per-player QR reconnect links (`player-qr`, `reconnect` with multi-tab admin isolation), interactive replay viewer + JSON export (`replay.json`), and `version_counter` auto-reload.
  - Integrated Codenames into `gamerooms` hub/room creation/joining, `language_support` matrix, ASGI WebSocket routing, and `INSTALLED_APPS`.

## [v158] - 2026-11-14

### Changed & Added
- **Word Impostor Explicit Moderator Vote Submission Form, Oral Steal Control & Auto-Reload (`impostor/`, `templates/impostor/game.html`)**:
  - Added an explicit `👑 Vote for player` (`#mod-voter-select`) → `Accuse` (`#mod-target-select`) + `🗳️ Submit Player Vote` (`submitModVote()`) row inside `#mod-vote-bar` synced with the voter pills and Table View seats so the Moderator can unmistakably submit or change votes for any player.
  - Added `by_mod` support to `submit_steal_guess()` (`impostor/game_state.py`, `impostor/consumers.py`) and `#btn-skip-steal` (`⏭️ Pass / Wrong`) in `#steal-panel` so the Moderator can enter or pass an oral Last-Chance Steal guess on a caught Impostor's behalf.
  - Exposed `version_counter` in `get_sanitized_player_view()` and triggered automatic page reload on version mismatch during WebSocket reconnects so open room tabs immediately pick up new UI controls after deployments.

## [v157] - 2026-11-14

### Changed & Added
- **Word Impostor Redraw Distinct Impostor Every Game (`impostor/`, `templates/impostor/game.html`)**:
  - Updated `start_round()` (`_sys_rng` via `random.SystemRandom`) and `play_again` / `last_impostor_id` tracking so every new game (`start_game`, `next_round`, `blind_redraw`, or starting after `play_again`) selects an `impostor_id` distinct from the previous game's Impostor whenever 2 or more active players are present.
  - Renamed the Host GM toolbar action to `🎲 New Game / Redraw` (available in every active phase until `gameover`) and updated the reveal controls to `🎲 New Game (Deal Word & Redraw Impostor)` alongside `🔄 Play Again (Lobby)`.
- **Word Impostor Individual Per-Player QR Codes & Multi-Tab Session Isolation (`impostor/`, `templates/impostor/game.html`)**:
  - Added `<str:code>/qr/<str:token>/` (`gamerooms:impostor:player-qr`) endpoint returning a per-player QR code image and reconnect URL, matching Lupus.
  - Added `#modal-player-qr` modal, `showPlayerQR(playerId)`, and `📱 QR` buttons on sidebar player rows (visible to the Host for all players, and to any player for themselves).
  - Hardened `game()` and `player_reconnect()` in `impostor/views.py` against session/admin leakage when opening player reconnect links.
  - Removed the redundant `🎙️ Spoke Out Loud` placeholder button from `#clue-input-box` so players and the Moderator enter spoken clues directly (or use Host `⏭️ Skip Turn` / `🗳️ Start Voting Early` controls).

## [v156] - 2026-11-14

### Changed
- **Word Impostor Unified "Rounds (Clue Cycles)" Setting (1–10, Default 2) (`impostor/`, `templates/impostor/game.html`)**:
  - Replaced the separate `"Clue Loops / Round"` (1–2) and `"Max Rounds"` (5-word cap) settings with a single **`Rounds (Clue Cycles)`** numeric setting (`1`–`10`, default **`2`** cycles around the table before voting), exposing `current_cycle` / `total_cycles` in `get_sanitized_player_view()`.
  - Updated Reveal `➡️ Next Word` (`start_game` / `next_round` in `impostor/consumers.py`) so groups can keep dealing new words freely until the Host chooses `🛑 End Match`, and updated Clue / Status badges to show `Round X/Y`.

## [v155] - 2026-11-14

### Changed & Added
- **Word Impostor Untimed Casual Default & Interactive Table View Voting (`impostor/`, `templates/impostor/game.html`)**:
  - Switched `DEFAULT_SETTINGS` timers (`turn_timer`, `vote_timer`, `steal_timer`) to `0` (`♾️ No Time Limits` casual default), added `enable_steal` (`True` by default so untimed Last-Chance Impostor Steal still triggers cleanly), fixed `0`-timer preservation in `update_settings()` and `saveSettings()`, and added a Lobby **Time Limit Preset** selector (`No Time Limits`, `Timed 45s/30s/15s`, `Custom`).
  - Upgraded the voting UI in `#voting-panel` to an interactive **Table View (`#impostor-table-view`)** displaying each participant's seat with their clues, pointing votes, and incoming suspicion counts so everyone can tap seats on the table to vote.
  - Updated `cast_vote(..., on_behalf_of=None, auto_tally=True)` and `ImpostorConsumer` (`voter_id`, `auto_tally`), and added `#mod-vote-bar` voter pills so the Moderator can tap any player pill and click a suspect's seat on the Table View to set or adjust their oral/table vote (with auto-advance and optional auto-tally).

## [v154] - 2026-11-14

### Changed
- **Word Impostor Hide Role & Secret Word by Default (`templates/impostor/game.html`, `impostor/tests.py`)**:
  - Updated `#secret-card-box` so both the player's role (`#card-role-label`) and secret word (`#card-word-text`, as well as Round Director lethal word previews) start blurred and masked (`🔒 Role Hidden` / `••••••••`) with `cardBlurred = true` until the player taps `👁️ Show Role & Word`.
  - Automatically resets `cardBlurred = true` whenever a new round or Blind Redraw deals a fresh card (`lastCardDealKey`).

## [v153] - 2026-11-14

### Fixed & Added
- **Word Impostor Always-Visible Clue Input & Moderator Oral Clue Recording (`impostor/`, `templates/impostor/game.html`)**:
  - Fixed `#clue-input-box` hiding for the Moderator and non-turn players during the Clue phase; placed the box directly below the host toolbar so it remains visible throughout `clue` phase.
  - Enabled the Moderator/Host (`is_admin`) to type and submit (or mark spoken) oral clues on behalf of any participating speaker via `#clue-speaker-select` (auto-defaulting to `current_player_id` on each turn advance, tagging entries with `"by_mod": True` / `logged by Mod`), while enforcing the Citizen anti-spoiler check and Lethal Taboo Poison Word elimination on that speaker.
  - Added `add_table_player()` (`action: "add_table_player"`) so the Host can add local oral/couch players directly in the lobby (`🪑` badge) and lowered the minimum active-player threshold to 2+.

## [v152] - 2026-11-13

### Fixed & Changed
- **Playwright CI Strict-Mode Locator Fix & Unified Games Hub / Room UI (`templates/gamerooms/`, `.github/workflows/ci.yml`)**:
  - Removed the redundant 5-link quick-action bar above the game cards in `templates/gamerooms/room_list.html` (which had created two `"create room"` links and triggered Playwright's strict-mode single-element failure in `tests/playwright/test_gamerooms.py::test_room_list_page`), replacing it with a single `+ create room` button in the header.
  - Redesigned the games showcase on `/games/` into a balanced 2×2 card grid with uniform player-count/tool badges and consistent `+ Host Room` / `Open Generator →` CTAs across Lupus, Emojinary, Word Impostor, and Pictionary.
  - Wrapped `templates/gamerooms/room_create.html`, `templates/gamerooms/room_name.html`, and `templates/gamerooms/room_password.html` in matching card shells with consistent form styling and a `← Game Rooms` back navigation link.
  - Included `impostor/` in the `.github/workflows/ci.yml` CI unit test step.

## [v151] - 2026-11-13

### Added
- **Room Language Option & Content Capability Badges (`gamerooms/models.py`, `gamerooms/language_support.py`, `gamerooms/views.py`, `templates/gamerooms/`)**:
  - Added `Room.language` (`CharField`, migration `gamerooms/migrations/0004_room_language.py`) plus `get_game_language_support()` classifying `(game_type, language)` pairs into **Full Content + UI** (English + 62 Wiktionary-covered languages for Emojinary & Word Impostor; 9 localized role packs for Lupus) vs **UI Only (English Game Words)**.
  - Added `game_type` (`emojinary`, `impostor`) and `language` selectors with live capability badge updates (`#lang-support-badge`) in `templates/gamerooms/room_create.html`, language capability badges on `/games/` (`room_list.html`) and join pages (`room_name.html`), and localized word propagation (`localized_word`) into `emojinary/game_state.py`.
- **Advanced Word Impostor Party Game (`impostor/`, `templates/impostor/game.html`)**:
  - Built real-time Channels multiplayer engine (`impostor/game_state.py`, `impostor/consumers.py`, `/ws/impostor/<code>/`) supporting **86 curated + Wiktionary-localized `(citizen_word, poison_word, lethal_word, category)` pairs** (`impostor/word_pairs.py`).
  - Added 4 configurable **Poison Word modes**: **Undercover Blind** (Impostor sees related Poison Word without knowing their role), **Undercover Informed**, **Poisoned Citizen ("The Drunk")** (one innocent Citizen sees the Poison Word identically to a normal Citizen card while the Impostor gets a blank card), and **Classic Blank**.
  - Added **Lethal Taboo Poison Word Hazard** (`enable_lethal_word`) eliminating anyone whose clue names the forbidden word, direct Citizen-word anti-spoiler blocking, and a **15-second Last-Chance Impostor Steal** guess (`submit_steal_guess`) when the Impostor is voted out.
  - Added zero-spoiler **Participating Game Master** support (Host plays in turn rotation with strictly stripped server state + non-spoiling `Blind Redraw Pair`, `Skip Turn`, `Start Voting Early`, and timer controls) plus **Custom Pair Deck ("Author-for-a-Round")** making card authors immune `🎬 Round Director` for their single round.

## [v150] - 2026-11-13

### Added
- **Mobile-Friendly Emoji Input Macro, Complete 12-Category Emoji Keyboard & Multilingual/Synonym/Typo Search (`emojinary/`, `templates/emojinary/game.html`)**:
  - Removed `readonly` from `#emoji-field` so players can type directly with native iOS/Android/desktop emoji keyboards while a client-side grapheme input macro (`handleEmojiFieldInput`) and server-side `sanitize_emoji_only()` enforcement strip any regular text, letters, numbers, or punctuation (displaying inline macro feedback `#emoji-macro-feedback` and returning WebSocket errors for text-only submissions).
  - Expanded `EMOJIS` in `templates/emojinary/game.html` to 12 categories (`1,190` emojis) adding **Crown & Clothing (`👑`)**, **Symbols/Keycaps/Arrows/Shapes (`🔣`)**, and **Country & Pride Flags (`🏳️`)**, and fixed `renderPage()` grapheme extraction via `Intl.Segmenter` so variation-selector symbols (`❤️`, `⚠️`, `♻️`, `✈️`), keycaps (`0️⃣`–`9️⃣`, `#️⃣`, `*️⃣`), ZWJ families, and regional-indicator flags render intact.
  - Integrated `muan/emojilib` (`emojinary/data/emoji_keywords.json`, MIT License attributed in `emojinary/data/LICENSES.md`), `emoji`'s 14 built-in CLDR languages, Wiktionary's 64-language lexicon (`emojinary/data/wiktionary_lexicon.json`), curated concept synonyms, ISO country codes (`pt`, `gr`, etc.), and `difflib` misspelling tolerance into `emojinary/emoji_search.py`.

## [v149] - 2026-11-13

### Added
- **Wiktionary Lexical & 64-Language Enrichment (`scripts/enrich_wiktionary.py`, `emojinary/`, `tools/pictionary.py`)**:
  - Extended `EmojinaryWord` (`emojinary/models.py`, migration `0003_emojinaryword_aliases_emojinaryword_definition_and_more`) with `pos` (Noun/Verb/Adjective/Phrase/Proper), `definition`, `etymology`, `aliases` (synonyms), `translations` (64-language map), `topics`, and `source`.
  - Built `scripts/enrich_wiktionary.py` using Wiktionary's MediaWiki Action API batch endpoint (including `/translations` subpages) to harvest **3,671 enriched entries** (`3,618` definitions, `1,788` synonym lists, `3,400` multilingual translation maps, `141` idiom etymologies) into `emojinary/data/wiktionary_lexicon.json` (CC BY-SA 4.0 attributed in `emojinary/data/LICENSES.md`).
  - Upgraded `seed_emojinary` to populate Wiktionary fields on new entries and bulk-backfill existing database rows.
  - Upgraded `check_guess()` (`emojinary/game_state.py`) with Unicode-safe diacritic folding (`_strip_combining_marks`) so players can match via English synonyms (e.g., `couch` for `sofa`) or localized translations (e.g., `omena`, `μήλο`, `maçã`, `яблоко`).
  - Added clue-giver definition tooltips, accepted synonym hints, localized translations, topic hints, and replay etymology notes in `templates/emojinary/game.html` and `tools/pictionary.py`.

## [v148] - 2026-11-13

### Added
- **Open-Source & Public-Domain Wordlists Integration for Emojinary & Pictionary (`6,949` Emojinary entries + `4,782` Pictionary entries)**:
  - Audited and integrated 5 MIT / CC0-1.0 datasets via `scripts/build_wordlists.py` into `emojinary/data/wordlists.json` (with full attribution in `emojinary/data/LICENSES.md`):
    - `dariusk/corpora` (CC0)
    - `nick-aschenbach/game-words` (MIT)
    - `imsky/wordlists` (MIT)
    - `engichang1467/word-pictionary-list` (MIT)
    - Wikidata Query Service (CC0) — Oscar-winning movies, Emmy-winning TV shows, Grammy-winning songs, and UNESCO World Heritage landmarks.
  - Expanded `EmojinaryWord.Category` (`emojinary/models.py`, migration `0002_alter_emojinaryword_category`) and room settings selector (`templates/emojinary/game.html`) to 10 categories: `movie`, `tvshow`, `song`, `phrase`, `thing`, `animal`, `food`, `person`, `place`, and `action`.
  - Upgraded `seed_emojinary` (`emojinary/management/commands/seed_emojinary.py`) to bulk-seed all curated + external entries idempotently, and upgraded `tools/pictionary.py` to draw from the curated open-source `noun`, `verb`, `adjective`, and `sentence` pools (with `wonderwords` fallback).

## [v147] - 2026-11-13

### Changed
- **Completed Priority Localization Batch (`pt`, `ru`, `pl`, `it`, `fi`, `fr`, `sv`, `sw`, `az`, `es`) & 4x Chunking Upgrade**:
  - Upgraded `scripts/translate_chunks_agy.py` (`locale/translate_with_agy.py`) default chunk size from `20` to `80` strings per `agy` invocation (cutting AI call volume by 4x), unified processing through `translations_master.csv` with priority language ordering, and refined symbol filtering so `+` and `🐺`-prefixed UI strings are translated.
  - Translated and compiled 1,767 strings across 10 priority languages, bringing coverage to 95%–99% for Azerbaijani (`az`, 98.9%), Russian (`ru`, 98.9%), Finnish (`fi`, 97.8%), Swahili (`sw`, 97.8%), Polish (`pl`, 97.6%), Spanish (`es`, 97.3%), Portuguese (`pt`, 97.0%), Swedish (`sv`, 96.5%), Italian (`it`, 96.2%), and French (`fr`, 94.9%).

## [v146] - 2026-11-13

### Added
- **Emojinary Party Game Full Revamp & Shared Room Architecture (`emojinary/`, `gamerooms/qr.py`)**:
  - **Shared Party-Game QR & URL Helper (`gamerooms/qr.py`)**: Extracted QR code data-URI generation and public URL builder into `gamerooms.qr`, shared by both Lupus and Emojinary.
  - **Persistent Player Identity & Reconnect Flow**: Replaced volatile `channel_name` player keys with persistent `player_id` (`p_1`, `p_2`, ...) and secret `token` identities, preserving scores and turn positions across mobile refreshes and disconnects. Added Room Invite QR modal (with `?pwd=` auto-authentication), Personal Reconnect QR & link (`/games/emojinary/<code>/reconnect/<token>/`), self-service live display name change (`rename_player`), and Playing Host (`is_admin`) controls (presets, settings, pause/resume/+15s timer, force-advance, kick player, transfer host, spectator toggle).
  - **Unified Chat & Guess Window + Live Progressive Emoji Hints**: Consolidated all guessing and room activity into the unified chat feed (`chat_log`) with automatic spoiler censoring (`censor_spoilers`) and word-length masking (`build_word_mask`). During guessing, the word writer can drop live additional emoji hints (`Hint #2`, `Hint #3`, ...) into the stream.
  - **Collective Prep Mode (`mode: "collective"`)**: Added a new game mode where all players simultaneously receive secret phrases and lock in their initial emoji clues in parallel (`prep` phase), followed by sequential Round Robin guessing rounds where each word writer can also drop live additional emoji hints.
  - **Smart Guess Matcher & Non-Repeating Word Pool**: Added article-insensitive (`"The Lion King"` ↔ `"Lion King"`), punctuation/hyphen-insensitive (`"E.T."` ↔ `"et"`, `"WALL-E"` ↔ `"wall e"`), partial-word, and `difflib` close-typo matching, plus `used_words` tracking so words never repeat within a match.
  - **Attempt-Level Replay Engine & JSON Export**: Recorded every player guess attempt, timestamp offset, and progressive hint in `rounds_history`, with an interactive post-game **Round-by-Round Replay Inspector**, `js-confetti` victory celebration, and `/games/emojinary/<code>/replay.json` export.
  - **Test Suite (`emojinary/tests.py`)**: Added 13 unit and async WebSocket tests covering persistent reconnects, renaming, host controls, smart matching, Round Robin progressive hints, Collective Prep mode, and Judge's Pick (`best_guess`) mode.

## [v145] - 2026-11-13

### Changed
- **Django 6.0, Wagtail 8.1 & Full Dependency Stack Upgrade**:
  - Upgraded project dependencies in `pyproject.toml` and `uv.lock` to latest upstream releases, including `django` (`5.1.7` → `6.0.10`), `wagtail` (`6.4.1` → `8.1`), `wagtail-markdown` (`0.12.1` → `0.15.0`), `celery` (`5.4.0` → `5.7.0`), `channels` (`4.2.0` → `4.3.2`), `channels-redis` (`4.2.1` → `4.3.0`), `daphne` (`4.1.2` → `4.2.3`), `django-celery-beat` (`2.7.0` → `2.9.0`), `django-celery-results` (`2.5.1` → `2.6.0`), `django-htmx` (`1.23.0` → `1.29.0`), `django-photologue` (`3.18` → `3.20`), `pillow` (`11.1.0` → `13.0.0`), `playwright` (`1.51.0` → `1.65.1`), `pytest` (`8.3.5` → `9.2.0`), `ruff` (`0.11.2` → `0.17.5`), `google-genai` (`1.68.0` → `3.3.0`), `pydantic` (`2.12.5` → `2.14.3`), and `redis` (`5.2.1` → `8.1.0`).
- **GitHub Actions Node 24 Upgrade & Orphan Process Cleanup**:
  - Upgraded all workflow actions in `.github/workflows/ci.yml` (`actions/checkout@v7`, `astral-sh/ruff-action@v4.1.0`, `astral-sh/setup-uv@v10.3.3`, `docker/login-action@v4`, `docker/build-push-action@v7`) to native Node.js 24 versions, eliminating the Node.js 20 deprecation warnings.
  - Added a `Stop Daphne background server` cleanup step (`if: always()`) in `.github/workflows/ci.yml` to cleanly terminate the background Daphne process before job teardown and eliminate the `Cleaning up orphan processes` runner warning.

## [v144] - 2026-11-13

### Fixed
- **Playwright `test_room_list_page` Case-Sensitivity Assertion & CI Annotation Filter**:
  - Updated `test_room_list_page` in `tests/playwright/test_gamerooms.py` to pass `ignore_case=True` when checking `<h1>Game Rooms</h1>` (`expect(page.locator("h1")).to_contain_text("game rooms", ignore_case=True)`).
  - Updated `.github/workflows/ci.yml` Playwright failure reporter to filter `FAILED|ERROR|AssertionError` lines so GitHub's 10-annotation limit always surfaces exact test assertions rather than pytest header lines.

## [v143] - 2026-11-13

### Fixed
- **Lupus Room Short URL Routing & Playwright Join Flow Smoke Test**:
  - Added `<str:code>/` root route (`room-root`) in `lupus/urls.py` pointing to `views.room_join` so visiting `/games/lupus/<code>/` directly serves the player join screen instead of returning a 404.
  - Updated `test_lupus_player_join_flow` in `tests/playwright/test_lupus.py` to match the `/games/lupus/<code>/play/` player URL and verify `#player-lobby-view`, `#b-tab-info`, and `#role-card`.

## [v142] - 2026-11-13

### Changed
- **Finalized Bengali & Belarusian Localization Batch and Updated Resume Reference**:
  - Completed Bengali (`bn`, 97.9% coverage, 330/337 strings) and progressed Belarusian (`be`, 39.8% coverage, 134/337 strings) catalogs, synchronizing all 64 `.po` / `.mo` binary catalogs and alias directories.
  - Updated `locale/TRANSLATION_RESUME.md` with the exact per-language completion table and resume commands.

## [v141] - 2026-11-13

### Added
- **Automated Chunked Localization Engine (`scripts/translate_chunks_agy.py`)**:
  - Built systematic CLI tool (`locale/translate_with_agy.py`) that scans CSV and PO catalogs, groups untranslated strings into context-aware chunks, spawns `agy --dangerously-skip-permissions`, and persists translations directly to disk and binary `.mo` catalogs after every chunk.
  - Configured automatic quota fallback rotation (`gemini-4-argon-medium` → `gemini-4-argon-low` → `gemini-4-argon-high` → `gemini-4-hydrogen-medium` → `gemini-4-hydrogen-low` → `gemini-4-hydrogen-high` → `claude-sonnet-5-5-medium` → `claude-sonnet-5-5-low` → `gpt-oss-120b-medium`) and pre-master CSV synchronization.
- **Expanded Multilingual Catalog Coverage**:
  - Completed and compiled full translations across Arabic (`ar`, 99.7%), Hindi (`hi`, 99.7%), Kannada (`kn`, 99.7%), Persian (`fa`, 99.4%), Greek (`el`, 98.8%), Azerbaijani (`az`, 97.6%), Basque (`eu`, 97.6%), Spanish (`es`, 96.7%), Afrikaans (`af`, 96.4%), Albanian (`sq`, 96.4%), Italian (`it`, 95.5%), French (`fr`, 93.8%), and Bengali (`bn`).

## [v140] - 2026-11-13

### Added
- **Complete 64-Language Internationalization Architecture**:
  - Generated full PO catalogs and compiled MO binary files for all 64 languages listed in the landing page selector (`af`, `sq`, `ar`, `az`, `eu`, `bn`, `be`, `bg`, `ca`, `zh-cn`, `zh-tw`, `hr`, `cs`, `da`, `nl`, `en`, `eo`, `et`, `tl`, `fi`, `fr`, `gl`, `ka`, `de`, `el`, `gu`, `ht`, `iw`, `hi`, `hu`, `is`, `id`, `ga`, `it`, `ja`, `kn`, `ko`, `la`, `lv`, `lt`, `mk`, `ms`, `mt`, `no`, `fa`, `pl`, `pt`, `ro`, `ru`, `sr`, `sk`, `sl`, `es`, `sw`, `sv`, `ta`, `te`, `th`, `tr`, `uk`, `ur`, `vi`, `cy`, `yi`).
  - Added locale aliases and BCP-47 variants (`zh_CN`, `zh_Hans`, `zh_TW`, `zh_Hant`, `he`, `iw`, `nb`, `no`, `fil`, `tl`) to guarantee full interoperability between browser headers and Django locale resolution.
  - Registered `EXTRA_LANG_INFO` in `website/settings.py` for languages missing from Django's built-in table (`tl`, `gu`, `ht`, `la`, `mt`, `yi`, `iw`, `zh-cn`, `zh-tw`, `no`).
  - Updated Lupus client language switcher (`templates/lupus/player.html`) with all 64 options, country flags, and full RTL bidirectional text isolation support for `ar`, `fa`, `ur`, `he`, `iw`, and `yi`.
  - Updated `SUPPORTED_LANGUAGES` in `lupus/translations.py` and `scripts/translations_tool.py` to maintain all 64 languages.
  - Added script `scripts/generate_all_64_locales.py` for automated compilation and synchronization of all 64 catalogs.

### Fixed
- **GitHub Actions CI PostgreSQL Service Health Check & Port Resolution**:
  - Configured PostgreSQL container health check to `--health-cmd "pg_isready -U testuser -d testdb"` to prevent auth failure on default user in GitHub Actions runner.
  - Set `POSTGRES_HOST: 127.0.0.1` and added dynamic `POSTGRES_PORT` configuration to `website/settings.py` to prevent IPv6 `::1` connection refused errors on GitHub runners.
- **CI Test Suite Coverage & `ALLOWED_HOSTS` Test Client Resolution**:
  - Configured `ALLOWED_HOSTS` in `website/settings.py` to always include `testserver` and loopback hosts, preventing `400 DisallowedHost` responses during `django.test.Client` requests.
  - Updated CI unit test step to run `USE_SQLITE=1 uv run pytest gamerooms/ lupus/ photos/ tools/ -v` covering all 242 unit tests.

## [v139] - 2026-11-13

### Fixed
- **GitHub Actions CI Pipeline Failure**:
  - Resolved `lint` job failure under `astral-sh/ruff-action@v3`.
  - Added `E501` (line-too-long) to `tool.ruff.lint.ignore` in `pyproject.toml` to prevent translatable strings and multilingual dictionaries from triggering false lint failures, aligning with Ruff documentation recommendations when using Ruff's formatter.
  - Auto-formatted codebase with `ruff format` across 100 Python source files.
  - Fixed unused imports (`F401`), unused test assignment (`F841`), and ambiguous loop variables (`E741`) in `scripts/translations_tool.py`, `lupus/tests.py`, `lupus/game_state.py`, and `scripts/add_missing_role_translations.py`.
  - Updated Playwright Lupus browser smoke tests default `PLAYWRIGHT_BASE_URL` to `http://localhost:8000` to properly target local Daphne server in CI.

## [v138] - 2026-11-13

### Changed
- **GM Dashboard Layout Overhaul (Table Next to Round Card)**:
  - Relocated the Physical Table Seating section (`#table-management-section` with the circular Ring Table and List view) from the very bottom of the page up directly adjacent to the Round Card in `#active-game-view`.
  - Implemented responsive side-by-side grid (`.gm-round-table-layout`):
    - **Desktop ($\ge 1040\text{px}$)**: 360px left sidebar for the Round Card (Phase badge, Round number steppers, Countdown Timer with quick actions, Phase buttons, and live player finger pointers) side-by-side with the Physical Table Seating stage, eliminating page scrolling during game rounds.
    - **Tablet / Mobile ($\le 1040\text{px}$)**: Seamless stacked layout keeping the Table immediately adjacent to the Round Card, instead of buried below 10 director cards, reports, and gazettes.
  - Implemented dual-slot DOM synchronization (`syncTableSlot`):
    - In active gameplay (`phase != 'lobby'`), the Table lives inside `#active-table-slot` next to the Round Card.
    - In lobby mode (`phase == 'lobby'`), the Table lives inside `#lobby-table-slot` directly below the Deck Builder and Start Game button.
  - Added unit test `test_table_placed_next_to_round_card_in_gm_dashboard` to `lupus/tests.py`.

## [v137] - 2026-11-13

### Fixed
- **GM Direct Message Player Switching Bug**:
  - Fixed `Uncaught ReferenceError: ws is not defined` in `selectGMDMPlayer` within `templates/lupus/gm_dashboard.html`, which prevented Game Masters from selecting and switching between different players in the DM modal.
  - Replaced rogue `ws` socket reference with standardized `sendAction("mark_dms_read", { player_id })`.

### Improved
- **Mobile Direct Message Interface Redesign**:
  - **Responsive Layout**: Replaced the cramped two-column layout on mobile devices ($\le 640\text{px}$) with an adaptive single-column conversation view.
  - **Mobile Player Switcher**: Added top player select dropdown (`#gm-dm-mobile-select`) and touch-friendly horizontal scrolling player pills (`#gm-dm-mobile-pills`) with status indicators and live unread badges.
  - **Input Box & Ergonomics**: Upgraded message input fields to 48px height with $1\text{rem}$ ($16\text{px}$) font size across GM Cockpit and Player Screen (preventing unwanted iOS mobile zoom).
  - **Quick Reply & Inquiry Chips**:
    - GM quick-replies: `👍 Confirmed`, `🤫 Stay Silent`, `❓ Clarify`, `⏳ Wait for Dawn`, `✅ Yes`, `❌ No`.
    - Player quick-inquiries: power check, limbo query, silence status, rule clarification.
  - **Table Seat Integration**: Added `💬 Direct Message Player` 1-tap launcher directly from the circular table seat details modal (`#player-seat-modal`).
  - **Desktop Search**: Integrated instant search filter (`#gm-dm-player-search`) into the GM DM sidebar.

## [v136] - 2026-11-12

### Added
- **Comprehensive Tunable Settings & Rules Schema (`lupus/settings_schema.py`)**:
  - Catalog of 38 granular game parameters grouped into 5 categories:
    - 🧙 **Roles & Powers**: Witch revive and poison potion inventories (0-3), Witch dual-use toggle, Sniper danger and silver bullet counts (0-5), Doctor consecutive shield cooldown, Doctor sniper save, Bodyguard self-guard & sacrifice rules, Detective investigation modes, Cupid lover bindings, Saboteur charges, Hacker scan quotas, Disgruntled ghost suppression, Wolf cub frenzy kills.
    - ⏱️ **Timers & Pacing**: Discussion timer (30-1800s), Defense timer (10-300s), Night stage timer (10-180s), Voting countdown timer (10-180s).
    - 🗳️ **Voting & Trials**: Voting system archetype (`two_stage_50pct`, `two_stage_top_n`, `simple_plurality`), Nomination threshold percentage (10-100%), Mayor variant (`public` vs `hidden`), Mayor pardon veto toggle, Self-voting allowance, Tie runoffs limit (0-5).
    - ⚰️ **Death, Limbo & Reveals**: Limbo mechanic toggle, Angel guess duration (10-180s), Death role reveal policy (Secret / Alignment / Faction / Full Role Card), Public heartbreak cause announcement, Martyrdom variant (`public` vs `hidden`).
    - 🗞️ **Gazette & Communications**: Anonymous news submissions toggle, Direct messaging toggle, Gazette posting cooldown (1-5 rounds).
  - Defined ready-to-use rule presets: `default` (Standard Lupus), `blitz` (Speed / fast pace), `chaos` (High firepower 2x potions & rampage), `competitive` (Strict mystery & closed graveyard).
  - Validation engine with boundary clamping, choice verification, and bidirectional legacy alias synchronization.
- **Game Master Settings Cockpit Modal (`#gm-settings-modal`)**:
  - Accessible via top-bar `⚙️ Settings` button.
  - Interactive search bar for instant filtering across variable names, keys, and descriptions.
  - Category pill tabs with dynamic counts (`⭐ All`, `🧙 Roles`, `⏱️ Timers`, `🗳️ Voting`, `⚰️ Death & Limbo`, `🗞️ Gazette`).
  - Granular responsive controls: toggle switches for booleans, stepper counters `[-] [val] [+]` with boundary clamping, and dropdown selects.
  - One-click preset loader (`✨ Preset: [...] -> Apply Preset`) and `↺ Reset to Defaults`.
  - Real-time Redis state synchronization pushing updates across all connected player devices.

## [v135] - 2026-11-12

### Added
- **Circular Table Turn Order Engine**:
  - Implemented `start_circular_turn_order(state, starter_id=None, direction=None)` allowing the Game Master to pick a random starting living player and a random direction (`clockwise` / "right" or `counterclockwise` / "left"), or manually choose.
  - Active queried player $X$ is prominently spotlighted across both GM Cockpit and all player screens with a golden pulsing ring, target icon, and directional turn indicators.
  - Added stepper controls (`⬅ Prev Player`, `Next Player ➔`) to advance or rewind through living players along the table circle.
- **Physical & Digital Arm/Hand-Raising System**:
  - Implemented `toggle_hand_raise(state, voter_id, candidate_id=None, raised=None, source="player"|"gm")`:
    - Players tap their screen (`✋ Raise Arm to Nominate X`) to raise or lower their hand in real-time.
    - Game Master can tap seats directly on the circular Ring Table (or quick player list buttons) to toggle hand raises for real-life players.
    - Real-time visualization: seats display floating bouncing `✋` badges, glowing gold borders, and live count vs threshold.
    - Synchronized with nomination threshold calculations and final trial execution votes.
    - Every arm raise is logged in `action_history` and recorded in the round replay breakdown (`hand_raises` mapping).
- **Winning Faction JS Confetti on Game Over**:
  - Bundled `static/vendor/js-confetti.browser.js` locally (100% offline homelab support, zero external CDN dependency).
  - Fires customized confetti explosions on the Game Over screen featuring the winning faction's distinct emojis:
    - Town: `👨‍🌾🌱🏡🎉🕊️✨`
    - Werewolves: `🐺🌕🐾🩸🌙💀`
    - Lovers: `💞❤️‍🔥💖💘🌹✨`
    - Jester: `🃏🎭🎉👑⭐🔥`
    - Serial Killer: `🔪🩸💀🖤⚡🔥`
  - Added interactive `🎉 Throw Confetti` celebration buttons in player and GM Game Over views.

## [v134] - 2026-11-12

### Added
- **Town Gazette Multi-Posting with Single-Pending Review Constraint**:
  - Relaxed former strict 1-post-per-day restriction, enabling players to submit multiple bulletins across a round or game.
  - Enforced single pending bulletin constraint: a player can only have one bulletin pending GM review at any time. If a submission is waiting, attempting to post another is cleanly prevented with an informative review notice.
  - As soon as the Game Master approves or rejects the pending submission, the player is immediately unlocked to post their next bulletin.
- **Game Master Round-Mute for Town Gazette**:
  - Implemented `toggle_player_gazette_mute(state, player_id, muted)` enabling the GM to silence disruptive players from posting to the Gazette for the rest of the round.
  - Added 1-click `🔇 Mute (Round)` and `🔊 Unmute` actions directly on pending bulletin review cards and player table rows in the GM Cockpit.
  - Displays a dedicated `🔇 Gazette Muted` badge and list of currently muted players with quick unmute.
  - Implemented automatic phase-change reset: all player gazette mutes automatically reset on every dusk (`advance_to_night`) and dawn (`resolve_night`).
- **Interactive Round-by-Round Game Replay Timeline**:
  - Implemented `build_round_timeline(state)` aggregating `action_history`, dawn reports, casualties, gazette editions, nominations, and trial execution votes into a clean chronological timeline.
  - Added interactive Replay Navigator in `templates/lupus/player.html` and `templates/lupus/gm_dashboard.html`:
    - Quick round pills (`[🌙 N0] [☀️ D0] [🌙 N1] [☀️ D1] ...`).
    - Detailed round inspection cards showing dawn reports, unmasked role casualties, published bulletins, trial voting breakdowns, and notable ability activations.
    - Added one-click `💬 Discuss in Host Chat` shortcut so players can discuss what happened directly with the GM and room.

## [v133] - 2026-11-12

### Added
- **Right-to-Left (RTL) Internationalization & Accessibility (WCAG 2.1/2.2)**:
  - Added Arabic (`ar`), Persian / Farsi (`fa`), and Urdu (`ur`) to `LANGUAGES` and `WAGTAIL_CONTENT_LANGUAGES` (now 12 supported languages total), strictly excluding Hebrew (`he`).
  - Dynamic BiDi directionality: root `<html lang="..." dir="...">` dynamically switches between `ltr` and `rtl` via Django's `get_current_language_bidi`.
  - W3C Accessibility conformance:
    - Directional navigation mirroring: chronological arrows (`←` back) mirror to `→` under `[dir="rtl"]` using CSS transforms.
    - Media controls and mathematical/technical text isolation: room codes, timers (`05:00`), and timestamps strictly isolated using `<bdi>` and `dir="ltr"` to prevent punctuation scrambling.
    - WCAG 1.4.12 typography: increased line-height (1.8) and specialized Arabic/Persian/Urdu font stack (`Noto Sans Arabic`, `Amiri`, `Vazirmatn`, `Noto Nastaliq Urdu`).
    - CSS logical properties transition: replaced directional physical properties (`margin-right`, `padding-left`) with logical counterparts (`margin-inline-end`, `padding-inline-start`, `text-align: start`).
- **Lupus Werewolf Mobile Game BiDi Presentation**:
  - Added live client-side RTL switching (`applyDirectionality(lang)`) updating `document.documentElement.dir` on the fly without disconnecting the WebSocket.
  - Room code pill and phase clock chips tagged with `dir="ltr"` and `unicode-bidi: isolate`.
  - Host Chat direct messages: player and GM messages align dynamically to flex-start/flex-end based on reading order, message text isolated with `<bdi>`, and timestamps forced to LTR.
  - Localized Lupus roles, phases, factions, statuses, and player screen UI strings for Arabic, Persian, and Urdu.
- **Translation Tooling & PO/MO Catalogs**:
  - Seeded and compiled `locale/ar/`, `locale/fa/`, `locale/ur/` GNU gettext catalogs (`django.po` and `django.mo`).
  - Exported master CSV (`locale/translations_master.csv`) and dedicated untranslated hand-off CSVs (`locale/translations_ar.csv`, `locale/translations_fa.csv`, `locale/translations_ur.csv`).
  - Added unit test suite in `gamerooms/tests.py` covering BiDi root directionality, RTL translations, and Lupus dictionary localization.

## [v132] - 2026-11-12

### Added
- **Systematic Internationalization (i18n) Across All Website Templates**:
  - Implemented `{% load i18n %}`, `{% trans "..." %}`, and `{% blocktrans %}` across all remaining template files in the platform:
    - Base & Error pages: `templates/index.html`, `templates/404.html`, `templates/500.html`, `templates/wip.html`, `templates/cv.html`, `templates/bot_privacy.html`, `templates/bot_terms.html`.
    - Photos gallery: `gallery_list.html`, `gallery_detail.html`, `photo_viewer.html`, `upload.html`, `map.html`, and partials.
    - Tools: `pictionary.html`, `ics_maker.html`, `planz.html`, `planz_full.html`, and `calendar.html`.
    - Blog: `blog_index_page.html`, `blog_post_page.html`, `post_list.html`, `post_detail.html`, and photo blocks.
    - Emojinary & Lupus: `templates/emojinary/game.html`, `templates/lupus/player.html`, `templates/lupus/gm_dashboard.html`.
  - Discovered and indexed 337 unique translatable strings, with core seed translations raising translation coverage to ~78% across 9 languages.
- **Centralized Translation Management CLI Tool (`scripts/translations_tool.py`)**:
  - `export-csv`: Generates spreadsheet-ready master CSV (`locale/translations_master.csv`) and per-language CSVs (`locale/translations_<lang>.csv`) compatible with Google Sheets and Excel (UTF-8 BOM).
  - `import-csv`: Parses translated CSV back from native speakers/Google Sheets, automatically updates GNU gettext `.po` files, and compiles binary `.mo` catalogs.
  - `status`: Displays real-time translation completion table and coverage metrics.
  - `extract`: Scans codebase for translatable strings and synchronizes catalogs.
  - `compile`: Pure-Python `.mo` binary compilation with GNU `msgfmt` verification.

## [v131] - 2026-11-12

### Added
- **Multi-Language Presentation Localization for Game Rooms & Lupus Hub**:
  - Fully translated `/games/` (`gamerooms:room-list`), `/games/lupus/` (`lupus:hub`), `/games/lupus/create/`, `/games/lupus/join/`, and legacy game room forms into all 9 supported languages (`en`, `pt`, `it`, `es`, `fr`, `el`, `ru`, `hi`, `kn`).
  - Localized room badges, lifecycle states (`Open (Lobby)`, `Running`, `Finished`, `Active`), and phase badges (`Day`, `Night`, `Voting`, `Limbo`) across views and templates.
  - Localized interactive forms, placeholders, help texts, and error/validation feedback.
- **Automated Locale Compilation**:
  - Overhauled `scripts/generate_locales.py` with full catalogs and dual-engine binary `.mo` compilation (native pure-Python + GNU `msgfmt`).
  - Added pytest suite `TestGameroomsI18n` (28 new test cases) and extended Robot Framework suite `09_internationalization.robot`.

## [v130] - 2026-11-12

### Added
- **Two-Way Private Direct Messaging (DMs)**:
  - Added discrete, real-time messaging between players and the Game Master (`send_dm`, `mark_dms_read`).
  - Added dedicated 5th tab `Host Chat` (`tab-content-chat`) on the player screen with full message feed, unread badge counter, and private composer.
  - Added `gm-dms-modal` on the Game Master Cockpit with player list conversation selector, live unread counter badge in top-bar, and direct response composer.
- **Mid-Game Waiting Player Prompt**:
  - Prominent alert banner (`#midgame-waiting-banner`) appears at the top of the GM cockpit whenever a player connects mid-game (`status="waiting"`).
  - Quick `Assign Role Now` shortcut opens role assignment with one click.
- **Mayor Executive Day Vote Veto & Self-Pardon**:
  - Mayor can now exercise executive veto to pardon themselves if voted out by town execution during the day (`was_lynched_yesterday`).
  - Added direct `👨‍⚖️ Mayor Veto / Cancel Vote` button in GM Day Voting Director (`cancel_day_vote_veto`) to immediately overturn day vote outcomes.

### Fixed
- **Mobile Bottom Navigation Dock**:
  - Modern native dock component fixed to the screen bottom (`z-index: 99999`) with proper mobile safe area inset padding (`max(env(safe-area-inset-bottom), 8px)`).
  - Clean active pill indicators, 5 tabs (`Table`, `Game`, `Chat`, `Notes`, `My Role`), and adjusted page container bottom padding to prevent content overlap.
- **Town Gazette Bulletin Visibility & Status**:
  - Resolved mobile viewport truncation and ensured submission box remains responsive.
  - Fixed misleading "submitted" notice for waiting players/spectators; displays clear waiting prompt instead.
- **Ghost & Disgruntled Ghost Lifecycle**:
  - Spirit roles only activate in night stages when an active player holds the role; leaving or removing the ghost removes the stage.
  - Haunting and suppression actions are now optional (`is_complete: True`), preventing blocked night transitions.
- **Iterative Multi-Language Localization**:
  - Localized all remaining hardcoded player screen UI strings (tabs, gazette, pointing, night rules, dawn report, timers) across 9 languages (`en`, `pt`, `it`, `es`, `fr`, `el`, `ru`, `hi`, `kn`).

## [v129] - 2026-11-12

### Fixed
- **Hacker Role Deck Builder & Selection**:
  - Restored missing `chip-hacker` toggle button in GM Dashboard Deck Builder (`templates/lupus/gm_dashboard.html`), allowing hosts to toggle and play the Hacker role.
  - Also added missing `chip-watson` (🕵️‍♂️ Watson) and `chip-saboteur_wolf` (🐺⚡ Saboteur Wolf) toggle chips in the Deck Builder HTML.
  - Added missing role pre-assignment buttons for `wolf_cub` (🐾 Wolf Cub) in Evil Team, and `martyrdom` (💣 Martyrdom) and `gull` (🕊️ The Gull) in Good Team within `manual-role-modal`.
- **Hacker Night Scan GM Interface & Real-Time Ratio Preview**:
  - Added specialized `hacker-widget` during the Hacker night stage:
    - Multi-select player toggle buttons and table-ring seat selection to pick 2–3 scan suspects.
    - Real-time evil presence ratio evaluation preview (All Evil, Majority Evil, Even Split, Minority Evil, Clean).
    - Clear selection button and scan target counter badge.
- **Hacker Player Screen Secret Intelligence Notes**:
  - Enhanced player view for Hacker to display scan mission instructions on Night 0 and live evaluated scan intel (`state.hacker_result`) during daytime deduction.
- **Engine Night Resolution & Day Voting Interlock**:
  - Automatically locks Day 1 voting when Hacker is in play or scan intelligence is announced, keeping Day 1 reserved for deduction and suspicions.
  - Updated Night 0 resolution to announce Hacker Intel in the dawn report immediately following the scan.

### Testing
- Added unit tests in `TestLupusV129HackerDeckAndScan` in `lupus/tests.py` verifying HTML markup, Hacker dealing, scan calculation, and day voting lock (172 passed in `pytest`).
- Verified all 47 Robot Framework game simulation scenarios pass.

## [v128] - 2026-11-11

### Added
- **Comprehensive Internationalization (i18n) Supporting 9 Languages**:
  - Full platform and game client localization across 9 languages: English (`en` - main/default), Portuguese (`pt`), Italian (`it`), Spanish (`es`), French (`fr`), Greek (`el`), Russian (`ru`), Hindi (`hi`), and Kannada (`kn`).
  - Added font fallbacks for non-Latin typography (`Noto Sans Devanagari`, `Noto Sans Kannada`, `Nirmala UI`) in base template layout.
- **Strict Separation of Concerns & Engine English Invariance**:
  - Internal game state, Redis storage keys, player attributes (`role`, `status`, `faction`), phases, rule mechanics, and action tapes remain 100% in canonical English.
  - Localization occurs exclusively at the serialization and presentation boundary (`get_sanitized_player_view` and `get_gm_view`).
- **Complete Role Catalog Translations (29 Roles)**:
  - Translated all 29 roles across all 9 languages in `lupus/translations.py`: localized display names, descriptions, objectives, day tips, night tips, and pro tips.
  - Localized lookups for player statuses (`Vivo`, `Morto`, `В лимбе`, `ಜೀವಂತ`, etc.), factions (`Aldeões`, `Lupo Mannaro`, `ತೋಳಗಳು`, etc.), phases (`Votação do Dia`, `Vote du Jour`, etc.), and UI strings (`hold_to_peek`, `release_to_hide`, `secret_role`).
- **Player Screen Dynamic Localization & Privacy Shield**:
  - Added `#player-lang-select` language switcher dropdown in top app bar.
  - Supported dynamic WebSocket language updates (`action: "set_player_language"`) allowing live switching without page reloads.
  - Localized privacy shield text (`#shield-title`, `#shield-desc`), status badges (`#my-status-badge`), and phase badges on the player screen.
- **Django Core i18n & Wagtail Readiness**:
  - Configured `LocaleMiddleware`, `LANGUAGES` tuple, and compiled binary gettext message catalogs (`locale/*/LC_MESSAGES/django.mo`) for all 9 languages.
  - Enabled Wagtail multi-locale infrastructure (`WAGTAIL_I18N_ENABLED = True`, `WAGTAIL_CONTENT_LANGUAGES`).
- **Testing**:
  - Added `TestLupusInternationalization` in `lupus/tests.py` verifying state invariance and presentation boundary translations (170 passed in `pytest`).
  - Added `tests/robot/lupus/suites/09_internationalization.robot` simulating simultaneous multi-lingual players in a single match and dynamic language switching (47 passed in Robot Framework).

## [v127] - 2026-11-11

### Added
- **Mid-Game Joiners & Near-GameOver Edge Cases Simulation Suite (`tests/robot/lupus/suites/08_midgame_joiners.robot`)**:
  - Added dedicated Robot Framework simulation test suite covering 7 distinct late-arrival and near-gameover edge cases.
  - Added keywords in `LupusLibrary`: `Assign Midgame Role`, `Pending Gameover Winner Should Be`, `Pending Gameover Should Be None`, `Living Players Count Should Be`, `Pair Lovers`, `Check Win Condition`.
  - Added 8 unit tests in `lupus/tests.py` under `TestMidgameJoinerAndNearGameoverEdgeCases`.

### Fixed
- **Unassigned Mid-Game Joiner Status**:
  - Late players joining mid-game (`phase != "lobby"`) now enter with `status="waiting"` rather than `"alive"`, preventing unassigned spectators from distorting living player counts, day voting thresholds, or wolf parity calculations.
- **Dynamic Pending GameOver Invalidation on Mid-Game Role Assignment**:
  - `assign_midgame_role` resets `pending_gameover = None` when the game is still active, allowing `check_win_condition` to re-evaluate whether a new Confirmed Traveler or Town player breaks parity and saves the village.
- **Successor (Understudy) Heartbreak & Role Inheritance at Dawn**:
  - Prevented double-killing lovers when a waiting Successor steps in to inherit a fallen Lover's role and binds to the surviving partner.
  - Added explicit announcement in the dawn report when a Successor steps in to avert heartbreak or inherit a fallen player's role.
  - Day vote elimination message accurately acknowledges when a Successor stepped in to avert lover heartbreak.
  - Standard roles assigned mid-game explicitly activate status as `"alive"`.
  - Joined players or role assignments after `phase="gameover"` strictly preserve finished state and recorded winner.

## [v126] - 2026-11-11

### Added
- **Public vs. Hidden Martyrdom Variations (`martyrdom_type`)**:
  - **Public Variety (`public`)**: Instant loud grenade detonation. When eliminated (by village vote or night attack), the grenade explodes immediately in the village square, taking down their primed target in public with a town-wide announcement. If unprimed, presents a live detonation picker.
  - **Hidden Variety (`hidden`)**: Stealthy delayed revenge trap. When eliminated (day or night), death remains silent with no public grenade leak. On the **immediate following night**, a dedicated secret night stage (`martyrdom`) prompts the deceased martyr to designate an explosive booby trap victim. Detonates at dawn alongside night casualties unless protected by Doctor.
  - **One-Night Revenge Window**: Enforced one-night limit; after dawn of the subsequent night, `pending_hidden_martyrdom` is retired.
  - **Bluff Pause**: On all other nights (or if Martyr is alive or not in play), the GM cockpit displays the standard 5–10s bluff pause to avoid leaking the Martyr's status.
- **Cockpit Role Builder Enhancements**:
  - Added `chip-martyrdom` with inline variation toggle (`📢 Public (Instant)` vs `🔒 Hidden (Night Trap)`).
  - Added `chip-wolf_cub` (🐾) and `chip-gull` (🕊️) into GM deck builder with complete metadata.
  - Added night review summary entry for Martyrdom explosive booby trap.
- **Frontend Testing & Smoke Suite**:
  - Built lean Playwright smoke tests (`tests/playwright/test_lupus.py`) verifying Lupus hub rendering, GM room creation, and player join/privacy peek shield, adhering to Carson Gross's *"Codin' Dirty"* testing philosophy.
  - Added host environment fallback in `tests/playwright/conftest.py` ensuring clean pytest execution across environments without FHS browser dependencies while relying on the ultra-fast (1.4s) Robot Framework simulation suite for rules verification.
- **Testing**:
  - Added unit tests in `lupus/tests.py` covering hidden martyrdom night trap resolution, one-night window expiration, and Doctor protection immunity.
  - Added Robot Framework scenario in `tests/robot/lupus/suites/07_roles_special_pack.robot` (37 passed).

## [v125] - 2026-11-11

### Added
- **Wolf Cub Role (`wolf_cub`, Werewolf Pack, 🐾)**:
  - Added beloved pup of the wolf pack to `ROLE_REGISTRY` and demo deck (`Filhote de Lobo`).
  - **Carnage Rampage Trigger**: When the Wolf Cub dies (via day execution, vigilante sniper, witch poison, or serial killer), the wolf pack enters an enraged frenzy (`state["wolf_cub_rampage"] = True`).
  - **Double Kill Night Hunt**: On the following night, the Werewolves hunt stage prompts the wolves for two victims, and `resolve_night` eliminates both chosen targets (with Bodyguard, Doctor, and Gull interactions).
- **Martyrdom Role (`martyrdom`, Town, 💣)**:
  - Call of Duty inspired perk! When eliminated (at night or executed by the village), drops a live grenade taking down one chosen player with them.
  - Players can prime their live grenade target in advance on their phone screen.
  - If eliminated without a primed target, GM dashboard and player screens present an interactive live grenade detonation picker.
- **The Gull Role (`gull`, Town ➔ Werewolf, 🕊️)**:
  - Based on "The Cursed" from Ultimate Werewolf.
  - Naive villager who starts aligned with Town and inspects as Good to the Detective.
  - **Nocturnal Infection**: If attacked by werewolves at night without Doctor protection, they do not die — they are secretly converted into a Werewolf (`faction: FACTION_WOLVES`, `gull_converted: True`).
  - After conversion, Detective inspects them as Evil, and their phone secret role view notifies them they are now a Wolf.
  - Doctor protection successfully shields The Gull from infection and death.
- **Robot Framework Test Suite (`07_roles_special_pack.robot`)**:
  - Added 4 end-to-end simulation tests covering Wolf Cub double-kill rampage, Martyrdom revenge live grenade, The Gull werewolf bite conversion, and Doctor protection immunity.
  - Extended `LupusLibrary.py` with `Wolves Attack With Rampage`, `Martyrdom Primes Target`, and `Player Faction Should Be`.

## [v124] - 2026-11-11

### Added
- **Portuguese 22-Role Demo Room**:
  - Replaced the 10 English demo players with all 22 playable Lupus roles with authentic Portuguese names (`Lobisomem`, `Lobo Alfa`, `Silenciador`, `Incriminador`, `Lobo Sabotador`, `Vidente`, `Watson`, `Médico`, `Guarda-Costas`, `Anjo`, `Anjo da Morte`, `Vigilante`, `Presidente`, `Bruxa`, `Amante 1`, `Amante 2`, `Cupido`, `Bobo da Corte`, `Assassino em Série`, `Caçador de Lobos`, `Hacker`, `Aldeão`).
  - Added NFKD unicode normalization (`normalize_text_for_matching`) so Portuguese accented names (`Médico`, `Aldeão`, `Assassino em Série`, `Caçador de Lobos`) match their role keywords 100% reliably.
  - Enabled Framer role in registry (`lupus/roles.py`).
- **Room Lifecycle States (`open`, `running`, `finished`)**:
  - Added `status` field to `gamerooms.models.Room` with database index and choices `open`, `running`, and `finished`.
  - Added migration `gamerooms/migrations/0003_room_status.py`.
  - Synchronized `state["status"]` across `create_initial_state` (`open`), `start_game` (`running`), `trigger_game_over` (`finished`), and `create_next_game_lobby`.
- **Automatic Room Title Incrementing (`increment_room_title`)**:
  - Automatically appends `" 2"` or increments trailing numbers (e.g. `"someones birthday"` ➔ `"someones birthday 2"` ➔ `"someones birthday 3"`).
- **Seamless Player Migration & WebSocket Redirection**:
  - Implemented `create_next_game_lobby`: creates the next room in `open` status, marks the existing room as `finished`, and moves all players across while preserving their reconnect tokens, player IDs, and table seating order.
  - Channels WebSocket broadcast `room.redirect`: automatically redirects GM cockpit and all connected players to the new room URL.
  - Added automatic forwarding in `gm_dashboard`, `room_play`, and `room_join` when visiting a room that has a `next_room_code`.
- **Finished Rooms Archive on Lupus Hub**:
  - Separated active games (`open`, `running`) from past finished games on `templates/lupus/hub.html` with direct links to GM cockpit and replay export.
- **Enhanced `clear_games` Management Command**:
  - Updated `clear_games` command to flush both `emojinary:game:*` and `lupus:*` Redis/Valkey keys alongside database rooms and sessions.

## [v122] - 2026-11-11

### Added
- **Robot Framework Game Simulation Testing Framework**:
  - Implemented headless in-memory simulation engine [`LupusSimulator.py`](file:///home/msilva/projects/marco-silva.com/tests/robot/lupus/LupusSimulator.py) using a dictionary-backed `MockRedis` to run multi-round Lupus sessions in milliseconds without external daemons.
  - Developed high-level Robot keyword library [`LupusLibrary.py`](file:///home/msilva/projects/marco-silva.com/tests/robot/lupus/LupusLibrary.py) with intuitive DSL keywords (`Given A New Game`, `Player Joins As`, `Wolves Attack`, `Doctor Protects`, `Sniper Shoots`, `Night Resolves`, `Day Voting Begins`, `Final Vote Is Tallied`).
  - Added 6 simulation test suites with 32 automated scenarios under `tests/robot/lupus/suites/`:
    - `01_roles_lethal.robot`: Werewolves, Serial Killer, Sniper (Danger & Silver), Death Angel, Saboteur Wolf.
    - `02_roles_protection.robot`: Doctor, Bodyguard single and double intercept, Witch revive, Angel limbo mechanic.
    - `03_roles_information.robot`: Detective, Alpha Wolf passive camouflage, Framer misdirection, Silencer.
    - `04_roles_social_and_power.robot`: Public Mayor immunity & 2x vote weight, Hidden Mayor, Mayor night veto, Innocent Lovers heartbreak, Jester solo victory.
    - `05_game_cycles.robot`: Multi-round game progression, voting runoff & double-tie peace, room lobby archival.
    - `06_regressions.robot`: v121 simultaneous resolution, dual witch potions, silenced voter rights, limbo voter restrictions.
- **Deterministic Action History Tape & Replay Export**:
  - Structured event recording (`state["action_history"]`) across room creation, player joins, role dealing, night actions, and day trials in [`lupus/game_state.py`](file:///home/msilva/projects/marco-silva.com/lupus/game_state.py).
  - Added `💾 Export Replay JSON` and `📋 Copy Replay Tape` buttons in the GM cockpit navigation bar and Live Activity Log header (`templates/lupus/gm_dashboard.html`).
  - Added HTTP export endpoint at `GET /games/lupus/<code/export-replay/`.
- **Replay CLI & Auto-Converter (`lupus/replay.py`)**:
  - Built CLI runner for inspecting exported games (`--summary`), verifying deterministic execution headlessly (`--verify`), and auto-generating reproducible `.robot` test files (`--to-robot`) from bug reports and live sessions.

### Fixed
- **Framer Night Action Recording**:
  - Added missing `stage_id == "framer"` handler to `record_gm_night_action` so Game Master finger-pointing records Framer targets accurately.
- **Jester Solo Victory State**:
  - Set `state["winner"] = "jester"` directly alongside `pending_gameover` when the Jester is executed by town vote.

## [v121] - 2026-11-11

### Fixed
- **Simultaneous Night Action Resolution for Alive Powers (Witch & Living Roles)**:
  - Fixed night resolution so that all players who started the night alive have their recorded powers execute simultaneously at dawn, even if the player is attacked and killed during that same night.
  - Specifically fixed the Witch: if the Witch was alive and is attacked/killed tonight by Wolves, Serial Killer, or Vigilante, her recorded potions (reviving a soul in Limbo and/or poisoning a living player) now successfully take effect at dawn instead of being wrongly cancelled.
  - The Witch cannot self-heal if attacked tonight (she still dies or enters Limbo alongside her potion victims).
  - Preserved no-op rule for non-living states: if the Witch was already dead or hovering in Limbo before the night began, or is suppressed by a Ghost/Saboteur, her recorded potion actions silently no-op.

## [v120] - 2026-11-10

### Changed
- **Distinct Role Emojis Across UI and Game State**:
  - **Alpha Wolf (`alpha_wolf`)**: Updated emoji to Gorilla `🦍` (replacing `👑`), distinguishing pack leadership from royalty/host icons.
  - **Framer (`framer`)**: Updated emoji to Face with Spiral Eyes `😵‍💫` (replacing `🎭`), visually highlighting hypnotic misdirection.
  - **Death Angel (`death_angel`)**: Updated emoji to Skull `💀` (replacing `👼🗡️`), cleanly signifying execution of souls hovering in Limbo.
  - **Mayor (`mayor`)**: Updated emoji to Man Judge `👨‍⚖️` (replacing `🎖️`), reinforcing daytime executive voting authority and immunity.
  - **Distinguished Lover Emojis**:
    - **Innocent Lovers (`lover`)**: Revolving Hearts `💞` for the bonded Town citizen couple across deck chips, pre-assign modal, night stages, table nodes, and secret notes.
    - **Cupid (`cupid`)**: Bow & Arrow `🏹` for the neutral matchmaker who binds obsessive lovers.
    - **Obsessive Lovers (`obsessive_lover` / Cupid victims)**: Heart on Fire `❤️‍🔥` across player secret cards, table seat nodes, and victory game over announcements.
    - **Wolf Hunter (`wolf_hunter`)**: Bow & Wolf `🏹🐺` distinguishing solo vigilante hunting from Cupid's matchmaker bow.

## [v119] - 2026-11-10

### Fixed
- **Mayor Veto Status Check**: Fixed conditional evaluation order in the GM night stage view so that when nobody was executed yesterday (`last_lynched_id is None`), it accurately displays `ℹ️ Nobody was executed yesterday. No victim available to pardon.` rather than erroneously warning that the Mayor had already vetoed the person.
- **Hacker Intel Announcement**: Decoupled Hacker Intel dawn reporting from hardcoded Round 1: Intel is now announced on the dawn immediately following the scan regardless of round number, and marked as announced.
- **Full Resolution Report in Activity Log**: Dawn resolution reports are now systematically appended to the GM Live Activity Log (`state["events_log"]`), detailing all night casualties, Limbo transitions, silenced players, Hacker intel, and Gazette bulletins.

### Added
- **Dual Witch Potions Selection**:
  - Redesigned Witch night interface to feature two dedicated, independent targets:
    - **🧪 Revive Potion**: Restores souls currently in Limbo back to living status (or saves tonight's wolf attack victim).
    - **☠️ Poison Potion**: Targets living players only.
  - The Witch stage is always callable by the GM for natural bluffing and table scripts; if the Witch is not alive, any recorded actions silently no-op during night resolution without revealing dead roles.
- **Final Night Stage Transition**:
  - Transformed the "Next Stage &rarr;" button on the final Dawn Review summary stage into `☀️ Wake Town (Resolve Night)` with green accent styling, executing `resolveNight()` seamlessly.

## [v118] - 2026-11-10

### Added
- **Death Angel Standalone Role Card**:
  - Separated Death Angel from being an Angel add-on into an independent Good Team role card in the deck builder.
  - Removed mandatory Angel requirement / demotion to citizen: Death Angel can now be assigned and dealt in games without an Angel (acting harmlessly like a citizen if no souls enter Limbo).
  - Updated pre-assignment manual modal with complete role listings including Framer and Cupid (Matchmaker).
- **Game History Archiving & Full Gazette Reset**:
  - `return_to_lobby` archives completed games into `state["game_history"]` capturing game number, timestamp, rounds played, winner, and full player rosters with roles, factions, and survival statuses.
  - Gazette submissions (`news_bulletins`, `approved_news_bulletins`), player bulletin limits (`last_news_post_round`, `used_dead_news_bulletin`), and player finger points are thoroughly wiped clean upon returning to the lobby or starting a new game.

### Changed
- **Ring Table Seating with GM Podium**:
  - Streamlined table layouts to exclusively use the open **Ring Table** (with GM podium anchored at the bottom) and the accessible **Card List** view, removing the overlapping Figure U mode.
  - Symmetrically distributed seats along an elliptical arc without corner overcrowding or node overlaps.
- **Eye-Contact / Recognition Night Stages**:
  - Non-targeting night stages (`lovers_meet`, `watson_intro`, `wolves_meet`) are designated as `no_target: True`.
  - GM night stage view hides target selection dropdowns and displays clear visual-check banners (`👀 Visual / Eye-Contact Only (No target action required)`), preventing accidental target registrations when tapping seats.
- **Hacker Night Scheduling**:
  - Hacker scan is strictly scheduled for Round 0 (Night 0) only, with scan intel announced on Day 1 dawn, eliminating redundant Night 1 scan steps.
- **Live Finger Pointers Placement**:
  - Relocated live finger pointers box right inside the Phase & Round controls card for instant visibility when the GM conducts table votes or suspect accusations.

## [v117] - 2026-11-10

### Added
- **Mayor Vote-Canceling Power Toggle (`mayor_can_cancel_vote`)**:
  - Both Public and Hidden Mayors can independently have the power to cancel the vote (executive pardon veto) enabled or disabled.
  - Added inline toggle to Mayor role chip in deck builder (`[ ⚖️ Cancel: ON ⇄ ]` vs `[ 🚫 Cancel: OFF ⇄ ]`).
  - Synced to player role descriptions and night execution veto permissions.
- **Pre-Assignment List & Indicators**:
  - Added missing roles `death_angel` and `wolf_hunter` to pre-assignment role picker modal.
  - Added dynamic status banner in modal showing player's current pre-assignment (`🎯 Currently Pre-assigned` vs `🎲 Random / Unassigned`).
  - Added active highlight (`✓ [Role] [Assigned]`) on current pre-assignment and subtle claimant tags (`[Role] (Pre-assigned: Alice)`) when a role is already claimed by another player at the table.
  - Added live header badge (`🎯 X Pre-assigned`) and seating node highlights (`.u-seat-node.is-preassigned`) on table diagram.
  - Enhanced name auto-assign keywords for `death_angel` ("death angel", "dark angel") and `wolf_hunter` ("wolf hunter", "lone hunter").

### Changed
- **Divider-Based GM Dashboard Layout**:
  - Replaced bulky enclosed card boxes (`.card-box`) with sleek horizontal section dividers (`.gm-section`).
  - Eliminated side whitespace padding to maximize horizontal density for role grids, table seating diagrams, and player controls on both mobile and desktop.

## [v116] - 2026-11-10

### Changed
- **Inline Extended Role Pills for Tuning & Variations**:
  - Replaced separate tuning sub-cards with seamless inline-extending pill chips in the lobby deck builder grid (`.role-toggle-chip.extended`).
  - **Mayor**: Pill extends when active to include an inline mode toggle (`📢 Public (Immune) ⇄` vs `🕵️ Hidden ⇄`).
  - **Sniper / Vigilante**: Pill extends when active to display danger (`💥`) and silver (`✨`) bullet steppers inline.
  - **Angel**: Pill extends when active to include an inline `+🗡️ Death Angel` add-on toggle button.
  - **Serial Killer**: Pill extends when active to toggle between `🔪 Solo Win ⇄` and `🎯 Wolf Hunter ⇄`.
  - Removed separate detached chips for Death Angel and Wolf Hunter, keeping the role selection grid tight, cohesive, and perfectly aligned across mobile and desktop.

## [v115] - 2026-11-10

### Added
- **Pre-Game Role Card Tuning UI**: Integrated role tuning controls directly on role chips/cards in the pre-game deck builder instead of the room creation page:
  - **Vigilante / Sniper Bullets Stepper**: Live steppers for Danger Bullets and Silver Bullets directly under the active Sniper card, automatically syncing to settings and player inventories.
  - **Mayor Variation Selector**: Live toggle between **Public Mayor** and **Hidden Mayor** on the Mayor card.
- **Public Mayor Lynching Immunity**:
  - A Public Mayor cannot be voted out by town execution ("public mayor can't be voted out"). If the Public Mayor receives the highest vote tally, executive immunity activates, the execution fails, and the town proceeds to night peacefully.
  - Public Mayor identity is confirmed publicly to all players and retains double voting power (`2x`).
- **Hidden Mayor Mechanic**:
  - Hidden Mayor keeps their role secret, votes with standard `1x` weight, and can be voted out normally (or exercise their 1-time pardon veto at night).
- **Lobby Grid Additions**: Added `Death Angel` to the Good Team toggle grid and `Wolf Hunter` to the Neutral Team toggle grid with custom pill rendering in the deck roster.

### Changed
- **Create Room Page Streamlining**: Removed danger and silver bullet inputs from `templates/lupus/create.html` in favor of in-lobby role card tuning.
- **Roster Tag Labels**: Dynamic deck roster tags now display tuned parameters (e.g. `🎯 Sniper (1D, 0S)`, `🎖️ Public Mayor`, `🎖️ Hidden Mayor`).

## [v114] - 2026-11-10

### Added
- **Night 0 & Day 0 Initial Sequence**: Introduced peaceful Night 0 (weapons holstered; wolves meet, lovers awaken, Watson identifies Detective, Hacker scans suspects) followed by Day 0 (discussion only, voting locked). Normal lethal night begins on Night 1; Day 1 reveals Hacker intel and unlocks voting.
- **Death Angel Role (`death_angel`)**: Good-aligned role dependent on a living Angel. Can directly strike a player in Limbo to permanent death. Can strike from Limbo! (Demotes to Citizen if room lacks an Angel).
- **Wolf Hunter Role (`wolf_hunter`)**: High-stakes lone hunter. If they strike a wolf at night, the wolf dies; if they strike a non-wolf, the hunter dies of backfire instead.
- **Quantified Role Reveal on Death**: Settings option (`0`: None, `1`: Alignment, `2`: Faction, `3`: Full Role). In Limbo games, revelation strictly triggers on permanent death ("death death"), never during Limbo.
- **Quantified Sniper Ammo**: Separate danger bullets and silver bullets pools configurable in settings and tracked per player inventory.
- **Integrated Limbo Night Stage (`limbo_angel_guess`)**: Dedicated night stage before Dawn Review where the GM processes limbo souls one-by-one for their Angel guess. If the Angel is dead, all remaining limbo souls pass permanently to death at dawn.
- **Real-Time Player Pointing**: Players can point at other players from mobile (`Alice 👉 Bob`); displayed live in the GM cockpit and auto-cleared on phase/stage shifts.
- **GM Coroner's Report / Gazette Leak**: Game Master can leak a fallen player's alignment or full role directly to the Town Gazette.
- **Tutorial Categorization**: Grouped all roles in the tutorial into 4 distinct categories: 🟢 Good, 🔴 Bad, 🟡 Neutral/Solo, and 🟣 Add-on/Midgame.

### Changed
- **Simplified Alignment Wording**: Simplified Detective inspection and logs from `"Good / Innocent"` to `"Good"` and `"Evil / Enemy"` to `"Evil"`.
- **Cupid & Lovers Cleanup**: Removed duplicate `obsessive_lover` from dealable decks; Cupid creates obsessive lovers dynamically while `lover` represents starting Innocent Lovers.
- **Midgame Add-ons Segregation**: Marked `traveler`, `ghost`, `disgruntled_ghost`, and `successor` as midgame-only, preventing them from being dealt in pre-game decks.
- **Unassigned Role Card**: Hidden the "How to Play My Role" guide button when a player has no role assigned.

## [v113] - 2026-11-10
- Active rooms hub at `/games/lupus/` and `/lupus/` redirects.
- Demo players named after their roles with lobby role pre-assignment & name-based auto-assignment.
- Danger bullet backfire fix (shooter dies of guilt, innocent target survives unharmed).
