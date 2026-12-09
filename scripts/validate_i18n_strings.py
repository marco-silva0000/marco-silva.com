#!/usr/bin/env python3
"""Static validator detecting naked (untranslated) strings in Django templates & Python files.

Checks:
1. Django HTML templates (`templates/**/*.html`):
   - Visible HTML text nodes not wrapped in `{% trans %}` / `{% blocktrans %}` / `{{ var }}`
   - User-facing attributes (`placeholder`, `title`, `aria-label`, `alt`) with raw strings
   - Unsafe raw `{% trans "..." %}` without `as <var>` inside `<script>` blocks (breaks JS on quotes)
   - Naked JS `alert("...")` / `confirm("...")` dialogs with hardcoded English phrases
2. User-facing Python modules (`views.py`, `models.py`, `blocks.py`, `feeds.py`, etc.):
   - Raw string literals in `Http404(...)`, `messages.<level>(...)`,
     `JsonResponse({"error": ...}` / `{"message": ...})`, and `verbose_name` / `help_text` / `label`

Suppressions:
- Templates: add `{# i18n-ignore #}` or `<!-- i18n-ignore -->` on the same line (or on its own line immediately before).
- Python: add `# i18n-ignore` on the same line (or on its own line immediately before).
"""

from __future__ import annotations

import argparse
import ast
import html
import re
import sys
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent

SKIP_HTML_TAGS = frozenset({"script", "style", "code", "pre", "svg", "noscript", "textarea", "kbd", "samp", "math"})
USER_FACING_ATTRS = frozenset({"placeholder", "title", "aria-label", "alt"})

# Only audit user-facing Python files (not internal engines, prompt banks, migrations, or tests)
ELIGIBLE_PY_FILENAMES = frozenset(
    {
        "views.py",
        "models.py",
        "blocks.py",
        "feeds.py",
        "forms.py",
        "ics_maker.py",
        "pictionary.py",
        "visuals_views.py",
        "language_support.py",
        "renderer.py",
    }
)
EXCLUDED_PY_DIRS = frozenset({".venv", "venv", "migrations", "scripts", "tests", "__pycache__", "locale", "management"})

GETTEXT_FUNC_NAMES = frozenset(
    {"_", "gettext", "gettext_lazy", "ngettext", "ngettext_lazy", "ugettext", "ugettext_lazy"}
)

# Explicit proper nouns, brand/game titles, and technical acronyms that stay untranslated
IGNORABLE_EXACT_TERMS = frozenset(
    {
        "marco silva",
        "github",
        "linkedin",
        "twitter",
        "instagram",
        "telegram",
        "django",
        "wagtail",
        "python",
        "kubernetes",
        "k3s",
        "proxmox",
        "linux",
        "docker",
        "redis",
        "postgres",
        "postgresql",
        "sqlite",
        "daphne",
        "traefik",
        "katex",
        "mermaid",
        "oritano",
        "lupus",
        "lupus in tabula",
        "smartn",
        "smartbox",
        "rank it!",
        "rank it",
        "ito",
        "emojinary",
        "codenames",
        "stop!",
        "stop",
        "planz",
        "secret santa",
        "pictionary",
        "mafia",
        "limbo",
        "qr",
        "json",
        "csv",
        "pdf",
        "ics",
        "exif",
        "raw",
        "utc",
        "http",
        "https",
        "url",
        "urls",
        "id",
        "ok",
        "ai",
        "gm",
        "nsfw",
        "min",
        "max",
        "vs",
        "n/a",
        "beta",
        "ctfs",
        "ctf",
        "api",
        "ui",
        "ws",
        "wss",
        "html",
        "css",
        "sql",
        "ssh",
        "dns",
        "ip",
        "cv",
        "iso",
        "osm",
        "gmaps",
        "colemak + nvim",
        "kayak, surf, sup, windsurf",
        "english",
        "português",
        "italiano",
        "español",
        "français",
        "deutsch",
        "reveal",
    }
)

