#!/usr/bin/env python3
"""Stable launcher for a managed, versioned PAB installation."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile


def version_directory(root, release_id):
    if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9._-]*', release_id) or release_id in ('.', '..'):
        raise ValueError('Invalid installation identifier.')
    directory = root / 'versions' / release_id
    if not directory.is_dir() or directory.is_symlink():
        raise ValueError(f'Unknown installed version: {release_id}')
    return directory


def release_info(root, release_id):
    directory = version_directory(root, release_id)
    with (directory / 'ready.json').open(encoding='utf-8') as stream:
        info = json.load(stream)
    if info.get('id') != release_id:
        raise ValueError(f'Invalid installation metadata: {release_id}')
    return directory, info


def activate(root, release_id):
    """Switch the active version atomically. Never delete an older version."""
    release_info(root, release_id)
    fd, name = tempfile.mkstemp(prefix='.current-', dir=root)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            stream.write(release_id + '\n')
            stream.flush()
            os.fsync(stream.fileno())
        os.replace(name, root / 'current')
    finally:
        Path(name).unlink(missing_ok=True)


def current_id(root):
    return (root / 'current').read_text(encoding='utf-8').strip()


def interpreter(directory, info):
    if info.get('python'):
        return Path(info['python'])
    return directory / '.venv' / ('Scripts/python.exe' if os.name == 'nt' else 'bin/python')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command', choices=['build', 'import', 'backup', 'verify', 'restore', 'version', 'versions', 'use'])
    parser.add_argument('arguments', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    root = Path(__file__).resolve().parent
    try:
        if args.command == 'versions':
            if args.arguments:
                parser.error('versions takes no arguments.')
            active = current_id(root) if (root / 'current').is_file() else ''
            for ready in sorted((root / 'versions').glob('*/ready.json')):
                release_id = ready.parent.name
                _, info = release_info(root, release_id)
                print(f"{'*' if release_id == active else ' '} {release_id} ({info['version']})")
            return
        if args.command == 'use':
            if len(args.arguments) != 1:
                parser.error('use requires one installation identifier (see versions).')
            activate(root, args.arguments[0])
            print(f'Active PAB installation: {args.arguments[0]}')
            return
        directory, info = release_info(root, current_id(root))
        if args.command == 'version':
            if args.arguments:
                parser.error('version takes no arguments.')
            print(f"PAB {info['version']} ({info['id']})")
            return
        script = {
            'build': 'build_album.py',
            'import': 'import_submissions.py',
            'backup': 'upgrade_album.py',
            'verify': 'upgrade_album.py',
            'restore': 'upgrade_album.py',
        }[args.command]
        extra = [args.command] if script == 'upgrade_album.py' else []
        result = subprocess.run([str(interpreter(directory, info)),
                                 str(directory / 'scripts' / script),
                                 *extra, *args.arguments], check=False)
        raise SystemExit(result.returncode)
    except (OSError, ValueError) as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
