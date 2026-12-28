#!/usr/bin/env python3
"""Stage the embedded recorder's swap reserve, without changing active swap.

rpi-swap applies this configuration at boot. Keeping the old devices active
until a controlled reboot avoids faulting their contents back into scarce RAM.
"""
import argparse
import configparser
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import tempfile


CONFIG = Path('etc/rpi/swap.conf.d/90-bird-atlas-memory.conf')
SWAP = Path('var/swap')
SWAP_MIB = 2048
FREE_RESERVE_MIB = 1024
MIB = 1024 * 1024
CONTENT = ("# Bird Atlas: disk-backed reserve for the 512 MiB recorder.\n"
           "# Apply at the next controlled reboot; do not swapoff live zram.\n"
           "[Main]\nMechanism=swapfile\n\n"
           "[File]\nPath=/var/swap\nFixedSizeMiB=2048\n").encode()


def digest(data):
    return sha256(data).hexdigest()


def plain_path(root, relative):
    """Reject symlinks, including parent directories, before privileged writes."""
    path = root
    for part in relative.parts:
        path /= part
        if path.is_symlink():
            raise ValueError('Refusing symlink in managed path: ' + str(path))
    return path


def atomic_write(path, data, mode):
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=path.parent, prefix='.' + path.name, delete=False) as output:
        temporary = Path(output.name)
        try:
            output.write(data)
            output.flush()
            os.fsync(output.fileno())
            temporary.chmod(mode)
            os.replace(temporary, path)
        finally:
            temporary.unlink(missing_ok=True)


def plan(root):
    root = Path(root).resolve()
    config = plain_path(root, CONFIG)
    swap = plain_path(root, SWAP)
    if not (root / 'etc/rpi/swap.conf').is_file():
        # Older verified images use dphys-swapfile. Preserve its working reserve
        # rather than installing a second swap manager or replacing its file.
        legacy = root / 'etc/dphys-swapfile'
        settings = dict(re.findall(r'^\s*(CONF_\w+)\s*=\s*[\"\']?([^\"\'\s#]+)',
                                   legacy.read_text() if legacy.exists() else '', re.MULTILINE))
        enabled = any((root / directory / 'dphys-swapfile.service').exists() for directory in
                      ('etc/systemd/system/multi-user.target.wants', 'etc/systemd/system/swap.target.wants'))
        active = root / 'proc/swaps'
        active_entries = [line.split() for line in active.read_text().splitlines()[1:]] if active.exists() else []
        matches = [entry for entry in active_entries if entry[:2] == ['/var/swap', 'file']]
        if (not enabled or settings.get('CONF_SWAPFILE', '/var/swap') != '/var/swap'
                or int(settings.get('CONF_SWAPSIZE', '0')) < SWAP_MIB
                or not matches or int(matches[0][2]) < (SWAP_MIB - 1) * 1024
                or not swap.is_file() or swap.stat().st_size < SWAP_MIB * MIB):
            raise ValueError('Require rpi-swap or a verified persistent 2 GiB dphys-swapfile reserve.')
        return {'mode': 'legacy_disk_swap_preserved', 'config': None, 'swap_size_mib': SWAP_MIB,
                'changed': False, 'requires_reboot': False, 'active_swap_changed': False}
    # Drop-ins are ordered by filename, independently of directory priority.
    # Do not report success if a later local/vendor file would undo this policy.
    later = {}
    for directory in ('usr/lib/rpi', 'usr/local/lib/rpi', 'run/rpi', 'etc/rpi'):
        for path in (root / directory / 'swap.conf.d').glob('*.conf'):
            if path.name > CONFIG.name:
                later[path.name] = path
    desired = {('Main', 'Mechanism'): 'swapfile', ('File', 'Path'): '/var/swap',
               ('File', 'FixedSizeMiB'): str(SWAP_MIB)}
    for path in later.values():
        parser = configparser.ConfigParser(interpolation=None, strict=False)
        parser.read(path)
        for (section, name), value in desired.items():
            if parser.has_option(section, name) and parser[section][name].strip() != value:
                raise ValueError('A later rpi-swap drop-in conflicts with the policy: ' + str(path))
    if config.exists() and not config.is_file():
        raise ValueError('Managed configuration is not a regular file.')
    if swap.exists() and not stat.S_ISREG(swap.stat().st_mode):
        raise ValueError('The swap reserve path is not a regular file.')
    fstab = root / 'etc/fstab'
    if fstab.exists():
        for line in fstab.read_text().splitlines():
            fields = line.split('#', 1)[0].split()
            if len(fields) > 2 and fields[0] == '/var/swap' and fields[2] == 'swap':
                raise ValueError('/var/swap is independently managed by fstab; migrate that configuration first.')
    if (root / 'etc/systemd/system/var-swap.swap').exists():
        raise ValueError('/var/swap has a separately installed systemd unit; inspect its ownership first.')
    active_swaps = root / 'proc/swaps'
    if active_swaps.exists() and any(line.split()[:1] == ['/var/swap']
                                    for line in active_swaps.read_text().splitlines()[1:]):
        generated = root / 'run/systemd/generator/var-swap.swap'
        if not generated.exists() or 'rpi-swap managed swap device' not in generated.read_text():
            raise ValueError('Active /var/swap is not proven to be managed by rpi-swap.')
    # An existing rpi-swap backing file is reusable after reboot; it need not
    # fit on disk twice. Leave at least 1 GiB for recordings and OS operation.
    free = shutil.disk_usage(root / 'var').free
    reusable = swap.stat().st_size if swap.exists() else 0
    required = SWAP_MIB * MIB + FREE_RESERVE_MIB * MIB
    if free + reusable < required:
        raise ValueError('Insufficient disk space for swap plus the 1 GiB free reserve.')
    return {'mode': 'rpi_swap_boot_configuration', 'config': str(config), 'swap_size_mib': SWAP_MIB,
            'free_reserve_mib': FREE_RESERVE_MIB,
            'free_bytes': free, 'reusable_swap_file_bytes': reusable,
            'changed': not config.exists() or config.read_bytes() != CONTENT,
            'requires_reboot': True, 'active_swap_changed': False,
            'desired_sha256': digest(CONTENT)}


