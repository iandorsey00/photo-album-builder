#!/usr/bin/env python3
"""Build photographic albums from a CSV and optional TOML design preset."""
import argparse
import csv
from datetime import datetime
from decimal import Decimal, InvalidOperation
from io import BytesIO
from itertools import groupby
from pathlib import Path
import unicodedata
import os
import re
import sys
import tempfile

from PIL import Image, ImageDraw, ImageFont, ImageOps
import reportlab
from reportlab.lib.colors import HexColor
from reportlab.lib.utils import ImageReader
from reportlab.pdfgen import canvas

from album_style import load_style, font_override, read_toml


def resolve(root, value):
    path = Path(value).expanduser()
    return (path if path.is_absolute() else root / path).resolve()


def load_plan(root, plan):
    root = Path(root).resolve()
    rows, orders = [], set()
    with plan.open(encoding='utf-8-sig', newline='') as stream:
        reader = csv.DictReader(stream)
        required = {'order', 'relative_path', 'include'}
        if not required <= set(reader.fieldnames or []):
            raise ValueError('CSV needs order, relative_path, and include columns.')
        for number, raw in enumerate(reader, 2):
            if None in raw or None in raw.values():
                raise ValueError(f'CSV row {number}: incomplete or extra columns; check the row and quote text containing commas.')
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


LOCALIZED_FIELDS = ('section', 'date_label', 'time_label', 'location_label', 'caption')


def shared_value(field, value, language):
    """Recognize language-independent dates/times and the existing circa convention."""
    if field == 'date_label':
        match = re.fullmatch(r'(\d{4}) circa|circa (\d{4})|约\s*(\d{4})\s*年', value, re.IGNORECASE)
        if match:
            year = next(group for group in match.groups() if group)
            return f'约{year}年' if language == 'zh-Hans' else f'Circa {year}'
        if re.fullmatch(r'\d{4}(?:-\d{2}(?:-\d{2})?)?', value):
            if language == 'zh-Hans':
                parts = value.split('-')
                return ''.join(f'{int(part)}{unit}' for part, unit in zip(parts, '年月日'))
            return value
    if field == 'time_label' and re.fullmatch(r'\d{1,2}:\d{2}(?::\d{2})?', value):
        return value
    return None


def localized_rows(rows, language, allow_untranslated=False):
    result = []
    missing = []
    for original in rows:
        row = dict(original)
        row['_section_key'] = row.get('section') or row.get('section_zh', '')
        for field in LOCALIZED_FIELDS:
            en, zh = row.get(field, ''), row.get(field + '_zh', '')
            selected, other = (zh, en) if language == 'zh-Hans' else (en, zh)
            if not selected and other:
                shared = shared_value(field, other, language)
                if shared is not None:
                    selected = shared
                elif allow_untranslated:
                    selected = other
                else:
                    missing.append(f"row {row['_line']}: {field + '_zh' if language == 'zh-Hans' else field}")
            row[field] = shared_value(field, selected, language) or selected
        result.append(row)
    if missing:
        raise ValueError('Missing edition translations: ' + '; '.join(missing)
                         + '. Fill these columns or use --allow-untranslated for a draft.')
    return result


def is_cjk(char):
    return (unicodedata.east_asian_width(char) in {'W', 'F'}
            and not char.isspace())


def wrap_line(line, measure, max_width, *, measure_at=None):
    """Wrap on spaces or CJK character boundaries, preserving Latin words."""
    # Tokenize wide characters individually but keep opening/closing punctuation
    # with the adjacent text as far as possible.
    tokens = re.findall(r'\s+|[^\s]', line)
    units = []
    word = ''
    for token in tokens:
        if token.isspace() or is_cjk(token):
            if word:
                units.append(word)
                word = ''
            units.append(' ' if token.isspace() else token)
        else:
            word += token
    if word:
        units.append(word)
    no_start = '，。！？；：、）》」』】〕〉…％,.!?;:)'
    no_end = '（《「『【〔〈('
    grouped = []
    for unit in units:
        if grouped and (unit[0] in no_start or grouped[-1][-1] in no_end):
            grouped[-1] += unit
        else:
            grouped.append(unit)
    lines = []
    current = ''
    consumed = line_start = 0
    measure_at = measure_at or (lambda text, start: measure(text))
    for unit in grouped:
        combined = current + unit
        candidate = combined.lstrip()
        start = line_start + len(combined) - len(candidate)
        if current.strip() and measure_at(candidate.rstrip(), start) > max_width:
            lines.append(current.rstrip())
            candidate = unit.lstrip()
            start = consumed + len(unit) - len(candidate)
        if measure_at(candidate.rstrip(), start) > max_width:
            raise ValueError(f'Text does not fit on the page: {unit}')
        current = candidate
        line_start = start
        consumed += len(unit)
    lines.append(current.rstrip())
    return lines


