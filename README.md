# rename-articles

Automatically rename downloaded academic article PDFs (like `1-s2.0-S0378517323001234-main.pdf` or `PIIS0140673623001234.pdf`) into clean, readable filenames:

```text
2023 - Becerril-Vega - Albendazole parenteral prodrug formulations.pdf
```

Format: `Year - FirstAuthor - Title.pdf` (when available).

## How it works

For each PDF, `rename_articles.py` tries three strategies in order and stops at the first reliable match:

1. **DOI → Crossref lookup** (requires internet): Finds a DOI in the first two pages, queries the Crossref API for the official year, first author, and title, and **verifies** that at least 60% of the title's words appear in the PDF text before accepting it.
2. **PDF metadata**: Uses the embedded PDF `title` metadata if it looks like a real title (not `Untitled`, `Microsoft Word`, a filename, or a numeric ID).
3. **Page-1 largest text**: Falls back to the largest-font text in the upper 60% of page 1.

If none of these succeed (for example, a scanned image-only PDF without OCR), the file is left untouched and reported as `SKIPPED`.

## Safety features

- **Preview by default**: Running the script without `--apply` only prints what *would* be renamed.
- **Undo support**: Every `--apply` run logs renames to `rename_log.csv` with a `run_id`, so `--undo` reverts the last run.
- **Collision-safe**: Duplicate titles automatically get `(2)`, `(3)`, etc., instead of overwriting files.

## Installation

Requires Python 3.8+ and [PyMuPDF](https://pymupdf.readthedocs.io/):

```bash
pip install -r requirements.txt
```

## Usage

```bash
# 1. Preview changes (safe, renames nothing)
python rename_articles.py "C:/Users/you/Downloads"

# 2. Apply renames
python rename_articles.py "C:/Users/you/Downloads" --apply

# 3. Revert the last --apply run
python rename_articles.py "C:/Users/you/Downloads" --undo
```

### Options

| Flag | Description |
| --- | --- |
| `--apply` | Actually rename files (default is preview only) |
| `--undo` | Revert the last `--apply` run using `rename_log.csv` |
| `--recursive` | Include PDFs in subfolders |
| `--no-online` | Skip Crossref API lookups (offline mode) |

### Windows one-click helper

Keep `rename_downloads.bat` in the same folder as `rename_articles.py`:
- **Double-click** it to preview and optionally rename PDFs in your `Downloads` folder.
- **Drag and drop** any folder onto `rename_downloads.bat` to run it on that folder.

## Running tests

```bash
python -m unittest discover -s tests -v
```
