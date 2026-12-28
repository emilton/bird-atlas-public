"""Keep the mobile playground out of embedded station builds."""
import importlib.util
from pathlib import Path
import sys
import unittest
from unittest.mock import patch
import tempfile

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
import site_assets
import station_pages

spec = importlib.util.spec_from_file_location("station_site_package", SOURCE.parent / "station-lab/pi-kit/atlas-site/package.py")
station = importlib.util.module_from_spec(spec)
spec.loader.exec_module(station)


class Editions(unittest.TestCase):
    def test_live_pages_keep_platform_controls_and_exactly_one_copy_of_shared_features(self):
        for hub in (True, False):
            assets = {"push.js": b"alerts"}
            home = station_pages.live_home(SOURCE, assets, embedded=not hub, hub=hub)
            self.assertEqual(home.count('id="star-status"'), 1)
            self.assertEqual('data-microphones' in home, hub)
            settings = station_pages.live_control(
                'settings', assets, embedded=not hub, phone_panel='<span id="test-alerts"></span>',
                microphones=('<div id="test-hub"></div>', '/*hub*/') if hub else None)
            self.assertEqual('id="test-hub"' in settings, hub)
            self.assertEqual(settings.count('id="test-alerts"'), 1)
            self.assertNotIn('<!--microphone-settings-->', settings)
            for page in (home, settings):
                self.assertEqual(page.count('data-portal-presence'), 1)
                self.assertEqual(page.count('data-station-mode-support'), 1)
                self.assertEqual(page.count('src="' + ('/' if hub else '/birds/') + 'push.js?v='), 1)

    def test_template_drift_stops_the_build(self):
        with tempfile.TemporaryDirectory() as temp:
            home = (SOURCE / 'index.html').read_text().replace('<main id="main">', '<main>')
            (Path(temp) / 'index.html').write_text(home)
            with self.assertRaisesRegex(ValueError, 'station template marker'):
                station_pages.station_home(Path(temp), {})
        settings = site_assets.control_page('settings') + '<!--phone-alert-settings-->'
        with patch.object(station_pages, 'control_page', return_value=settings):
            with self.assertRaisesRegex(ValueError, 'phone-alert-settings'):
                station_pages.live_control('settings', {})

    def test_portal_presence_requires_explicit_native_pi_support_and_deduplicates(self):
        template = '<html><head></head><body><main></main></body></html>'
        supported = site_assets.portal_presence_support(template, embedded=True)
        self.assertEqual(supported.count('data-portal-presence'), 1)
        self.assertIn('data-embedded="true" src="/birds/portal-presence.js?v=', supported)
        self.assertEqual(site_assets.portal_presence_support(supported), supported)
        self.assertIn('data-embedded="false"', site_assets.portal_presence_support(template))
        hub = site_assets.station_mode_support(template, hub=True)
        self.assertIn('data-portal-presence', hub)
        self.assertIn('data-endpoint="/api/microphones/presence"', hub)

    def test_embedded_default_can_restore_full_mode_without_a_rebuild(self):
        assets = {"activity.js": b"", "activity.css": b"", "station-feed.js": b""}
        embedded = station.station_home(SOURCE, assets, embedded=True)
        full = station.station_home(SOURCE, assets)
        self.assertIn('id="booper"', embedded)
        self.assertIn('data-embedded', embedded)
        runtime = site_assets.station_mode_support(embedded, embedded=True)
        self.assertIn('data-station-mode-support', runtime)
        self.assertIn('html[data-station-embedded]', runtime)
        self.assertIn('id="booper"', full)
        self.assertIn('#booper', full)
        for page in (embedded, full):
            self.assertNotIn('href="booper.css"', page)
            self.assertNotIn('src="booper.js"', page)
            self.assertIn('data-source="station"', page)
            self.assertIn('href="atlas/settings.html"', page)
        for name in ("settings", "status"):
            self.assertNotIn('#booper', site_assets.control_page(name, embedded=True))
            self.assertIn('#booper', site_assets.control_page(name))

    def test_guide_links_respect_edition_at_every_depth(self):
        template = '<nav><!--activity-navigation--><!--activity-settings--></nav>'
        for path in (Path('index.html'), Path('species/norcar.html')):
            full = site_assets.guide_navigation(template, path, 'station')
            embedded = site_assets.guide_navigation(template, path, 'station', embedded=True)
            self.assertIn('#booper', full)
            self.assertNotIn('#booper', embedded)
            self.assertIn('#station/register', embedded)
            self.assertIn('status.html', embedded)

    def test_embedded_skips_game_catalog_and_styles(self):
        # Embedded mode must not need any optional game catalog or mass traits.
        self.assertNotIn('function createBooper', site_assets.activity_script(None, embedded=True))
        self.assertNotIn('booper-woodland', site_assets.activity_styles(embedded=True))
        self.assertIn('function createBooper', site_assets.activity_script({}))
        self.assertIn('booper-woodland', site_assets.activity_styles())

    def test_dashboard_carries_seasonal_ranks_without_fetching_the_wiki(self):
        import json
        script = site_assets.activity_script({"norcar": {"emoji": False}}, embedded=True)
        catalog = json.loads(script.split('const birdAtlasRarity = ', 1)[1].split(';\n', 1)[0])
        self.assertIn("norcar", catalog["species"])
        self.assertEqual(catalog["regions"]["chicago"]["levels"]["R"]["rank"], 4)

    def test_embedded_mode_keeps_precomputed_wiki_spectrograms_visible(self):
        page = site_assets.station_mode_support('<html><head></head><body><img class="recording-spectrum"></body></html>', embedded=True)
        self.assertRegex(page, r'html\[data-station-embedded\] #spectrum(?:,[^{}]+)?\{display:none')
        self.assertIn('html[data-station-embedded] a[href$="#booper"]', page)
        self.assertNotIn('html[data-station-embedded] .recording-spectrum', page)


if __name__ == '__main__':
    unittest.main()
