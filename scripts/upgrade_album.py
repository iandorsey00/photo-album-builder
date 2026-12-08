#!/usr/bin/env python3
"""Verify a full album backup, then install a new PAB release outside the album."""
import argparse
from datetime import datetime, timezone
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import tempfile
from uuid import uuid4

SOURCE = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SOURCE))
from pab import activate, current_id, interpreter, release_info

# Only application files are installed, never working albums, .git, or a
# developer's virtual environment.
RELEASE_FILES = (
    'VERSION', 'README.md', 'CHANGELOG.md', 'LICENSE', 'requirements.txt', 'pab.py',
    'scripts/build_album.py', 'scripts/album_style.py',
    'scripts/import_submissions.py', 'scripts/upgrade_album.py',
    'styles/classic.toml', 'styles/gallery.toml', 'styles/contact-sheet.toml',
    'intake/submit-photo.html', 'intake/submit-photo.en.html',
    'intake/submit-photo.zh-Hans.html', 'examples/album-plan.example.csv',
    'examples/album-plan.grid.example.csv', 'examples/generate_sample_images.py',
)


def separate(a, b, description):
    if a.is_relative_to(b) or b.is_relative_to(a):
        raise ValueError(f'{description} must be separate, non-overlapping directories: {a}, {b}')


def file_digest(path):
    digest = sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            digest.update(block)
    return digest.hexdigest()


def inventory(directory):
    """Record regular file bytes, directory entries and symlink targets."""
    contents = {}

    def visit(parent):
        for path in sorted(parent.iterdir(), key=lambda p: p.name):
            key = path.relative_to(directory).as_posix()
            mode = path.lstat().st_mode
            if stat.S_ISLNK(mode):
                contents[key] = {'type': 'symlink', 'target': os.readlink(path)}
            elif stat.S_ISDIR(mode):
                contents[key] = {'type': 'directory'}
                visit(path)
            elif stat.S_ISREG(mode):
                contents[key] = {'type': 'file', 'sha256': file_digest(path)}
            else:
                raise ValueError(f'Cannot safely back up special file: {path}')

    visit(directory)
    return contents


def default_backup_dir(album):
    return album.parent / (album.name + '.backups')


def snapshot_album(album, backup_root):
    album, backup_root = album.resolve(), backup_root.resolve()
    if not album.is_dir():
        raise ValueError(f'Album directory does not exist: {album}')
    separate(album, backup_root, 'Album and backup location')
    backup_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    before = inventory(album)
    staging = Path(tempfile.mkdtemp(prefix='.backup-', dir=backup_root))
    try:
        copy = staging / 'album'
        shutil.copytree(album, copy, symlinks=True)
        if inventory(copy) != before or inventory(album) != before:
            raise ValueError('Backup verification failed or album changed during backup. '
                             'Close editors and retry; no new version has been activated.')
        metadata = {'format': 1, 'album_name': album.name,
                    'created_utc': datetime.now(timezone.utc).isoformat(),
                    'entries': before}
        (staging / 'manifest.json').write_text(json.dumps(metadata, ensure_ascii=False, indent=2),
                                               encoding='utf-8')
        stamp = datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')
        final = backup_root / f'{album.name}-{stamp}-{uuid4().hex[:12]}'
        staging.rename(final)
        print(f'Verified album backup: {final}', flush=True)
        return final
    finally:
        if staging.exists():
            shutil.rmtree(staging)


def verify_snapshot(snapshot):
    snapshot = snapshot.resolve()
    metadata = json.loads((snapshot / 'manifest.json').read_text(encoding='utf-8'))
    if metadata.get('format') != 1 or inventory(snapshot / 'album') != metadata.get('entries'):
        raise ValueError(f'Backup verification failed: {snapshot}')
    print(f'Backup verified: {snapshot}')
    return metadata


