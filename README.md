# Photo Album Builder

Build a PDF album from one master spreadsheet (CSV) and a local image folder.
The classic design adds a cover, section dividers, and one photo per page. It
fits images without cropping, applies EXIF orientation and optional rotation, and
draws captions and page numbers below each photo. Reusable TOML design presets
let you change the layout and typography without changing the publishing CSV.

## Recommended workflow

Keep **photo collection separate from publication**. Contributors should not
need to know filenames, sorting, rotation, section names, or CSV conventions.

1. **Collect:** Send contributors the [English form](intake/submit-photo.en.html),
   [Simplified Chinese form](intake/submit-photo.zh-Hans.html), or
   [bilingual form](intake/submit-photo.html). Host the chosen file privately
   and send its link, or send the standalone HTML file. They drag and drop
   several JPEG/PNG photos or choose them from a file picker, then enter a
   description, date, and location for each photo, if known. They save one
   submission ZIP for the batch and return it privately to the organizer.
   No spreadsheet or account is required.
2. **Import:** Put returned `.album-submission.zip` (or earlier `.album-submission.json`) files into a private
   submissions folder. Run the importer below to copy the original photos into
   the album's image folder and append metadata to the master CSV.
3. **Review:** Open the master CSV in a spreadsheet editor, check the original
   descriptions/dates/locations, translate text for the other edition, set
   sections and ordering, and set `include=yes` for approved photos.
4. **Publish:** Build the English and/or Simplified Chinese PDF from that same
   CSV. There is no need to duplicate the image folder or maintain two plans.

Each ZIP contains the original JPEG/PNG files in `photos/` and a `manifest.json` with the metadata for each photo. The form works offline and does **not** send information to a server. Contributors
must return the saved file. For large-scale solicitation, a private hosted form
with direct photo uploads and spreadsheet export may be more convenient; choose
a service your contributors can access, and use the same four questions (photo,
description, date if known, location if known) plus answer language. Its export
would need to be mapped to the master plan; this importer specifically handles
the included form's submission files.

### Suggested invitation

> We're putting together a photo album and would love your contributions.
> Please open the photo contribution form and choose or drop your photos.
> Add a short description, the date (even an approximate year is fine), and
> location for each photo if known. Leave anything uncertain blank. Save the
> submission file and send it back to us privately. Please
> send original-quality images you have permission to share.

> 我们正在制作一本相册，诚邀您提供照片。请打开照片提交表，选择或拖放照片，
> 并填写简短说明、拍摄日期（大致年份也可以）及拍摄地点（如知道）。
> 不清楚的信息可以留空。保存提交文件后，请私下发送给我们。
> 每张照片都可以填写各自的信息，一次保存为一个提交文件。请提供您有权分享的原始清晰照片。

## Setup and example

### For existing albums: backup-first upgrades

The recommended architecture separates the **PAB application** from the
**album data**. Do not install or update PAB inside a working album. One
PAB installation can serve several albums, and each album keeps its original
photographs, CSV, custom style, and previous PDFs.

```text
PAB/                         # Managed application; separate from the album
  pab.py                     # Stable launcher
  current                    # Active installation identifier
  versions/
    0.1.0-<id>/              # Versioned application and its own Python environment
    0.2.0-<id>/
Family album/                # Existing album; never overwritten by upgrade
  album-plan.csv
  style.toml                 # Your own design, rather than a modified built-in preset
  images/
  album.en.pdf
  album.zh-Hans.pdf
Family album.backups/         # Timestamped, verified snapshots
  Family album-<timestamp>-<id>/
    album/                   # Complete copy of the original album directory
    manifest.json            # File hashes, directory entries and symlink targets
```

Download or check out a trusted new PAB release in a separate folder
(Python 3.10 or newer is required). From that release's root, run:

```sh
python scripts/upgrade_album.py upgrade \
  --album "/path/to/Family album" \
  --install-dir "$HOME/.pab"
```

This is the safe transition for any existing album, including a legacy album
with PAB source files in it. The command:

1. Copies the entire album to a new timestamped snapshot, including photos,
   CSV, styles, previous PDFs, hidden files and empty directories.
2. Checks SHA-256 hashes and directory contents against the original. If the
   album changes during backup, or the backup fails, installation does not proceed.
3. Installs the new application into a new version directory, creates an
   isolated Python environment and installs its dependencies.
