"""Build the current offline phone setup bundle, retaining verified ARM64 dependencies."""
import argparse
from hashlib import sha256
import io
import json
from pathlib import Path, PurePosixPath
import tarfile
import tempfile

HERE = Path(__file__).resolve().parent
OUT = HERE.parents[2] / 'output/bird-atlas-wifi-arm64.tar.gz'


def dependency_files(directory, previous):
    if directory is not None:
        result = {}
        for name in ('dbus', 'qrcode'):
            matches = list(directory.glob('python3-' + name + '_*.deb'))
            if len(matches) != 1:
                raise ValueError('Expected one ARM64 target dependency for python3-' + name)
            result['debs/' + matches[0].name] = matches[0].read_bytes()
        return result
    # Rebuilding source never silently fetches or changes the validated OS packages.
    expected = previous.with_suffix('.gz.sha256').read_text().split()[0]
    if sha256(previous.read_bytes()).hexdigest() != expected:
        raise ValueError('Previous Wi-Fi dependency archive failed its checksum')
    result = {}
    with tarfile.open(previous) as archive:
        checks = dict(line.split('  ', 1)[::-1] for line in archive.extractfile('bird-atlas-wifi/SHA256SUMS').read().decode().splitlines())
        for member in archive.getmembers():
            parts = PurePosixPath(member.name).parts
            if len(parts) == 3 and parts[:2] == ('bird-atlas-wifi', 'debs') and member.isfile():
                name = 'debs/' + parts[2]
                if not parts[2].endswith('.deb'):
                    raise ValueError('Unexpected dependency file')
                data = archive.extractfile(member).read()
                if sha256(data).hexdigest() != checks.get(name):
                    raise ValueError('Dependency failed its checksum: ' + name)
                result[name] = data
    for package in ('dbus', 'qrcode'):
        if len([n for n in result if n.startswith('debs/python3-' + package + '_')]) != 1:
            raise ValueError('Missing verified dependency: ' + package)
    return result


def build(dependencies=None, output=OUT, previous=OUT):
    files = dependency_files(dependencies, previous)
    for path in sorted(HERE.iterdir()):
        if path.suffix in {'.py', '.sh', '.js', '.html', '.socket', '.service'} and path.name != 'package.py' and not path.name.startswith('test_'):
            if path.suffix == '.py':
                compile(path.read_bytes(), path.name, 'exec')
            files[path.name] = path.read_bytes()
    manifest = {'format': 1, 'files': {name: sha256(data).hexdigest() for name, data in sorted(files.items())}}
    files['source-manifest.json'] = (json.dumps(manifest, indent=2) + '\n').encode()
    files['SHA256SUMS'] = ''.join(sha256(data).hexdigest() + '  ' + name + '\n' for name, data in sorted(files.items())).encode()
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='wifi-build-', dir=output.parent) as temporary:
        staged = Path(temporary) / output.name
        with tarfile.open(staged, 'w:gz') as archive:
            for name, data in sorted(files.items()):
                member = tarfile.TarInfo('bird-atlas-wifi/' + name)
                member.size, member.mtime = len(data), 0
                member.mode = 0o755 if name.endswith('.sh') else 0o644
                archive.addfile(member, io.BytesIO(data))
        with tarfile.open(staged) as archive:
            for name, data in files.items():
                if archive.extractfile('bird-atlas-wifi/' + name).read() != data:
                    raise ValueError('Packaged file differs from source: ' + name)
        checksum = sha256(staged.read_bytes()).hexdigest()
        staged.replace(output)
        check = Path(temporary) / 'checksum'
        check.write_text(checksum + '  ' + output.name + '\n')
        check.replace(output.with_suffix('.gz.sha256'))
    print(output)
    return output


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('dependencies', nargs='?', type=Path, help='verified target OS .deb directory; otherwise reuse the checksum-verified previous bundle')
    parser.add_argument('--output', type=Path, default=OUT)
    options = parser.parse_args()
    build(options.dependencies, options.output)