def install(root, backup):
    root = Path(root).resolve()
    if root == Path('/') and os.geteuid() != 0:
        raise ValueError('Swap policy installation requires root.')
    result = plan(root)
    backup = Path(backup).resolve()
    backup.mkdir(mode=0o700, parents=True, exist_ok=False)
    if result['mode'] == 'legacy_disk_swap_preserved':
        atomic_write(backup / 'previous.json', (json.dumps({'mode': result['mode']}) + '\n').encode(), 0o600)
        return {**result, 'backup': str(backup)}
    config = Path(result['config'])
    previous = {'root': str(root), 'path': str(CONFIG), 'existed': config.exists(),
                'installed_sha256': digest(CONTENT)}
    if config.exists():
        previous.update(sha256=digest(config.read_bytes()), mode=stat.S_IMODE(config.stat().st_mode))
        shutil.copy2(config, backup / 'previous.conf')
    atomic_write(backup / 'previous.json', (json.dumps(previous, indent=2) + '\n').encode(), 0o600)
    atomic_write(config, CONTENT, 0o644)
    return {**result, 'backup': str(backup)}


def restore(backup):
    backup = Path(backup).resolve()
    previous = json.loads((backup / 'previous.json').read_text())
    if previous.get('mode') == 'legacy_disk_swap_preserved':
        return {'restored': True, 'requires_reboot': False, 'active_swap_changed': False}
    root = Path(previous['root'])
    if root == Path('/') and os.geteuid() != 0:
        raise ValueError('Swap policy rollback requires root.')
    if previous['path'] != str(CONFIG):
        raise ValueError('Unexpected rollback target.')
    config = plain_path(root, CONFIG)
    if not config.is_file() or digest(config.read_bytes()) != previous['installed_sha256']:
        raise ValueError('Managed configuration changed after installation; refusing to overwrite it.')
    if previous['existed']:
        data = (backup / 'previous.conf').read_bytes()
        if digest(data) != previous['sha256']:
            raise ValueError('Rollback configuration checksum mismatch.')
        atomic_write(config, data, previous['mode'])
    else:
        config.unlink()
    return {'restored': True, 'requires_reboot': True, 'active_swap_changed': False}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest='action', required=True)
    for action in ('plan', 'install'):
        command = sub.add_parser(action)
        command.add_argument('--root', type=Path, default=Path('/'))
        if action == 'install':
            command.add_argument('--backup', type=Path, required=True)
    command = sub.add_parser('restore')
    command.add_argument('--backup', type=Path, required=True)
    args = parser.parse_args()
    if args.action == 'plan':
        result = plan(args.root)
    elif args.action == 'install':
        result = install(args.root, args.backup)
    else:
        result = restore(args.backup)
    print(json.dumps(result, indent=2))


if __name__ == '__main__':
    main()
