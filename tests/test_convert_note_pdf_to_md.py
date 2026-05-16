import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import patch

from convert_note_pdf_to_md import (
    ConvertError,
    ConvertFailure,
    NotePdfConverter,
    Summary,
    main,
    print_summary,
    validate_input_directory,
)


class NotePdfConverterTest(unittest.TestCase):
    def test_convert_directory_only_processes_note_pdf_and_writes_md_next_to_pdf(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            target_pdf = root / "a.note.pdf"
            ignored_pdf = root / "b.pdf"
            ignored_txt = root / "c.note.txt"
            target_pdf.write_bytes(b"%PDF-1.4")
            ignored_pdf.write_bytes(b"%PDF-1.4")
            ignored_txt.write_text("x", encoding="utf-8")

            with patch(
                "convert_note_pdf_to_md.pymupdf4llm.to_markdown",
                return_value="# ok",
            ) as mocked:
                summary = NotePdfConverter().convert_directory(root)

            self.assertIsInstance(summary, Summary)
            self.assertEqual(summary.scanned_pdf_files, 1)
            self.assertEqual(summary.succeeded_pdf_files, 1)
            self.assertEqual(summary.failed_pdf_files, 0)
            self.assertTrue((root / "a.note.md").exists())
            self.assertFalse((root / "b.md").exists())
            mocked.assert_called_once()

    def test_convert_pdf_uses_sibling_images_directory(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            nested_dir = root / "folder"
            nested_dir.mkdir()
            target_pdf = nested_dir / "sample.note.pdf"
            target_pdf.write_bytes(b"%PDF-1.4")

            with patch(
                "convert_note_pdf_to_md.pymupdf4llm.to_markdown",
                return_value="![img](images/p1.png)",
            ) as mocked:
                NotePdfConverter().convert_directory(root)

            self.assertTrue((nested_dir / "images").exists())
            kwargs = mocked.call_args.kwargs
            self.assertEqual(kwargs["image_path"], str(nested_dir / "images"))
            self.assertEqual(kwargs["image_format"], "png")
            self.assertEqual(kwargs["dpi"], 150)
            self.assertTrue((nested_dir / "sample.note.md").exists())

    def test_convert_directory_keeps_processing_after_single_pdf_failure(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            first_pdf = root / "bad.note.pdf"
            second_pdf = root / "good.note.pdf"
            first_pdf.write_bytes(b"%PDF-1.4")
            second_pdf.write_bytes(b"%PDF-1.4")

            def fake_to_markdown(pdf_path, **kwargs):
                if pdf_path.endswith("bad.note.pdf"):
                    raise RuntimeError("boom")
                return "# ok"

            with patch(
                "convert_note_pdf_to_md.pymupdf4llm.to_markdown",
                side_effect=fake_to_markdown,
            ):
                summary = NotePdfConverter().convert_directory(root)

            self.assertEqual(summary.scanned_pdf_files, 2)
            self.assertEqual(summary.succeeded_pdf_files, 1)
            self.assertEqual(summary.failed_pdf_files, 1)
            self.assertEqual(len(summary.failures), 1)
            self.assertTrue((root / "good.note.md").exists())
            self.assertFalse((root / "bad.note.md").exists())

    def test_convert_directory_logs_each_pdf_result(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "ok.note.pdf").write_bytes(b"%PDF-1.4")

            output = io.StringIO()
            with patch(
                "convert_note_pdf_to_md.pymupdf4llm.to_markdown",
                return_value="# ok",
            ):
                with redirect_stdout(output):
                    NotePdfConverter().convert_directory(root)

            self.assertIn("成功：", output.getvalue())
            self.assertIn("ok.note.pdf", output.getvalue())
            self.assertIn("ok.note.md", output.getvalue())


class MainFunctionTest(unittest.TestCase):
    def test_validate_input_directory_requires_absolute_path(self):
        with self.assertRaises(ConvertError):
            validate_input_directory("relative/path")

    def test_main_returns_non_zero_when_any_pdf_failed(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "bad.note.pdf").write_bytes(b"%PDF-1.4")

            with patch(
                "convert_note_pdf_to_md.pymupdf4llm.to_markdown",
                side_effect=RuntimeError("boom"),
            ):
                exit_code = main(["-i", str(root)])

            self.assertEqual(exit_code, 1)

    def test_print_summary_outputs_failure_list(self):
        output = io.StringIO()
        summary = Summary(
            scanned_pdf_files=2,
            succeeded_pdf_files=1,
            failed_pdf_files=1,
            failures=[
                ConvertFailure(
                    pdf_file=Path("/tmp/a.note.pdf"),
                    error_message="boom",
                )
            ],
        )

        with redirect_stdout(output):
            print_summary(summary)

        text = output.getvalue()
        self.assertIn("扫描 PDF 文件：2", text)
        self.assertIn("成功转换：1", text)
        self.assertIn("失败数量：1", text)
        self.assertIn("boom", text)


if __name__ == "__main__":
    unittest.main()
