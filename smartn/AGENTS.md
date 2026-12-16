# AGENTS.md — smartn (Push-Your-Luck Smart Trivia Engine)

This document contains operational instructions, architecture invariants, and reference schemas for AI coding agents modifying the `smartn/` module.

---

## 1. Overview & Mechanics

`smartn` is a real-time multiplayer push-your-luck trivia party game engine:
- Each card has $N$ hidden answers (typically 10 capsules) covering a prompt.
- **Push-Your-Luck**: Opening a correct answer adds +1 point to the player's round basket. The player can choose to **Pass & Bank** their basket points safely or continue. Opening an incorrect answer busts the player (losing their basket) and eliminates them for the rest of the card.
- **Order (1 to 10 Sequence) Mode**: Players pick any capsule in any order and select its predicted sequence rank (`#1` to `#N`). Revealed ranks are dynamically disabled.
- **Single-Device Couch Pass & Play**: A single device can be passed around the couch; offline players (`is_couch: true`) participate in the turn order without individual devices.
- **Direct Tap-to-Override**: Host or couch players can tap ANY revealed capsule on ANY question type to open `#modal-override-outcome` and flip the result between `Correct (+1 pt)` and `Wrong (Bust)`.

---

## 2. Key Files Map

| File | Purpose |
| :--- | :--- |
| `smartn/game_state.py` | State lifecycle, Redis persistence, `pick_capsule`, `pass_turn`, `host_arbitrate`, `_deal_next_card`, `get_sanitized_player_view`. |
| `smartn/consumers.py` | Async WebSocket consumer handling client actions and broadcasting sanitized snapshots. |
| `smartn/questions.py` | Question deck loader (`_base_deck()` reads `SmartNCard` rows with `status=published`, offline fallback to JSON seeds), pack/type/difficulty/Finnish-specificity filtering, and per-language content localization via `lang=` (`smartn/deck_i18n.py`). |
| `smartn/data/decks/` | Canonical JSON seed files (`geo.json`, `science.json`, `media.json`, `food.json`, `sports.json`, `history.json`, plus digitized `historia.json`, `internetkulture.json`, `luonto.json`, `sciencefi.json`, `kysymykset.json`; 757 cards total), including `is_finnish_specific` and `difficulty`. |
| `smartn/deck_i18n.py` | Loads `smartn/data/deck_i18n/<lang>.json` catalogs and merges translated prompt/item fields into cards with per-field English fallback; aliases are never localized. |
| `smartn/models.py` | `SmartNCard`/`SmartNCardItem`: unified database single source of truth for all SmartN cards (`source`: `curated`/`digitized`/`manual`; `status`: `published`/`draft`; `is_finnish_specific` bool; `difficulty`: `easy`/`medium`/`hard`/`very_hard`); migrations `0004`/`0005` add & backfill classification fields; `structural_problems()` enforces the playability contract. |
| `smartn/admin.py` | Full-catalog Django admin for all SmartN cards: pack/source/status/type/difficulty/Finnish-specificity filters, item search, item inlines, validated publish/unpublish + Finnish-flag actions, auto-revert guard on save. |
| `smartn/management/commands/sync_smartn_cards.py` | Idempotently syncs `smartn/data/decks/*.json` into `SmartNCard`/`SmartNCardItem` (`--pack`, `--overwrite`, `--reset-digitized`, `--dry-run`; never overwrites `manual` cards). |
| `scripts/classify_smartn_decks.py` | Two-pass CT 104 local-LLM QA & difficulty classifier (`is_finnish_specific` bool pass followed by `difficulty` pass clamping Finnish-specific cards to `very_hard`). |
| `scripts/translate_smartn_decks.py` | Zero-cloud-token CT 104 local-LLM deck translator (chunked cards, slot validation, resumable catalogs). |
| `templates/smartn/game.html` | High-density tactile frontend, `#modal-order-rank`, `#modal-override-outcome`, GM slide-out drawer, optimistic click locking. |
| `smartn/tests.py` | Unit tests for game flow, zero-spoiler projection, rank picking, couch player management, and outcome overrides. |