def default_font_for(language, *, bold=True):
    if language == 'en':
        return str(Path(reportlab.__file__).with_name('fonts') / ('VeraBd.ttf' if bold else 'Vera.ttf')), 0
    candidates = [
        (Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc'), 2),
        (Path('/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc'), 2),
        (Path.home() / 'Library/Fonts/NotoSansSC-Regular.ttf', 0),
        (Path.home() / '.local/share/fonts/NotoSansSC-Regular.ttf', 0),
        (Path(os.environ.get('WINDIR', 'C:/Windows')) / 'Fonts/msyh.ttc', 0),
    ]
    if not bold:
        candidates[0], candidates[1] = candidates[1], candidates[0]
    for path, index in candidates:
        if path.is_file():
            return str(path), index
    raise ValueError('No Simplified Chinese font found. Install Noto Sans SC or provide '
                     '--cover-font and --heading-font with Chinese glyphs.')


def make_paragraph(text, size, color, width, font_path, align='left', tracking=0, line_height=1.2, outline_suffix='', font_index=0, background='#FFFFFF'):
    # Draw complete text blocks as static graphics at 576 dpi.
    scale = 8
    font = ImageFont.truetype(str(Path(font_path).expanduser()), round(size * scale), index=font_index)
    pixel_width = int(width * scale)
    tracking_px = tracking * size * scale

    def measure(line):
        return font.getlength(line) + max(0, len(line) - 1) * tracking_px

    lines = []
    for line in text.split('\n'):
        lines.extend(wrap_line(line, measure, pixel_width))
    leading = round(size * scale * line_height)
    height = len(lines) * leading / scale

    def draw(pdf, x, y):
        if not text.strip():
            return
        graphic = Image.new('RGB', (pixel_width, len(lines) * leading), background)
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
                                 char, font=font, fill=background if outlined else color,
                                 stroke_width=stroke if outlined else 0, stroke_fill=color)
            else:
                painter.text((x_start, y_start), line, font=font, fill=color)
        pdf.drawImage(ImageReader(graphic), x, y, width=pixel_width / scale, height=height)

    return draw, height


def make_caption_paragraph(text, prefix, settings, width, body_font, date_font, background):
    """Render two font faces on a common baseline with font-aware word wrapping."""
    scale = 8
    size = settings['size'] * scale
    regular = ImageFont.truetype(body_font[0], round(size), index=body_font[1])
    bold = ImageFont.truetype(date_font[0], round(size), index=date_font[1])
    pixel_width = int(width * scale)
    leading = round(size * settings['line_height'])
    tracking = settings['tracking'] * size
    text = '\n'.join(' '.join(line.split()) for line in text.split('\n'))
    prefix_length = len('\n'.join(' '.join(line.split()) for line in prefix.split('\n')))

    def runs(line, offset):
        split = max(0, min(len(line), prefix_length - offset))
        return [(value, face) for value, face in
                ((line[:split], bold), (line[split:], regular)) if value]

    def measure(line, offset):
        return sum(face.getlength(value) for value, face in runs(line, offset)) + max(0, len(line) - 1) * tracking

    lines = []
    offset = 0
    for paragraph in text.split('\n'):
        wrapped = wrap_line(paragraph, regular.getlength, pixel_width,
                            measure_at=lambda line, start: measure(line, offset + start))
        cursor = 0
        for line in wrapped:
            start = paragraph.index(line, cursor)
            lines.append((line, offset + start))
            cursor = start + len(line)
        offset += len(paragraph) + 1
    height = len(lines) * leading / scale

    def draw(pdf, x, y):
        graphic = Image.new('RGB', (pixel_width, len(lines) * leading), background)
        painter = ImageDraw.Draw(graphic)
        ascent = max(regular.getmetrics()[0], bold.getmetrics()[0])
        descent = max(regular.getmetrics()[1], bold.getmetrics()[1])
        for index, (line, offset) in enumerate(lines):
            position = horizontal_offset(pixel_width - measure(line, offset), settings['align'])
            baseline = index * leading + (leading - ascent - descent) / 2 + ascent
            for value, face in runs(line, offset):
                if tracking:
                    for char_index, char in enumerate(value):
                        advance = face.getlength(value[:char_index + 1]) - face.getlength(char)
                        painter.text((position + advance + char_index * tracking, baseline),
                                     char, font=face, fill=settings['color'], anchor='ls')
                else:
                    painter.text((position, baseline), value, font=face,
                                 fill=settings['color'], anchor='ls')
                position += face.getlength(value) + len(value) * tracking
        pdf.drawImage(ImageReader(graphic), x, y, width=pixel_width / scale, height=height)

    return draw, height