4. Smoke-tests PDF generation and the import tool using synthetic example
   data, not your private album.
5. Atomically switches the active PAB version, retaining previous versions.

Your existing album stays unchanged. Old CSVs supported by the previous
builder remain supported; no automatic CSV migration or rebuilding is needed.
If you customized an older copy of the Python rendering code, port those
settings to a custom TOML style before rebuilding. The installer does not
overwrite or attempt to translate your custom code.

Choose a separate backup destination (for example, an external drive) using
`--backup-dir /path/to/backups`; otherwise the backup folder is a sibling
named after the album, with a `.backups` suffix. Close spreadsheet editors
and don't edit or synchronize the album during the backup. Symlinks are
preserved as links, not followed; any external targets must be backed up
separately. Protect the private backup files just as you protect the originals.
A copy on the same drive protects against editing mistakes but is not a
substitute for an independent backup.

#### Use the installed application

```sh
python "$HOME/.pab/pab.py" version
python "$HOME/.pab/pab.py" build \
  --root "/path/to/Family album" --plan album-plan.csv \
  --output album.new.en.pdf --title "Family Album"
python "$HOME/.pab/pab.py" build \
  --root "/path/to/Family album" --plan album-plan.csv \
  --style style.toml --language zh-Hans \
  --output album.new.zh-Hans.pdf --title "家庭相册"
```

Use a new output filename to preserve earlier editions. Omit `--style` if
the album has no custom style. Existing build and import options work with
the launcher using the `build` and `import` commands.
On Windows, use `py -3` instead of `python` if needed, and adjust the file
paths for your shell. The installer automatically selects the correct
virtual-environment Python executable.

#### Future application-only releases

Once the application and album are separate, an ordinary PAB software update
need not copy every large album again. To update only the program, run this
from a trusted new release's folder:

```sh
python scripts/upgrade_album.py install --install-dir "$HOME/.pab"
```

This never reads or writes any album. Use `upgrade` instead when you want
the extra precaution of making a fresh album snapshot first. Back up your
albums regularly and before importing, editing, or migrating their data,
independently of software releases.

The install root must be dedicated to PAB. Installation normally downloads
the Python dependencies from the configured package index. For offline use,
an explicit `--python /path/to/preconfigured/venv/bin/python` reuses an
existing compatible Python environment; keep that environment available for
as long as you need that installation. The default per-version environment
provides better isolation and rollback.

#### Roll back PAB or restore album data

These are independent operations. Use the version launcher to switch PAB back:

```sh
python "$HOME/.pab/pab.py" versions
python "$HOME/.pab/pab.py" use INSTALLATION_ID
```

Use the exact installation ID shown by `versions`. This changes only the
active application, not the album. Failed installs leave the old version
active and retain the verified backup.

You can also back up, verify and restore independently:

```sh
python "$HOME/.pab/pab.py" backup --album "/path/to/Family album"
python "$HOME/.pab/pab.py" verify "/path/to/snapshot"
python "$HOME/.pab/pab.py" restore "/path/to/snapshot" \
  --destination "/path/to/Family album restored"
```

Restore verifies the snapshot and the copied files and refuses an existing
destination. Compare the restored copy with your current album before
deciding which to keep; the tool never overwrites the working album.
The same three commands are available from `scripts/upgrade_album.py`
without an installed launcher. Keep backups and old application versions
until you no longer need them; the installer does not automatically delete
either.

### Run directly from source

Use Python 3.10 or newer. From the repository root, run:

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python examples/generate_sample_images.py examples/images
.venv/bin/python scripts/build_album.py --root examples \
  --plan album-plan.example.csv --output album.en.pdf \
  --title "Shapes and Patterns" --volume "Volume 01"
.venv/bin/python scripts/build_album.py --root examples \
  --plan album-plan.example.csv --output album.zh-Hans.pdf \
  --language zh-Hans --title "形状与图案" --volume "第一卷"
