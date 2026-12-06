# Changelog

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
