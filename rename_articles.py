#!/usr/bin/env python3
"""
rename_articles.py - give downloaded article PDFs readable names.

Result:   2023 - Becerril-Vega - Albendazole parenteral prodrug formulations.pdf
          (Year - FirstAuthor - Title)

How it finds the title (in this order, first success wins):
  1. DOI printed in the PDF -> looks up exact title/author/year on Crossref
     (needs internet; result is double-checked against the PDF's own text)
  2. Title stored in the PDF metadata (if it looks real)
  3. The largest-font text at the top of page 1 (usually the title)
If nothing works, the file is left alone and listed as "SKIPPED".

SAFE BY DEFAULT: running it only PREVIEWS. Nothing is renamed until you add --apply.
Every rename is logged to rename_log.csv so you can undo the last run with --undo.

Setup (once):   pip install pymupdf
Usage:
    python rename_articles.py "C:/Users/you/Downloads"            # preview
    python rename_articles.py "C:/Users/you/Downloads" --apply    # do it
    python rename_articles.py "C:/Users/you/Downloads" --undo     # revert last run
Options: --recursive (include subfolders), --no-online (skip Crossref lookup)
"""
import argparse
import csv
import datetime
import html
import json
import os
import re
import sys
import unicodedata
import urllib.parse
import urllib.request
from pathlib import Path

try:
    import pymupdf as fitz  # PyMuPDF (new name)
except ImportError:
    try:
        import fitz  # PyMuPDF (old name)
    except ImportError:
        sys.exit("Missing package. Run:  pip install pymupdf")

# Prevent UnicodeEncodeError on Windows cp1252 consoles when titles have α, β, –, etc.
for _stream in (sys.stdout, sys.stderr):
    if hasattr(_stream, "reconfigure"):
        try:
            _stream.reconfigure(errors="replace")
        except Exception:
            pass

LOG_NAME = "rename_log.csv"
MAX_NAME_LEN = 150
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[^\s\"<>]+)", re.I)
BAD_TITLES = {"", "untitled", "microsoft word", "title", "document", "pdf"}
WIN_RESERVED = {
    "CON", "PRN", "AUX", "NUL",
    *(f"COM{i}" for i in range(1, 10)),
    *(f"LPT{i}" for i in range(1, 10)),
}


# ---------------------------------------------------------------- helpers
def clean_name(text: str) -> str:
    text = html.unescape(text)
    text = re.sub(r"<[^>]+>", "", text)                 # strip HTML tags (Crossref)
    text = re.sub(r"[<>:\"/\\|?*\x00-\x1f]", " ", text) # illegal filename chars
    text = re.sub(r"\s+", " ", text).strip(" .-_")
    return text


def words(s: str, min_len: int = 3):
    folded = unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode("ascii")
    return set(re.findall(rf"[a-z0-9]{{{min_len},}}", folded.lower()))


def find_dois(text: str, limit: int = 5):
    seen = set()
    dois = []
    for m in DOI_RE.finditer(text):
        doi = m.group(1).rstrip(".,;)]}")
        key = doi.lower()
        if doi and key not in seen:
            seen.add(key)
            dois.append(doi)
            if len(dois) >= limit:
                break
    return dois


