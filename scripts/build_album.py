#!/usr/bin/env python3
"""Build one-photo-per-page albums from a CSV; see README.md for usage."""
import argparse
import csv
from decimal import Decimal, InvalidOperation
from io import BytesIO
from pathlib import Path
import os
import re
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont, ImageOps
import reportlab
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas


def resolve(root, value):
    path = Path(value).expanduser()
    return (path if path.is_absolute() else root / path).resolve()


def load_plan(root, plan):
    rows, orders = [], set()
    with plan.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        required = {'order', 'relative_path', 'include'}
        if not required <= set(reader.fieldnames or []):
            raise ValueError('CSV needs order, relative_path, and include columns.')
        for number, raw in enumerate(reader, 2):
            if None in raw:
                raise ValueError(f'CSV row {number}: extra columns; quote text containing commas.')
            row = {k: (v or '').strip() for k, v in raw.items()}
            selected = row['include'].lower()
            if selected in {'', 'no', 'false', '0'}:
                continue
            if selected not in {'yes', 'true', '1'}:
                raise ValueError(f'CSV row {number}: invalid include value.')
            try:
                order = Decimal(row['order'])
            except InvalidOperation:
                raise ValueError(f'CSV row {number}: order must be numeric.') from None
            if not order.is_finite() or order in orders:
                raise ValueError(f'CSV row {number}: order must be finite and unique.')
            orders.add(order)
            name = row['relative_path']
            if not name or Path(name).is_absolute() or '\\' in name:
                raise ValueError(f'CSV row {number}: use a relative path with forward slashes.')
            source = resolve(root, name)
            if not source.is_relative_to(root):
                raise ValueError(f'CSV row {number}: image must be inside the archive root.')
            if not source.is_file() or source.suffix.lower() not in {'.jpg', '.jpeg', '.png'}:
                raise ValueError(f'CSV row {number}: missing or unsupported JPEG/PNG: {name}')
            row.update(_order=order, _source=source, _line=number)
            rows.append(row)
    if not rows:
        raise ValueError('No selected photographs. Set include=yes for at least one row.')
    return sorted(rows, key=lambda row: row['_order'])


def make_paragraph(text, size, color, width, font_path, align='left', tracking=0, line_height=1.2, outline_suffix=''):
    # Draw complete text blocks as static graphics at 576 dpi.
    scale = 8
    font = ImageFont.truetype(str(Path(font_path).expanduser()), size * scale)
    pixel_width = int(width * scale)
    tracking_px = tracking * size * scale

    def measure(line):
        return font.getlength(line) + max(0, len(line) - 1) * tracking_px

    lines = []
    for line in text.split('\n'):
        current = ''
        for word in line.split():
            candidate = f'{current} {word}' if current else word
            if current and measure(candidate) > pixel_width:
                lines.append(current)
                candidate = word
            if measure(candidate) > pixel_width:
                raise ValueError(f'Text does not fit on the page: {word}')
            current = candidate
        lines.append(current)
    leading = round(size * scale * line_height)
    height = len(lines) * leading / scale

    def draw(pdf, x, y):
        if not text.strip():
            return
        graphic = Image.new('RGB', (pixel_width, len(lines) * leading), 'white')
        painter = ImageDraw.Draw(graphic)
        for index, line in enumerate(lines):
            outline_start = len(line)
            if outline_suffix and index == len(lines) - 1 and line.endswith(outline_suffix):
                outline_start -= len(outline_suffix)
            stroke = max(1, round(size * scale / 60))
            left, top, right, bottom = font.getbbox(line)
            if outline_start < len(line):
                right += stroke
                if outline_start == 0:
                    left -= stroke
            ink_width = right - left + max(0, len(line) - 1) * tracking_px
            offset = {'left': 0, 'center': (pixel_width - ink_width) / 2,
                      'right': pixel_width - ink_width}[align]
            x_start = offset - left
            y_start = index * leading + (leading - bottom + top) / 2 - top
            if tracking_px or outline_start < len(line):
                for char_index, char in enumerate(line):
                    prefix = line[:char_index + 1]
                    advance = font.getlength(prefix) - font.getlength(char)
                    outlined = char_index >= outline_start
                    painter.text((x_start + advance + char_index * tracking_px, y_start),
                                 char, font=font, fill="white" if outlined else color,
                                 stroke_width=stroke if outlined else 0, stroke_fill=color)
            else:
                painter.text((x_start, y_start), line, font=font, fill=color)
        pdf.drawImage(ImageReader(graphic), x, y, width=pixel_width / scale, height=height)

    return draw, height


