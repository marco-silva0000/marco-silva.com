from __future__ import annotations

import pytest
from django.test import Client, override_settings


@pytest.mark.django_db
class TestVisualsRoute:
    def test_navbar_includes_visuals_link(self):
        client = Client()
        resp = client.get("/")
        assert resp.status_code == 200
        assert 'href="/visuals/"' in resp.content.decode("utf-8")

    def test_visuals_without_trailing_slash_redirects(self):
        client = Client()
        resp = client.get("/visuals")
        assert resp.status_code == 301
        assert resp["Location"].endswith("/visuals/")

    @override_settings(VISUALS_WEB_DIR="")
    def test_fallback_when_bundle_unconfigured(self):
        client = Client()
        resp = client.get("/visuals/")
        assert resp.status_code == 200
        assert "VISUALS_WEB_DIR" in resp.content.decode("utf-8")

        missing = client.get("/visuals/missing.wasm")
        assert missing.status_code == 404

    def test_serves_local_bundle_with_mime_types_and_traversal_guard(self, tmp_path):
        (tmp_path / "index.html").write_text("<html>visuals</html>", encoding="utf-8")
        (tmp_path / "visuals.js").write_text("export default function() {}", encoding="utf-8")
        (tmp_path / "visuals_bg.wasm").write_bytes(b"\x00asm\x01\x00\x00\x00")
        (tmp_path / "assets" / "models").mkdir(parents=True)
        (tmp_path / "assets" / "models" / "test.glb").write_bytes(b"glTF")
        (tmp_path / "assets" / "shaders").mkdir(parents=True)
        (tmp_path / "assets" / "shaders" / "test.wgsl").write_text("@fragment fn fs() {}", encoding="utf-8")

        with override_settings(VISUALS_WEB_DIR=str(tmp_path)):
            client = Client()

            idx = client.get("/visuals/")
            assert idx.status_code == 200
            assert idx["Content-Type"].startswith("text/html")
            assert idx["Cache-Control"] == "no-cache"

            wasm = client.get("/visuals/visuals_bg.wasm")
            assert wasm.status_code == 200
            assert wasm["Content-Type"] == "application/wasm"

            js = client.get("/visuals/visuals.js")
            assert js.status_code == 200
            assert "javascript" in js["Content-Type"]

            glb = client.get("/visuals/assets/models/test.glb")
            assert glb.status_code == 200
            assert glb["Content-Type"] == "model/gltf-binary"

            wgsl = client.get("/visuals/assets/shaders/test.wgsl")
            assert wgsl.status_code == 200
            assert wgsl["Content-Type"].startswith("text/plain")

            assert client.get("/visuals/../settings.py").status_code == 404
            assert client.get("/visuals/%2e%2e/settings.py").status_code == 404
