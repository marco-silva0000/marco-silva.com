"""Tests for i18n naked-string validation and pre-commit catalog sync hooks."""

from __future__ import annotations

import os
from pathlib import Path

from scripts import precommit_i18n_sync
from scripts.translations_tool import parse_po_file, write_po_file
from scripts.validate_i18n_strings import check_html_file, check_python_file


def test_validate_html_detects_naked_strings_and_unsafe_script(tmp_path: Path):
    tpl = tmp_path / "sample.html"
    tpl.write_text(
        """{% load i18n %}
{% block extra_css %}
  .demo { color: red; content: "Ignored CSS"; }
{% endblock %}
<h1>Naked Heading Title</h1>
<p>{% trans "Properly Translated" %}</p>
<p>{% blocktrans with x=name %}Welcome {{ x }}!{% endblocktrans %}</p>
<p>{# i18n-ignore #} Proper Noun Only</p>
{# i18n-ignore-start #}
<select><option>Français</option><option>Español</option></select>
{# i18n-ignore-end #}
<button title="Raw Tooltip" aria-label="Close Drawer">⬇️ JSON</button>
<input type="text" placeholder="Enter your city">
<img src="/a.png" alt="Profile Preview">
<span>Marco Silva · Lupus · +15s · 100%</span>
{% trans "Safe JS String" as t_safe %}
<script>
  const bad = "{% trans "Unsafe Direct JS" %}";
  const good = "{{ t_safe|escapejs }}";
  function warnUser() {
    alert("Something went very wrong!");
  }
</script>
""",
        encoding="utf-8",
    )

    findings = check_html_file(tpl)
    summary = {(f.kind, f.snippet) for f in findings}

    assert ("html-text", "Naked Heading Title") in summary
    assert ("attr:title", "Raw Tooltip") in summary
    assert ("attr:aria-label", "Close Drawer") in summary
    assert ("attr:placeholder", "Enter your city") in summary
    assert ("attr:alt", "Profile Preview") in summary
    assert ("script-raw-trans", '{% trans "Unsafe Direct JS" %}') in summary
    assert ("script-dialog", "Something went very wrong!") in summary

    # Ignored & safe items must not appear
    snippets = {f.snippet for f in findings}
    assert "Properly Translated" not in snippets
    assert "Proper Noun Only" not in snippets
    assert "Français" not in snippets
    assert "⬇️ JSON" not in snippets
    assert "Ignored CSS" not in snippets


def test_validate_python_ast_detects_naked_literals(tmp_path: Path):
    app_dir = tmp_path / "myapp"
    app_dir.mkdir()
    views_py = app_dir / "views.py"
    views_py.write_text(
        """from django.contrib import messages
from django.http import Http404, JsonResponse
from django.utils.translation import gettext as _

def ok_view(request):
    messages.success(request, _("Saved successfully"))
    if False:
        raise Http404(_("Not found"))
    return JsonResponse({"error": _("Invalid input")})

def bad_view(request):
    messages.error(request, "Database connection failed")
    # i18n-ignore
    messages.warning(request, "Suppressed warning message")
    if False:
        raise Http404("Missing room record")
    return JsonResponse({"message": "Please retry again later"})
""",
        encoding="utf-8",
    )

    models_py = app_dir / "models.py"
    models_py.write_text(
        """from django.db import models
from django.utils.translation import gettext_lazy as _

class Demo(models.Model):
    good = models.CharField(max_length=20, verbose_name=_("Good Field"), help_text=_("Helpful note"))
    bad = models.CharField(max_length=20, verbose_name="Naked Field Label", help_text="Unwrapped help text")
""",
        encoding="utf-8",
    )

    view_findings = {(f.kind, f.snippet) for f in check_python_file(views_py)}
    assert ("py-message", "Database connection failed") in view_findings
    assert ("py-http404", "Missing room record") in view_findings
    assert ("py-json:message", "Please retry again later") in view_findings
    assert ("py-message", "Suppressed warning message") not in view_findings
    assert ("py-message", "Saved successfully") not in view_findings

    model_findings = {(f.kind, f.snippet) for f in check_python_file(models_py)}
    assert ("py-kwarg:verbose_name", "Naked Field Label") in model_findings
    assert ("py-kwarg:help_text", "Unwrapped help text") in model_findings
    assert ("py-kwarg:verbose_name", "Good Field") not in model_findings


