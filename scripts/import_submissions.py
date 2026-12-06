#!/usr/bin/env python3
"""Import private photo submission files into an album plan for editorial review."""
import argparse
import base64
import binascii
import csv
from decimal import Decimal, InvalidOperation
from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
import tempfile

from PIL import Image

from build_album import LOCALIZED_FIELDS, shared_value

PLAN_FIELDS = [
    'order', 'section', 'relative_path', 'date_label', 'time_label', 'location_label',
    'caption', 'include', 'rotation_degrees',
    *(field + '_zh' for field in LOCALIZED_FIELDS), 'submission_id',
]
MAX_PHOTO_BYTES = 25 * 1024 * 1024
MAX_PACKET_BYTES = 36 * 1024 * 1024


def read_packet(path):
    if path.stat().st_size > MAX_PACKET_BYTES:
        raise ValueError('Submission file exceeds the size limit.')
    packet = json.loads(path.read_text(encoding='utf-8-sig'))
    if not isinstance(packet, dict) or packet.get('version') != 1:
        raise ValueError('Unsupported submission format.')
    language = packet.get('language')
    if language not in ('en', 'zh-Hans'):
        raise ValueError('Unsupported submission language.')
    fields = {}
    for field, maximum in [('caption', 1500), ('date_label', 200), ('location_label', 300)]:
        value = packet.get(field, '')
        if not isinstance(value, str) or len(value) > maximum or '\x00' in value:
            raise ValueError(f'Invalid {field}.')
        fields[field] = value.strip()
    try:
        data = base64.b64decode(packet.get('photo_base64', ''), validate=True)
    except (ValueError, TypeError, binascii.Error) as exc:
        raise ValueError('Invalid image data.') from exc
    if not 0 < len(data) <= MAX_PHOTO_BYTES:
        raise ValueError('Photo must be nonempty and no larger than 25 MB.')
    with Image.open(BytesIO(data)) as photo:
        extension = {'JPEG': '.jpg', 'PNG': '.png'}.get(photo.format)
        if not extension:
            raise ValueError('Photo must be a JPEG or PNG.')
        photo.verify()
    photo_id = sha256(data).hexdigest()
    fingerprint = sha256(json.dumps([photo_id, language, fields], sort_keys=True,
                                    ensure_ascii=False).encode('utf-8')).hexdigest()
    return language, fields, data, photo_id + extension, fingerprint


def spreadsheet_text(value):
    # Avoid treating contributor-provided text as a formula in spreadsheet editors.
    return "'" + value if value.startswith(('=', '+', '-', '@', '\t', '\r', '\n')) else value


def read_plan(plan):
    if not plan.exists():
        return list(PLAN_FIELDS), []
    with plan.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)) or not {'order', 'relative_path', 'include'} <= set(headers):
            raise ValueError('Existing plan must have unique headers including order, relative_path, include.')
        rows = list(reader)
        if any(None in row or None in row.values() for row in rows):
            raise ValueError('Existing plan has malformed rows.')
    return headers + [field for field in PLAN_FIELDS if field not in headers], rows


def import_packets(root, plan, paths):
    root = root.resolve()
    plan = (root / plan).resolve()
    if not plan.is_relative_to(root):
        raise ValueError('Plan must be inside the album root.')
    headers, rows = read_plan(plan)
    used_ids = {row.get('submission_id') for row in rows}
    orders = []
    for row in rows:
        if row['order'].strip():
            try:
                order = Decimal(row['order'])
                if not order.is_finite():
                    raise InvalidOperation
                orders.append(order)
            except InvalidOperation:
                raise ValueError('Existing plan has a nonnumeric or nonfinite order.') from None
    next_order = (max(orders) if orders else Decimal(0)) + 10
    image_dir = (root / 'images' / 'submissions').resolve()
    if not image_dir.is_relative_to(root):
        raise ValueError('Submission image directory must stay inside the album root.')
    imported = 0
    for path in paths:
        try:
            language, fields, data, photo_name, fingerprint = read_packet(path)
        except Exception as exc:
            raise ValueError(f'{path}: {exc}') from exc
        if fingerprint in used_ids:
            print(f'Skipped already imported: {path.name}')
            continue
        image_path = image_dir / photo_name
        if image_path.is_symlink():
            raise ValueError(f'Unexpected symlink: {image_path}')
        image_dir.mkdir(parents=True, exist_ok=True)
        try:
            with image_path.open('xb') as stream:
                stream.write(data)
        except FileExistsError:
            if image_path.read_bytes() != data:
                raise ValueError(f'Image path collision: {image_path}')
        row = {
            'order': str(next_order), 'relative_path': image_path.relative_to(root).as_posix(),
            'include': 'no', 'submission_id': fingerprint,
        }
        for field, value in fields.items():
            key = field
            if language == 'zh-Hans' and shared_value(field, value, 'en') is None:
                key += '_zh'
            row[key] = spreadsheet_text(value)
        rows.append(row)
        used_ids.add(fingerprint)
        next_order += 10
        imported += 1
        print(f'Queued for review: {path.name}')
    if imported:
        plan.parent.mkdir(parents=True, exist_ok=True)
        fd, name = tempfile.mkstemp(dir=plan.parent, prefix='.plan-', suffix='.csv')
        try:
            with os.fdopen(fd, 'w', encoding='utf-8-sig', newline='') as stream:
                writer = csv.DictWriter(stream, fieldnames=headers)
                writer.writeheader()
                writer.writerows(rows)
            os.replace(name, plan)
        finally:
            Path(name).unlink(missing_ok=True)
    print(f'{imported} new submission(s). Review {plan} and set include=yes to publish.')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', type=Path, default=Path('.'))
    parser.add_argument('--plan', type=Path, default=Path('album-plan.csv'))
    parser.add_argument('submissions', type=Path, nargs='+', help='Submission files or folders')
    args = parser.parse_args()
    paths = []
    for path in args.submissions:
        paths.extend(sorted(path.glob('*.album-submission.json')) if path.is_dir() else [path])
    if not paths:
        parser.exit(1, 'Error: No submission files found.\n')
    try:
        import_packets(args.root, args.plan, paths)
    except Exception as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
