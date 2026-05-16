import argparse
import hashlib
import os
import re
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional, Tuple
from urllib.parse import unquote, urlparse

import requests


MARKDOWN_IMAGE_PATTERN = re.compile(
    r"!\[(?P<alt>[^\]]*)\]\((?P<url>https://note\.youdao\.com/[^)\s]+)\)"
)
IMAGE_DIR_NAME = "images"
COOKIE_TXT_NAME = "cookie.txt"
CONTENT_TYPE_EXTENSION_MAP = {
    "image/jpeg": ".jpg",
    "image/jpg": ".jpg",
    "image/png": ".png",
    "image/gif": ".gif",
    "image/webp": ".webp",
    "image/bmp": ".bmp",
    "image/svg+xml": ".svg",
}
READ_ENCODINGS = ("utf-8", "utf-8-sig", "gb18030")
MAX_DOWNLOAD_RETRIES = 3
CONTENT_DISPOSITION_FILENAME_STAR_PATTERN = re.compile(
    r"filename\*=(?P<value>[^;]+)", re.IGNORECASE
)
CONTENT_DISPOSITION_FILENAME_PATTERN = re.compile(
    r'filename=(?P<value>"[^"]+"|[^;]+)', re.IGNORECASE
)


class FixerError(Exception):
    pass


@dataclass
class DownloadFailure:
    markdown_file: Path
    image_url: str
    error_message: str


@dataclass
class Summary:
    scanned_markdown_files: int = 0
    matched_markdown_files: int = 0
    downloaded_images: int = 0
    reused_images: int = 0
    replaced_links: int = 0
    failures: List[DownloadFailure] = field(default_factory=list)


class YoudaoSessionFactory:
    def __init__(self, script_dir: Path):
        self.script_dir = script_dir

    def create_session(self) -> requests.Session:
        session = requests.Session()
        session.headers.update(
            {
                "User-Agent": (
                    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
                    "AppleWebKit/537.36 (KHTML, like Gecko) "
                    "Chrome/124.0.0.0 Safari/537.36"
                ),
                "Accept": "*/*",
                "Accept-Encoding": "gzip, deflate, br",
                "Accept-Language": "zh-CN,zh;q=0.9,en;q=0.8",
            }
        )

        cookie_txt_path = self.script_dir / COOKIE_TXT_NAME
        if not cookie_txt_path.exists():
            raise FixerError(
                f"未找到登录文件，请在脚本同级目录放置 {COOKIE_TXT_NAME}"
            )

        self._load_cookie_txt(session, cookie_txt_path)
        return session

    def _load_cookie_txt(self, session: requests.Session, cookie_txt_path: Path) -> None:
        cookie_text = cookie_txt_path.read_text(encoding="utf-8").strip()
        if not cookie_text:
            raise FixerError(f"{COOKIE_TXT_NAME} 为空")

        loaded = 0
        for chunk in cookie_text.split(";"):
            chunk = chunk.strip()
            if not chunk or "=" not in chunk:
                continue
            name, value = chunk.split("=", 1)
            name = name.strip()
            value = value.strip()
            if not name:
                continue
            session.cookies.set(
                name=name,
                value=value,
                domain=".note.youdao.com",
                path="/",
            )
            loaded += 1

        if loaded == 0:
            raise FixerError(f"{COOKIE_TXT_NAME} 中没有可用的 Cookie")


