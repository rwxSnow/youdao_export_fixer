import io
import hashlib
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest.mock import Mock, patch

import requests

from fix_youdao_export_images import MarkdownImageFixer, YoudaoSessionFactory, main


class FakeResponse:
    def __init__(
        self,
        status_code=200,
        content=b"",
        content_type="image/png",
        extra_headers=None,
    ):
        self.status_code = status_code
        self.content = content
        self.headers = {"Content-Type": content_type}
        if extra_headers:
            self.headers.update(extra_headers)


class YoudaoSessionFactoryTest(unittest.TestCase):
    def test_load_cookie_txt(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            (root / "cookie.txt").write_text(
                "YNOTE_CSTK=abc; YNOTE_SESS=def", encoding="utf-8"
            )

            session = YoudaoSessionFactory(root).create_session()

            self.assertEqual(session.cookies.get("YNOTE_CSTK"), "abc")
            self.assertEqual(session.cookies.get("YNOTE_SESS"), "def")


class MainFunctionTest(unittest.TestCase):
    def test_main_returns_non_zero_when_any_download_failed(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_file = root / "a.md"
            image_url = "https://note.youdao.com/yws/res/1000/FAIL"
            markdown_file.write_text(f"![image]({image_url})", encoding="utf-8")

            cookie_txt = Path(__file__).resolve().parent.parent / "cookie.txt"
            cookie_txt.write_text("YNOTE_CSTK=abc", encoding="utf-8")
            try:
                with patch.object(
                    requests.Session,
                    "get",
                    Mock(
                        side_effect=[
                            FakeResponse(status_code=500, content=b""),
                            FakeResponse(status_code=500, content=b""),
                            FakeResponse(status_code=500, content=b""),
                        ]
                    ),
                ):
                    exit_code = main(["-i", str(root)])
            finally:
                cookie_txt.unlink(missing_ok=True)

            self.assertEqual(exit_code, 1)


class MarkdownImageFixerTest(unittest.TestCase):
    def test_repair_mojibake_filename_from_content_disposition(self):
        fixer = MarkdownImageFixer(requests.Session())
        filename = fixer._extract_filename_from_content_disposition(
            'attachment; filename="æ\x9cªå\x91½å\x90\x8dæ\x96\x87ä»¶.jpg"'
        )
        self.assertEqual(filename, "未命名文件.jpg")

    def test_parse_rfc5987_filename_star(self):
        fixer = MarkdownImageFixer(requests.Session())
        filename = fixer._extract_filename_from_content_disposition(
            "attachment; filename*=UTF-8''%E6%9C%AA%E5%91%BD%E5%90%8D%E6%96%87%E4%BB%B6.jpg"
        )
        self.assertEqual(filename, "未命名文件.jpg")

    def test_fix_markdown_file_and_reuse_same_directory_image(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            note_dir = root / "notes"
            note_dir.mkdir()
            first_md = note_dir / "a.md"
            second_md = note_dir / "b.md"
            image_url = "https://note.youdao.com/yws/res/1000/ABCDEF"
            first_md.write_text(f"![image]({image_url})", encoding="utf-8")
            second_md.write_text(f"![second]({image_url})", encoding="utf-8")

            session = requests.Session()
            session.get = Mock(
                return_value=FakeResponse(content=b"fake-image", content_type="image/png")
            )

            summary = MarkdownImageFixer(session).fix_directory(root)

            self.assertEqual(summary.scanned_markdown_files, 2)
            self.assertEqual(summary.matched_markdown_files, 2)
            self.assertEqual(summary.downloaded_images, 1)
            self.assertEqual(summary.reused_images, 1)
            self.assertEqual(summary.replaced_links, 2)
            self.assertIn("![image](images/ABCDEF.png)", first_md.read_text("utf-8"))
            self.assertIn("![second](images/ABCDEF.png)", second_md.read_text("utf-8"))
            self.assertTrue((note_dir / "images" / "ABCDEF.png").exists())

    def test_keep_remote_link_when_download_failed(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_file = root / "a.md"
            image_url = "https://note.youdao.com/yws/res/1000/ABCDEF"
            markdown_file.write_text(f"![image]({image_url})", encoding="utf-8")

            session = requests.Session()
            session.get = Mock(
                side_effect=[
                    FakeResponse(status_code=500, content=b""),
                    FakeResponse(status_code=500, content=b""),
                    FakeResponse(status_code=500, content=b""),
                ]
            )

            summary = MarkdownImageFixer(session).fix_directory(root)

            self.assertEqual(summary.downloaded_images, 0)
            self.assertEqual(summary.replaced_links, 0)
            self.assertEqual(len(summary.failures), 1)
            self.assertEqual(session.get.call_count, 3)
            self.assertIn(image_url, markdown_file.read_text("utf-8"))

    def test_use_content_disposition_filename_with_hash_prefix(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_file = root / "a.md"
            image_url = "https://note.youdao.com/yws/res/1000/ABCDEF"
            markdown_file.write_text(f"![image]({image_url})", encoding="utf-8")

            session = requests.Session()
            session.get = Mock(
                return_value=FakeResponse(
                    content=b"fake-image",
                    content_type="image/png",
                    extra_headers={
                        "Content-Disposition": 'attachment; filename="clipboard.png"'
                    },
                )
            )

            summary = MarkdownImageFixer(session).fix_directory(root)

            self.assertEqual(summary.downloaded_images, 1)
            self.assertIn(
                "![image](images/ABCDEF.png)",
                markdown_file.read_text("utf-8"),
            )
            self.assertTrue((root / "images" / "ABCDEF.png").exists())

    def test_add_extension_from_content_type_when_filename_has_no_suffix(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_file = root / "a.md"
            image_url = "https://note.youdao.com/yws/res/1000/NOEXT"
            markdown_file.write_text(f"![image]({image_url})", encoding="utf-8")

            session = requests.Session()
            session.get = Mock(
                return_value=FakeResponse(
                    content=b"fake-image",
                    content_type="image/png",
                    extra_headers={
                        "Content-Disposition": 'attachment; filename="clipboard"'
                    },
                )
            )

            MarkdownImageFixer(session).fix_directory(root)

            self.assertIn(
                "![image](images/NOEXT.png)",
                markdown_file.read_text("utf-8"),
            )
            self.assertTrue((root / "images" / "NOEXT.png").exists())

    def test_fallback_to_jpg_when_content_type_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_file = root / "a.md"
            image_url = "https://note.youdao.com/yws/res/1000/UNKNOWN"
            markdown_file.write_text(f"![image]({image_url})", encoding="utf-8")

            session = requests.Session()
            session.get = Mock(
                return_value=FakeResponse(
                    content=b"fake-image",
                    content_type="application/octet-stream",
                )
            )

            MarkdownImageFixer(session).fix_directory(root)

            self.assertIn(
                "![image](images/UNKNOWN.jpg)",
                markdown_file.read_text("utf-8"),
            )
            self.assertTrue((root / "images" / "UNKNOWN.jpg").exists())

    def test_use_content_disposition_when_content_type_is_unknown(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            markdown_file = root / "a.md"
            image_url = "https://note.youdao.com/yws/res/1000/CDONLY"
            markdown_file.write_text(f"![image]({image_url})", encoding="utf-8")

            session = requests.Session()
            session.get = Mock(
                return_value=FakeResponse(
                    content=b"fake-image",
                    content_type="application/octet-stream",
                    extra_headers={
                        "Content-Disposition": 'attachment; filename="clipboard.png"'
                    },
                )
            )

            MarkdownImageFixer(session).fix_directory(root)
            expected_name = (
                f"{hashlib.md5(image_url.encode('utf-8')).hexdigest()}clipboard.png"
            )

            self.assertIn(
                f"![image](images/{expected_name})",
                markdown_file.read_text("utf-8"),
            )
            self.assertTrue((root / "images" / expected_name).exists())

    def test_log_path_is_relative_to_input_directory(self):
        with tempfile.TemporaryDirectory() as tmp_dir:
            root = Path(tmp_dir)
            note_dir = root / "folder1"
            note_dir.mkdir()
            markdown_file = note_dir / "a.md"
            image_url = "https://note.youdao.com/yws/res/1000/LOGPATH"
            markdown_file.write_text(f"![image]({image_url})", encoding="utf-8")

            session = requests.Session()
            session.get = Mock(
                return_value=FakeResponse(content=b"fake-image", content_type="image/png")
            )

            output = io.StringIO()
            with redirect_stdout(output):
                MarkdownImageFixer(session, input_dir=root).fix_directory(root)

            self.assertIn(
                f"下载图片：{image_url} -> folder1/images/LOGPATH.png",
                output.getvalue(),
            )
            self.assertIn(
                "![image](images/LOGPATH.png)",
                markdown_file.read_text("utf-8"),
            )


if __name__ == "__main__":
    unittest.main()