def restore_snapshot(snapshot, destination):
    snapshot = snapshot.resolve()
    destination = destination.expanduser()
    if destination.exists() or destination.is_symlink():
        raise ValueError(f'Restore destination already exists: {destination}')
    destination = destination.resolve()
    separate(snapshot, destination, 'Backup snapshot and restore destination')
    metadata = verify_snapshot(snapshot)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix='.restore-', dir=destination.parent))
    try:
        copy = staging / 'album'
        shutil.copytree(snapshot / 'album', copy, symlinks=True)
        if inventory(copy) != metadata['entries']:
            raise ValueError('Restored copy failed verification.')
        if destination.exists() or destination.is_symlink():
            raise ValueError(f'Restore destination already exists: {destination}')
        copy.rename(destination)
    finally:
        shutil.rmtree(staging)
    print(f'Restored verified album copy: {destination}')


def source_version(source):
    for name in RELEASE_FILES:
        path = source / name
        if not path.is_file() or path.is_symlink() or not path.resolve().is_relative_to(source):
            raise ValueError(f'Incomplete release source: {name}')
    version = (source / 'VERSION').read_text(encoding='utf-8').strip()
    if not re.fullmatch(r'[0-9][A-Za-z0-9._-]{0,63}', version):
        raise ValueError('Invalid release VERSION file.')
    return version


def create_runtime(directory, python):
    if python:
        # Explicit offline/development option: the caller manages dependencies.
        # Preserve the venv executable path rather than resolving its symlink.
        path = Path(python).expanduser().absolute()
        if not path.is_file():
            raise ValueError(f'Python executable not found: {path}')
        return {'python': str(path)}
    subprocess.run([sys.executable, '-m', 'venv', str(directory / '.venv')], check=True)
    runtime = interpreter(directory, {})
    subprocess.run([str(runtime), '-m', 'pip', 'install', '-r', str(directory / 'requirements.txt')],
                   check=True)
    return {'python': None}


def smoke_test(directory, info):
    runtime = str(interpreter(directory, info))
    with tempfile.TemporaryDirectory(prefix='pab-smoke-') as temp:
        root = Path(temp)
        shutil.copyfile(directory / 'examples/album-plan.example.csv', root / 'plan.csv')
        subprocess.run([runtime, str(directory / 'examples/generate_sample_images.py'),
                        str(root / 'images')], check=True)
        subprocess.run([runtime, str(directory / 'scripts/build_album.py'),
                        '--root', str(root), '--plan', 'plan.csv', '--output', 'smoke.pdf'],
                       check=True)
        if not (root / 'smoke.pdf').is_file() or (root / 'smoke.pdf').stat().st_size == 0:
            raise ValueError('New version did not produce a PDF.')
        subprocess.run([runtime, str(directory / 'scripts/import_submissions.py'), '--help'],
                       stdout=subprocess.DEVNULL, check=True)


def upgrade(album, backup_root, install_root, source, python=None):
    album, backup_root, install_root, source = (
        path.resolve() for path in (album, backup_root, install_root, source))
    if not album.is_dir():
        raise ValueError(f'Album directory does not exist: {album}')
    separate(album, install_root, 'Album and PAB installation')
    separate(album, backup_root, 'Album and backup location')
    separate(backup_root, install_root, 'Backup location and PAB installation')
    separate(source, install_root, 'Release source and PAB installation')
    source_version(source)
    # All writes to the PAB installation happen only after backup verification.
    backup = snapshot_album(album, backup_root)
    return backup, install_release(install_root, source, python)