def build(args):
    root = Path(args.root).expanduser().resolve()
    plan = resolve(root, args.plan)
    output = resolve(root, args.output)
    if output.suffix.lower() != '.pdf':
        raise ValueError('Output must have a .pdf extension.')
    if output.exists() and not args.force:
        raise ValueError('Output exists. Choose another filename or pass --force.')
    if not (4 <= args.width <= 24 and 4 <= args.height <= 24):
        raise ValueError('Page width and height must be between 4 and 24 inches.')
    if not (0.35 <= args.margin < min(args.width, args.height) / 3):
        raise ValueError('Margin must be at least 0.35 inches and less than one-third of the page.')
    rows = load_plan(root, plan)
    page_w, page_h, margin = args.width * 72, args.height * 72, args.margin * 72
    width = page_w - 2 * margin
    volume = args.volume.strip()
    running_title = ' '.join(filter(None, (args.title, volume)))
    cover_title = '\n'.join(filter(None, (args.title, volume)))
    title, title_h = make_paragraph(running_title, 15, '#000000', width, args.cover_font,
                                    tracking=-0.025, outline_suffix=volume)
    if title_h > 60:
        raise ValueError('Album title is too long for the page width.')
    output.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix='.album-', suffix='.pdf', dir=output.parent)
    os.close(handle)
    temporary = Path(temp_name)
    warnings = []
    try:
        pdf = canvas.Canvas(str(temporary), pagesize=(page_w, page_h), pageCompression=1)
        pdf.setTitle(running_title)
        pdf.setAuthor('')

        def divider(text, size, *, cover=False):
            draw, height = make_paragraph(text, size, '#000000', width,
                                          args.cover_font,
                                          align='right' if cover else 'center',
                                          tracking=-0.025, line_height=0.95,
                                          outline_suffix=volume if cover else '')
            if height > page_h - 2 * margin:
                raise ValueError('Title or section heading does not fit on the page.')
            y = page_h - margin - height if cover else (page_h - height) / 2
            draw(pdf, margin, y)
            pdf.showPage()

        divider(cover_title, 60, cover=True)
        page_count = 1
        previous_section = ''

        for index, row in enumerate(rows, 1):
            section_name = row.get('section', '')
            if section_name and section_name != previous_section:
                divider(section_name, 60)
                page_count += 1
            previous_section = section_name
            top = page_h - margin
            title(pdf, margin, top - title_h)
            top -= title_h + 10
            if row.get('section'):
                section, section_h = make_paragraph(row['section'], 12, '#000000', width, args.heading_font)
                section(pdf, margin, top - section_h)
                top -= section_h + 12
            date_label = re.sub(r'^(\d{4}) circa$', r'Circa \1',
                                row.get('date_label', ''), flags=re.IGNORECASE)
            date_time = ' '.join(filter(None, [date_label, row.get('time_label')]))
            label_parts = []
            seen = set()
            for value in (date_time, row.get('location_label', ''), row.get('caption', '')):
                part = value.strip().rstrip('.')
                key = ' '.join(part.casefold().split())
                if key and key not in seen:
                    seen.add(key)
                    label_parts.append(part)
            label = '. '.join(label_parts) + '.' if label_parts else ''
            label_p, label_h = make_paragraph(label, 12, '#000000', width, args.heading_font)
            text_h = label_h if label else 0
            image_bottom = margin + 26 + text_h + 16
            image_h = top - image_bottom
            if image_h < 144 or text_h > page_h * 0.3:
                raise ValueError(f"CSV row {row['_line']}: label/section too long; shorten it or enlarge the page.")
            with Image.open(row['_source']) as original:
                if original.format not in {'JPEG', 'PNG', 'MPO'}:
                    raise ValueError(f"CSV row {row['_line']}: file content is not JPEG, PNG, or MPO.")
                im = ImageOps.exif_transpose(original)
                rotation = row.get('rotation_degrees', '') or '0'
                if rotation not in {'0', '90', '180', '270'}:
                    raise ValueError(f"CSV row {row['_line']}: rotation_degrees must be 0, 90, 180, or 270.")
                if rotation != '0':
                    im = im.rotate(int(rotation), expand=True)
                if im.mode in {'RGBA', 'LA'} or 'transparency' in im.info:
                    rgba = im.convert('RGBA')
                    image = Image.new('RGB', rgba.size, 'white')
                    image.paste(rgba, mask=rgba.getchannel('A'))
                else:
                    image = im.convert('RGB')
                pixel_w, pixel_h = image.size
                scale = min(width / pixel_w, image_h / pixel_h)
                draw_w, draw_h = pixel_w * scale, pixel_h * scale
                ppi = 72 / scale
                if ppi < 200:
                    warnings.append(f"{row['relative_path']}: {ppi:.0f} pixels/inch at placed size")
                # Re-encode in memory without carrying private metadata into the PDF image.
                encoded = BytesIO()
                image.save(encoded, format='PNG')
                encoded.seek(0)
                pdf.drawImage(ImageReader(encoded), margin + (width - draw_w) / 2,
                              image_bottom + (image_h - draw_h) / 2,
                              width=draw_w, height=draw_h)
            rule_y = margin + 12
            rule_gap = 8
            if label:
                label_p(pdf, margin, rule_y + rule_gap)
            pdf.setStrokeColor(HexColor('#000000'))
            pdf.line(0, rule_y, page_w, rule_y)
            footer, footer_h = make_paragraph(str(index), 12, '#000000',
                                              width, args.heading_font, align='right')
            footer(pdf, margin, rule_y - rule_gap - footer_h)
            pdf.showPage()
            page_count += 1
        pdf.save()
        if args.force:
            os.replace(temporary, output)
        else:
            # Publish only complete output, refusing an existing path even in a race.
            os.link(temporary, output)
            temporary.unlink()
    finally:
        temporary.unlink(missing_ok=True)
    for warning in warnings:
        print(f'Warning: {warning}', file=sys.stderr)
    print(f'Created {output} ({page_count} pages)')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--root', default='.')
    parser.add_argument('--plan', required=True)
    parser.add_argument('--output', required=True)
    parser.add_argument('--title', default='Photo Album')
    parser.add_argument('--volume', default='', help='Optional outlined volume label')
    parser.add_argument('--width', type=float, default=8.5, help='Page width in inches')
    parser.add_argument('--height', type=float, default=11, help='Page height in inches')
    parser.add_argument('--margin', type=float, default=0.6, help='Page margin in inches')
    default_font = str(Path(reportlab.__file__).with_name('fonts') / 'VeraBd.ttf')
    parser.add_argument('--heading-font', default=default_font,
                        help='Local TrueType or OpenType font for photo labels')
    parser.add_argument('--cover-font', default=default_font,
                        help='Local TrueType or OpenType font for titles and section dividers')
    parser.add_argument('--force', action='store_true', help='Replace an existing output PDF')
    args = parser.parse_args()
    try:
        build(args)
    except Exception as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