class MarkdownImageFixer:
    def __init__(self, session: requests.Session, input_dir: Optional[Path] = None):
        self.session = session
        self.input_dir = input_dir
        self.directory_url_cache: Dict[Path, Dict[str, str]] = {}

    def fix_directory(self, input_dir: Path) -> Summary:
        summary = Summary()

        for markdown_file in self._iter_markdown_files(input_dir):
            summary.scanned_markdown_files += 1
            try:
                self._fix_markdown_file(markdown_file, summary)
            except FixerError as exc:
                summary.failures.append(
                    DownloadFailure(
                        markdown_file=markdown_file,
                        image_url="",
                        error_message=str(exc),
                    )
                )

        return summary

    def _iter_markdown_files(self, input_dir: Path):
        for path in input_dir.rglob("*"):
            if path.is_file() and path.suffix.lower() == ".md":
                yield path

    def _fix_markdown_file(self, markdown_file: Path, summary: Summary) -> None:
        content, encoding = self._read_text(markdown_file)
        matches = list(MARKDOWN_IMAGE_PATTERN.finditer(content))
        if not matches:
            return

        summary.matched_markdown_files += 1
        images_dir = markdown_file.parent / IMAGE_DIR_NAME
        url_mapping: Dict[str, str] = {}
        file_changed = False

        for match in matches:
            image_url = match.group("url")
            local_relative_path, reused_existing = self._ensure_local_image(
                markdown_file=markdown_file,
                images_dir=images_dir,
                image_url=image_url,
            )
            if not local_relative_path:
                summary.failures.append(
                    DownloadFailure(
                        markdown_file=markdown_file,
                        image_url=image_url,
                        error_message="下载失败，已保留原始链接",
                    )
                )
                continue

            url_mapping[image_url] = local_relative_path
            if reused_existing:
                summary.reused_images += 1
            else:
                summary.downloaded_images += 1

        if not url_mapping:
            return

        def replace_match(match_obj: re.Match) -> str:
            url = match_obj.group("url")
            new_url = url_mapping.get(url)
            if not new_url:
                return match_obj.group(0)
            nonlocal file_changed
            file_changed = True
            summary.replaced_links += 1
            return match_obj.group(0).replace(url, new_url)

        new_content = MARKDOWN_IMAGE_PATTERN.sub(replace_match, content)
        if file_changed and new_content != content:
            markdown_file.write_text(new_content, encoding=encoding)

    def _ensure_local_image(
        self, markdown_file: Path, images_dir: Path, image_url: str
    ) -> Tuple[Optional[str], bool]:
        dir_cache = self.directory_url_cache.setdefault(markdown_file.parent, {})
        if image_url in dir_cache:
            markdown_relative_path = dir_cache[image_url]
            log_relative_path = self._get_log_relative_path(
                markdown_file.parent / markdown_relative_path
            )
            self._log_image_action("复用图片", image_url, log_relative_path)
            return markdown_relative_path, True

        downloaded_path, reused_existing = self._download_image(images_dir, image_url)
        if not downloaded_path:
            return None, False

        markdown_relative_path = os.path.relpath(
            downloaded_path, markdown_file.parent
        ).replace("\\", "/")
        log_relative_path = self._get_log_relative_path(downloaded_path)
        dir_cache[image_url] = markdown_relative_path
        action = "复用图片" if reused_existing else "下载图片"
        self._log_image_action(action, image_url, log_relative_path)
        return markdown_relative_path, reused_existing

    def _get_log_relative_path(self, downloaded_path: Path) -> str:
        if not self.input_dir:
            return str(downloaded_path).replace("\\", "/")
        return os.path.relpath(downloaded_path, self.input_dir).replace(
            "\\", "/"
        )

    def _download_image(
        self, images_dir: Path, image_url: str
    ) -> Tuple[Optional[Path], bool]:
        response = None
        content_type = ""
        for attempt in range(1, MAX_DOWNLOAD_RETRIES + 1):
            try:
                response = self.session.get(image_url, timeout=30)
            except requests.RequestException:
                response = None
            if response is not None:
                content_type = (
                    response.headers.get("Content-Type", "").split(";")[0].strip()
                )
                if self._is_valid_image_response(response, content_type):
                    break
            if attempt < MAX_DOWNLOAD_RETRIES:
                print(
                    f"下载重试：第 {attempt + 1} 次 {image_url}"
                )
        else:
            return None, False

        images_dir.mkdir(exist_ok=True)
        file_name = self._build_image_name(image_url, response, content_type)
        local_path = images_dir / file_name
        if local_path.exists():
            return local_path, True

        local_path.write_bytes(response.content)
        return local_path, False

    def _is_valid_image_response(
        self, response: requests.Response, content_type: str
    ) -> bool:
        if response.status_code != 200:
            return False
        if content_type.startswith("text/") or content_type.endswith("json"):
            return False
        if not response.content:
            return False
        return True

    def _build_image_name(
        self, image_url: str, response: requests.Response, content_type: str
    ) -> str:
        extension = self._get_extension_from_content_type(content_type)
        path_name = Path(urlparse(image_url).path).name
        base_name = path_name or "image"

        if extension:
            if base_name.lower().endswith(extension):
                return base_name
            return f"{base_name}{extension}"

        content_disposition = response.headers.get("Content-Disposition", "")
        filename = self._extract_filename_from_content_disposition(content_disposition)
        if filename:
            filename = self._ensure_filename_extension(filename, ".jpg")
            file_hash = hashlib.md5(image_url.encode("utf-8")).hexdigest()
            return f"{file_hash}{filename}"

        if base_name.lower().endswith(".jpg"):
            return base_name
        return f"{base_name}.jpg"

    def _get_extension_from_content_type(self, content_type: str) -> Optional[str]:
        return CONTENT_TYPE_EXTENSION_MAP.get(content_type.lower())

    def _extract_filename_from_content_disposition(
        self, content_disposition: str
    ) -> str:
        if not content_disposition:
            return ""

        filename = self._parse_content_disposition_filename(content_disposition)
        if not filename:
            return ""

        filename = self._repair_mojibake_filename(filename)
        filename = Path(filename).name
        filename = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", filename)
        return filename

    def _ensure_filename_extension(self, filename: str, extension: str) -> str:
        if Path(filename).suffix:
            return filename
        return f"{filename}{extension}"

    def _parse_content_disposition_filename(self, content_disposition: str) -> str:
        filename_star_match = CONTENT_DISPOSITION_FILENAME_STAR_PATTERN.search(
            content_disposition
        )
        if filename_star_match:
            value = filename_star_match.group("value").strip().strip('"')
            if "''" in value:
                _, encoded_filename = value.split("''", 1)
                return unquote(encoded_filename)
            return unquote(value)

        filename_match = CONTENT_DISPOSITION_FILENAME_PATTERN.search(
            content_disposition
        )
        if not filename_match:
            return ""

        return unquote(filename_match.group("value").strip().strip('"'))

    def _repair_mojibake_filename(self, filename: str) -> str:
        try:
            repaired = filename.encode("latin-1").decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            return filename
        return repaired

    def _read_text(self, file_path: Path) -> Tuple[str, str]:
        last_error = None
        for encoding in READ_ENCODINGS:
            try:
                return file_path.read_text(encoding=encoding), encoding
            except UnicodeDecodeError as exc:
                last_error = exc
        raise FixerError(f"读取文件失败：{file_path}，{last_error}")

    def _log_image_action(self, action: str, image_url: str, relative_path: str) -> None:
        print(f"{action}：{image_url} -> {relative_path}")


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="将有道云官方导出的 Markdown 在线图片链接下载到本地 images 目录"
    )
    parser.add_argument(
        "-i",
        "--input",
        required=True,
        help="有道云官方导出目录的绝对路径",
    )
    return parser


