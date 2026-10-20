"""把每日复盘 Markdown 切成可检索、可引用的块。

设计取舍：
- 先按二级标题切，保留报告的语义边界；
- 标题内按段落聚合到约 500 字，长段落再按标点切；
- 表格不拆，避免把一行数据切成两半；
- 每个块同时保存原文行号范围（char_start/char_end），引用可以回到原文件。

用法：
    .venv/bin/python -m rag.ingest --rebuild
    .venv/bin/python -m rag.ingest --stats
"""

from __future__ import annotations

import argparse
import json
import re
from pathlib import Path
from typing import Iterable

ROOT = Path(__file__).resolve().parents[1]
DEFAULT_REPORT_DIR = ROOT / "market" / "reports"
DEFAULT_INDEX_PATH = Path(__file__).resolve().parent / "index" / "chunks.jsonl"
DEFAULT_MAX_CHARS = 520
DEFAULT_OVERLAP_CHARS = 60

_HEADING_RE = re.compile(r"(?m)^##[ \t]+(.+?)[ \t]*$")
_DATE_RE = re.compile(r"(20\d{2})[-/年](\d{1,2})[-/月](\d{1,2})")
_TABLE_LINE_RE = re.compile(r"(?m)^\s*\|.*\|\s*$")


def trade_date_from_path(path: Path) -> str:
    """从文件名取交易日；报告命名约定是 YYYY-MM-DD.md。"""
    parts = _DATE_RE.search(path.stem)
    if not parts:
        return path.stem
    year, month, day = parts.groups()
    return f"{int(year):04d}-{int(month):02d}-{int(day):02d}"


def _sections(markdown: str) -> Iterable[tuple[str, int, int]]:
    """返回 (标题, 正文起点, 正文终点)，第一段是标题前的概览。"""
    headings = list(_HEADING_RE.finditer(markdown))
    if not headings:
        yield "概览", 0, len(markdown)
        return

    yield "概览", 0, headings[0].start()
    for index, heading in enumerate(headings):
        end = headings[index + 1].start() if index + 1 < len(headings) else len(markdown)
        yield heading.group(1).strip(), heading.end(), end


def _blocks(content: str, base_offset: int) -> list[tuple[int, int, str]]:
    """按空行切段落；返回原文绝对偏移，便于引用定位。"""
    result: list[tuple[int, int, str]] = []
    position = 0
    for match in re.finditer(r"\n{2,}", content):
        raw = content[position : match.start()]
        stripped = raw.strip()
        if stripped:
            local_start = raw.find(stripped)
            start = base_offset + position + local_start
            result.append((start, start + len(stripped), stripped))
        position = match.end()

    raw = content[position:]
    stripped = raw.strip()
    if stripped:
        local_start = raw.find(stripped)
        start = base_offset + position + local_start
        result.append((start, start + len(stripped), stripped))
    return result


def _is_table(text: str) -> bool:
    return bool(_TABLE_LINE_RE.search(text))


def _split_long_text(text: str, start: int, max_chars: int, overlap: int) -> list[tuple[int, int, str]]:
    """长段落按标点/换行优先切，保留字符偏移；表格不进入这里。"""
    if len(text) <= max_chars:
        return [(start, start + len(text), text)]

    result: list[tuple[int, int, str]] = []
    cursor = 0
    while cursor < len(text):
        end = min(cursor + max_chars, len(text))
        if end < len(text):
            window = text[cursor:end]
            cut = max(window.rfind(p) for p in "。！？；;\n")
            # 切点太靠前会留下很短的块，宁可继续到下一处标点
            if cut >= int(max_chars * 0.55):
                end = cursor + cut + 1
        result.append((start + cursor, start + end, text[cursor:end].strip()))
        if end >= len(text):
            break
        # 只有重叠起点落在句子边界上才回退；否则下一次从头开始，
        # 不能为了“重叠 60 字”把下一块切在半句话中间。
        next_cursor = end
        if overlap > 0:
            tail_start = max(cursor, end - overlap)
            tail = text[tail_start:end]
            cut = max(tail.rfind(p) for p in "。！？；;\n")
            if cut >= 0:
                next_cursor = tail_start + cut + 1
        cursor = max(next_cursor, cursor + 1)
    return [(s, e, t) for s, e, t in result if t]