```

Open the PDFs in `examples/`. On Windows, use `.venv\Scripts\python.exe` in
place of `.venv/bin/python`. The sample image generator expects a new
destination; skip it when the sample images already exist. The album builder
requires `--force` to replace an existing PDF.

### Chinese fonts

The default English font is supplied by ReportLab. For Simplified Chinese, the
builder searches for Noto Sans CJK SC (on Debian/Ubuntu install
`fonts-noto-cjk`), Noto Sans SC in common user font folders, or Microsoft YaHei
on Windows. If not found, install a Simplified Chinese font such as
[Noto Sans SC](https://fonts.google.com/noto/specimen/Noto+Sans+SC), then pass
the downloaded font file to both `--cover-font` and `--heading-font`.
For a font collection, use `--cover-font-index` and `--heading-font-index`
to choose the face (e.g. Noto Sans CJK SC is index 2 in the standard Noto CJK
collection). Ensure the selected font has the glyphs you need.

The builder supports Chinese line wrapping and punctuation and localizes common
date formats. It does not automatically translate stories, names, or locations;
those should be translated and checked by the editor.

## Import contributions

For example, keep a private album directory and a separate folder containing
the returned submission files. From the repository root:

```sh
.venv/bin/python scripts/import_submissions.py \
  --root /path/to/my-album --plan album-plan.csv /path/to/returned-submissions
```

You can pass single-photo or batch submission files, or one or more directories.
The importer accepts submission ZIPs and both earlier JSON formats (single-photo and batch). The forms support up to 100 JPEG/PNG photos, 25 MB per photo and
90 MB of original photos per batch. If the
plan does not exist, the importer creates it; otherwise it preserves existing
rows and columns and adds missing standard columns. It uses the original
image bytes (not compressed previews) and stores them under
`images/submissions/` with collision-resistant names. The same photo can have
different submissions, but importing an identical submission again skips it.

New rows get a suggested order and **`include=no`**. This is an intentional
review gate. The importer never publishes a contributor's photo automatically.
It puts the contributor's text in the language-appropriate columns and leaves
unknown information blank. If supplied text begins with spreadsheet formula
characters it is prefixed with an apostrophe; review such cells before publishing.

Close the spreadsheet editor before importing, and keep a backup of the plan.
Store private submission files and original photos securely (original images
can contain location or other EXIF metadata), and review what may be shared.

## The master CSV

CSV is a suitable portable publishing format, not a contributor-facing form.
There is one row per photo and the same image, inclusion decision, and ordering
are shared by both editions. To work without submissions, copy
[the sample CSV](examples/album-plan.example.csv) and add rows yourself.

| Column | Purpose |
| --- | --- |
| `order` | Unique numeric order of every included photo (10, 20, 30, etc. leaves room to insert rows). |
| `relative_path` | JPEG/PNG file path relative to the album root, with forward slashes. |
| `include` | `yes` to publish; `no` to keep the photo out of the PDF. |
| `section`, `section_zh` | English and Simplified Chinese section titles. Keep section rows consecutive and section translations consistent. |
| `date_label`, `date_label_zh` | Date or approximate date. See below. |
| `time_label`, `time_label_zh` | Optional time of day. A numeric time (e.g. `14:30`) can be shared. |
| `location_label`, `location_label_zh` | English and Simplified Chinese location, if known. |
| `caption`, `caption_zh` | English and Simplified Chinese description, if known. |
| `rotation_degrees` | Optional extra counterclockwise rotation: 0, 90, 180, or 270 after EXIF correction. |
| `submission_id` | Importer-managed identifier to avoid repeating a previously imported submission. |

Only `order`, `relative_path`, and `include` are required by the builder.
Existing English-only plans still work with `--language en` (the default).
Additional columns are ignored by the renderer. Save CSV as **UTF-8** and
treat dates as text in the spreadsheet to preserve partial dates and uncertain
dates exactly. The importer writes UTF-8 with a BOM for spreadsheet compatibility.

Use one shared date rather than entering it twice when possible:

| Shared value in `date_label` | English | 简体中文 |
| --- | --- | --- |
| `1985` | 1985 | 1985年 |
| `1985-06` | 1985-06 | 1985年6月 |
| `1985-06-17` | 1985-06-17 | 1985年6月17日 |
| `1985 circa` | Circa 1985 | 约1985年 |
| blank | omitted | omitted |

Other dates, such as "Summer of 1985", may be entered in the two language
columns ("1985年夏"). Uncertain information should never be guessed just to
fill a cell. Empty fields are omitted from photo labels and repeated details
are shown once.

To avoid silently publishing incomplete translations, a build reports any
included row with text only in the other language (except shared dates/times).
Use `--allow-untranslated` only for review drafts. If text is identical in
both languages (e.g. a proper name), copy it into both language columns.

## Build your own album

```sh
.venv/bin/python scripts/build_album.py --root /path/to/my-album \
  --plan album-plan.csv --output album.en.pdf --title "Family Album"