def install_release(install_root, source, python=None):
    """Install only application files. No album directory is involved."""
    install_root, source = install_root.resolve(), source.resolve()
    separate(source, install_root, 'Release source and PAB installation')
    version = source_version(source)
    if install_root.exists():
        if not install_root.is_dir():
            raise ValueError('PAB installation root must be a directory.')
        unexpected = set(path.name for path in install_root.iterdir()) - {'versions', 'current', 'pab.py'}
        if unexpected:
            raise ValueError('Installation root must be dedicated to PAB, not contain unrelated files.')
    install_root.mkdir(parents=True, exist_ok=True, mode=0o700)
    versions = install_root / 'versions'
    if versions.is_symlink():
        raise ValueError('The versions directory must not be a symlink.')
    versions.mkdir(exist_ok=True)
    launcher = install_root / 'pab.py'
    if launcher.is_symlink():
        raise ValueError('The PAB launcher must not be a symlink.')
    if (install_root / 'current').is_symlink():
        raise ValueError('The current-version pointer must not be a symlink.')
    previous = current_id(install_root) if (install_root / 'current').is_file() else None
    if previous:
        release_info(install_root, previous)
    if launcher.exists() and not previous:
        raise ValueError('Installation root contains an unmanaged launcher. Choose a new directory.')
    # A new directory is never substituted for an existing installation. Create
    # the venv at its final path, because venv executables aren't relocatable.
    release_id = f'{version}-{uuid4().hex[:12]}'
    directory = versions / release_id
    directory.mkdir(mode=0o700)
    created_launcher = False
    try:
        for name in RELEASE_FILES:
            target = directory / name
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source / name, target)
        info = {'id': release_id, 'version': version, **create_runtime(directory, python)}
        smoke_test(directory, info)
        (directory / 'ready.json').write_text(json.dumps(info, indent=2), encoding='utf-8')
        # The root launcher is stable across versions and never overwritten.
        if not launcher.exists():
            with launcher.open('xb') as stream:
                created_launcher = True
                stream.write((directory / 'pab.py').read_bytes())
        elif not launcher.is_file() or not (install_root / 'current').is_file():
            raise ValueError('Installation root contains an unmanaged launcher. Choose a new directory.')
        activate(install_root, release_id)
    except BaseException:
        # Retain the verified backup and every previously activated release.
        active = (install_root / 'current').is_file() and current_id(install_root) == release_id
        if not active:
            shutil.rmtree(directory, ignore_errors=True)
            if created_launcher:
                launcher.unlink(missing_ok=True)
        raise
    print(f'Installed PAB {version}: {directory}', flush=True)
    if previous:
        print(f'Previous version retained: {previous}')
    print(f'Launcher: {launcher}')
    return release_id


def add_album_options(parser):
    parser.add_argument('--album', type=Path, required=True, help='Existing photo album directory')
    parser.add_argument('--backup-dir', type=Path, help='Backup destination (default: sibling ALBUM.backups)')


def add_install_options(parser):
    parser.add_argument('--install-dir', type=Path, default=Path.home() / '.pab',
                        help='Separate PAB install root (default: ~/.pab)')
    parser.add_argument('--source', type=Path, default=SOURCE, help='Trusted, extracted new release folder')
    parser.add_argument('--python', help='Reuse a preconfigured Python interpreter instead of creating a venv')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    backup = commands.add_parser('backup', help='Create and verify a complete album snapshot')
    add_album_options(backup)
    verify = commands.add_parser('verify', help='Verify a previously created snapshot')
    verify.add_argument('snapshot', type=Path)
    restore = commands.add_parser('restore', help='Restore a verified snapshot into a new directory')
    restore.add_argument('snapshot', type=Path)
    restore.add_argument('--destination', type=Path, required=True)
    upgrade_parser = commands.add_parser('upgrade', help='Back up the album, install and activate a new PAB version')
    add_album_options(upgrade_parser)
    add_install_options(upgrade_parser)
    install = commands.add_parser('install', help='Install only PAB, without touching any album')
    add_install_options(install)
    args = parser.parse_args()
    try:
        if args.command == 'verify':
            verify_snapshot(args.snapshot.expanduser())
        elif args.command == 'restore':
            restore_snapshot(args.snapshot.expanduser(), args.destination)
        elif args.command == 'install':
            install_release(args.install_dir.expanduser(), args.source.expanduser(), args.python)
        else:
            album = args.album.expanduser().resolve()
            backup_root = (args.backup_dir or default_backup_dir(album)).expanduser().resolve()
            if args.command == 'backup':
                snapshot_album(album, backup_root)
            else:
                upgrade(album, backup_root, args.install_dir.expanduser(), args.source.expanduser(), args.python)
    except (OSError, ValueError, subprocess.CalledProcessError) as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
