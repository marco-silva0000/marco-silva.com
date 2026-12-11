# SmartN deck localization catalogs

Per-language JSON catalogs of translated SmartN question-card content,
generated from the canonical English decks by
`scripts/translate_smartn_decks.py` (CT 104 local LLM, zero cloud tokens).

Loaded at deal time by `smartn/deck_i18n.py` via `get_deck(..., lang=...)`;
every missing field falls back to the canonical English card, so partial
catalogs are safe.

## Format

```json
{
  "sn_kysymykset_201": {
    "prompt": "<translated question>",
    "items": {
      "1": {"label": "...", "value": "...", "explanation": "..."}
    }
  }
}
```

- Keys are canonical card ids (`smartn/questions.py`); items are keyed by
  slot number as strings.
- `aliases` are never stored here: they keep the original Finnish/English
  print forms of the physical Smart10 cards.
- File names are locale codes (`pt.json`, `zh-cn.json`, ...).

## Regenerating

```bash
uv run python scripts/translate_smartn_decks.py --langs pt,es --dry-run  # plan
uv run python scripts/translate_smartn_decks.py --langs all              # full run
```

Reruns resume from the existing catalog (already-translated cards are
skipped unless `--force`).
