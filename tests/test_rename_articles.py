import csv
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import pymupdf as fitz

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import rename_articles as ra


def make_pdf(
    path: Path,
    text_blocks=None,
    metadata_title: str = "",
    empty_pages: bool = False,
):
    doc = fitz.open()
    if not empty_pages:
        page = doc.new_page()
        if text_blocks:
            for text, y, fontsize in text_blocks:
                page.insert_text((50, y), text, fontsize=fontsize)
    if metadata_title:
        doc.set_metadata({"title": metadata_title})
    doc.save(path)
    doc.close()


class TestHelpers(unittest.TestCase):
    def test_clean_name_html_entities_and_illegal_chars(self):
        raw = "<i>In vitro</i> &amp; in vivo: A/B? *Test*..."
        self.assertEqual(ra.clean_name(raw), "In vitro & in vivo A B Test")

    def test_build_name_truncation_and_reserved(self):
        self.assertEqual(ra.build_name("", "", "CON"), "_CON")
        long_title = "Word " * 50
        name = ra.build_name("2024", "Smith", long_title)
        self.assertLessEqual(len(name), ra.MAX_NAME_LEN)
        self.assertTrue(name.startswith("2024 - Smith - "))

    def test_find_dois_multiple_and_dedup(self):
        txt = (
            "Cited: 10.1000/first.ref, and 10.1000/FIRST.REF. "
            "Article DOI: https://doi.org/10.1016/j.ejpb.2023.114012)."
        )
        self.assertEqual(
            ra.find_dois(txt),
            ["10.1000/first.ref", "10.1016/j.ejpb.2023.114012"],
        )

    def test_title_matches_text_unicode_and_short(self):
        self.assertTrue(ra.title_matches_text("Café & Müller study", "Cafe and Muller study 2023"))
        self.assertTrue(ra.title_matches_text("On AI", "A short note on AI in medicine"))
        self.assertFalse(ra.title_matches_text("Quantum Gravity", "Albendazole prodrug formulations"))


