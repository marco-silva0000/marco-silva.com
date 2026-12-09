#!/usr/bin/env python3
"""Pre-commit hook to extract new i18n strings, prefill locally, compile .mo catalogs, and stage updates."""

from __future__ import annotations

import argparse
import os
import subprocess
import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
BASE_DIR = SCRIPT_DIR.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from scripts.translations_tool import (  # noqa: E402
    COGNATES_FILE,
    LANGUAGES,
    LOCALE_DIR,
    extract_translatable_strings,
    get_locale_dir,
    load_all_catalogs,
    parse_po_file,
    prefill_catalogs_locally,
    write_po_file,
)


def _snapshot_file_bytes(paths: list[Path]) -> dict[Path, bytes | None]:
    snap: dict[Path, bytes | None] = {}
    for p in paths:
        snap[p] = p.read_bytes() if p.exists() else None
    return snap


def _stage_paths(paths: list[Path]) -> None:
    rel_paths = []
    for p in paths:
        if p.exists() and p.suffix != ".mo":
            try:
                rel_paths.append(str(p.resolve().relative_to(BASE_DIR)))
            except ValueError:
                rel_paths.append(str(p))
    if rel_paths:
        subprocess.run(["git", "add", *rel_paths], cwd=BASE_DIR, check=True)


def _collect_po_paths() -> list[Path]:
    paths: list[Path] = []
    for lang in LANGUAGES:
        paths.append(get_locale_dir(lang) / "LC_MESSAGES" / "django.po")
    for alias_dir in ("it_OR", "it-or", "zh_CN", "zh-CN", "zh-cn", "zh_TW", "zh-TW", "zh-tw"):
        p = LOCALE_DIR / alias_dir / "LC_MESSAGES" / "django.po"
        if p not in paths:
            paths.append(p)
    if COGNATES_FILE not in paths:
        paths.append(COGNATES_FILE)
    return paths


def _staged_po_languages(files: list[str]) -> list[str]:
    langs: list[str] = []
    for raw in files:
        p = Path(raw)
        parts = p.parts
        if len(parts) >= 3 and parts[-1] == "django.po" and parts[-2] == "LC_MESSAGES":
            lang_dir = parts[-3]
            norm = lang_dir.lower().replace("_", "-")
            if norm in LANGUAGES and norm not in langs:
                langs.append(norm)
    return langs


def sync_catalogs(files: list[str] | None = None, stage: bool = False, force_compile: bool = False) -> int:
    """Sync new strings into .po catalogs, compile .mo binaries, and stage modified locale files."""
    extracted = extract_translatable_strings()
    en_po = get_locale_dir("en") / "LC_MESSAGES" / "django.po"
    en_catalog = parse_po_file(en_po)
    new_keys = sorted(k for k in extracted if k not in en_catalog)
    staged_po_langs = _staged_po_languages(files or [])

    if not new_keys and not force_compile:
        if not staged_po_langs:
            return 0

        # Only recompile touched .po files when no new source strings were added
        tracked_po_paths = _collect_po_paths()
        before = _snapshot_file_bytes(tracked_po_paths)
        recompiled = 0
        for lang in staged_po_langs:
            po_path = get_locale_dir(lang) / "LC_MESSAGES" / "django.po"
            mo_path = po_path.parent / "django.mo"
            if po_path.exists() and (not mo_path.exists() or po_path.stat().st_mtime > mo_path.stat().st_mtime):
                write_po_file(lang, parse_po_file(po_path), po_path)
                recompiled += 1

        if stage:
            changed = [p for p, prev in before.items() if p.exists() and p.read_bytes() != prev]
            _stage_paths(changed)
        if recompiled:
            print(f"Recompiled {recompiled} modified .mo catalog(s).")
        return 0

    # Branch A: new keys discovered (or --force-compile)
    tracked_po_paths = _collect_po_paths()
    before = _snapshot_file_bytes(tracked_po_paths)

    catalogs = load_all_catalogs()
    for lang_code in LANGUAGES:
        cat = catalogs.setdefault(lang_code, {})
        for msgid in extracted:
            if lang_code == "en":
                cat[msgid] = msgid
            elif msgid not in cat:
                cat[msgid] = ""

    prefill_stats = prefill_catalogs_locally(catalogs, extracted, cleanup_placeholders=False)

    wrote_count = 0
    for lang_code in LANGUAGES:
        po_path = get_locale_dir(lang_code) / "LC_MESSAGES" / "django.po"
        mo_path = po_path.parent / "django.mo"
        old_disk = parse_po_file(po_path)
        if old_disk != catalogs[lang_code] or force_compile or not mo_path.exists():
            write_po_file(lang_code, catalogs[lang_code], po_path)
            wrote_count += 1

    if stage:
        changed = [p for p, prev in before.items() if p.exists() and p.read_bytes() != prev]
        _stage_paths(changed)

    if new_keys:
        print(
            f"i18n sync: added {len(new_keys)} new string(s) across {len(LANGUAGES)} catalogs "
            f"(prefilled {prefill_stats.get('filled', 0)}, compiled {wrote_count} catalog(s))."
        )
        if os.environ.get("AUTO_TRANSLATE_ON_COMMIT") == "1":
            print("AUTO_TRANSLATE_ON_COMMIT=1 detected — running local LLM core translation...")
            subprocess.run(
                [
                    sys.executable,
                    str(SCRIPT_DIR / "translate_with_local_llm.py"),
                    "--tier",
                    "core",
                    "--no-prefill",
                ],
                cwd=BASE_DIR,
                check=False,
            )
            if stage:
                changed_after = [p for p, prev in before.items() if p.exists() and p.read_bytes() != prev]
                _stage_paths(changed_after)
        else:
            print("Tip: run `uv run python scripts/translate_with_local_llm.py --tier priority` to translate them.")
    elif force_compile:
        print(f"Force-compiled {wrote_count} .mo catalog(s).")

    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Pre-commit sync and .mo compilation hook for Django i18n.")
    parser.add_argument("--stage", action="store_true", help="Run `git add` on modified locale/*.po files.")
    parser.add_argument("--force-compile", action="store_true", help="Recompile all 65 .mo catalogs unconditionally.")
    parser.add_argument("files", nargs="*", help="Changed filenames passed by pre-commit.")
    args = parser.parse_args(argv)
    return sync_catalogs(files=args.files, stage=args.stage, force_compile=args.force_compile)


if __name__ == "__main__":
    sys.exit(main())