def crossref(doi: str):
    url = "https://api.crossref.org/works/" + urllib.parse.quote(doi)
    req = urllib.request.Request(url, headers={"User-Agent": "rename-articles/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=10) as r:
            msg = json.load(r)["message"]
    except Exception:
        return None
    title = (msg.get("title") or [""])[0]
    if not title:
        return None
    author = ""
    if msg.get("author"):
        first = msg["author"][0]
        author = first.get("family") or first.get("name") or ""
    year = ""
    for key in ("published-print", "published-online", "issued", "created"):
        parts = (msg.get(key) or {}).get("date-parts")
        if parts and parts[0] and parts[0][0]:
            year = str(parts[0][0])
            break
    return {"title": title, "author": author, "year": year}


def page_title_guess(page):
    """Largest-font text block in the top part of the page."""
    spans = []
    height = page.rect.height
    for block in page.get_text("dict").get("blocks", []):
        for line in block.get("lines", []):
            for sp in line.get("spans", []):
                t = sp.get("text", "").strip()
                if t and sp["bbox"][1] < height * 0.6:
                    spans.append((sp["size"], sp["bbox"][1], t))
    if not spans:
        return None
    biggest = max(s[0] for s in spans)
    chosen = sorted((s for s in spans if s[0] >= biggest - 1.0), key=lambda s: s[1])
    title = " ".join(s[2] for s in chosen)
    return title if len(title) >= 12 else None


def year_guess(text: str):
    m = re.search(r"\b(19[89]\d|20[0-3]\d)\b", text)
    return m.group(1) if m else ""


def build_name(year, author, title):
    parts = [p for p in (year, clean_name(author), clean_name(title)) if p]
    name = " - ".join(parts)
    if len(name) > MAX_NAME_LEN:
        cut = name[:MAX_NAME_LEN].rsplit(" ", 1)[0]
        name = cut if cut else name[:MAX_NAME_LEN]
    name = name.rstrip(" .-_")
    if name.upper() in WIN_RESERVED:
        name = f"_{name}"
    return name


def title_matches_text(title: str, text: str) -> bool:
    tw = words(title, min_len=3) or words(title, min_len=2)
    if not tw:
        return False
    text_words = words(text, min_len=3) | words(text, min_len=2)
    return len(tw & text_words) / len(tw) >= 0.6


def analyse(pdf: Path, online: bool):
    """Return (new_stem, source) or (None, reason)."""
    try:
        with fitz.open(pdf) as doc:
            if doc.page_count == 0:
                return None, "empty PDF"
            text = ""
            for i in range(min(2, doc.page_count)):
                text += doc[i].get_text() + "\n"
            first_page = doc[0].get_text()
            meta_title = (doc.metadata or {}).get("title", "") or ""
            guess = page_title_guess(doc[0])
    except Exception as e:
        return None, f"cannot open ({e.__class__.__name__})"

    # 1. DOI -> Crossref
    if online:
        dois = find_dois(first_page)
        for d in find_dois(text):
            if d.lower() not in {x.lower() for x in dois}:
                dois.append(d)
        for doi in dois:
            info = crossref(doi)
            if info and title_matches_text(info["title"], text):
                name = build_name(info["year"], info["author"], info["title"])
                if name:
                    return name, "DOI/Crossref"

    year = year_guess(first_page)

    # 2. PDF metadata
    mt = meta_title.strip()
    if (mt.lower() not in BAD_TITLES and len(mt) >= 15
            and not re.search(r"\.(pdf|docx?|indd|tex)$", mt, re.I)
            and not re.fullmatch(r"[\w\-. ]*\d{5,}[\w\-. ]*", mt)):
        name = build_name(year, "", mt)
        if name:
            return name, "PDF metadata"

    # 3. Biggest text on page 1
    if guess:
        name = build_name(year, "", guess)
        if name:
            return name, "page-1 text (check this one)"

    return None, "no title found (scanned image PDF?)"


def norm_key(path: Path) -> str:
    return os.path.normcase(str(path.resolve()))


def unique_path(path: Path, reserved: set[str]):
    cand = path
    n = 2
    while cand.exists() or norm_key(cand) in reserved:
        cand = path.with_name(f"{path.stem} ({n}){path.suffix}")
        n += 1
    reserved.add(norm_key(cand))
    return cand


# ------------------------------------------------------------------- main
def do_undo(folder: Path):
    log = folder / LOG_NAME
    if not log.exists():
        sys.exit("No rename_log.csv in that folder - nothing to undo.")
    with log.open(encoding="utf-8", newline="") as f:
        all_rows = [r for r in csv.reader(f) if r]
    if len(all_rows) <= 1:
        log.unlink()
        sys.exit("rename_log.csv is empty - nothing to undo.")

    header, data_rows = all_rows[0], all_rows[1:]
    has_run_id = len(header) >= 3 and header[0] == "run_id"

    if has_run_id:
        last_run = data_rows[-1][0]
        to_undo = [r for r in data_rows if r[0] == last_run]
        remaining = [r for r in data_rows if r[0] != last_run]
        pairs = [(r[2], r[1]) for r in reversed(to_undo) if len(r) >= 3]
    else:
        remaining = []
        pairs = [(r[1], r[0]) for r in reversed(data_rows) if len(r) >= 2]

    undone = 0
    for new, old in pairs:
        n, o = Path(new), Path(old)
        if not n.exists():
            print(f"skipped (missing): {n.name}")
        elif o.exists():
            print(f"skipped (target exists): {o.name}")
        else:
            try:
                n.rename(o)
                undone += 1
                print(f"restored: {o.name}")
            except OSError as e:
                print(f"failed to restore {n.name}: {e}")

    if remaining:
        with log.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(remaining)
    else:
        log.unlink()
    print(f"\nUndone {undone} rename(s).")


def write_log(log: Path, run_id: str, done: list[tuple[str, str]]):
    if not done:
        return
    existing_rows = []
    upgrade_header = False
    if log.exists():
        with log.open(encoding="utf-8", newline="") as f:
            rows = [r for r in csv.reader(f) if r]
        if rows and rows[0][:2] == ["old_path", "new_path"]:
            upgrade_header = True
            existing_rows = [["legacy", r[0], r[1]] for r in rows[1:] if len(r) >= 2]

    if upgrade_header or not log.exists():
        with log.open("w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(["run_id", "old_path", "new_path"])
            w.writerows(existing_rows)
            w.writerows((run_id, old, new) for old, new in done)
    else:
        with log.open("a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerows((run_id, old, new) for old, new in done)


def main():
    ap = argparse.ArgumentParser(description="Rename article PDFs by their real title.")
    ap.add_argument("folder", help="folder containing the PDFs")
    ap.add_argument("--apply", action="store_true", help="actually rename (default: preview)")
    ap.add_argument("--undo", action="store_true", help="revert the last --apply run")
    ap.add_argument("--recursive", action="store_true", help="include subfolders")
    ap.add_argument("--no-online", action="store_true", help="skip Crossref DOI lookup")
    args = ap.parse_args()

    folder = Path(args.folder).expanduser()
    if not folder.is_dir():
        sys.exit(f"Folder not found: {folder}")
    if args.undo:
        return do_undo(folder)

    it = folder.rglob("*") if args.recursive else folder.glob("*")
    pdfs = sorted(p for p in it if p.is_file() and p.suffix.lower() == ".pdf")
    if not pdfs:
        sys.exit("No PDF files found.")

    plan, skipped = [], []
    reserved: set[str] = set()
    for pdf in pdfs:
        stem, why = analyse(pdf, online=not args.no_online)
        if not stem:
            skipped.append((pdf, why))
            continue
        if stem == pdf.stem or re.fullmatch(re.escape(stem) + r" \(\d+\)", pdf.stem):
            reserved.add(norm_key(pdf))
            continue  # already named correctly
        target = unique_path(pdf.with_name(stem + ".pdf"), reserved)
        plan.append((pdf, target, why))

    print(f"\n{'APPLYING' if args.apply else 'PREVIEW (nothing renamed yet)'}\n" + "-" * 70)
    done: list[tuple[str, str]] = []
    failed = 0
    try:
        for pdf, target, why in plan:
            print(f"{pdf.name}\n   -> {target.name}   [{why}]")
            if args.apply:
                try:
                    pdf.rename(target)
                    done.append((str(pdf), str(target)))
                except OSError as e:
                    failed += 1
                    print(f"   ERROR: could not rename ({e})")
    finally:
        if args.apply and done:
            run_id = datetime.datetime.now(datetime.timezone.utc).isoformat()
            write_log(folder / LOG_NAME, run_id, done)

    for pdf, why in skipped:
        print(f"SKIPPED {pdf.name}: {why}")

    if args.apply:
        msg = f"\nRenamed {len(done)} file(s)."
        if failed:
            msg += f" {failed} failed."
        if done:
            msg += " Undo anytime with --undo."
        print(msg)
    else:
        print(f"\n{len(plan)} file(s) would be renamed, {len(skipped)} skipped. "
              f"Add --apply to do it.")


if __name__ == "__main__":
    main()
