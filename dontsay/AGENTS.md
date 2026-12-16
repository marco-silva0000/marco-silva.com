# AGENTS.md — dontsay ("Don't Say the Same Thing as Me" Party Game)

This document contains operational instructions, architecture invariants, and reference schemas for AI coding agents modifying the `dontsay/` module.

---

## 1. Overview & Mechanics

`dontsay` is an anti-hivemind word collision party game:
- Players receive a category prompt (e.g. *"Name a European capital"*, *"Name a green fruit"*).
- Players secretly submit one answer before the timer expires.
- **Collision Rule**: Players who submit matching or similar answers **clash** and receive 0 points (or -50 in Harsh mode).
- **Uniqueness Rule**: Players who submit unique valid answers score +100 points (+50 obscurity bonus for rare answers).
- **"The ME" Mode**: A designated player ("The ME") submits their answer first. All other players must submit answers that do NOT collide with "The ME". Players who collide with "The ME" are eliminated until 1 survivor remains!

---

## 2. Key Files Map

| File | Purpose |
| :--- | :--- |
| `dontsay/game_state.py` | State lifecycle, Redis persistence, answer clustering, clash detection, scoring, AI adjudication. |
| `dontsay/consumers.py` | Async WebSocket consumer handling secret submissions, oral rounds, arbitration, and prompt suggestions. |
| `gamerooms/prompt_engine/` | Prompt generation, linguistic synthetics, cardinality brackets, and fuzzy similarity evaluator. |
| `templates/dontsay/game.html` | Client interface, countdown animations, synchronized submission, reveal cards, host arbitration grid. |
| `dontsay/tests.py` | Unit tests for answer clustering, clash detection, "The ME" mode, prompt filtering, and scoring. |

---

## 3. Core Architectural Invariants

### 1. Zero-Spoiler Hidden Submissions
In `get_sanitized_player_view`:
- During `submitting` or `the_me_submitting` phases, no player may see another player's answer text:
  - `answers[other_pid]["raw_answer"]` MUST be `None`.
  - `answers[other_pid]["has_submitted"]` is `True` to show a green checkmark without spoiling content.
- Answers are only revealed during the `revealed` or `round_summary` phases.

### 2. "The ME" Mode Elimination Status
- In `the_me` game mode, eliminated players must receive `"eliminated": True` in `view["viewer"]`.
- The frontend uses this to lock input and display the elimination banner instead of hanging on the answer form.

### 3. Fuzzy Clustering & AI Semantic Evaluation
- Use `cluster_answer_keys` and `are_similar_answers` from `gamerooms.prompt_engine.evaluator` for deterministic typo/plural clustering.
- `validate_player_answer()` deterministically accepts `sample_answers` (`curated_match`) AND deterministically rejects `invalid_answers` trap entries (`curated_reject`) with verified reasons before querying CT 104 AI. `evaluate_and_reveal_round()` passes `invalid_answers` to both `validate_player_answer()` and `evaluate_round_with_ai()` and keeps `curated_reject` over batch AI when `not force_ai`.
- `get_next_prompt()` (both DB via `_pick_from_db(game_type="dontsay")` and static `GOLD_PROMPTS` + `smartn_dontsay_prompts.json` fallback) applies dual-axis `funnel` pacing: broad + `easy`/`medium` in early rounds, ramping to narrow/tight + `hard`/`very_hard` in late rounds (`round_num >= 7`).
- When `ai_validation` is enabled, `evaluate_and_reveal_round` runs a single batched `evaluate_round_with_ai` call against CT 104 (`qwen4:35b` via `/v1/chat/completions` with `reasoning_effort="none"`, falling back to `/api/generate` and optional `GEMINI_API_KEY`) to validate answers, calibrate obscurity, detect semantic collisions (synonyms/abbreviations/cross-language equivalents when `ai_semantic_clash` is enabled), and produce a 1-line `ai_commentary`.
- `ai_rejudge_round` rolls back `pre_round_scores` / `pre_round_eliminated` (stripped from `get_sanitized_player_view`) before recomputing, and returns `False` untouched if AI is offline.
- `generate_ai_prompt` powers `ai_prompts` and `custom_theme` with automatic fallback to `get_next_prompt`.
- All AI calls in `DontSayConsumer` run via `asyncio.to_thread()` inside a per-loop, per-room `asyncio.Lock`, broadcasting `ai_thinking` / `ai_thinking_done` game events.
- Host retains manual override authority: `toggle_validity`, `toggle_clash`, `toggle_obscure` (+50/-50 rarity bonus), `ai_arbitrate`, `ai_rejudge_round`, `ai_check_duplicates` (conceptual/multilingual same-idea merge), and `ai_clarify` (deep Host clarification notes without silent score mutation).

### 4. Synchronized Clock, Auto-Timeout & Exclusive Host Transfer
- `round_timer_ends_at` (plus `server_time`) drives synced countdowns across clients; `submit_answer` validates `client_game_time` and `round_num` with a `1.2s` in-flight lag grace window and returns an explicit `answer_ack`.
- `DontSayConsumer` schedules a per-loop/per-room async timeout (`_schedule_round_timeout`) and handles client `round_timeout` via `expire_round_if_timed_out()` so timed rounds always end automatically.
- `transfer_host()` revokes `is_admin` from every other player and rotates `state["admin_token"]`; `add_player()` and `game_play()` never re-promote a demoted creator.

---

## 4. WebSocket Protocol Reference

### Inbound Actions (`DontSayConsumer`)

```json
// Submit or update answer with synced client game timestamp and sequence number
{"action": "submit_answer", "answer": "Lisbon", "client_game_time": 1733600000.5, "round_num": 1, "seq": 1}

// "The ME" submits initial trap answer
{"action": "submit_the_me_answer", "answer": "London"}

// Signal synchronized timer expiry to lock & reveal round
{"action": "round_timeout", "round_num": 1}

// Host triggers reveal phase
{"action": "reveal_round"}

// Host draws a fresh prompt mid-round
{"action": "reroll_prompt", "prefer_ai": true}

// Host toggles clash status on answer
{"action": "toggle_clash", "player_id": "p1"}

// Host toggles validity on answer
{"action": "toggle_validity", "player_id": "p1", "is_valid": true}

// Host awards or cancels +50 uniqueness / rarity bonus on valid unique answer
{"action": "toggle_obscure", "player_id": "p1"}

// Host requests AI verification on a single player's answer
{"action": "ai_arbitrate", "player_id": "p1"}

// Host requests full-round AI re-judging (validity, semantic clashes, commentary)
{"action": "ai_rejudge_round"}

// Host scans revealed answers for conceptual / multilingual same-idea duplicates
{"action": "ai_check_duplicates", "apply_merges": true}

// Host asks AI for detailed multi-sentence clarification & edge-case analysis
{"action": "ai_clarify", "player_id": "p1", "question": "Does this count in Portuguese?"}

// Host requests AI suggestions for Oral Table spoken answers
{"action": "ai_check_oral", "answers": {"p1": "France", "p2": "França"}}

// Advance to next round
{"action": "next_round"}
```

---

## 5. Test Execution

Run all Don't Say tests:
```bash
USE_SQLITE=1 USE_INMEMORY_CHANNELS=1 uv run pytest dontsay/tests.py
```
Lint & Format:
```bash
uv run ruff check dontsay/ && uv run ruff format --check dontsay/
```