def test_precommit_i18n_sync_branches(tmp_path: Path, monkeypatch):
    loc_dir = tmp_path / "locale"
    cog_file = loc_dir / ".translated_cognates.json"

    def fake_get_locale_dir(lang: str) -> Path:
        if lang == "zh-cn":
            return loc_dir / "zh_CN"
        return loc_dir / lang

    # Seed initial catalogs with 1 string ("Hello" -> pt "Olá", zh-cn "你好")
    write_po_file("en", {"Hello": "Hello"}, fake_get_locale_dir("en") / "LC_MESSAGES" / "django.po")
    write_po_file("pt", {"Hello": "Olá"}, fake_get_locale_dir("pt") / "LC_MESSAGES" / "django.po")
    write_po_file("zh-cn", {"Hello": "你好"}, fake_get_locale_dir("zh-cn") / "LC_MESSAGES" / "django.po")

    monkeypatch.setattr(precommit_i18n_sync, "LOCALE_DIR", loc_dir)
    monkeypatch.setattr(precommit_i18n_sync, "COGNATES_FILE", cog_file)
    monkeypatch.setattr(precommit_i18n_sync, "LANGUAGES", ["en", "pt", "zh-cn"])
    monkeypatch.setattr(precommit_i18n_sync, "get_locale_dir", fake_get_locale_dir)
    monkeypatch.setattr(
        precommit_i18n_sync,
        "load_all_catalogs",
        lambda: {
            lang: parse_po_file(fake_get_locale_dir(lang) / "LC_MESSAGES" / "django.po")
            for lang in ("en", "pt", "zh-cn")
        },
    )
    monkeypatch.setattr(
        precommit_i18n_sync, "prefill_catalogs_locally", lambda catalogs, extracted, **kw: {"filled": 0}
    )
    monkeypatch.setattr(
        precommit_i18n_sync, "extract_translatable_strings", lambda: {"Hello": ["a.html"], "New Button": ["a.html"]}
    )

    # Also patch translations_tool LOCALE_DIR used inside write_po_file for alias mirroring
    import scripts.translations_tool as tt

    monkeypatch.setattr(tt, "LOCALE_DIR", loc_dir)

    # Branch A: new string discovered -> updates .po (preserving Olá/你好) and builds .mo
    assert precommit_i18n_sync.sync_catalogs(stage=False) == 0
    en_cat = parse_po_file(fake_get_locale_dir("en") / "LC_MESSAGES" / "django.po")
    pt_cat = parse_po_file(fake_get_locale_dir("pt") / "LC_MESSAGES" / "django.po")
    zh_cat = parse_po_file(fake_get_locale_dir("zh-cn") / "LC_MESSAGES" / "django.po")
    assert en_cat["New Button"] == "New Button"
    assert pt_cat["Hello"] == "Olá"
    assert "New Button" in pt_cat
    assert zh_cat["Hello"] == "你好"
    assert (fake_get_locale_dir("pt") / "LC_MESSAGES" / "django.mo").exists()
    assert (loc_dir / "zh-cn" / "LC_MESSAGES" / "django.mo").exists()

    # Branch B: touched .po file newer than .mo -> recompiles .mo
    pt_po = fake_get_locale_dir("pt") / "LC_MESSAGES" / "django.po"
    pt_mo = pt_po.parent / "django.mo"
    pt_mo.unlink()
    assert precommit_i18n_sync.sync_catalogs(files=[str(pt_po)], stage=False) == 0
    assert pt_mo.exists()

    # Branch C: no new keys and no .po files passed -> quick no-op
    old_mtime = os.stat(pt_mo).st_mtime
    assert precommit_i18n_sync.sync_catalogs(files=["templates/base.html"], stage=False) == 0
    assert os.stat(pt_mo).st_mtime == old_mtime
