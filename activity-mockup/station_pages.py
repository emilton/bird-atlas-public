"""Render the live station pages for the home hub and the native Pi."""
from hashlib import sha256
import re

from site_assets import control_page, portal_presence_support, public_origin_attribute, station_mode_support

PI_ICONS = '<link rel="manifest" href="/manifest.json"><link rel="apple-touch-icon" href="/birds/assets/norcar.png"><meta name="apple-mobile-web-app-capable" content="yes">'


def require_once(page, *markers):
    """Fail the build if a template edit would silently drop a control."""
    for marker in markers:
        if page.count(marker) != 1:
            raise ValueError("Expected exactly one station template marker: " + marker)


CATALOG = re.compile(r'<script type="application/json" id="catalog">(.*?)</script><script>(.*?)</script>', re.S)
CATALOG_READ = 'JSON.parse(document.getElementById("catalog").textContent)'


def shared_assets(page):
    style = re.search(r"<style>(.*?)</style>", page, re.S)
    script = CATALOG.search(page)
    if not style or not script or script[2].count(CATALOG_READ) != 1:
        raise ValueError("Unexpected field guide template; rebuild and verify the offline bundle")
    replacements = {}
    files = {}
    for ext, original, body in (("css", style[0], style[1]),
                                ("js", script[0], script[2].replace(CATALOG_READ, script[1]).replace("(?:chicago|boston)", "(?:chicago|boston|station)"))):
        data = body.encode()
        filename = "guide-" + sha256(data).hexdigest()[:16] + "." + ext
        files["site/atlas/" + filename] = data
        replacements[original] = (f'<link rel="stylesheet" href="@{filename}">' if ext == "css"
                                  else f'<script defer src="@{filename}"></script>')
    return files, replacements


def station_home(source, assets, *, embedded=False):
    page = (source / "index.html").read_text()
    require_once(page, '<body>', '</head>', '<main id="main">', 'src="sample.js"',
                 'href="activity.css"', 'src="activity.js"', '<label class="station">')
    page = page.replace("<body>", '<body data-source="station" data-atlas="atlas/">')
    page = page.replace('  <link rel="stylesheet" href="../field-guide/assets/mast.css">\n', "")
    page = page.replace('src="sample.js"', 'src="station-feed.js"')
    page = page.replace('  <script defer src="booper.js"></script>\n', "")
    page = page.replace('  <script defer src="../field-guide/dist/preview-portraits.js"></script>\n', "")
    page = page.replace('  <link rel="stylesheet" href="booper.css">\n', "")
    # The public CDN caches these paths. A changed asset needs a fresh URL in the HTML.
    for name, content in assets.items():
        version = sha256(content).hexdigest()[:16]
        page = page.replace(f'"{name}"', f'"{name}?v={version}"')
    page = page.replace("../field-guide/dist/index-chicago.html", "atlas/index.html")
    for name in ("settings", "status"):
        page = page.replace(f'href="{name}.html"', f'href="atlas/{name}.html"')
    page = page.replace('href="#chicago/', 'href="#station/')
    page = page.replace("Sample day</span>", "Connecting to station</span>")
    page = page.replace("Chicago local time</span>", "Station local time</span>")
    page = page.replace(">CDT</span>", "></span>")
    page = page.replace("explore the sample observations", "view station observations")
    page = page.replace("Sample observations use credited field recordings from the offline Bird Atlas.",
                        "Sightings and saved calls come from this station.")
    if embedded:
        page = page.replace('<body data-source="station"', '<body data-embedded data-source="station"')
        page = page.replace('<label class="station">', '<label class="station" hidden>')
    return page


def push_script(assets, *, hub):
    prefix = '/' if hub else '/birds/'
    digest = sha256(assets['push.js']).hexdigest()[:16]
    return f'<script defer src="{prefix}push.js?v={digest}"></script>'


def live_home(source, assets, *, hub=False, embedded=False, origin=None):
    """Keep the native and hub script order stable for cached installations."""
    page = station_home(source, assets, embedded=embedded)
    push = push_script(assets, hub=hub)
    if hub:
        page = page.replace('<body data-source="station"', '<body data-microphones data-source="station"')
    page = page.replace('<body ', '<body data-enhanced-playback ', 1)
    page = page.replace('<main id="main">', '<main id="main"><p id="star-status" role="status" aria-live="polite"></p>')
    if hub:
        page = station_mode_support(page, hub=True)
        page = public_origin_attribute(page, origin)
        return page.replace('</head>', push + '</head>')
    page = page.replace('</head>', push + PI_ICONS + '</head>')
    return portal_presence_support(station_mode_support(page, embedded=embedded), embedded=embedded)


def live_control(name, assets, *, embedded=False, phone_panel=None, microphones=None):
    """A supplied microphone panel selects the hub. Pi input controls come from station_mode_support."""
    hub = microphones is not None
    page = control_page(name)
    require_once(page, '</head>', '</body>', 'data-device="preview"')
    page = page.replace('data-device="preview"', 'data-device="connected"')
    page = page.replace('[hidden],html[data-device=connected] .atlas-nav', '[hidden]')
    page = page.replace("#chicago/", "#station/").replace('href="index-chicago.html"', 'href="index.html"')
    if name == 'settings':
        require_once(page, '<!--phone-alert-settings-->', '<!--microphone-settings-->', 'id="station-mode-form"')
        page = page.replace('<!--phone-alert-settings-->', phone_panel)
        if hub:
            panel, script = microphones
            page = page.replace('<!--microphone-settings-->', panel)
            page = page.replace('</body>', '<script>' + script + '</script></body>')
        page = page.replace('</head>', push_script(assets, hub=hub) + '</head>')
    if hub:
        return station_mode_support(page, hub=True)
    page = page.replace('</head>', PI_ICONS + '</head>')
    return portal_presence_support(station_mode_support(page, embedded=embedded), embedded=embedded)