---

## 3. Core Architectural Invariants

### 1. Zero-Spoiler State Sanitization
In `get_sanitized_player_view`:
- For every capsule in `state["card"]["items"]`:
  - If the capsule is NOT in `revealed_capsules` and the round is NOT in `round_summary` or `gameover`:
    - `value` MUST be `None`.
    - `is_correct` MUST be `None`.
    - `explanation` MUST be `None`.
    - `guessed_value` MUST be `None`.
- Never broadcast raw card items to clients during the `playing` phase!

### 2. Universal Shuffling on Card Deal
In `_deal_next_card(state)`:
- Items on **all** question types (`order`, `number`, `match`, `true_false`)—including AI-generated cards from `generate_smartn_ai_card()`—MUST be shuffled via `random.shuffle(items)` and re-indexed `item["slot"] = idx` ($1 \dots N$).
- Never deal cards in authored order, or chronological year and rank sequence will leak across physical slots 1..10!
- AI round commentary (`ai_commentary`) MUST remain masked (`""`) in `get_sanitized_player_view()` outside `round_summary` / `gameover`.
- `match_smartn_chat_with_ai()` receives only unrevealed `{slot, label}` dictionaries (never secret values or explanations).

### 3. Click Locking & Idempotent Actions
- Frontend must maintain `isPickingSlot = true` during capsule reveal requests with a 3-second failsafe timeout.
- Backend `pick_capsule` and `pass_turn` must handle duplicate rapid clicks idempotently without raising red error toasts.

### 4. No Inline Crown Emojis (`👑`)
- Never render inline crown buttons in `.capsule-actions` or capsule rows. Host arbitration on revealed capsules is triggered by tapping the capsule directly.

### 5. Revealed Capsule Outcome Override
In `host_arbitrate`:
- Must support overriding already revealed capsules.
- Flipping Wrong $\rightarrow$ Correct: Restores player status to `active`, awards +1 pt to round basket (or score in `round_summary`).
- Flipping Correct $\rightarrow$ Wrong: Sets player status to `busted`, resets basket to 0, advances turn if it is that player's turn (or deducts 1 from banked score if in `round_summary`).
- Automatically resolves target player from prior `revealed_by` if `target_player_id` is omitted.

---

## 4. WebSocket Protocol Reference

### Inbound Actions (`SmartNConsumer`)

```json
// Pick capsule
{"action": "pick_capsule", "slot": 3, "prediction": "#1"}

// Pass & Bank points
{"action": "pass_turn"}

// Direct outcome override (Host / Couch mode)
{"action": "host_arbitrate", "slot": 1, "mark_correct": false, "target_player_id": "p1"}

// Fact-check / explain an already-revealed capsule (strictly rejects unrevealed slots)
{"action": "ai_clarify_capsule", "slot": 1, "question": "Why is this ranked here?"}

// Add offline couch player
{"action": "add_offline_player", "name": "Bob"}

// Update settings (Host only)
{"action": "update_settings", "settings": {"pack": "geo", "type_filter": "order", "mode": "single_device"}}

// Advance round
{"action": "next_round"}

// Draw a fresh card (AI-preferred when AI enabled or triggered via GM drawer)
{"action": "reroll_card"}

// Reset to lobby
{"action": "reset_game"}
```

AI settings: `ai_cards`, `ai_chat_matching`, `ai_commentary`, and `custom_theme` (max 80 chars). Consumers emit `ai_thinking` / `ai_thinking_done` `game_event` frames during AI card generation.

---

## 5. Test Execution

Run all SmartN tests:
```bash
USE_SQLITE=1 USE_INMEMORY_CHANNELS=1 uv run pytest smartn/tests.py
```
Lint & Format:
```bash
uv run ruff check smartn/ && uv run ruff format --check smartn/
```
