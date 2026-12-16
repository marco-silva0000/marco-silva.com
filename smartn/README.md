# SmartN: Real-Time Trivia Party Game

SmartN is a real-time multiplayer trivia game built on Django Channels, Redis, and WebSockets. Featuring $N$ covered answers per question card, tactile zero-spoiler reveals, push-your-luck point banking, and couch pass-and-play mechanics.

---

## 1. Reference

### Game Specifications
- **Player Count**: 1 to 16+ players (or couch teams).
- **Match Duration**: 15–25 minutes.
- **Card Question Types**:
  - `true_false`: Items that are factually True or False for the given prompt.
  - `order`: 10 items to arrange in chronological, spatial, or hierarchical sequence (1 to 10).
  - `number`: 10 items with numerical or year answers.
  - `match`: 10 items categorized into groups.
- **Question Packs**: Geography (`geo`), Cinema & Pop Culture (`media`), Science & Nature (`science`), History & Inventions (`history`), Culinary & Food (`food`), Sports & Athletics (`sports`), Historia (`historia`), Internet-kulture (`internetkulture`), Luonto (`luonto`), Science FI (`sciencefi`), Kysymykset (`kysymykset`), or All Mixed (`mix`). 757 cards total (164 curated + 593 digitized).

### Rules of Play
1. **Dealing**: A question card is dealt with a prompt and 10 covered capsules. Slots 1..10 are randomly shuffled.
2. **Taking a Turn**:
   - The active player chooses one covered capsule.
   - For `order` cards, the player selects their predicted sequence position (`#1` through `#10`) from an interactive modal.
   - For other cards, tapping reveals the secret value immediately.
3. **Scoring**:
   - **Correct Answer**: Awards +1 point into the player's round basket. The player remains active.
   - **Incorrect Answer (Bust)**: The player busts, forfeits all unbanked basket points for that card, and is eliminated from the remainder of the round.
4. **Pass & Bank**:
   - On their turn, an active player may choose to **Pass & Bank**. All unbanked basket points are safely transferred into their permanent score, and the player bows out safely for that card.
5. **Round End & Victory**:
   - The round ends when all players have either passed or busted, or when all 10 capsules are opened.
   - The first player to reach the match target score (default: 20 points) wins the match.

### Configuration Options (`settings`)

| Key | Default | Options | Description |
| :--- | :--- | :--- | :--- |
| `target_score` | `20` | `10`, `15`, `20`, `25`, `30` | Points required to win the match. |
| `mode` | `multi_device` | `multi_device`, `single_device` | Multi-phone sync or single-device couch pass & play. |
| `pack` | `mix` | `mix`, `geo`, `science`, `media`, `food`, `sports`, `history`, `historia`, `internetkulture`, `luonto`, `sciencefi`, `kysymykset` | Question topic theme. The last five mirror the digitized physical Smart10 packs 1:1 (`sciencefi` avoids colliding with curated `science`). |
| `type_filter` | `all` | `all`, `order`, `true_false`, `number`, `match` | Restrict deck to specific question styles. |
| `yes_no_scoring`| `standard` | `standard`, `prediction` | In prediction mode, guessing "No/False" correctly awards +1 pt. |

### Question Decks & Localization (Reference)
- **Database Single Source of Truth (`smartn/models.py`)**: All 757 cards (164 curated + 593 digitized) live in `SmartNCard` and `SmartNCardItem` and are managed directly in the Django admin (`SmartN cards`). `get_deck()` queries `status=published` rows directly; `status=draft` rows are editable drafts hidden from gameplay. `published` always enforces structural playability (`structural_problems()`).
- **Card Classification Fields**: Every card stores `is_finnish_specific` (`bool`; `true` when fair play requires Finland-specific domestic cultural, geographic, or language knowledge) and `difficulty` (`easy`, `medium`, `hard`, `very_hard` calibrated for an international audience; `is_finnish_specific=true` always sets `difficulty="very_hard"` while keeping the card in the deck).
- **Canonical Seed Files (`smartn/data/decks/*.json`)**: 11 JSON pack files (one per pack) seed the database via migrations (`0003_seed_all_smartn_cards`, `0005_backfill_difficulty_and_finnish_flag`) and `manage.py sync_smartn_cards`. `SMARTN_QUESTIONS` exposes the seed catalog for offline scripts (`scripts/translate_smartn_decks.py`), and `_base_deck()` falls back to it only when the database is unavailable or unseeded.
- `get_deck(pack_filter, count_filter, type_filter, lang, difficulty_filter="all", exclude_finnish_specific=False)` supports filtering by `difficulty_filter` and `exclude_finnish_specific`, and localizes cards when `lang` has a catalog in `smartn/data/deck_i18n/<lang>.json` (see the catalog `README.md` there); missing fields fall back to English per field. Aliases always keep the original Finnish/English print forms.