_RE_EXTRA_CSS_BLOCK = re.compile(
    r"\{%\s*block\s+(?:extra_css|css|style)\b[^%]*%\}.*?\{%\s*endblock(?:\s+[^%]+)?\s*%\}",
    re.DOTALL,
)
_RE_DJANGO_COMMENT = re.compile(r"\{#.*?#\}|\{%\s*comment\b[^%]*%\}.*?\{%\s*endcomment\s*%\}", re.DOTALL)
_RE_HTML_COMMENT = re.compile(r"<!--.*?-->", re.DOTALL)
_RE_BLOCKTRANS = re.compile(
    r"\{%\s*(?:blocktrans|blocktranslate)\b[^%]*%\}.*?\{%\s*end(?:blocktrans|blocktranslate)\s*%\}",
    re.DOTALL,
)
_RE_TRANS = re.compile(r"\{%\s*(?:trans|translate)\b[^%]*%\}")
_RE_ANY_TAG = re.compile(r"\{%.*?%\}", re.DOTALL)
_RE_ANY_VAR = re.compile(r"\{\{.*?\}\}", re.DOTALL)
_RE_SCRIPT_BLOCK = re.compile(r"<script\b[^>]*>(.*?)</script>", re.DOTALL | re.IGNORECASE)
_RE_SCRIPT_RAW_TRANS = re.compile(r'\{%\s*(?:trans|translate)\s+(?:"(?:\\.|[^"\\])*"|\'(?:\\.|[^\'\\])*\')([^%]*?)%\}')
_RE_SCRIPT_DIALOG = re.compile(r"""\b(?:alert|confirm)\s*\(\s*(["'])((?:\\.|(?!\1).)*)\1\s*\)""")

_RE_ENTITY_OR_URL = re.compile(r"^(?:https?://\S+|mailto:\S+|/[a-zA-Z0-9_./:-]*|@[a-zA-Z0-9_.-]+|#[0-9a-fA-F]{3,8})$")
_RE_CODE_IDENT = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_.-]*$")
_RE_UNIT_OR_VER = re.compile(
    r"^[+\-]?\d+(?:[.,:/x%]\d+)*(?:s|ms|m|h|d|x|%|kb|mb|gb|px|rem|em|\+)?$|^v\d+(?:\.\d+)*$", re.I
)
_RE_WORD_CHARS = re.compile(r"[A-Za-zÀ-ÖØ-öø-ÿ]{2,}")


@dataclass(frozen=True)
class Finding:
    path: Path
    line: int
    kind: str
    snippet: str


def _keep_newlines(match: re.Match[str], token: str = "") -> str:
    """Replace matched span with token plus identical newline count to preserve line numbers."""
    return token + ("\n" * match.group(0).count("\n"))


def _collect_ignored_lines(raw_text: str, marker: str = "i18n-ignore") -> set[int]:
    """Collect 1-based line numbers suppressed via single-line or start/end i18n-ignore comments."""
    ignored: set[int] = set()
    in_block = False
    lines = raw_text.splitlines()
    for idx, line in enumerate(lines, start=1):
        if "i18n-ignore-end" in line:
            in_block = False
            ignored.add(idx)
            continue
        if "i18n-ignore-start" in line:
            in_block = True
            ignored.add(idx)
            continue
        if in_block:
            ignored.add(idx)
            continue
        if marker in line:
            ignored.add(idx)
            # Standalone comment line suppresses the following line too
            stripped = line.strip()
            if (
                stripped.startswith("{#")
                or stripped.startswith("<!--")
                or stripped.startswith("#")
                or stripped.startswith("//")
            ):
                ignored.add(idx + 1)
    return ignored


