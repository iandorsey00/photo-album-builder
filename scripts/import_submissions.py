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
from zipfile import ZipFile, is_zipfile

from PIL import Image

from build_album import LOCALIZED_FIELDS, shared_value

PLAN_FIELDS = [
    'order', 'section', 'relative_path', 'date_label', 'time_label', 'location_label',
    'caption', 'include', 'rotation_degrees',
    *(field + '_zh' for field in LOCALIZED_FIELDS), 'submission_id',
]
MAX_PHOTO_BYTES = 25 * 1024 * 1024
MAX_PACKET_BYTES = 36 * 1024 * 1024
MAX_BATCH_BYTES = 128 * 1024 * 1024
MAX_BATCH_PHOTOS = 100
MAX_MANIFEST_BYTES = 2 * 1024 * 1024
MAX_BATCH_PHOTO_BYTES = 90 * 1024 * 1024


def validate_packet(packet, data=None):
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
    if data is None:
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


def read_zip_packets(path):
    """Read only the declared images; never extract archive paths to disk."""
    with ZipFile(path) as archive:
        entries = archive.infolist()
        names = {entry.filename: entry for entry in entries}
        if len(names) != len(entries) or len(entries) > MAX_BATCH_PHOTOS + 1:
            raise ValueError('Invalid submission archive entries.')
        manifest = names.get('manifest.json')
        if manifest is None or manifest.file_size > MAX_MANIFEST_BYTES:
            raise ValueError('Missing or oversized submission manifest.')
        with archive.open(manifest) as stream:
            manifest_data = stream.read(MAX_MANIFEST_BYTES + 1)
        if len(manifest_data) > MAX_MANIFEST_BYTES:
            raise ValueError('Oversized submission manifest.')
        batch = json.loads(manifest_data.decode('utf-8-sig'))
        if not isinstance(batch, dict) or batch.get('version') != 3:
            raise ValueError('Unsupported submission archive format.')
        submissions = batch.get('submissions')
        if not isinstance(submissions, list) or not 1 <= len(submissions) <= MAX_BATCH_PHOTOS:
            raise ValueError('A batch must contain between 1 and 100 photo submissions.')
        expected = {'manifest.json'}
        packets = []
        total = 0
        for item in submissions:
            name = item.get('photo_path') if isinstance(item, dict) else None
            if not isinstance(name, str) or not name.startswith('photos/') or name in expected:
                raise ValueError('Invalid or duplicate photo path in manifest.')
            filename = name.removeprefix('photos/')
            if not filename or '/' in filename or '\\' in filename or filename in ('.', '..'):
                raise ValueError('Photo paths must be files directly inside photos/.')
            entry = names.get(name)
            if entry is None or not 0 < entry.file_size <= MAX_PHOTO_BYTES:
                raise ValueError('Missing or oversized photo in archive.')
            total += entry.file_size
            if total > MAX_BATCH_PHOTO_BYTES:
                raise ValueError('Original photos exceed the 90 MB batch limit.')
            with archive.open(entry) as stream:
                data = stream.read(MAX_PHOTO_BYTES + 1)
            if len(data) != entry.file_size:
                raise ValueError('Invalid photo size in archive.')
            packets.append(validate_packet(item, data))
            expected.add(name)
        if set(names) != expected:
            raise ValueError('Archive contains files not declared in its manifest.')
        return packets


def read_packets(path):
    size = path.stat().st_size
    if size > MAX_BATCH_BYTES:
        raise ValueError('Submission file exceeds the batch size limit.')
    if path.suffix.lower() == '.zip' or is_zipfile(path):
        return read_zip_packets(path)
    packet = json.loads(path.read_text(encoding='utf-8-sig'))
    if isinstance(packet, dict) and packet.get('version') == 2:
        submissions = packet.get('submissions')
        if not isinstance(submissions, list) or not 1 <= len(submissions) <= MAX_BATCH_PHOTOS:
            raise ValueError('A batch must contain between 1 and 100 photo submissions.')
        # Validate every photo in the batch before writing any of its images.
        return [validate_packet(item) for item in submissions]
    if size > MAX_PACKET_BYTES:
        raise ValueError('Submission file exceeds the single-photo size limit.')
    return [validate_packet(packet)]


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
            packets = read_packets(path)
        except Exception as exc:
            raise ValueError(f'{path}: {exc}') from exc
        for language, fields, data, photo_name, fingerprint in packets:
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
        paths.extend(sorted([*path.glob('*.album-submission.json'), *path.glob('*.album-submission.zip')])
                     if path.is_dir() else [path])
    if not paths:
        parser.exit(1, 'Error: No submission files found.\n')
    try:
        import_packets(args.root, args.plan, paths)
    except Exception as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