def caption_date_prefix(row, language):
    value = ' '.join(filter(None, [row.get('date_label'), row.get('time_label')])).strip().rstrip('.。')
    return value + ('。' if language == 'zh-Hans' else '.') if value else ''


def caption_text(row, language):
    date_time = ' '.join(filter(None, [row.get('date_label'), row.get('time_label')]))
    label_parts, seen = [], set()
    for value in (date_time, row.get('location_label', ''), row.get('caption', '')):
        part = value.strip().rstrip('.。')
        key = ' '.join(part.casefold().split())
        if key and key not in seen:
            seen.add(key)
            label_parts.append(part)
    separator = '。' if language == 'zh-Hans' else '. '
    return separator.join(label_parts) + separator.rstrip() if label_parts else ''


def horizontal_offset(space, align):
    return space * {'left': 0, 'center': 0.5, 'right': 1}[align]


def vertical_offset(space, align):
    return space * {'bottom': 0, 'center': 0.5, 'top': 1}[align]


def draw_photo(pdf, row, x, y, width, height, style, background, warnings):
    """Draw a single oriented photograph in its layout frame."""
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
            image = Image.new('RGB', rgba.size, background)
            image.paste(rgba, mask=rgba.getchannel('A'))
        else:
            image = im.convert('RGB')
        pixel_w, pixel_h = image.size
        if style['fit'] == 'cover':
            # Opt-in crop only: keep original pixels and crop the excess from
            # the selected alignment rather than resampling or stretching.
            crop_w = max(1, min(pixel_w, round(pixel_h * width / height)))
            crop_h = max(1, min(pixel_h, round(pixel_w * height / width)))
            left = round(horizontal_offset(pixel_w - crop_w, style['align']))
            upper = round(vertical_offset(pixel_h - crop_h, {
                'top': 'bottom', 'bottom': 'top', 'center': 'center'
            }[style['vertical']]))
            image = image.crop((left, upper, left + crop_w, upper + crop_h))
            draw_w, draw_h = width, height
            ppi = 72 * min(crop_w / width, crop_h / height)
        else:
            scale = min(width / pixel_w, height / pixel_h)
            draw_w, draw_h = pixel_w * scale, pixel_h * scale
            ppi = 72 / scale
        if ppi < style['resolution_warning']:
            warnings.append(f"{row['relative_path']}: {ppi:.0f} pixels/inch at placed size")
        # Re-encode without carrying private metadata into the PDF image.
        encoded = BytesIO()
        image.save(encoded, format='PNG')
        encoded.seek(0)
        image_x = x + horizontal_offset(width - draw_w, style['align'])
        image_y = y + vertical_offset(height - draw_h, style['vertical'])
        pdf.drawImage(ImageReader(encoded), image_x, image_y, width=draw_w, height=draw_h)
        if style['border_width']:
            pdf.setStrokeColor(HexColor(style['border_color']))
            pdf.setLineWidth(style['border_width'])
            pdf.rect(image_x, image_y, draw_w, draw_h, stroke=1, fill=0)