.venv/bin/python scripts/build_album.py --root /path/to/my-album \
  --plan album-plan.csv --output album.zh-Hans.pdf --language zh-Hans \
  --title "家庭相册"
```

To save the build settings for an album, create an `album.toml` beside
the plan and optional style:

```toml
title = "Family Album"
volume = "Volume 01"
language = "en"
plan = "album-plan.csv"
style = "style.toml"
output = "Family Album Vol 1 {timestamp}.pdf"
```

Then build with:

```sh
python "$HOME/.pab/pab.py" build --config /path/to/my-album/album.toml
```

The config file's directory is the default album root. An optional `root`
setting can specify a different root relative to the config file. The
`{timestamp}` placeholder in the configured output expands to local time
in `YYYY-MM-DD_HHMMSS` format. Explicit CLI flags override the corresponding
settings. If `--config` is omitted, PAB looks for `album.toml` in the
directory given by `--root` or the current working directory. Omit `style`
to use the classic design.

Relative plan, output, and image paths resolve from the album root. Use
`--width`, `--height`, and `--margin` to set page dimensions in inches.
The default is US Letter with 0.6-inch margins. Text is rendered as
high-resolution graphics. The builder warns when image resolution falls below
200 pixels per inch at its placed size.

## Customize the design

Keep the album content (CSV and photos) separate from its design (TOML):

| Preset | Description |
| --- | --- |
| [Classic](styles/classic.toml) | Original standard: Letter portrait, one uncropped photo per page. The default if no style is specified. |
| [Gallery](styles/gallery.toml) | Warm paper background, muted green typography, centered cover, fine photo borders and content-width footer rule. |
| [Contact sheet](styles/contact-sheet.toml) | Letter landscape, two photographs side by side, captions above, no cover or divider pages. |

Use either built-in preset or make your own. For example, from the repository root:

```sh
.venv/bin/python scripts/build_album.py --root examples \
  --plan album-plan.example.csv --style ../styles/gallery.toml \
  --output album.gallery.en.pdf --title "Shapes and Patterns" --volume "Volume 01"
.venv/bin/python scripts/build_album.py --root examples \
  --plan album-plan.example.csv --style ../styles/gallery.toml \
  --language zh-Hans --output album.gallery.zh-Hans.pdf \
  --title "形状与图案" --volume "第一卷"
.venv/bin/python scripts/build_album.py --root examples \
  --plan album-plan.grid.example.csv --style ../styles/contact-sheet.toml \
  --output album.contact-sheet.en.pdf --title "Shapes and Patterns"
```

Copy [classic.toml](styles/classic.toml) to your own album folder as
`style.toml`, then pass `--style style.toml`. You can also write a short
file containing only the settings you want to override, for example:

```toml
[page]
width = 9
height = 9
margin = 0.75
background = "#FAF6EF"

[cover]
align = "center"
vertical = "center"
size = 48
outline_volume = false

[caption]
align = "center"
position = "bottom"
size = 11
color = "#253A36"

[photo]
rows = 1
columns = 1
border_width = 0.5
border_color = "#AAAAAA"