class TestAnalyseAndCLI(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_analyse_doi_skips_mismatched_first_doi_and_uses_second(self):
        pdf = self.dir / "paper.pdf"
        make_pdf(
            pdf,
            text_blocks=[
                ("See 10.1000/ref123 for background.", 60, 11),
                ("Albendazole parenteral prodrug formulations", 100, 18),
                ("DOI: 10.1016/j.ejpb.2023.114012", 130, 10),
            ],
        )

        def fake_crossref(doi):
            if doi == "10.1000/ref123":
                return {"title": "Unrelated Cited Paper", "author": "Other", "year": "2019"}
            return {
                "title": "Albendazole parenteral prodrug formulations",
                "author": "Becerril-Vega",
                "year": "2023",
            }

        with patch.object(ra, "crossref", side_effect=fake_crossref):
            stem, why = ra.analyse(pdf, online=True)
        self.assertEqual(why, "DOI/Crossref")
        self.assertEqual(stem, "2023 - Becerril-Vega - Albendazole parenteral prodrug formulations")

    def test_analyse_metadata_and_page1_fallback_and_corrupt(self):
        meta_pdf = self.dir / "meta.pdf"
        make_pdf(
            meta_pdf,
            text_blocks=[("Published 2022", 60, 10)],
            metadata_title="A Valid Metadata Title For Testing",
        )
        stem, why = ra.analyse(meta_pdf, online=False)
        self.assertEqual(why, "PDF metadata")
        self.assertEqual(stem, "2022 - A Valid Metadata Title For Testing")

        p1_pdf = self.dir / "p1.pdf"
        make_pdf(
            p1_pdf,
            text_blocks=[
                ("A", 80, 20),
                ("Study of Novel Catalysts", 105, 20),
                ("2021 Journal of Chemistry", 200, 10),
            ],
            metadata_title="Untitled",
        )
        stem, why = ra.analyse(p1_pdf, online=False)
        self.assertEqual(why, "page-1 text (check this one)")
        self.assertEqual(stem, "2021 - A Study of Novel Catalysts")

        bad_pdf = self.dir / "corrupt.pdf"
        bad_pdf.write_bytes(b"not a pdf")
        stem, why = ra.analyse(bad_pdf, online=False)
        self.assertIsNone(stem)
        self.assertIn("cannot open", why)

        blank_pdf = self.dir / "scanned.pdf"
        make_pdf(blank_pdf)
        stem, why = ra.analyse(blank_pdf, online=False)
        self.assertIsNone(stem)
        self.assertEqual(why, "no title found (scanned image PDF?)")

    def test_preview_apply_collision_and_per_run_undo(self):
        p1 = self.dir / "raw1.pdf"
        p2 = self.dir / "raw2.PDF"
        make_pdf(p1, text_blocks=[("2023", 60, 10)], metadata_title="Duplicate Article Title Here")
        make_pdf(p2, text_blocks=[("2023", 60, 10)], metadata_title="Duplicate Article Title Here")

        # 1. Preview does not rename
        with patch.object(sys, "argv", ["rename_articles.py", str(self.dir), "--no-online"]):
            ra.main()
        self.assertTrue(p1.exists() and p2.exists())
        self.assertFalse((self.dir / ra.LOG_NAME).exists())

        # 2. First --apply
        with patch.object(sys, "argv", ["rename_articles.py", str(self.dir), "--no-online", "--apply"]):
            ra.main()
        renamed1 = self.dir / "2023 - Duplicate Article Title Here.pdf"
        renamed2 = self.dir / "2023 - Duplicate Article Title Here (2).pdf"
        self.assertTrue(renamed1.exists() and renamed2.exists())

        # 3. Second --apply on a new file
        p3 = self.dir / "raw3.pdf"
        make_pdf(p3, text_blocks=[("2024", 60, 10)], metadata_title="Second Batch Article Title")
        with patch.object(sys, "argv", ["rename_articles.py", str(self.dir), "--no-online", "--apply"]):
            ra.main()
        renamed3 = self.dir / "2024 - Second Batch Article Title.pdf"
        self.assertTrue(renamed3.exists())

        # 4. First --undo only reverts second batch
        with patch.object(sys, "argv", ["rename_articles.py", str(self.dir), "--undo"]):
            ra.main()
        self.assertTrue(p3.exists())
        self.assertFalse(renamed3.exists())
        self.assertTrue(renamed1.exists() and renamed2.exists())
        self.assertTrue((self.dir / ra.LOG_NAME).exists())

        # 5. Second --undo reverts first batch and deletes log
        with patch.object(sys, "argv", ["rename_articles.py", str(self.dir), "--undo"]):
            ra.main()
        self.assertTrue(p1.exists() and p2.exists())
        self.assertFalse((self.dir / ra.LOG_NAME).exists())

    def test_apply_writes_log_even_if_one_rename_fails(self):
        p1 = self.dir / "ok.pdf"
        p2 = self.dir / "locked.pdf"
        make_pdf(p1, text_blocks=[("2023", 60, 10)], metadata_title="First Valid Paper Title")
        make_pdf(p2, text_blocks=[("2023", 60, 10)], metadata_title="Second Valid Paper Title")

        orig_rename = Path.rename

        def flaky_rename(self_path, target):
            if self_path.name == "locked.pdf":
                raise PermissionError("file is open")
            return orig_rename(self_path, target)

        with patch.object(Path, "rename", flaky_rename):
            with patch.object(sys, "argv", ["rename_articles.py", str(self.dir), "--no-online", "--apply"]):
                ra.main()

        log = self.dir / ra.LOG_NAME
        self.assertTrue(log.exists())
        with log.open(encoding="utf-8") as f:
            rows = list(csv.reader(f))
        self.assertEqual(len(rows), 2)  # header + 1 successful rename


if __name__ == "__main__":
    unittest.main()