def is_ignorable_text(raw: str) -> bool:
    """Return True for numbers, symbols, URLs, pure technical tokens, and proper-noun allowlist."""
    text = " ".join(html.unescape(raw or "").split()).strip()
    if not text:
        return True

    # Strip leading/trailing punctuation/emojis/arrows/digits before checking letters
    cleaned = re.sub(r"^[\W\d_]+|[\W\d_]+$", "", text, flags=re.UNICODE)
    if not cleaned:
        return True

    # Must contain at least one 2+ alphabetic sequence
    words = _RE_WORD_CHARS.findall(cleaned)
    if not words:
        return True

    low = text.lower()
    low_clean = cleaned.lower()
    if low in IGNORABLE_EXACT_TERMS or low_clean in IGNORABLE_EXACT_TERMS:
        return True

    if _RE_ENTITY_OR_URL.match(text):
        return True

    if _RE_UNIT_OR_VER.match(text):
        return True

    # Single technical token (e.g., snake_case, camelCase, CSS selector, file extension)
    if " " not in text:
        if "_" in text or text.startswith("."):
            return True
        if len(cleaned) <= 2 and cleaned.isupper():
            return True
        # e.g. myCamelVar
        if _RE_CODE_IDENT.match(text) and any(c.isupper() for c in text[1:]) and text[0].islower():
            return True
        # File names / MIME / domains
        if re.match(r"^[a-zA-Z0-9_-]+\.[a-zA-Z0-9._-]+$", text):
            return True

    # Keyboard shortcut / format pattern placeholders like "YYYY-MM-DD", "HH:MM", "1-100"
    if re.fullmatch(r"[YMDHhms/:.\-\s]+", text) and text.isupper():
        return True

    return False


class _TemplateHTMLScanner(HTMLParser):
    """HTMLParser collecting naked text nodes and untranslated user-facing attributes."""

    def __init__(self, path: Path, ignored_lines: set[int]):
        super().__init__(convert_charrefs=False)
        self.path = path
        self.ignored_lines = ignored_lines
        self.tag_stack: list[str] = []
        self.findings: list[Finding] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        t_low = tag.lower()
        self.tag_stack.append(t_low)
        line, _ = self.getpos()
        if line in self.ignored_lines or t_low in SKIP_HTML_TAGS:
            return

        for attr_name, attr_val in attrs:
            if not attr_val or attr_name.lower() not in USER_FACING_ATTRS:
                continue
            # Clean if value already invokes trans / Django var / template logic
            if "⟦TR⟧" in attr_val or "⟦VAR⟧" in attr_val or "⟦TAG⟧" in attr_val:
                continue
            if not is_ignorable_text(attr_val):
                snippet = " ".join(html.unescape(attr_val).split())[:90]
                self.findings.append(Finding(self.path, line, f"attr:{attr_name.lower()}", snippet))

    def handle_endtag(self, tag: str) -> None:
        t_low = tag.lower()
        for idx in range(len(self.tag_stack) - 1, -1, -1):
            if self.tag_stack[idx] == t_low:
                del self.tag_stack[idx:]
                break

    def handle_data(self, data: str) -> None:
        if any(t in SKIP_HTML_TAGS for t in self.tag_stack):
            return
        start_line, _ = self.getpos()
        # Split by lines so line numbers stay precise for multi-line text blocks
        for offset, raw_line in enumerate(data.splitlines()):
            cur_line = start_line + offset
            if cur_line in self.ignored_lines:
                continue
            # Remove masked trans/var/tag placeholders and inspect leftover naked chunks
            parts = re.split(r"⟦(?:TR|TAG|VAR)⟧", raw_line)
            for part in parts:
                if not is_ignorable_text(part):
                    snippet = " ".join(html.unescape(part).split())[:90]
                    self.findings.append(Finding(self.path, cur_line, "html-text", snippet))
                    break


