import base64
import json
import os
import urllib.error
import urllib.parse
import urllib.request
import xml.etree.ElementTree as ET
from dataclasses import dataclass
from pathlib import Path

ATOM = "{http://www.w3.org/2005/Atom}"


class CwaError(Exception):
    pass


@dataclass
class BookEntry:
    id: int
    title: str
    author: str
    epub_url: str | None
    description: str


@dataclass
class Progress:
    percentage: float
    xpointer: str
    device: str
    timestamp: int


class CwaClient:
    def __init__(self, base_url: str, username: str, password: str, timeout: float = 60):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        token = base64.b64encode(f"{username}:{password}".encode()).decode()
        self.headers = {"Authorization": f"Basic {token}", "User-Agent": "bookcards"}

    @classmethod
    def from_env(cls) -> "CwaClient":
        missing = [k for k in ("CWA_USERNAME", "CWA_PASSWORD") if not os.environ.get(k)]
        if missing:
            raise CwaError(f"Missing env vars: {', '.join(missing)}")
        return cls(
            os.environ.get("CWA_URL", "https://lib.kwkaiser.io"),
            os.environ["CWA_USERNAME"],
            os.environ["CWA_PASSWORD"],
        )

    def _get(self, path: str, accept: str = "*/*") -> bytes:
        request = urllib.request.Request(
            self.base_url + path, headers={**self.headers, "Accept": accept}
        )
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                return response.read()
        except urllib.error.HTTPError as e:
            raise CwaError(f"GET {path} returned HTTP {e.code}") from e
        except urllib.error.URLError as e:
            raise CwaError(f"Could not reach {self.base_url}: {e}") from e

    def search(self, query: str) -> list[BookEntry]:
        feed = ET.fromstring(
            self._get(f"/opds/search/{urllib.parse.quote(query)}", "application/atom+xml")
        )
        return [_parse_entry(e) for e in feed.iter(f"{ATOM}entry")]

    def describe(self, book_id: int, title: str) -> str:
        return next((e.description for e in self.search(title) if e.id == book_id), "")

    def download_epub(self, book_id: int, dest: Path) -> Path:
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(self._get(f"/opds/download/{book_id}/epub/"))
        return dest

    def progress(self, document: str) -> Progress | None:
        data = json.loads(
            self._get(f"/kosync/syncs/progress/{document}", "application/vnd.koreader.v1+json")
        )
        if "percentage" not in data:
            return None
        return Progress(
            percentage=float(data["percentage"]) * 100,
            xpointer=data["progress"],
            device=data.get("device", ""),
            timestamp=int(data.get("timestamp", 0)),
        )


def _parse_entry(entry: ET.Element) -> BookEntry:
    epub_url = None
    book_id = None
    for link in entry.iter(f"{ATOM}link"):
        href = link.get("href", "")
        if "/opds/download/" in href:
            book_id = int(href.split("/opds/download/")[1].split("/")[0])
            if "/epub" in href.lower():
                epub_url = href
    author = entry.findtext(f"{ATOM}author/{ATOM}name", default="")
    summary = entry.findtext(f"{ATOM}summary") or entry.findtext(f"{ATOM}content") or ""
    return BookEntry(
        id=book_id or -1,
        title=entry.findtext(f"{ATOM}title", default=""),
        author=author,
        epub_url=epub_url,
        description=" ".join(summary.split()),
    )
