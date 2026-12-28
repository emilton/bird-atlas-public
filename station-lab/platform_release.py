"""Fingerprint the common Bird Atlas app independently of host and saved mode."""
import ast
from hashlib import sha256
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CORE = (
    'detector_settings.py', 'station_mode.py', 'station_activity.py', 'station_status.py',
    'bird_taxonomy.py', 'retention.py', 'portal_presence.py', 'thermal_settings.py',
    'recorder_config.py', 'screen_preview.py', 'image_defaults.py',
)


def manifest(root=ROOT, *, native_build=None):
    paths = [root / 'station-lab/pi-kit' / name for name in CORE]
    paths += [root / 'station-container/microphones/playback.py',
              root / 'station-container/access/access.py',
              root / 'station-lab/platform_release.py', root / 'field-guide/dist/articles.json',
              root / 'bird-emoji/credits.json']
    paths += [path for path in (root / 'activity-mockup').iterdir()
              if path.is_file() and path.suffix in {'.js', '.css', '.html', '.py'}
              and not path.name.startswith('test_')]
    paths += [root / 'station-oled' / name for name in (
        'station.py', 'display.py', 'pending_detections.py', 'pixel_font.py',
        'wifi.py', 'screen_preview.py', 'spectrogram.py', 'panel_present.py')]
    for directory in ('station-container/microphones', 'station-lab/pi-kit/atlas-site',
                      'station-lab/pi-kit', 'station-lab/pi-kit/codec-zero',
                      'station-lab/pi-kit/wifi', 'station-lab/pi-kit/peripherals', 'field-guide/assets'):
        paths += [path for path in (root / directory).iterdir()
                  if path.is_file() and path.suffix in {'.py', '.js', '.css', '.html', '.in', '.service', '.socket', '.sh'}
                  and not path.name.startswith('test_')]
    paths += [root / name for name in ('station-container/Dockerfile', 'station-container/compose.yaml',
              'station-container/recorder.py', 'station-container/release_retention.py',
              'station-container/engine.json',
              'field-guide/build.py', 'field-guide/environmental.py')]
    components = {str(path.relative_to(root)): sha256(path.read_bytes()).hexdigest()
                  for path in sorted(set(paths))}
    tree = ast.parse((root / 'station-lab/pi-kit/detector_settings.py').read_text())
    threshold = next(ast.literal_eval(node.value) for node in tree.body
                     if isinstance(node, ast.Assign)
                     and any(isinstance(target, ast.Name) and target.id == 'DEFAULT_THRESHOLD'
                             for target in node.targets))
    exports = [*sorted((root / 'bird-emoji/web').glob('*.png')),
               *sorted((root / 'bird-emoji/oled').glob('*.png')),
               *sorted((root / 'bird-emoji/oled').glob('*.bin'))]
    artwork = {str(path.relative_to(root)): sha256(path.read_bytes()).hexdigest() for path in exports}
    artwork_id = sha256(json.dumps(artwork, sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    identity_inputs = {'components': components, 'artwork': artwork_id}
    inference = json.loads((root / 'station-container/engine.json').read_text())['source']
    if native_build is not None:
        # The Pi caller has already validated this selected build against the
        # intended source, overlays and runtime. Keep its exact field names.
        native = json.loads(json.dumps(native_build))
        for key in ('source', 'target', 'go', 'build_tags', 'onnxruntime',
                    'api_listener', 'replay_sha256', 'binaries'):
            if key not in native:
                raise ValueError('Selected native build lacks provenance: ' + key)
        identity_inputs['nativeBuild'] = native
        inference = native['source']
    identity = sha256(json.dumps(identity_inputs,
                                 sort_keys=True, separators=(',', ':')).encode()).hexdigest()
    result = {'format': 1, 'id': identity, 'defaultDetectionConfidence': threshold,
              'inference': inference, 'components': components,
              'artwork': {'id': artwork_id, 'files': len(exports)}}
    if native_build is not None:
        result['nativeBuild'] = native
    return result
