# Translation Run & Resume Reference

_Updated 2026-12-08 with zero-cloud-token local LLM pipeline (`scripts/translate_with_local_llm.py` targeting CT 104 `qwen4:35b` at `http://192.168.1.104:11434/v1`)._

## Local LLM Pipeline (0 Cloud Tokens — Recommended)

Uses the self-hosted `qwen4:35b` endpoint on CT 104 with `reasoning_effort="none"` and strict `json_object` mode, automatic placeholder validation, recursive chunk-split retries, and immediate per-chunk `.po`/`.mo` compilation:

```bash
cd ~/projects/marco-silva.com

# 1. Extract new i18n strings and run 0-token local prefill:
uv run python scripts/translations_tool.py extract
uv run python scripts/translations_tool.py prefill
uv run python scripts/translations_tool.py status

# 2. Preview local LLM batches (dry-run):
uv run python scripts/translate_with_local_llm.py --tier priority --dry-run

# 3. Translate 13 core or 23 priority languages using CT 104 qwen4:35b:
uv run python scripts/translate_with_local_llm.py --tier core
uv run python scripts/translate_with_local_llm.py --tier priority

# 4. Translate all remaining languages (all 64 non-English locales):
uv run python scripts/translate_with_local_llm.py --tier all
```

## Pre-Commit i18n Hooks (`validate-i18n-strings` & `sync-i18n-catalogs`)

Configured under `.pre-commit-config.yaml` (`repo: local`):

1. **`validate-i18n-strings`** (`scripts/validate_i18n_strings.py`):
   - Scans staged `templates/**/*.html` and user-facing `.py` modules (`views.py`, `models.py`, `blocks.py`, `feeds.py`, etc.) for naked untranslated UI strings, unsafe raw `{% trans %}` inside `<script>` without `as <var>`, and naked JS `alert`/`confirm` calls.
   - Manual full-repo check:
     ```bash
     python3 scripts/validate_i18n_strings.py --all
     ```
   - Suppress genuine proper nouns or untranslatable snippets using `{# i18n-ignore #}` (or `{# i18n-ignore-start #}` / `{# i18n-ignore-end #}`) in templates, or `# i18n-ignore` in Python.
2. **`sync-i18n-catalogs`** (`scripts/precommit_i18n_sync.py --stage`):
   - Automatically extracts newly added translatable keys into all 65 `locale/*/LC_MESSAGES/django.po` catalogs, applies 0-token local prefill, recompiles `.mo` binaries (including `zh_CN`, `zh_TW`, `it_OR` mirrors), and auto-stages modified `.po`/cognates files via `git add`.
   - Recompiles `.mo` binaries automatically whenever any `django.po` file is edited and staged.
   - Set `AUTO_TRANSLATE_ON_COMMIT=1` in the environment to automatically translate newly discovered strings across the 13 `core` languages via CT 104 `qwen4:35b` during commit.

---

_Legacy Antigravity CLI notes below (2026-11-15 with credit-optimized `agy` settings across 578 earlier strings)._

## Recommended Model & Credit-Saving Configuration

- **Best Primary Model**: `gemini-3.8-flash-low` (`--effort low`) — short-window rolling Flash quota, zero wasted reasoning tokens, ideal for JSON UI translation.
- **Secondary Fallback**: `gemini-4-hydrogen-low` (`--effort low`) — shares short-window rolling quota; fallback chain stops at `gemini-4-argon-low` (never escalates to `claude-*`, `gpt-oss-120b-medium`, or `argon-high`).
- **Zero-Credit Local Prefill**: Run `python3 ../scripts/translations_tool.py prefill` (also automatic in `translate_with_agy.py`) before spending credits.
- **Multi-Language Batching**: Default `--langs-per-call 6` translates 6 languages in a single prompt; default `--tier priority` targets the 22 primary languages (use `--tier core` for the 12 main site/game languages, or `--tier all` for all 63).

## Language Coverage Snapshot (578 Total Strings)

| Code | Language | Translated | Missing | Coverage | Status |
|---|---|---|---|---|---|
| `en` | 🇬🇧 English | 578 | 0 | **100.0%** | Source |
| `es` | 🇪🇸 Spanish | 376 | 202 | **65.1%** | Batch 1 + New Strings Left |
| `fr` | 🇫🇷 French | 376 | 202 | **65.1%** | Batch 1 + New Strings Left |
| `it` | 🇮🇹 Italian | 376 | 202 | **65.1%** | Batch 1 + New Strings Left |
| `ru` | 🇷🇺 Russian | 376 | 202 | **65.1%** | Batch 1 + New Strings Left |
| `pt` | 🇵🇹 Portuguese | 375 | 203 | **64.9%** | Batch 1 + New Strings Left |
| `az` | 🇦🇿 Azerbaijani | 372 | 206 | **64.4%** | Batch 1 + New Strings Left |
| `fi` | 🇫🇮 Finnish | 372 | 206 | **64.4%** | Batch 1 + New Strings Left |
| `pl` | 🇵🇱 Polish | 372 | 206 | **64.4%** | Batch 1 + New Strings Left |
| `sv` | 🇸🇪 Swedish | 372 | 206 | **64.4%** | Batch 1 + New Strings Left |
| `sw` | 🏴 Swahili | 372 | 206 | **64.4%** | Batch 1 + New Strings Left |
| `el` | 🇬🇷 Greek | 341 | 237 | **59.0%** | Near-Complete |
| `hi` | 🇮🇳 Hindi | 341 | 237 | **59.0%** | Near-Complete |
| `kn` | 🇮🇳 Kannada | 341 | 237 | **59.0%** | Near-Complete |
| `ar` | 🇸🇦 Arabic | 340 | 238 | **58.8%** | Near-Complete |
| `fa` | 🇮🇷 Persian | 339 | 239 | **58.7%** | Near-Complete |
| `sq` | 🇦🇱 Albanian | 331 | 247 | **57.3%** | Near-Complete |
| `bn` | 🇧🇩 Bengali | 330 | 248 | **57.1%** | Near-Complete |
| `eu` | 🏴 Basque | 330 | 248 | **57.1%** | Near-Complete |
| `af` | 🇿🇦 Afrikaans | 327 | 251 | **56.6%** | Near-Complete |
| `be` | 🇧🇾 Belarusian | 149 | 429 | **25.8%** | Partial |
| `ur` | 🇵🇰 Urdu | 143 | 435 | **24.7%** | Partial |
| Others (42 langs) | `de`, `nl`, `ja`, `ko`, `zh-*`, etc. | 22–38 | 540–556 | 3.8%–6.6% | Cleaned + Prefilled |

## How to Run / Resume (Credit-Optimized)

```bash
cd ~/projects/marco-silva.com/locale

# 1. Inspect dry-run plan first (0 credits):
./translate_with_agy.py --dry-run

# 2. Top up core 12 site/game languages (batched 6-at-a-time on gemini-3.8-flash-low):
./translate_with_agy.py --tier core

# 3. Top up all 22 priority languages (default):
./translate_with_agy.py

# 4. Run explicit subset:
./translate_with_agy.py --lang de nl ja ko zh-cn zh-tw

# 5. Pre-fill local variants/cognates with 0 LLM credits & check status anytime:
python3 ../scripts/translations_tool.py prefill
python3 ../scripts/translations_tool.py status
```
