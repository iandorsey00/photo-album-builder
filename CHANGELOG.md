# Changelog

## [0.1.2] - 2026-12-10

### Added

- Local browser test runner with disposable sample albums, PDF previews, style and language selection, and automated checks.
- Batch drag-and-drop contribution forms in English, Simplified Chinese and bilingual editions, with individual dates, locations and descriptions.
- Offline ZIP submissions containing original JPEG/PNG files and a JSON manifest; archive import validates each photo and preserves the original image bytes.
- Intake review with thumbnails, select-all, downloadable photos and review CSV, and one-step publishing of selected test photos.

### Changed

- The classic preset now displays physical PDF page numbers on photo pages; set the numbering mode to `photo_pages` for the previous behavior.
- Existing single-photo and batch JSON submissions remain supported, including duplicate detection across formats.

## [0.1.1] - 2026-12-08

### Added

- Standalone offline English and Simplified Chinese contribution forms that generate the same submission format as the existing bilingual form.
- Caption date and time emphasis, with configurable fonts for the date and remaining text in TOML styles.
- Per-album TOML build defaults, command-line overrides, automatic configuration discovery, and timestamped output names.

### Changed

- Default photo captions use bold date and time text, with regular weight for locations and descriptions. Captions with no date or time use regular weight throughout.
- Versioned installations include all three contribution forms.
- Incomplete CSV rows fail with a diagnostic instead of being silently skipped.

## [0.1.0] - 2026-12-06

First versioned release of Photo Album Builder.

### Added

- One master UTF-8 CSV for English and Simplified Chinese editions, including localized dates, Chinese typography and missing-translation checks.
- Offline bilingual photo intake form and submission importer; original image bytes are retained, duplicate submissions are skipped, and new rows require editorial approval.
- Reusable TOML design presets for classic, gallery and contact-sheet albums, with independent role fonts, colors, sizes, spacing, layout and photo grid settings.
- Backup-first upgrade tool with timestamped, SHA-256-verified album snapshots, isolated versioned installations, a PDF smoke test and atomic activation.
- Stable application launcher, software rollback, application-only updates, and verified album restore to a new directory.
- Automated tests and continuous integration.

### Compatibility

- The original English-only CSV format remains supported, and the default classic layout preserves the original presentation.
- Existing album files are never modified by the upgrade tool. Opt-in alternate styles and multi-photo layouts do not change the master CSV.
- Python 3.10 or newer is required. Simplified Chinese editions require a suitable installed or explicitly selected font.