---

## 2. Explanation

### Push-Your-Luck Psychology
In traditional trivia games, players answer individually with no penalty for guessing. SmartN introduces high-tension risk assessment:
- Do you take an easy point on capsule #1 and pass, banking 1 point safely?
- Or do you risk 3 banked points to guess an obscure #9 rank, knowing a bust wipes out your round's entire earnings?
This dynamic keeps all players invested, as conservative play can be overtaken by a single brave multi-point streak.

### Single-Device Couch Mode Ergonomics
In party settings where not everyone wants to scan a QR code or connect to Wi-Fi:
- A single phone acts as the physical "Smartbox" toy passed between players.
- Prominent banners instruct who holds the device.
- Administrative tools (settings, skips, mid-match additions) are tucked inside a slide-out GM drawer (`#gm-drawer`) so couch players do not see spoilers or settings clutter.

### Direct Outcome Overrides
Trivia debates are common in casual party games. If a player states "1066" verbally on a `number` card or disputes a foreign spelling, the host can tap the revealed capsule and flip the result between Correct (+1 pt) and Bust with zero interruption to game flow.

---

## 3. How-To Guides

### How to Host a Single-Device Couch Match
1. Navigate to `/games/create/?game=smartn` and create a room.
2. Join as Host. In the lobby, click **🛋️ Couch Pass & Play (Single Device)**.
3. Type the names of your friends and click **➕ Add Player**.
4. Click **Start SmartN Match** and pass the phone around the room!

### How to Override an Answer Outcome
1. When a capsule is revealed on the board, tap directly on the capsule row.
2. The **Override Capsule Outcome** modal opens.
3. Click **💥 Mark as WRONG (Bust)** to revoke the point and bust the player, or **✅ Mark as CORRECT (+1 pt)** to validate.

### How to Translate Question Cards into a New Language
Prerequisites: CT 104 local LLM reachable (`LOCAL_LLM_URL`, default `http://192.168.1.104:11434/v1`).
1. Preview the plan: `uv run python scripts/translate_smartn_decks.py --langs <code> --dry-run`.
2. Run the translation: `uv run python scripts/translate_smartn_decks.py --langs <code>` (add `--packs kysymykset` to limit scope; reruns resume automatically).
3. Verify: `uv run python -c "from smartn.questions import get_deck; print(get_deck('mix', lang='<code>')[0]['prompt'])"` returns a localized prompt.
4. The room's language badge upgrades to "✅ Full Content + UI" automatically once `smartn/data/deck_i18n/<code>.json` exists.

### How to Manage and Sync SmartN Cards in the Django Admin
All 757 SmartN cards (curated, digitized, and manually authored) are stored in PostgreSQL/SQLite and edited in **SmartN cards** in the Django admin:
1. **Edit or author cards**: Open **SmartN cards**, filter by `pack`, `source`, or `status`, and edit `prompt` or inline items (`slot`, `label`, `value`, `is_correct`, `aliases` one per line, `explanation`). Leave `deck_id` blank on a new card to auto-assign `sn_<pack>_NNN`.
2. **Publish or unpublish**: Select cards and run **Validate selected cards and publish (live in game)** or **Move selected cards to draft (hide from game)**. Saving a published card whose items violate `structural_problems()` automatically reverts it to `draft` with an error banner.
3. **Sync updated JSON seed files**: Copy updated `<pack>.json` files into `smartn/data/decks/` and run:
   ```bash
   uv run python manage.py sync_smartn_cards --dry-run
   uv run python manage.py sync_smartn_cards --overwrite
   ```
   Pass `--reset-digitized` to cleanly replace all `source=digitized` cards; `source=manual` cards are never overwritten.
4. **Verify**: `USE_SQLITE=1 uv run python -c "import django; django.setup(); from smartn.questions import get_deck; print(len(get_deck()))"` returns the live published count.

### How to Classify Card Finnish-Specificity and Difficulty
Prerequisites: CT 104 local LLM reachable (`LOCAL_LLM_URL`, default `http://192.168.1.104:11434/v1`).
1. Smoke-test on one pack without modifying JSON files:
   `uv run python scripts/classify_smartn_decks.py --packs food --dry-run`
2. Run both QA passes across all 11 packs (Pass 1 sets `is_finnish_specific`; Pass 2 sets `difficulty` and clamps Finnish-specific cards to `very_hard`):
   `uv run python scripts/classify_smartn_decks.py --pass both`
3. Sync the updated JSON fields into the database catalog:
   `uv run python manage.py sync_smartn_cards --overwrite`
4. Verify in Python that all 757 cards carry valid `is_finnish_specific` and `difficulty` values:
   `USE_SQLITE=1 uv run python -c "import django; django.setup(); from smartn.questions import get_deck; print(len(get_deck(exclude_finnish_specific=True)))"`