def build(args):
    root = Path(args.root).expanduser().resolve()
    plan = resolve(root, args.plan)
    output = resolve(root, args.output)
    if output.suffix.lower() != '.pdf':
        raise ValueError('Output must have a .pdf extension.')
    if output.exists() and not args.force:
        raise ValueError('Output exists. Choose another filename or pass --force.')
    style = load_style(resolve(root, args.style) if args.style else None,
                       width=args.width, height=args.height, margin=args.margin)
    rows = localized_rows(load_plan(root, plan), args.language, args.allow_untranslated)
    if args.title is None:
        args.title = '照片相册' if args.language == 'zh-Hans' else 'Photo Album'
    font_language = args.language
    if font_language == 'en' and any(
        is_cjk(char) for text in [args.title, args.volume, *(
            row[field] for row in rows for field in LOCALIZED_FIELDS)]
        for char in text
    ):
        font_language = 'zh-Hans'

    page = style['page']
    page_w, page_h, margin = page['width'] * 72, page['height'] * 72, page['margin'] * 72
    width = page_w - 2 * margin
    volume = args.volume.strip()
    running_title = ' '.join(filter(None, (args.title, volume)))
    cover_title = ('\n' if style['cover']['volume_new_line'] else ' ').join(
        filter(None, (args.title, volume)))
    background = page['background']

    def paragraph(role, text, available_width, *, bg=background, outline='', date_prefix=''):
        settings = style[role]
        if role in ('cover', 'divider', 'header'):
            cli_font, cli_index = args.cover_font, args.cover_font_index
        else:
            cli_font, cli_index = args.heading_font, args.heading_font_index
        selected_font = (cli_font, cli_index) if cli_font else font_override(settings, args.language)
        if role == 'caption' and settings['bold_date']:
            body_font = selected_font or default_font_for(font_language, bold=False)
            date_font = font_override(settings, args.language, prefix='date_')
            date_font = date_font or (selected_font or default_font_for(font_language))
            return make_caption_paragraph(text, date_prefix, settings, available_width,
                                          body_font, date_font, bg)
        font_path, font_index = selected_font or default_font_for(font_language)
        return make_paragraph(text, settings['size'], settings['color'], available_width,
                              font_path, align=settings['align'], tracking=settings['tracking'],
                              line_height=settings['line_height'], outline_suffix=outline,
                              font_index=font_index, background=bg)

    title, title_h = (paragraph('header', running_title, width,
                               outline=volume if style['header']['outline_volume'] else '')
                      if style['header']['visible'] and running_title else (None, 0))
    output.parent.mkdir(parents=True, exist_ok=True)
    handle, temp_name = tempfile.mkstemp(prefix='.album-', suffix='.pdf', dir=output.parent)
    os.close(handle)
    temporary = Path(temp_name)
    warnings = []
    try:
        pdf = canvas.Canvas(str(temporary), pagesize=(page_w, page_h), pageCompression=1)
        pdf.setTitle(running_title)
        pdf.setAuthor('')

        def paint_background(color):
            if color.upper() != '#FFFFFF':
                pdf.setFillColor(HexColor(color))
                pdf.rect(0, 0, page_w, page_h, stroke=0, fill=1)

        def divider(role, text):
            settings = style[role]
            bg = settings['background'] or background
            paint_background(bg)
            draw, height = paragraph(role, text, width, bg=bg,
                                     outline=volume if role == 'cover' and settings['outline_volume'] else '')
            if height > page_h - 2 * margin:
                raise ValueError(f'[{role}]: title or section heading does not fit on the page.')
            y = margin + vertical_offset(page_h - 2 * margin - height, settings['vertical'])
            draw(pdf, margin, y)
            pdf.showPage()

        page_count = photo_page_count = 0
        if style['cover']['visible']:
            divider('cover', cover_title)
            page_count += 1

        photo = style['photo']
        caption = style['caption']
        footer = style['footer']
        capacity = photo['rows'] * photo['columns']
        # Do not mix sections on one page, even when using multi-photo grids.
        for section_key, section_group in groupby(rows, key=lambda row: row['_section_key']):
            section_rows = list(section_group)
            if section_key and style['divider']['visible']:
                divider('divider', section_rows[0]['section'])
                page_count += 1
            for start in range(0, len(section_rows), capacity):
                batch = section_rows[start:start + capacity]
                paint_background(background)
                photo_page_count += 1
                top = page_h - margin
                if title:
                    title(pdf, margin, top - title_h)
                    top -= title_h + style['header']['gap']
                section_name = batch[0].get('section', '')
                if section_name and style['section']['visible']:
                    section, section_h = paragraph('section', section_name, width)
                    section(pdf, margin, top - section_h)
                    top -= section_h + style['section']['gap']

                rule_y = margin + footer['rule_offset']
                bottom = rule_y + footer['rule_gap'] if (footer['visible'] or footer['rule_visible']) else margin
                cell_width = (width - (photo['columns'] - 1) * photo['column_gap']) / photo['columns']
                cell_height = (top - bottom - (photo['rows'] - 1) * photo['row_gap']) / photo['rows']
                if min(cell_width, cell_height) < photo['min_size']:
                    raise ValueError('[photo]: layout has too little space for photographs. '
                                     'Reduce the grid, margins, font sizes, or spacing.')

                for index, row in enumerate(batch):
                    r, c = divmod(index, photo['columns'])
                    cell_x = margin + c * (cell_width + photo['column_gap'])
                    cell_top = top - r * (cell_height + photo['row_gap'])
                    cell_bottom = cell_top - cell_height
                    label = caption_text(row, args.language) if caption['visible'] else ''
                    label_p, text_h = paragraph('caption', label, cell_width, date_prefix=caption_date_prefix(row, args.language)) if label else (None, 0)
                    gap = caption['gap'] if caption['visible'] else 0
                    image_h = cell_height - text_h - gap
                    if min(cell_width, image_h) < photo['min_size'] or text_h > page_h * caption['max_page_fraction']:
                        raise ValueError(f"CSV row {row['_line']}: caption/layout leaves too little room "
                                         "for the photo; shorten the caption or adjust the style.")
                    if caption['position'] == 'top':
                        image_bottom = cell_bottom
                        label_y = cell_top - text_h
                    else:
                        label_y = cell_bottom
                        image_bottom = cell_bottom + text_h + gap
                    draw_photo(pdf, row, cell_x, image_bottom, cell_width, image_h,
                               photo, background, warnings)
                    if label_p:
                        label_p(pdf, cell_x, label_y)

                if footer['rule_visible']:
                    pdf.setStrokeColor(HexColor(footer['rule_color']))
                    pdf.setLineWidth(footer['rule_width'])
                    left = margin if footer['rule_span'] == 'content' else 0
                    pdf.line(left, rule_y, page_w - left, rule_y)
                if footer['visible']:
                    number = photo_page_count if footer['numbering'] == 'photo_pages' else page_count + 1
                    footer_p, footer_h = paragraph('footer', str(number), width)
                    footer_y = rule_y - footer['rule_gap'] - footer_h
                    if footer_y < 0:
                        raise ValueError('[footer]: number falls outside the page. Increase the margin '
                                         'or rule_offset, or decrease the size or rule_gap.')
                    footer_p(pdf, margin, footer_y)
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