def check_html_file(path: Path) -> list[Finding]:
    """Scan a Django HTML template for naked untranslated strings and unsafe JS trans tags."""
    if path.name.endswith("_styles.html"):
        return []
    raw = path.read_text(encoding="utf-8", errors="ignore")
    ignored_lines = _collect_ignored_lines(raw)
    findings: list[Finding] = []

    # 1. Inspect raw <script> blocks for unsafe {% trans %} without `as var` and naked alert/confirm
    for m in _RE_SCRIPT_BLOCK.finditer(raw):
        script_body = m.group(1)
        base_line = 1 + raw.count("\n", 0, m.start(1))
        for tm in _RE_SCRIPT_RAW_TRANS.finditer(script_body):
            tail = tm.group(1) or ""
            if not re.search(r"\bas\s+[a-zA-Z0-9_]+\b", tail):
                ln = base_line + script_body.count("\n", 0, tm.start())
                if ln not in ignored_lines:
                    findings.append(Finding(path, ln, "script-raw-trans", tm.group(0)[:90]))
        for dm in _RE_SCRIPT_DIALOG.finditer(script_body):
            msg = dm.group(2)
            ln = base_line + script_body.count("\n", 0, dm.start())
            if ln in ignored_lines or "{{" in msg or "{%" in msg:
                continue
            if len(_RE_WORD_CHARS.findall(msg)) >= 2 and not is_ignorable_text(msg):
                findings.append(Finding(path, ln, "script-dialog", msg[:90]))

    # 2. Mask Django comments/style-blocks/tags/variables preserving exact line numbers, then parse HTML
    masked = _RE_EXTRA_CSS_BLOCK.sub(lambda m: _keep_newlines(m), raw)
    masked = _RE_DJANGO_COMMENT.sub(lambda m: _keep_newlines(m), masked)
    masked = _RE_HTML_COMMENT.sub(lambda m: _keep_newlines(m), masked)
    masked = _RE_BLOCKTRANS.sub(lambda m: _keep_newlines(m, "⟦TR⟧"), masked)
    masked = _RE_TRANS.sub(lambda m: _keep_newlines(m, "⟦TR⟧"), masked)
    masked = _RE_ANY_TAG.sub(lambda m: _keep_newlines(m, "⟦TAG⟧"), masked)
    masked = _RE_ANY_VAR.sub(lambda m: _keep_newlines(m, "⟦VAR⟧"), masked)

    scanner = _TemplateHTMLScanner(path, ignored_lines)
    scanner.feed(masked)
    scanner.close()
    findings.extend(scanner.findings)
    return findings


def _is_str_literal(node: ast.AST | None) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    return None


def _is_gettext_call(node: ast.AST | None) -> bool:
    return isinstance(node, ast.Call) and isinstance(node.func, ast.Name) and node.func.id in GETTEXT_FUNC_NAMES


def _attr_root_name(node: ast.AST) -> str | None:
    if isinstance(node, ast.Name):
        return node.id
    if isinstance(node, ast.Attribute):
        return node.attr
    return None


