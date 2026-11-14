# Photo Album Builder

Build a PDF album from a CSV and a local image folder. The builder adds a cover, section dividers, and one photo per page. It fits images without cropping, applies EXIF orientation and optional rotation, and draws captions and page numbers below each photo.

## Run the example

Use Python 3.10 or newer. From the repository root, run:

```sh
python -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python examples/generate_sample_images.py examples/images
.venv/bin/python scripts/build_album.py --root examples \
  --plan album-plan.example.csv --output album.pdf \
  --title "Shapes and Patterns" --volume "Volume 01"
```

Open `examples/album.pdf`. On Windows, use `.venv\Scripts\python.exe` in place of `.venv/bin/python`. The sample image generator expects a new destination. The album builder requires `--force` to replace an existing PDF.

## Build your own album

Keep your images and working CSV in a separate directory. Copy the example CSV, edit it, and pass that directory as `--root`. Relative plan, output, and image paths resolve from that directory. The builder accepts JPEG and PNG images.

- **Required columns** are `order`, `relative_path`, and `include`. Give each included row a unique numeric order and use forward slashes in image paths. Set `include` to `yes` for photos you want in the PDF.
- **Sections** are optional. Set `section` and place its rows consecutively to get one divider per section.
- **Labels** combine `date_label`, `time_label`, `location_label`, and `caption`. Empty fields are skipped, repeated details are shown once, and dates such as `2000 circa` display as `Circa 2000`.
- **Rotation** is optional. Set `rotation_degrees` to 90, 180, or 270 for counterclockwise rotation after EXIF orientation.

Use `--width`, `--height`, and `--margin` to set page dimensions in inches. The default is US Letter with 0.6-inch margins. The builder uses a font supplied by ReportLab by default. Use `--cover-font` and `--heading-font` to select local font files. Text is rendered as high-resolution graphics. The builder warns when image resolution falls below 200 pixels per inch at its placed size.

The example generates abstract images locally. The builder leaves source images untouched and re-encodes images without copying their EXIF metadata into the PDF. Review visible photos and labels before sharing any generated album.
