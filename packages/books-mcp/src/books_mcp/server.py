import functools
import os
from collections.abc import Callable
from dataclasses import asdict
from pathlib import Path

from dotenv import find_dotenv, load_dotenv
from mcp.server.mcpserver import MCPServer
from mcp.server.mcpserver.exceptions import ToolError

from .cwa import CwaClient, CwaError
from .epub import Epub, Position
from .koreader import partial_md5

CACHE_DIR = Path(os.environ.get("XDG_CACHE_HOME", Path.home() / ".cache")) / "books-mcp"

mcp = MCPServer(
    "books",
    instructions=(
        "Reads books from the Calibre Web Automated library and the reader's KOReader progress. "
        "Positions are 'fragment:block' strings (fragment = 1-based spine item, block = 0-based "
        "paragraph within it). Anywhere a position is accepted you may also pass 'start', 'end', "
        "'progress' (the reader's current position), a percentage like '24%', or a KOReader xpointer. "
        "read_text returns at most max_chars; when 'next' is set, call again with start=next to continue."
    ),
)

_books: dict[int, Epub] = {}


def _tool[F: Callable](fn: F) -> F:
    @functools.wraps(fn)
    def wrapper(*args, **kwargs):
        try:
            return fn(*args, **kwargs)
        except (CwaError, ValueError) as e:
            raise ToolError(str(e)) from e

    return mcp.tool()(wrapper)

_client: CwaClient | None = None


def _cwa() -> CwaClient:
    global _client
    if _client is None:
        _client = CwaClient.from_env()
    return _client


def _path(book_id: int) -> Path:
    return CACHE_DIR / f"{book_id}.epub"


def _book(book_id: int, refresh: bool = False) -> Epub:
    path = _path(book_id)
    if refresh or not path.exists():
        _cwa().download_epub(book_id, path)
        _books.pop(book_id, None)
    if book_id not in _books:
        _books[book_id] = Epub(path)
    return _books[book_id]


def _progress(book_id: int, document: str | None) -> dict:
    book = _book(book_id)
    document = document or partial_md5(_path(book_id))
    progress = _cwa().progress(document)
    if progress is None:
        raise ValueError(
            f"No KOReader progress for document {document}. CWA may have embedded metadata on "
            "download, so this file's checksum can differ from the device's; pass document explicitly."
        )
    pos = book.locate_xpointer(progress.xpointer)
    return {
        "percentage": round(progress.percentage, 2),
        "position": str(pos),
        "chapter": book.title_for(pos.fragment),
        "xpointer": progress.xpointer,
        "device": progress.device,
        "timestamp": progress.timestamp,
        "document": document,
    }


def _locate(book_id: int, spec: str, document: str | None) -> Position:
    book = _book(book_id)
    if spec == "end":
        return book.end()
    if spec == "progress":
        return book.locate(_progress(book_id, document)["position"])
    return book.locate(spec)


@_tool
def search_books(query: str) -> list[dict]:
    """Search the library by title or author. Returns book ids for the other tools."""
    return [asdict(e) for e in _cwa().search(query)]


@_tool
def get_book(book_id: int, refresh: bool = False) -> dict:
    """Download (and cache) a book's epub and return its title, library description (may be truncated) and chapter list with start positions and sizes."""
    book = _book(book_id, refresh)
    chapters = book.chapters()
    return {
        "book_id": book_id,
        "title": book.title,
        "description": _cwa().describe(book_id, book.title or ""),
        "fragments": len(book.spine),
        "total_chars": sum(c.chars for c in chapters),
        "chapters": [asdict(c) for c in chapters],
    }


@_tool
def get_progress(book_id: int, document: str | None = None) -> dict:
    """Get the reader's current KOReader position in a book: percentage, position and chapter."""
    return _progress(book_id, document)


@_tool
def read_text(
    book_id: int,
    start: str,
    end: str = "progress",
    max_chars: int = 40_000,
    document: str | None = None,
) -> dict:
    """Read the book's text from start to end (inclusive), grouped by chapter, up to max_chars."""
    book = _book(book_id)
    lo = _locate(book_id, start, document)
    hi = _locate(book_id, end, document)
    if lo > hi:
        raise ValueError(f"start {lo} is after end {hi}")
    sections, next_pos = book.read(lo, hi, max_chars)
    return {
        "start": str(lo),
        "end": str(hi),
        "next": str(next_pos) if next_pos else None,
        "sections": [asdict(s) for s in sections],
    }


def main() -> None:
    load_dotenv(find_dotenv(usecwd=True))
    mcp.run()