def load_build_config(path):
    """Read album-specific build options and resolve the default album root."""
    path = Path(path).expanduser().resolve()
    settings = read_toml(path)
    allowed = {'root', 'plan', 'output', 'title', 'volume', 'style', 'language'}
    for key, value in settings.items():
        if key not in allowed:
            raise ValueError(f'Unknown album configuration setting: {key}')
        if not isinstance(value, str):
            raise ValueError(f'Album configuration {key} must be a string.')
        if key in {'root', 'plan', 'output', 'style'} and not value.strip():
            raise ValueError(f'Album configuration {key} must not be empty.')
    if settings.get('language', 'en') not in {'en', 'zh-Hans'}:
        raise ValueError('Album configuration language must be en or zh-Hans.')
    settings['root'] = str(resolve(path.parent, settings.get('root', '.')))
    return settings


def apply_build_config(args):
    config = args.config
    if not config:
        candidate = Path(args.root or '.').expanduser() / 'album.toml'
        if candidate.is_file():
            config = candidate
    defaults = load_build_config(config) if config else {}
    if 'output' in defaults:
        defaults['output'] = defaults['output'].replace(
            '{timestamp}', datetime.now().strftime('%Y-%m-%d_%H%M%S'))
    for key in ('root', 'plan', 'output', 'title', 'volume', 'style', 'language'):
        if getattr(args, key) is None:
            setattr(args, key, defaults.get(key))
    args.root = args.root or '.'
    args.volume = args.volume or ''
    args.language = args.language or 'en'



def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--config', help='TOML album configuration file (defaults to album.toml in the root)')
    parser.add_argument('--root', help='Album root (defaults to the config directory or working directory)')
    parser.add_argument('--plan', help='CSV album plan')
    parser.add_argument('--output', help='Output PDF')
    parser.add_argument('--title', help='Edition-specific album title')
    parser.add_argument('--volume', help='Optional outlined volume label')
    parser.add_argument('--style', help='TOML design preset (relative to album root)')
    parser.add_argument('--width', type=float, help='Override style page width in inches')
    parser.add_argument('--height', type=float, help='Override style page height in inches')
    parser.add_argument('--margin', type=float, help='Override style page margin in inches')
    parser.add_argument('--language', choices=['en', 'zh-Hans'],
                        help='Select English or Simplified Chinese text from the same plan')
    parser.add_argument('--allow-untranslated', action='store_true',
                        help='Use original text if its translation is missing (drafts only)')
    parser.add_argument('--heading-font', help='Local TrueType or OpenType font for photo labels')
    parser.add_argument('--cover-font', help='Local TrueType or OpenType font for titles and dividers')
    parser.add_argument('--heading-font-index', type=int, default=0, help='Face index for font collections')
    parser.add_argument('--cover-font-index', type=int, default=0, help='Face index for font collections')
    parser.add_argument('--force', action='store_true', help='Replace an existing output PDF')
    args = parser.parse_args()
    try:
        apply_build_config(args)
        if not args.plan or not args.output:
            parser.error('--plan and --output are required, either directly or in --config.')
        build(args)
    except Exception as error:
        parser.exit(1, f'Error: {error}\n')


if __name__ == '__main__':
    main()