def validate_input_directory(input_value: str) -> Path:
    input_dir = Path(input_value).expanduser()
    if not input_dir.is_absolute():
        raise FixerError("参数 -i 必须为绝对路径")
    if not input_dir.exists():
        raise FixerError(f"输入目录不存在：{input_dir}")
    if not input_dir.is_dir():
        raise FixerError(f"输入路径不是目录：{input_dir}")
    return input_dir


def print_summary(summary: Summary) -> None:
    print(f"扫描 Markdown 文件：{summary.scanned_markdown_files}")
    print(f"命中含有在线图片的 Markdown 文件：{summary.matched_markdown_files}")
    print(f"新下载图片：{summary.downloaded_images}")
    print(f"复用已有图片：{summary.reused_images}")
    print(f"替换链接数量：{summary.replaced_links}")
    print(f"失败数量：{len(summary.failures)}")
    if summary.failures:
        print("")
        print("失败清单：")
        for failure in summary.failures:
            print(
                f"- {failure.markdown_file}: {failure.image_url} -> {failure.error_message}"
            )


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)

    try:
        input_dir = validate_input_directory(args.input)
        script_dir = Path(__file__).resolve().parent
        session = YoudaoSessionFactory(script_dir).create_session()
        summary = MarkdownImageFixer(session, input_dir=input_dir).fix_directory(
            input_dir
        )
        print_summary(summary)
        return 0 if not summary.failures else 1
    except FixerError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