def split_markdown(markdown: str, path: Path, max_chars: int = DEFAULT_MAX_CHARS,
                   overlap: int = DEFAULT_OVERLAP_CHARS) -> list[dict]:
    """把一份报告切成带来源元数据的块。"""
    trade_date = trade_date_from_path(path)
    source_path = str(path.relative_to(ROOT)) if path.is_relative_to(ROOT) else str(path)
    chunks: list[dict] = []

    for section_index, (heading, section_start, section_end) in enumerate(_sections(markdown)):
        content = markdown[section_start:section_end]
        blocks = _blocks(content, section_start)
        if not blocks:
            continue

        # 一个标题下的内容不长时保持完整，报告里的一节通常就是一个人能读懂的语义单元。
        if len(content.strip()) <= max_chars:
            text = content.strip()
            start = section_start + content.find(text)
            pieces = [(start, start + len(text), text)]
        else:
            pieces: list[tuple[int, int, str]] = []
            current_start: int | None = None
            current_end: int | None = None

            def flush() -> None:
                nonlocal current_start, current_end
                if current_start is not None and current_end is not None:
                    text = markdown[current_start:current_end].strip()
                    if text:
                        pieces.append((current_start, current_end, text))
                current_start = current_end = None

            for block_start, block_end, block_text in blocks:
                if _is_table(block_text):
                    flush()
                    pieces.append((block_start, block_end, block_text))
                    continue

                for piece_start, piece_end, piece_text in _split_long_text(
                    block_text, block_start, max_chars, overlap
                ):
                    candidate_len = piece_end - (
                        current_start if current_start is not None else piece_start
                    )
                    if current_start is not None and candidate_len > max_chars:
                        previous_end = current_end or piece_start
                        flush()
                        # 用上一块尾部做重叠，但只在能落在句子边界时启用，
                        # 避免引用片段从半句话开始。
                        tail_start = max(section_start, previous_end - overlap)
                        tail = markdown[tail_start:previous_end]
                        cut = max(tail.rfind(p) for p in "。！？；;\n")
                        # 只有落在句子边界之后才保留重叠；否则宁可不要重叠，
                        # 也不能让引用片段从半句话开始。
                        tail = tail[cut + 1 :] if cut >= 0 else ""
                        tail_start = previous_end - len(tail)
                        if tail.strip() and (piece_end - tail_start) <= max_chars:
                            current_start = tail_start
                            current_end = previous_end

                    if current_start is None:
                        current_start = piece_start
                    current_end = piece_end
            flush()

        for chunk_index, (start, end, text) in enumerate(pieces):
            if not text:
                continue
            chunks.append(
                {
                    "chunk_id": f"{trade_date}-{section_index:02d}-{chunk_index:02d}",
                    "doc_id": f"{trade_date}:{path.name}",
                    "trade_date": trade_date,
                    "section": heading or "概览",
                    "section_index": section_index,
                    "chunk_index": chunk_index,
                    "text": text,
                    "char_start": start,
                    "char_end": end,
                    "source_path": source_path,
                }
            )
    return chunks


def build_chunks(report_dir: Path | str = DEFAULT_REPORT_DIR,
                 max_chars: int = DEFAULT_MAX_CHARS,
                 overlap: int = DEFAULT_OVERLAP_CHARS) -> list[dict]:
    """扫描目录，按日期排序后切块。"""
    directory = Path(report_dir)
    chunks: list[dict] = []
    for path in sorted(directory.glob("*.md")):
        markdown = path.read_text(encoding="utf-8")
        chunks.extend(split_markdown(markdown, path, max_chars=max_chars, overlap=overlap))
    return chunks


def save_chunks(chunks: list[dict], path: Path | str = DEFAULT_INDEX_PATH) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", encoding="utf-8") as handle:
        for chunk in chunks:
            handle.write(json.dumps(chunk, ensure_ascii=False) + "\n")
    return destination


def load_chunks(path: Path | str = DEFAULT_INDEX_PATH) -> list[dict]:
    source = Path(path)
    if not source.exists():
        return []
    chunks: list[dict] = []
    with source.open(encoding="utf-8") as handle:
        for line in handle:
            line = line.strip()
            if line:
                chunks.append(json.loads(line))
    return chunks


def ensure_index(report_dir: Path | str = DEFAULT_REPORT_DIR,
                 index_path: Path | str = DEFAULT_INDEX_PATH,
                 rebuild: bool = False) -> list[dict]:
    """索引存在就复用；不存在或要求重建时重新切块。"""
    destination = Path(index_path)
    if destination.exists() and not rebuild:
        reports = list(Path(report_dir).glob("*.md"))
        newest_report = max((path.stat().st_mtime for path in reports), default=0)
        # 新报告落盘后自动重建，避免页面一直检索旧索引。
        if newest_report <= destination.stat().st_mtime:
            return load_chunks(destination)
    chunks = build_chunks(report_dir)
    save_chunks(chunks, destination)
    return chunks


def stats(chunks: list[dict]) -> dict:
    dates = sorted({chunk["trade_date"] for chunk in chunks})
    sections = sorted({chunk["section"] for chunk in chunks})
    return {
        "chunks": len(chunks),
        "reports": len(dates),
        "dates": dates,
        "sections": sections,
        "chars": sum(len(chunk["text"]) for chunk in chunks),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="复盘报告切块与索引")
    parser.add_argument("--report-dir", default=str(DEFAULT_REPORT_DIR))
    parser.add_argument("--index", default=str(DEFAULT_INDEX_PATH))
    parser.add_argument("--rebuild", action="store_true", help="忽略已有索引，重新切块")
    parser.add_argument("--stats", action="store_true", help="只打印统计信息")
    args = parser.parse_args()

    chunks = ensure_index(args.report_dir, args.index, rebuild=args.rebuild)
    info = stats(chunks)
    print(json.dumps(info, ensure_ascii=False, indent=2))
    if not args.stats:
        print(f"索引已写入：{args.index}")


if __name__ == "__main__":
    main()
