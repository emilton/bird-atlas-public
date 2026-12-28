"""Refresh the complete native ARM64 kit from pinned binaries and current sources."""
import argparse
import json
from pathlib import Path, PurePosixPath
import tarfile
import tempfile

import stage
from build_cache import publication_locks

OUTPUT = stage.ROOT / 'output/birdnet-go-pi-test-arm64.tar.gz'


def reuse_fixtures(archive, dest):
    with publication_locks(archive):
        return _reuse_fixtures(archive, dest)


def _reuse_fixtures(archive, dest):
    expected = archive.with_suffix(archive.suffix + '.sha256').read_text().split()[0]
    if stage.digest(archive) != expected:
        raise ValueError('Previous kit archive checksum mismatch')
    with tarfile.open(archive) as package:
        checks = dict(line.split('  ', 1)[::-1] for line in
                      package.extractfile('birdnet-pi-test/SHA256SUMS').read().decode().splitlines())
        for member in package:
            parts = PurePosixPath(member.name).parts
            if len(parts) != 3 or parts[:2] != ('birdnet-pi-test', 'fixtures'):
                continue
            if not member.isfile() or parts[2] in ('.', '..'):
                raise ValueError('Unexpected cached fixture entry')
            data = package.extractfile(member).read()
            from hashlib import sha256
            if sha256(data).hexdigest() != checks.get('fixtures/' + parts[2]):
                raise ValueError('Cached fixture failed its kit checksum')
            dest.mkdir(parents=True, exist_ok=True)
            (dest / parts[2]).write_bytes(data)


def build(output=OUTPUT, *, previous=OUTPUT, ffmpeg=None):
    # Includes the prior-fixture read and all three publication writes. The
    # inner stage() takes the distinct cache-reader lock in this fixed order.
    with publication_locks(output, *([previous] if not ffmpeg else []), exclusive=True):
        return _build_locked(output, previous=previous, ffmpeg=ffmpeg)


def _build_locked(output, *, previous, ffmpeg):
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='native-kit-', dir=output.parent) as temporary:
        directory = Path(temporary)
        source = None
        if not ffmpeg:
            source = directory / 'fixtures'
            _reuse_fixtures(previous, source)
        kit = directory / 'birdnet-pi-test'
        stage.stage('linux-arm64', kit, ffmpeg, fixture_source=source)
        staged = directory / output.name
        with tarfile.open(staged, 'w:gz') as archive:
            archive.add(kit, arcname=kit.name)
        checksum = stage.digest(staged)
        staged.replace(output)
        output.with_suffix(output.suffix + '.sha256').write_text(checksum + '  ' + output.name + '\n')
        manifest = {'format': 1, 'sha256': checksum, 'build': json.loads((kit / 'build.json').read_text()),
                    'files': dict(line.split('  ', 1)[::-1] for line in (kit / 'SHA256SUMS').read_text().splitlines())}
        output.with_suffix(output.suffix + '.manifest.json').write_text(json.dumps(manifest, indent=2) + '\n')
    print(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=OUTPUT)
    parser.add_argument('--previous', type=Path, default=OUTPUT)
    parser.add_argument('--ffmpeg', help='regenerate fixtures instead of reusing the checked prior kit')
    args = parser.parse_args()
    build(args.output, previous=args.previous, ffmpeg=args.ffmpeg)