def check_python_file(path: Path) -> list[Finding]:
    """Scan user-facing Python module via AST for high-confidence naked literals."""
    if any(part in EXCLUDED_PY_DIRS for part in path.parts):
        return []
    if path.name not in ELIGIBLE_PY_FILENAMES:
        return []

    raw = path.read_text(encoding="utf-8", errors="ignore")
    ignored_lines = _collect_ignored_lines(raw)
    try:
        tree = ast.parse(raw, filename=str(path))
    except SyntaxError:
        return []

    findings: list[Finding] = []
    for node in ast.walk(tree):
        if not isinstance(node, ast.Call):
            continue
        line = getattr(node, "lineno", 0)
        if line in ignored_lines:
            continue

        func_name = _attr_root_name(node.func)

        # 1. Http404("naked string")
        if func_name == "Http404" and node.args and not _is_gettext_call(node.args[0]):
            lit = _is_str_literal(node.args[0])
            if lit and not is_ignorable_text(lit):
                findings.append(Finding(path, line, "py-http404", lit[:90]))

        # 2. messages.info/success/warning/error/debug(request, "naked string")
        if (
            isinstance(node.func, ast.Attribute)
            and isinstance(node.func.value, ast.Name)
            and node.func.value.id == "messages"
            and node.func.attr in {"debug", "info", "success", "warning", "error"}
            and len(node.args) >= 2
            and not _is_gettext_call(node.args[1])
        ):
            lit = _is_str_literal(node.args[1])
            if lit and not is_ignorable_text(lit):
                findings.append(Finding(path, line, "py-message", lit[:90]))

        # 3. JsonResponse({"error": "naked...", "message": "naked..."})
        if func_name == "JsonResponse" and node.args and isinstance(node.args[0], ast.Dict):
            for k_node, v_node in zip(node.args[0].keys, node.args[0].values):
                k_lit = _is_str_literal(k_node)
                if k_lit in {"error", "message"} and not _is_gettext_call(v_node):
                    v_lit = _is_str_literal(v_node)
                    if v_lit and len(_RE_WORD_CHARS.findall(v_lit)) >= 2 and not is_ignorable_text(v_lit):
                        findings.append(Finding(path, line, f"py-json:{k_lit}", v_lit[:90]))

        # 4. Field kwargs verbose_name / verbose_name_plural / help_text / label
        for kw in node.keywords:
            if kw.arg in {"verbose_name", "verbose_name_plural", "help_text", "label"} and not _is_gettext_call(
                kw.value
            ):
                lit = _is_str_literal(kw.value)
                if lit and not is_ignorable_text(lit):
                    # Skip single lower-case identifier-style verbose_names only if not multi-word
                    findings.append(Finding(path, line, f"py-kwarg:{kw.arg}", lit[:90]))

    findings.sort(key=lambda f: (f.line, f.kind))
    return findings


def discover_all_files() -> list[Path]:
    """Return all eligible HTML templates and user-facing Python files across the repo."""
    html_files = sorted((BASE_DIR / "templates").rglob("*.html"))
    py_files = [
        p
        for p in sorted(BASE_DIR.rglob("*.py"))
        if not any(part in EXCLUDED_PY_DIRS for part in p.parts) and p.name in ELIGIBLE_PY_FILENAMES
    ]
    return [*html_files, *py_files]


def scan_paths(paths: list[Path]) -> list[Finding]:
    """Scan given template and Python paths, returning sorted findings."""
    all_findings: list[Finding] = []
    for p in paths:
        if not p.exists() or not p.is_file():
            continue
        if p.suffix == ".html":
            all_findings.extend(check_html_file(p))
        elif p.suffix == ".py":
            all_findings.extend(check_python_file(p))
    return all_findings


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate templates and user-facing Python files for naked strings.")
    parser.add_argument("--all", action="store_true", help="Scan all repository templates and eligible Python files.")
    parser.add_argument("--warn-only", action="store_true", help="Print findings without exiting non-zero.")
    parser.add_argument("files", nargs="*", help="Explicit file paths to inspect.")
    args = parser.parse_args(argv)

    if args.all:
        targets = discover_all_files()
    elif args.files:
        targets = [Path(f) if Path(f).is_absolute() else (Path.cwd() / f) for f in args.files]
    else:
        targets = discover_all_files()

    findings = scan_paths(targets)
    if findings:
        print("\n❌ Naked (untranslated) strings or unsafe <script> i18n patterns detected:")
        for f in findings:
            try:
                rel = f.path.resolve().relative_to(BASE_DIR)
            except ValueError:
                rel = f.path
            print(f'  {rel}:{f.line}: [{f.kind}] "{f.snippet}"')
        print(
            f"\nFound {len(findings)} issue(s). "
            'Wrap strings in {% trans "..." %} / _("...") (using `{% trans ... as v %}` + `|escapejs` in <script>), '
            "or suppress proper nouns with {# i18n-ignore #} / # i18n-ignore."
        )
        return 0 if args.warn_only else 1

    return 0


if __name__ == "__main__":
    sys.exit(main())
