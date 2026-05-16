"""递归将 .note.pdf 转为 Markdown 并提取图片到同级 images 目录。

主要输入：
- 命令行参数 `-i/--input`，要求为绝对路径目录

主要输出：
- 每个 `.note.pdf` 对应一个同目录同名 `.md`
- Markdown 同级 `images/` 目录中的提取图片
- 逐文件日志和最终汇总

使用示例：
- `python convert_note_pdf_to_md.py -i "D:\\YoudaoExport"`
"""

import argparse
import sys
from dataclasses import dataclass, field
from pathlib import Path
from typing import Iterator, List, Optional

try:
    import pymupdf4llm
except ModuleNotFoundError:
    class _MissingPyMuPdf4Llm:
        def to_markdown(self, *args, **kwargs):
            raise ModuleNotFoundError("未安装依赖 pymupdf4llm")

    pymupdf4llm = _MissingPyMuPdf4Llm()


class ConvertError(Exception):
    pass


@dataclass
class ConvertFailure:
    pdf_file: Path
    error_message: str


@dataclass
class Summary:
    scanned_pdf_files: int = 0
    succeeded_pdf_files: int = 0
    failed_pdf_files: int = 0
    failures: List[ConvertFailure] = field(default_factory=list)


class NotePdfConverter:
    def convert_directory(self, input_dir: Path) -> Summary:
        summary = Summary()
        for pdf_file in self._iter_note_pdfs(input_dir):
            summary.scanned_pdf_files += 1
            try:
                markdown_path = self.convert_pdf(pdf_file)
            except ConvertError as exc:
                summary.failed_pdf_files += 1
                summary.failures.append(
                    ConvertFailure(pdf_file=pdf_file, error_message=str(exc))
                )
                print(f"失败：{pdf_file} -> {exc}")
                continue
            summary.succeeded_pdf_files += 1
            print(f"成功：{pdf_file} -> {markdown_path}")
        return summary

    def _iter_note_pdfs(self, input_dir: Path) -> Iterator[Path]:
        for path in input_dir.rglob("*"):
            if path.is_file() and path.name.lower().endswith(".note.pdf"):
                yield path

    def convert_pdf(self, pdf_file: Path) -> Path:
        markdown_path = pdf_file.with_name(pdf_file.name[:-4] + ".md")
        image_dir = markdown_path.parent / "images"
        image_dir.mkdir(parents=True, exist_ok=True)
        try:
            markdown_text = pymupdf4llm.to_markdown(
                str(pdf_file),
                write_images=True,
                image_path=str(image_dir),
                image_format="png",
                dpi=150,
            )
        except Exception as exc:
            raise ConvertError(f"转换失败：{exc}") from exc
        markdown_path.write_text(markdown_text, encoding="utf-8")
        return markdown_path


def build_argument_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="递归将 .note.pdf 转为 Markdown 并提取图片到同级 images 目录"
    )
    parser.add_argument("-i", "--input", required=True, help="输入目录的绝对路径")
    return parser


def validate_input_directory(input_value: str) -> Path:
    input_dir = Path(input_value).expanduser()
    if not input_dir.is_absolute():
        raise ConvertError("参数 -i 必须为绝对路径")
    if not input_dir.exists():
        raise ConvertError(f"输入目录不存在：{input_dir}")
    if not input_dir.is_dir():
        raise ConvertError(f"输入路径不是目录：{input_dir}")
    return input_dir


def print_summary(summary: Summary) -> None:
    print(f"扫描 PDF 文件：{summary.scanned_pdf_files}")
    print(f"成功转换：{summary.succeeded_pdf_files}")
    print(f"失败数量：{summary.failed_pdf_files}")
    if summary.failures:
        print("")
        print("失败清单：")
        for failure in summary.failures:
            print(f"- {failure.pdf_file}: {failure.error_message}")


def main(argv: Optional[List[str]] = None) -> int:
    parser = build_argument_parser()
    args = parser.parse_args(argv)
    try:
        input_dir = validate_input_directory(args.input)
        summary = NotePdfConverter().convert_directory(input_dir)
        print_summary(summary)
        return 0 if summary.failed_pdf_files == 0 else 1
    except ConvertError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
