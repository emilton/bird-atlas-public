"""Catch split builds, stale public routes, and failed paired deployments."""
import ast
from copy import deepcopy
from hashlib import sha256
import importlib.util
import io
import json
import os
from pathlib import Path
import re
import shutil
import sys
import tarfile
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
from urllib.parse import urlsplit
from urllib.error import HTTPError

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import dashboard_release as release


def module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    result = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(result)
    return result


builder = module("microphone_package", HERE / "package.py")
installer = module("microphone_install", HERE / "install.py")


def write_pair(root, files, manifest):
    for edition, directory in release.EDITIONS.items():
        if manifest["schema"] == 2:
            directory = "site"
        for name, data in files[edition].items():
            path = root / directory / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
    (root / release.MANIFEST).write_text(json.dumps(manifest))


class DashboardTests(unittest.TestCase):
    def test_online_request_budget_migration_is_idempotent_and_fails_closed_for_custom_limits(self):
        template = (HERE.parent / "gateway/public.nginx.conf.in").read_text()
        legacy = re.sub(r'    # Empty keys exempt reads; presence has its own browsing budget\.\n.*?'
                        r'    limit_req_zone \$atlas_write_key zone=atlas_presence:1m rate=120r/m;\n','',template,flags=re.S)
        self.assertNotIn('$atlas_write_key',legacy)
        updated = installer.public_methods(legacy)
        renderer = module("budget_renderer", HERE.parent / "gateway/render.py")
        self.assertEqual(installer.public_methods(renderer.public_request_budgets(legacy)), updated)
        self.assertEqual(installer.public_methods(updated),updated)
        self.assertIn('limit_req_zone $atlas_write_key zone=atlas_save_posts:1m rate=12r/m;',updated)
        self.assertIn('limit_req_zone $server_port zone=atlas_saves:1m rate=12r/m;',updated)
        self.assertIn('"POST:/live/api/microphones/presence" 1;',updated)
        for bad in (legacy.replace('rate=12r/m;','rate=20r/m;'), updated.replace('rate=120r/m;','rate=60r/m;')):
            with self.assertRaisesRegex(ValueError,'request budgets'):
                installer.public_methods(bad)

    @classmethod
    def setUpClass(cls):
        cls.files, cls.manifest = builder.dashboard_pair({})

    def test_runtime_list_covers_transitive_imports_and_data_used_by_all_containers(self):
        # Derive the expected set from the packaging inventory, independently of the
        # installer's comparison list. This also finds imports inside request handlers.
        sources = builder.bundle_sources()
        overlay = sources["compose.yaml.in"].read_text()
        pending = set(re.findall(r"/opt/microphones/([\w.]+\.py)", overlay))
        self.assertTrue({"server.py", "retain.py"}.issubset(pending))
        pending.update(re.findall(r"__RELEASE__/([\w.]+\.py):", overlay))
        required = set()
        while pending:
            name = pending.pop()
            required.add(name)
            if not name.endswith(".py"):
                continue
            dependencies = set()
            for node in ast.walk(ast.parse(sources[name].read_text())):
                if isinstance(node, ast.Import):
                    dependencies.update(alias.name + ".py" for alias in node.names)
                elif isinstance(node, ast.ImportFrom) and node.module:
                    dependencies.add(node.module + ".py")
                elif isinstance(node, ast.Constant) and isinstance(node.value, str):
                    dependencies.add(node.value)
            pending.update((dependencies & sources.keys()) - required)
        self.assertEqual(required, set(installer.RUNTIME_FILES))

    def test_display_binds_use_the_shared_profile_and_package_regular_files(self):
        sources = builder.bundle_sources()
        overlay = sources["compose.yaml.in"].read_text()
        for template in (overlay, (HERE.parent / "compose.yaml").read_text()):
            display = template.split("\n  display:\n")[1].split("\n  retention:\n")[0].split("\n  recorder:\n")[0]
            self.assertIn("profile:/profile:ro", display)
        self.assertNotIn("detector_settings.py", sources)
        for service, destination, name in installer.DISPLAY_BINDS:
            section = overlay.split("\n  " + service + ":\n")[1].split("\n  display:\n")[0].split("\n  recorder:\n")[0]
            self.assertIn(f"__RELEASE__/{name}:{destination}:ro", section)
            self.assertTrue(sources[name].is_file())
            self.assertFalse(sources[name].is_symlink())

    def test_check_compares_the_running_recorder_bind_even_when_both_websites_are_healthy(self):
        with tempfile.TemporaryDirectory() as temporary:
            home = Path(temporary)
            base, root = home / "base", home / "microphones"
            current, prior = root / "current", root / "earlier-backend"
            for path in (base, current, prior):
                path.mkdir(parents=True)
            shutil.copyfile(HERE / "compose.yaml.in", current / "compose.yaml.in")
            for name in installer.RUNTIME_FILES:
                for path in (current, prior):
                    (path / name).write_text("same runtime")
            mount = {"Destination": "/opt/microphones", "Source": str(prior), "Type": "bind"}
            recorder = {"Name": "/bird-atlas-station-recorder-1", "Mounts": [mount]}
            running = [recorder]
            for service in ("atlas", "display"):
                binds = [{"Destination": dest, "Source": str(prior / name), "Type": "bind", "RW": False}
                         for owner, dest, name in installer.DISPLAY_BINDS if owner == service]
                binds.append({"Destination": "/profile", "Name": "shared", "Type": "volume", "RW": service == "atlas"})
                running.append({"Name": f"/bird-atlas-station-{service}-1", "Mounts": binds})
            with patch.multiple(installer, BASE=base, ROOT=root), \
                    patch.object(installer, "validate_release", return_value={"editions": {"private": {}}}), \
                    patch.object(installer, "verify_pair", return_value="healthy") as pair, \
                    patch.object(installer, "read", return_value=(200, b'[{"id":"primary"}]')), \
                    patch.object(installer, "containers", return_value=running):
                # A static-only update can keep an older byte-identical directory.
                installer.main(["--check"])
                self.assertEqual(pair.call_args.kwargs, {"settings": True, "display": True})
                for service in running[1:]:
                    for binding in service["Mounts"][:-1]:
                        for change in ({"Source": "/stale"}, {"RW": True}):
                            with patch.dict(binding, change), self.assertRaisesRegex(RuntimeError, "read-only"):
                                installer.verify()
                for change in ({"Name": "other"}, {"RW": True}):
                    with patch.dict(running[-1]["Mounts"][-1], change), self.assertRaisesRegex(RuntimeError, "profile"):
                        installer.verify()
                for name in installer.DISPLAY_FILES:
                    (prior / name).write_text("old runtime")
                    with self.assertRaisesRegex(RuntimeError, name):
                        installer.verify()
                    (prior / name).write_text("same runtime")
                (prior / "station_reset.py").write_text("old runtime")
                with self.assertRaisesRegex(RuntimeError, "station_reset.py"):
                    installer.main(["--check"])
                (prior / "station_reset.py").unlink()
                with self.assertRaisesRegex(RuntimeError, "station_reset.py"):
                    installer.verify()
                for mounts in ([], [mount, mount], [{**mount, "Type": "volume"}]):
                    recorder["Mounts"] = mounts
                    with self.subTest(mounts=mounts), self.assertRaisesRegex(RuntimeError, "running recorder"):
                        installer.verify()

    def test_legacy_partial_updates_keep_the_installed_backend_and_its_checker(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            current = root / "current"
            current.mkdir()
            (current / "compose.yaml.in").write_text("      - __RELEASE__:/opt/microphones:ro\n")
            for name in set(installer.RUNTIME_FILES) - set(installer.DISPLAY_FILES):
                (current / name).touch()
            mount = {"Destination": "/opt/microphones", "Source": str(current), "Type": "bind"}
            recorder = {"Name": "/bird-atlas-station-recorder-1", "Mounts": [mount]}
            with patch.object(installer, "ROOT", root), \
                    patch.object(installer, "validate_release", return_value={"editions": {"private": {}}}), \
                    patch.object(installer, "verify_pair", return_value="healthy") as pair, \
                    patch.object(installer, "read", return_value=(200, b'[{"id":"primary"}]')), \
                    patch.object(installer, "containers", return_value=[recorder]):
                self.assertEqual(installer.verify(), "healthy")
                self.assertEqual(pair.call_args.kwargs, {"settings": True})

    def test_public_origin_rejects_credentials_paths_and_config_injection(self):
        self.assertEqual(builder.public_origin("https://Station.Example:443/"), "https://station.example")
        self.assertEqual(builder.public_origin("https://station.example:8443"), "https://station.example:8443")
        for origin in ("http://station.example", "https://owner:secret@station.example", "https://station.example/path",
                       "https://station.example?", "https://station.example#fragment", "https://station.example\nother",
                       'https://station.example";alert(1)', "https://station..example", "https://station.example:",
                       "https://station.example:0", "https://station.example:65536"):
            with self.subTest(origin=origin), self.assertRaises(ValueError):
                builder.public_origin(origin)
        with patch.dict(os.environ, {"BIRD_ATLAS_PUBLIC_ORIGIN": "https://station.example"}):
            self.assertEqual(builder.public_origin(), "https://station.example")

    def test_configured_phone_templates_reproduce_only_the_supplied_station(self):
        origin = "https://station.example"
        source = (HERE / "push.js").read_bytes()
        self.assertEqual(builder.phone_template("push.js", origin), source.replace(b"__PUBLIC_ORIGIN__", origin.encode()))
        files, _ = builder.dashboard_pair({}, origin=origin)
        self.assertIn((origin + "/atlas/settings.html#push-settings").encode(), files["private"]["atlas/settings.html"])
        self.assertRegex(files["private"]["push.js"], rb'(?:const|let) origin = "https://station\.example";')
        for name in ("push.py", "push_install.py"):
            rendered = builder.phone_template(name, origin)
            self.assertNotIn(b"__PUBLIC_ORIGIN__", rendered)
            self.assertIn(origin.encode(), rendered)
            compile(rendered, name, "exec")
        overlay = builder.phone_template("compose.yaml.in", origin)
        self.assertIn(b"BIRD_ATLAS_PUBLIC_ORIGIN: https://station.example", overlay)
        # The base image supplies detector_settings; test its public-style
        # environment lookup rather than assuming a station-specific constant.
        source = (HERE.parents[1] / "station-lab/pi-kit/detector_settings.py").read_text()
        expression = next(line for line in source.splitlines() if line.startswith("DASHBOARD = "))
        with patch.dict(os.environ, {"BIRD_ATLAS_PUBLIC_ORIGIN": origin}):
            namespace = {"os": os}
            exec(expression, namespace)
        self.assertEqual(namespace["DASHBOARD"], origin)

    def test_unconfigured_phone_setup_uses_no_live_station_and_explains_setup(self):
        with patch.dict(os.environ, {"BIRD_ATLAS_PUBLIC_ORIGIN": ""}):
            self.assertEqual(builder.public_origin(), builder.UNCONFIGURED_ORIGIN)
            files, _ = builder.dashboard_pair({})
        script = files["private"]["push.js"]
        self.assertIn(b'if (onlineRow) onlineRow.hidden = true;', script)
        self.assertIn('Phone alerts need this station’s own public HTTPS address.'.encode(), script)
        self.assertIn(b'<span id="push-online-row" hidden>', files["private"]["atlas/settings.html"])

    def test_phone_setup_image_has_matching_packaged_and_online_routes(self):
        import re
        files, _ = builder.dashboard_pair({}, origin="https://station.example")
        path = "assets/ios-alerts-example.jpg"
        self.assertIn(path, files["private"])
        self.assertIn(path.encode() + b"?v=", files["private"]["atlas/settings.html"])
        rules = (HERE.parents[1] / "public-bird-atlas/origin/live-locations.conf").read_text()
        pattern = re.search(r'location ~ "([^"]+)"', rules)[1]
        self.assertRegex("/live/" + path, pattern)
        self.assertRegex("/live/atlas/preview-portraits.js", pattern)
        self.assertNotRegex("/live/assets/other-example.jpg", pattern)

    def test_game_audio_is_served_with_an_audio_mime_type(self):
        locations = installer.static_locations('/birds/', Path('/release/site'), ['atlas/species/audio/norcar.mp3'])
        self.assertIn('default_type audio/mpeg;', locations)
        self.assertIn('alias /release/site/atlas/species/audio/norcar.mp3;', locations)

    def test_standalone_clip_owns_versioned_assets_without_activity_feed(self):
        files, manifest = builder.dashboard_pair({}, origin="https://station.example")
        self.assertEqual(files["public"], files["private"])
        for edition, pages in files.items():
            page = pages["clip.html"]
            self.assertIn(b'data-atlas="atlas/"', page)
            self.assertIn(b'data-microphones', page)
            self.assertIn(b'data-public-origin="https://station.example"', page)
            self.assertIn(b'data-public-origin="https://station.example"', pages["index.html"])
            self.assertIn(b'href="index.html#station/day"', page)
            self.assertIn(b'href="atlas/settings.html"', page)
            self.assertIn(b'href="atlas/index.html"', page)
            self.assertNotIn(b'../field-guide/', page)
            self.assertIn(b'data-station-mode-support', page)
            self.assertIn(b'data-portal-presence', page)
            self.assertIn(b'"watch":false', page)
            self.assertIn(b'data-endpoint="/api/microphones/presence"', page)
            for name in ("activity.css", "clip.css", "clip.js"):
                self.assertIn((name + '?v=' + manifest["editions"][edition][name][:16]).encode(), page)
            for name in (b'src="activity.js', b'src="station-feed.js', b'src="push.js', b'src="booper.js'):
                self.assertNotIn(name, page)
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_pair(root, files, manifest)
            release.validate_release(root)

    def test_unconfigured_sharing_has_no_example_origin_or_injected_html(self):
        for name in ("index.html", "clip.html"):
            self.assertNotIn(b'data-public-origin=', self.files["private"][name])
        rendered = builder.public_origin_attribute('<body></body>', 'https://safe.example" data-extra="no')
        self.assertIn('data-public-origin="https://safe.example&quot; data-extra=&quot;no"', rendered)
        self.assertNotIn('" data-extra="no"', rendered)

    def test_clip_dependency_failure_does_not_break_legacy_rollback_validation(self):
        for keep_clip in (True, False):
            files = {edition: {name: release.REVISION.sub(b"", data) for name, data in pages.items()
                              if name not in ({"clip.js"} if keep_clip else {"clip.html", "clip.js", "clip.css"})}
                     for edition, pages in self.files.items()}
            manifest = release.release_manifest(files)
            with tempfile.TemporaryDirectory() as temp:
                root = Path(temp)
                write_pair(root, files, manifest)
                if keep_clip:
                    with self.assertRaisesRegex(ValueError, "Missing or unversioned clip asset"):
                        release.validate_release(root)
                else:
                    release.validate_release(root)

    def test_complete_bundle_owns_game_guide_and_station_portrait_media(self):
        bird = {"emoji": "species/emoji/test.png", "photo": "species/images/test-aabb.jpg",
                "recording": "species/audio/test.mp3", "nativeRange": {"path": "species/images/testrange-aabb.jpg"}}
        media = {"atlas/" + value: b"media" for value in (bird["emoji"], bird["photo"], bird["recording"],
                    bird["nativeRange"]["path"])}
        builder.verify_guide_media({"private": media}, {"test": bird})
        for name in media:
            missing = {key: value for key, value in media.items() if key != name}
            with self.assertRaisesRegex(ValueError, "Missing bundled guide media"):
                builder.verify_guide_media({"private": missing}, {"test": bird})

    def test_read_waits_for_rate_limit_without_repeating_successful_checks(self):
        response = unittest.mock.MagicMock()
        response.__enter__.return_value = SimpleNamespace(status=200, read=lambda: b"ready")
        throttled = HTTPError("http://public/config", 429, "Too Many Requests", {"Retry-After": "7"}, io.BytesIO())
        with patch.object(release, "urlopen", side_effect=[throttled, response]) as request, \
                patch.object(release.time, "sleep") as sleep:
            self.assertEqual(release.read("http://public/config"), (200, b"ready"))
            sleep.assert_called_once_with(7)
            self.assertEqual(request.call_count, 2)

    def test_read_stops_when_rate_limit_does_not_recover(self):
        throttled = HTTPError("http://public/config", 429, "Too Many Requests", {}, io.BytesIO())
        with patch.object(release, "urlopen", side_effect=throttled) as request, \
                patch.object(release.time, "sleep") as sleep:
            with self.assertRaises(HTTPError):
                release.read("http://public/config")
            self.assertEqual(request.call_count, 5)
            self.assertEqual([call.args[0] for call in sleep.call_args_list], [5, 10, 20, 20])

    def test_one_build_versions_both_addresses_and_includes_all_microphones(self):
        with patch.object(builder, "activity_styles", return_value=builder.activity_styles() + "\n/* change */"):
            changed, manifest = builder.dashboard_pair({})
        self.assertNotEqual(manifest["revision"], self.manifest["revision"])
        self.assertEqual(changed["public"]["activity.css"], changed["private"]["activity.css"])
        for edition in release.EDITIONS:
            self.assertIn(manifest["revision"].encode(), changed[edition]["index.html"])
            css = sha256(changed[edition]["activity.css"]).hexdigest()[:16].encode()
            self.assertIn(b'activity.css?v=' + css, changed[edition]["index.html"])
            self.assertIn(b'assets/booper-woodland.png?v=', changed[edition]["activity.css"])
        self.assertIn(b'data-microphones', changed["private"]["index.html"])
        self.assertEqual(changed["public"], changed["private"])
        self.assertTrue(b'id="mic-list"' in changed["private"]["atlas/settings.html"], "Private settings lost microphone controls")
        self.assertTrue(b'id="mic-list"' in changed["public"]["atlas/settings.html"])

    def test_missing_or_mixed_public_edition_is_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_pair(root, self.files, self.manifest)
            self.assertEqual(release.validate_release(root)["revision"], self.manifest["revision"])
            self.assertFalse((root / "public-site").exists())
            (root / "site/activity.css").write_text("stale")
            with self.assertRaisesRegex(ValueError, "checksum mismatch: public"):
                release.validate_release(root)
            shutil.rmtree(root / "site")
            with self.assertRaises(FileNotFoundError):
                release.validate_release(root)

    def test_wiki_photo_update_preserves_installed_dashboard_and_controls(self):
        files = {edition: {name: release.REVISION.sub(b"", data) for name, data in pages.items()}
                 for edition, pages in self.files.items()}
        old_photo = "test-" + "a" * 16 + ".jpg"
        new_photo = "test-" + "b" * 16 + ".jpg"
        article = ('<html><head></head><main><img width="1920" height="1280" '
                   f'src="images/{old_photo}">Via Wikimedia Commons.</main></html>').encode()
        for pages in files.values():
            pages["atlas/species/test.html"] = article
        old_manifest = release.release_manifest(files)
        guide = {"atlas/credits.json": json.dumps({"test": {"photo": {
                    "path": "species/images/" + new_photo, "width": 640, "height": 427}}}).encode(),
                 "atlas/articles.json": b"{}", "atlas/species/images/" + new_photo: b"photo",
                 "atlas/species/test.html": ('<a class="photo-link" href="https://example.test/original.jpg" '
                    f'target="_blank" rel="noopener noreferrer"><img width="640" height="427" src="images/{new_photo}"></a>'
                    'unrelated draft page').encode()}
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            write_pair(root, files, old_manifest)
            updated, manifest = builder.preserve_installed_dashboard(
                root, {"test": {"photo": "species/images/" + new_photo}}, guide)
            page = updated["private"]["atlas/species/test.html"]
            self.assertIn(f'src="images/{new_photo}"'.encode(), page)
            self.assertIn(b'width="640" height="427"', page)
            self.assertIn(b'href="https://example.test/original.jpg"', page)
            self.assertIn(b"Resized for this atlas.", page)
            self.assertNotIn(b"unrelated draft", page)
            for name in ("index.html", "activity.js", "activity.css", "station-feed.js", "atlas/settings.html"):
                self.assertEqual(release.REVISION.sub(b"", updated["private"][name]),
                                 release.REVISION.sub(b"", files["private"][name]))
            write_pair(root, updated, manifest)
            release.validate_release(root)

    def test_served_public_staleness_and_ignored_dates_fail_verification(self):
        public, private = "http://public/live/", "http://private/birds/"
        live = {"date": "2026-12-03", "today": "2026-12-03", "rows": []}
        history = {**live, "date": "2026-12-02"}

        def response(url, **headers):
            for edition, base in (("public", public), ("private", private)):
                if url.startswith(base):
                    path = urlsplit(url[len(base):]).path
                    if path in self.files[edition]:
                        return 200, self.files[edition][path]
            return 200, json.dumps(history if "?date=" in url else live).encode()

        with patch.object(release, "read", side_effect=response):
            self.assertEqual(release.verify_pair(self.manifest, public, private), self.manifest["revision"])

        def stale(url, **headers):
            return (200, b"old dashboard") if url.startswith(public + "index.html") else response(url)

        with patch.object(release, "read", side_effect=stale):
            with self.assertRaisesRegex(RuntimeError, "Stale public dashboard"):
                release.verify_pair(self.manifest, public, private)

        def ignored_date(url, **headers):
            return (200, json.dumps(live).encode()) if url.startswith(public + "api/") else response(url)

        with patch.object(release, "read", side_effect=ignored_date):
            with self.assertRaisesRegex(RuntimeError, "ignored the selected date"):
                release.verify_pair(self.manifest, public, private)

    def test_checker_validates_original_and_enhanced_audio_on_both_gateways(self):
        public, private = "http://public/live/", "http://private/birds/"
        live = {"date": "2026-12-03", "today": "2026-12-03", "rows": [[0, "Bird", "2026-12-03", 42, True, .9]]}
        history = {**live, "date": "2026-12-02"}
        requests = []
        wav = b"RIFF" + (248).to_bytes(4, "little") + b"WAVE" + bytes(244)

        def response(url, **headers):
            for edition, base in (("public", public), ("private", private)):
                if url.startswith(base):
                    path = urlsplit(url[len(base):]).path
                    if path in self.files[edition]:
                        return 200, self.files[edition][path]
            if "/recordings/" in url:
                requests.append((url, headers))
                if "spectrogram=1" in url:
                    return 200, b'\x89PNG\r\n\x1a\n' + b"pixels"
                return 206, wav
            return 200, json.dumps(history if "?date=" in url else live).encode()

        with patch.object(release, "read", side_effect=response):
            release.verify_pair(self.manifest, public, private)
        self.assertEqual(len(requests), 8)
        self.assertTrue(all(headers["Range"] == "bytes=0-255" for url, headers in requests if "spectrogram" not in url))
        self.assertEqual(sum("spectrogram=1" in url for url, _ in requests), 4)
        self.assertIn(("http://private/api/microphones/primary/recordings/42?playback=enhanced", {"Range": "bytes=0-255"}), requests)

        def broken(url, **headers):
            return (503, b"") if "playback=enhanced" in url else response(url, **headers)

        with patch.object(release, "read", side_effect=broken):
            with self.assertRaisesRegex(RuntimeError, "enhanced playback failed"):
                release.verify_pair(self.manifest, public, private)

    def write_bundle(self, archive, *, corrupt=False, missing=None):
        source = archive.parent / "source"
        write_pair(source, self.files, self.manifest)
        if corrupt:
            (source / "site/index.html").write_text("incorrect page")
        with tarfile.open(archive, "w:gz") as bundle:
            bundle.add(source / "site", arcname="site")
            bundle.add(source / release.MANIFEST, arcname=release.MANIFEST)
            sources = builder.bundle_sources()
            for name in ("install.py", "server.py", "compose.yaml.in", "dashboard_release.py", *installer.DISPLAY_FILES):
                if name != missing:
                    bundle.add(sources[name], arcname=name)

    def test_publication_writes_matching_checksum_and_preserves_both_files_on_failure(self):
        with tempfile.TemporaryDirectory() as temp:
            archive = Path(temp) / "home.tar.gz"
            checksum = archive.with_name(archive.name + ".sha256")
            checksum.write_text("stale")
            builder.publish_bundle(archive, self.write_bundle)
            original = archive.read_bytes(), checksum.read_bytes()
            self.assertEqual(checksum.read_text(), f"{sha256(original[0]).hexdigest()}  {archive.name}\n")

            def interrupted(path):
                path.write_bytes(b"incomplete")
                raise OSError("disk full")

            def truncated(path):
                self.write_bundle(path)
                path.write_bytes(path.read_bytes()[:-8])

            for writer, error in ((interrupted, OSError), (truncated, EOFError),
                                  (lambda path: self.write_bundle(path, missing="screen_preview.py"), ValueError),
                                  (lambda path: self.write_bundle(path, corrupt=True), ValueError)):
                with self.subTest(error=error):
                    with self.assertRaises(error):
                        builder.publish_bundle(archive, writer)
                    self.assertEqual((archive.read_bytes(), checksum.read_bytes()), original)

            replace = Path.replace
            def fail_checksum(path, target):
                if target == checksum and path.parent.name != "previous":
                    raise OSError("checksum rename failed")
                return replace(path, target)

            with patch.object(Path, "replace", fail_checksum), self.assertRaisesRegex(OSError, "checksum rename"):
                builder.publish_bundle(archive, self.write_bundle)
            self.assertEqual((archive.read_bytes(), checksum.read_bytes()), original)
            self.assertEqual(set(Path(temp).iterdir()), {archive, checksum})

    def exercise_installer(self, healthy, *, changed_module=None, interrupt_record=False):
        from contextlib import ExitStack
        with tempfile.TemporaryDirectory() as temp, ExitStack() as stack:
            home = Path(temp).resolve()
            base, root, payload = home / "station", home / "microphones", home / "payload"
            current_base = base / "release-current/bird-atlas-station"
            old_atlas = base / "release-rollback/bird-atlas-station/atlas"
            for path in (current_base / "atlas", old_atlas, root, payload):
                path.mkdir(parents=True)
            (current_base / "atlas/station_activity.py").touch()
            (current_base / "gateway").mkdir()
            (current_base / "gateway/render.py").write_text("old renderer")
            (base / "current").symlink_to(current_base)
            previous, obsolete = root / "release-previous", root / "release-obsolete"
            previous.mkdir()
            obsolete.mkdir()
            (root / "current").symlink_to(previous)
            write_pair(payload, self.files, self.manifest)
            stray = payload / "site/atlas/species/images/unused-legacy.jpg"
            stray.parent.mkdir(parents=True, exist_ok=True)
            stray.write_bytes(b"left over from a staging copy")
            for name in installer.RUNTIME_FILES:
                for directory in (payload, previous):
                    (directory / name).write_text("unchanged runtime")
            if changed_module:
                (payload / changed_module).write_text("updated runtime")
            for name in ("private.conf.in", "compose.yaml.in"):
                shutil.copyfile(HERE / name, payload / name)
            for name in ("live-locations.conf", "microphone-controls.conf.in"):
                shutil.copyfile(HERE.parents[1] / "public-bird-atlas/origin" / name, payload / name)
            shutil.copyfile(HERE.parent / "gateway/render.py", payload / "gateway-render.py")
            shutil.copyfile(HERE / "push-requirements.txt", payload / "push-requirements.txt")
            private = home / "private.conf"
            public = home / "live-locations.conf"
            old_private = "server {\n        location = / { return 302 /birds/; }\n}\n"
            old_public = f"# original rules\ninclude {base}/current/gateway/camera-history.conf;\n"
            private.write_text(old_private)
            public.write_text(old_public)
            old_public_server = ('http {\n    limit_req_zone $server_port zone=atlas_saves:1m rate=12r/m;\n'
                                 '    map "$request_method:$uri" $atlas_public_method {\n'
                                 '        "POST:/live/settings-save" 1;\n    }\n}\n')
            public.with_name("nginx.conf").write_text(old_public_server)
            overlay = (payload / "compose.yaml.in").read_text()
            bridge = "172.21.0.1"
            for token, value in {"UID": os.getuid(), "GID": os.getgid(), "AUDIO_GID": 29,
                                 "STATE": root / "state", "RELEASE": previous, "ATLAS": old_atlas,
                                 "LOCAL_PROXY": bridge}.items():
                overlay = overlay.replace("__" + token + "__", str(value))
            old_override = installer.MARKER + overlay
            override = current_base / "compose.override.yaml"
            override.write_text(old_override)
            for key, value in {"HERE": payload, "BASE": base, "ROOT": root, "STATION": base / "current",
                               "GATEWAY": private, "PUBLIC": public}.items():
                stack.enter_context(patch.object(installer, key, value))
            stack.enter_context(patch.object(installer.grp, "getgrnam", return_value=SimpleNamespace(gr_gid=29)))
            stack.enter_context(patch.object(installer, "read", return_value=(200, b"old page")))
            stack.enter_context(patch.object(installer, "previous_metadata", return_value={
                "link": str(old_atlas.parent.relative_to(base)), "image": "rollback-image"}))
            stack.enter_context(patch.object(installer, "runtime_identity", return_value={"recorder": "unchanged"}))
            stack.enter_context(patch.object(installer, "containers", return_value=[{
                "Name": "/bird-atlas-station-atlas-1", "Mounts": [],
                "NetworkSettings": {"Networks": {"bridge": {"Gateway": bridge}}},
            }]))
            stack.enter_context(patch.object(installer, "gateway"))
            stack.enter_context(patch.object(installer.push_install, "prepare", return_value=root / "push-runtime-test"))
            stack.enter_context(patch.object(installer.push_install, "snapshot", return_value={"unit": None, "active": False, "enabled": False}))
            push_apply = stack.enter_context(patch.object(installer.push_install, "apply"))
            push_restore = stack.enter_context(patch.object(installer.push_install, "restore"))
            stack.enter_context(patch.object(installer.subprocess, "run"))
            recreate = stack.enter_context(patch.object(installer, "compose"))
            check = stack.enter_context(patch.object(installer, "verify", return_value=self.manifest["revision"]))
            if not healthy:
                check.side_effect = RuntimeError("public dashboard stale")
                with self.assertRaisesRegex(RuntimeError, "public dashboard stale"):
                    installer.install()
                self.assertEqual((root / "current").resolve(), previous)
                self.assertEqual(private.read_text(), old_private)
                self.assertEqual(public.read_text(), old_public)
                self.assertEqual(public.with_name("nginx.conf").read_text(), old_public_server)
                self.assertEqual(override.read_text(), old_override)
                self.assertEqual((current_base / "gateway/render.py").read_text(), "old renderer")
                self.assertTrue(obsolete.exists())
                self.assertFalse(list(base.glob("backups/*/previous.json")))
                push_restore.assert_called_once()
            else:
                if interrupt_record:
                    atomic = installer.atomic

                    def fail_record(path, data):
                        if path.name == "previous.json":
                            raise OSError("rollback record publication interrupted")
                        atomic(path, data)

                    with patch.object(installer, "atomic", side_effect=fail_record):
                        with self.assertRaisesRegex(OSError, "publication interrupted"):
                            installer.install()
                    self.assertTrue(obsolete.exists())
                    self.assertTrue(previous.exists())
                    self.assertFalse(list(base.glob("backups/*/previous.json")))
                    with patch.object(installer, "verify_pair", return_value=self.manifest["revision"]):
                        with patch.object(installer, "verify", side_effect=RuntimeError("not healthy")):
                            with self.assertRaisesRegex(RuntimeError, "not healthy"):
                                installer.install()
                        self.assertTrue(obsolete.exists())
                        self.assertFalse(list(base.glob("backups/*/previous.json")))
                        installer.install()
                    self.assertEqual(len(list(base.glob("backups/*/restore.json"))), 1)
                else:
                    installer.install()
                current = (root / "current").resolve()
                release.validate_release(current)
                self.assertFalse((current / "site/atlas/species/images/unused-legacy.jpg").exists())
                self.assertIn(str(root / "current/public.conf"), public.read_text())
                self.assertNotIn("camera-history.conf;", public.read_text())
                self.assertIn('zone=atlas_save_posts:1m rate=12r/m;', public.with_name("nginx.conf").read_text())
                self.assertIn('zone=atlas_presence:1m rate=120r/m;', public.with_name("nginx.conf").read_text())
                self.assertIn('limit_req zone=atlas_save_posts', (current / "public.conf").read_text())
                self.assertTrue(previous.exists())
                self.assertFalse(obsolete.exists())
                metadata = json.loads(next(base.glob("backups/*/previous.json")).read_text())
                self.assertEqual(metadata["webOnly"], not changed_module)
                if changed_module:
                    self.assertIn(f"{current}:/opt/microphones:ro", override.read_text())
                    for _, destination, name in installer.DISPLAY_BINDS:
                        self.assertIn(f"{current}/{name}:{destination}:ro", override.read_text())
                    self.assertEqual(metadata["rollbackBackendLink"], previous.name)
                self.assertEqual(metadata["microphonesLink"], previous.name)
                self.assertEqual(metadata["link"], str(old_atlas.parent.relative_to(base)))
                push_apply.assert_called_once()
                self.assertIsNone(metadata["pushService"]["unit"])
                # Reinstalling the same bundle verifies it without overwriting the
                # previous version's restore record with a self-reference.
                records = list(base.glob("backups/*/previous.json"))
                with patch.object(installer, "verify_pair", return_value=self.manifest["revision"]):
                    installer.install()
                self.assertEqual(list(base.glob("backups/*/previous.json")), records)
                self.assertEqual(json.loads(records[0].read_text())["microphonesLink"], previous.name)
            # When a backend update fails, the old override must also be applied.
            self.assertEqual(recreate.call_count, (1 if healthy else 2) if changed_module else 0)

    def test_static_update_switches_both_routes_and_preserves_recorder(self):
        self.exercise_installer(True)

    def test_public_failure_rolls_back_both_sites_before_cleanup(self):
        self.exercise_installer(False)

    def test_changed_reset_module_binds_the_new_backend(self):
        self.exercise_installer(True, changed_module="station_reset.py")

    def test_display_only_changes_rebind_both_services_and_support_rollback(self):
        self.exercise_installer(True, changed_module="display.py")
        self.exercise_installer(False, changed_module="screen_preview.py")

    def test_verified_retry_recovers_interrupted_rollback_record_before_cleanup(self):
        self.exercise_installer(True, interrupt_record=True)


if __name__ == "__main__":
    unittest.main()