[footer]
align = "center"
rule_visible = false
```

### Style reference

The complete set of default values is in [classic.toml](styles/classic.toml).
A partial style inherits everything it does not specify. Page width, height
and margin are in inches; font sizes, gaps, offsets and border widths are in
points (72 points = 1 inch). Colors are six-digit hex strings.

| Section | Settings |
| --- | --- |
| `[page]` | Width, height, uniform margin, and background. |
| `[cover]` | Show/hide, typography, horizontal and vertical alignment, optional background override, outlined volume and newline between title/volume. |
| `[divider]` | Show/hide, typography, horizontal and vertical alignment, optional background override. |
| `[header]` | Running album title: show/hide, typography, volume outline, gap below. |
| `[section]` | Running section heading: show/hide, typography, gap below. |
| `[caption]` | Show/hide, typography, top or bottom position, image gap and maximum fraction of page height. |
| `[photo]` | Grid rows/columns, row/column gaps, horizontal and vertical placement, contain or fill-by-cropping, border, minimum frame size, and resolution warning threshold. |
| `[footer]` | Show/hide page number, typography, numbering mode, rule visibility, color, width, span, and spacing. |

Every text element (cover, divider, header, section, caption, footer) supports
independent `size`, `color`, `align` (`left`, `center`, `right`),
`tracking` (extra letter spacing as a fraction of font size), `line_height`
(multiplier), `font`, `font_index`, `font_zh` and `font_zh_index`.
Vertical alignment takes `top`, `center` or `bottom`.

Empty font paths use the same automatic language-appropriate fonts as the
classic design. For custom fonts, use paths relative to the style file
(not the CSV), or absolute paths. For example:

```toml
[caption]
font = "fonts/MyLatinFont.ttf"
font_index = 0
font_zh = "fonts/MyChineseFont.ttc"
font_zh_index = 2
size = 12
line_height = 1.35
```

Captions emphasize the date and time through the first separator by default.
The rest of the caption uses regular type. Set `bold_date = false` in
`[caption]` for uniform type. With custom caption font files, specify
`date_font` (and optionally `date_font_index`, `date_font_zh`, and
`date_font_zh_index`) for the emphasized face. If no corresponding bold
font is available, the selected custom font is used throughout.

The Chinese-specific font takes priority for `--language zh-Hans`; if
omitted, a nonempty `font` applies to both languages. Make sure the selected
font files contain the needed characters. Explicit CLI font flags
(`--cover-font`, `--heading-font` and their collection indices)
override the corresponding role fonts, and CLI page dimensions override the
style's dimensions. CLI font paths remain relative to the working directory.

### Layout details

- Set `[photo].rows` and `columns` to create a grid of up to eight photos
  per page. Photos fill the grid in CSV order; a new section begins on a new
  page, even when dividers are hidden. Unused cells remain blank.
- `fit = "contain"` (default) shows the entire photo without cropping.
  `fit = "cover"` intentionally crops the image to fill its frame; the
  alignment settings determine the crop anchor. Source files are unchanged.
- `[photo].min_size` specifies the minimum frame width and height in points.
  `resolution_warning` specifies the pixels-per-inch warning threshold
  (0 disables the warning). Use smaller fonts or a larger page for dense grids.
- `[footer].numbering = "all_pages"` (the default) uses the actual PDF page
  position, counting the cover and section dividers. Numbers appear on photo
  pages only. Choose `"photo_pages"` to count only pages containing photos.
  The number and rule can be hidden independently. `rule_span = "page"`
  extends the line to both page edges; `"content"` limits it to the margins.
- Unknown settings, invalid values and layouts that leave too little room
  for photos fail with a diagnostic rather than publishing a partial PDF.

The style system is parameter-based: it supports the listed layouts and
typography without Python changes, but is not a drag-and-drop or arbitrary
per-page composition editor.

The example uses abstract images. The builder leaves source images untouched
and re-encodes images without copying their EXIF metadata into the PDF. Review
visible photos and labels before sharing any generated album.

## Tests

### Interactive test runner

From the source checkout, install the dependencies and launch a disposable
local browser workspace:

```sh
python3 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python scripts/runner.py --open
```

If you launch with `python3 scripts/runner.py --open` and the system
interpreter is missing dependencies, the runner uses the repository's
`.venv` when available.

Open [http://127.0.0.1:8766](http://127.0.0.1:8766) if the browser does not
open automatically. Use `--port 8767` if port 8766 is busy. Select a style
and edition to build and preview an example PDF, open the contribution forms,
or run the automated test suite from the same screen. To exercise intake,
download synthetic images, open an English, Simplified Chinese, or bilingual
form, drop or choose one or more photos, save the submission ZIP, and choose the saved file under **Import
submission**. The runner uses the real importer and displays the queued
metadata and review status, with a downloadable test CSV or a ZIP containing the CSV and imported original photos. Reimporting the
same packet tests duplicate detection. Select photos in the intake queue and click **Publish selected photos** to save
the review and build those photos in the selected language and style. To save
the selection for later, use **Save review without publishing**. The intake queue is separate from
the example build plans. The runner creates its
own temporary album using the synthetic example photos and removes it when
stopped with Ctrl+C. The Chinese edition uses the same font requirements as
the regular builder. If Poppler's optional `pdftoppm` is available, the
runner also renders page previews as images. Otherwise, it uses the
browser's PDF viewer. The runner listens only on the local machine.

### Automated tests

```sh
.venv/bin/python -m unittest discover -s tests -v
```
