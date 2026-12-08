"""Load and validate reusable album design presets."""
from copy import deepcopy
from math import isfinite
from pathlib import Path
import re

try:
    import tomllib
except ModuleNotFoundError:  # Python 3.10
    import tomli as tomllib


CLASSIC = Path(__file__).resolve().parents[1] / 'styles' / 'classic.toml'
TEXT_ROLES = ('cover', 'divider', 'header', 'section', 'caption', 'footer')
FONT_FIELDS = ('font', 'font_zh', 'date_font', 'date_font_zh')


def read_toml(path):
    with path.open('rb') as stream:
        return tomllib.load(stream)


def _validate_value(section, key, value, default):
    name = f'[{section}].{key}'
    if type(default) is bool:
        valid = type(value) is bool
    elif key in ('rows', 'columns', 'font_index', 'font_zh_index', 'date_font_index', 'date_font_zh_index'):
        valid = type(value) is int
    elif type(default) in (int, float):
        valid = type(value) in (int, float) and isfinite(value)
    else:
        valid = isinstance(value, str)
    if not valid:
        raise ValueError(f'{name}: invalid value or type.')
    if key in ('color', 'background', 'border_color', 'rule_color'):
        if key == 'background' and section in ('cover', 'divider') and value == '':
            return
        if not re.fullmatch(r'#[0-9a-fA-F]{6}', value):
            raise ValueError(f'{name}: use a six-digit hex color, e.g. "#FFFFFF".')
    choices = {
        'align': ('left', 'center', 'right'),
        'vertical': ('top', 'center', 'bottom'),
        'position': ('top', 'bottom'),
        'fit': ('contain', 'cover'),
        'numbering': ('photo_pages', 'all_pages'),
        'rule_span': ('page', 'content'),
    }
    if key in choices and value not in choices[key]:
        raise ValueError(f'{name}: choose one of {", ".join(choices[key])}.')
    ranges = {
        'size': (4, 144), 'tracking': (-0.15, 1), 'line_height': (0.8, 4),
        'rows': (1, 4), 'columns': (1, 4),
        'font_index': (0, 100), 'font_zh_index': (0, 100),
        'date_font_index': (0, 100), 'date_font_zh_index': (0, 100),
        'margin': (0.1, 8), 'width': (4, 24), 'height': (4, 24),
        'min_size': (12, 1000), 'resolution_warning': (0, 1000),
        'max_page_fraction': (0.05, 1),
    }
    if key in ranges:
        minimum, maximum = ranges[key]
        if not minimum <= value <= maximum:
            raise ValueError(f'{name}: must be between {minimum} and {maximum}.')
    elif key in ('gap', 'row_gap', 'column_gap', 'rule_gap', 'rule_offset', 'border_width', 'rule_width'):
        if not 0 <= value <= 500:
            raise ValueError(f'{name}: must be between 0 and 500 points.')


def _apply(style, overrides, directory):
    for section, values in overrides.items():
        if section not in style or not isinstance(values, dict):
            raise ValueError(f'Unknown style section [{section}].')
        for key, value in values.items():
            if key not in style[section]:
                raise ValueError(f'Unknown style setting [{section}].{key}.')
            _validate_value(section, key, value, style[section][key])
            if key in FONT_FIELDS and value:
                path = Path(value).expanduser()
                value = str((directory / path).resolve())
            style[section][key] = value


def load_style(path=None, *, width=None, height=None, margin=None):
    """Merge a partial TOML style over the classic defaults, then apply CLI dimensions."""
    classic = read_toml(CLASSIC)
    style = deepcopy(classic)
    _apply(style, classic, CLASSIC.parent)
    if path is not None:
        path = Path(path).expanduser().resolve()
        _apply(style, read_toml(path), path.parent)
    overrides = {key: value for key, value in {
        'width': width, 'height': height, 'margin': margin
    }.items() if value is not None}
    _apply(style, {'page': overrides}, CLASSIC.parent)
    page = style['page']
    if page['margin'] >= min(page['width'], page['height']) / 3:
        raise ValueError('[page].margin must be less than one-third of the page.')
    if style['photo']['rows'] * style['photo']['columns'] > 8:
        raise ValueError('[photo]: at most eight photographs per page.')
    return style


def font_override(role, language, *, prefix=''):
    """Return an optional language-specific font path and collection index."""
    if language == 'zh-Hans' and role[prefix + 'font_zh']:
        return role[prefix + 'font_zh'], role[prefix + 'font_zh_index']
    if role[prefix + 'font']:
        return role[prefix + 'font'], role[prefix + 'font_index']
    return None
