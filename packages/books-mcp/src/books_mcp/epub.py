import html.entities
import posixpath
import re
import urllib.parse
import xml.etree.ElementTree as ET
import zipfile
from dataclasses import dataclass
from functools import cached_property
from pathlib import Path

BLOCK_TAGS = {
    "p", "h1", "h2", "h3", "h4", "h5", "h6", "li", "blockquote", "pre", "dd", "dt",
    "td", "th", "figcaption", "div", "section", "aside", "tr", "table", "ul", "ol",
}
SKIP_TAGS = {"script", "style", "head"}
XML_ENTITIES = {"amp", "lt", "gt", "quot", "apos"}
XPOINTER = re.compile(r"^/body/DocFragment\[(\d+)\](.*)$")
SEGMENT = re.compile(r"^([A-Za-z0-9_-]+)(?:\[(\d+)\])?$")
POSITION = re.compile(r"^(\d+):(\d+)$")


@dataclass
class Block:
    text: str
    start: int
    end: int


@dataclass
class Fragment:
    index: int
    href: str
    title: str | None
    blocks: list[Block]
    root: ET.Element | None
    order: dict[int, int]

    @property
    def chars(self) -> int:
        return sum(len(b.text) for b in self.blocks)


@dataclass(frozen=True, order=True)
class Position:
    fragment: int
    block: int

    def __str__(self) -> str:
        return f"{self.fragment}:{self.block}"


@dataclass
class Section:
    title: str | None
    start: str
    end: str
    text: str


@dataclass
class Chapter:
    title: str
    start: str
    fragments: int
    chars: int


def _local(tag: object) -> str:
    return tag.rsplit("}", 1)[-1].lower() if isinstance(tag, str) else ""


def _fix_entities(raw: str) -> str:
    def replace(m: re.Match) -> str:
        name = m.group(1)
        if name in XML_ENTITIES or name not in html.entities.name2codepoint:
            return m.group(0)
        return f"&#{html.entities.name2codepoint[name]};"

    return re.sub(r"&([A-Za-z][A-Za-z0-9]*);", replace, raw)


def _body(root: ET.Element) -> ET.Element:
    return next((e for e in root.iter() if _local(e.tag) == "body"), root)


def _blocks(body: ET.Element, order: dict[int, int]) -> list[Block]:
    out: list[Block] = []

    def walk(el: ET.Element) -> None:
        tag = _local(el.tag)
        if tag in SKIP_TAGS:
            return
        descendants = [d for d in el.iter() if d is not el]
        if tag in BLOCK_TAGS and not any(_local(d.tag) in BLOCK_TAGS for d in descendants):
            text = " ".join("".join(el.itertext()).split())
            if text:
                end = max((order[id(d)] for d in descendants), default=order[id(el)])
                out.append(Block(text, order[id(el)], end))
            return
        for child in el:
            walk(child)

    walk(body)
    return out


class Epub:
    def __init__(self, path: Path):
        self.zip = zipfile.ZipFile(path)
        container = ET.fromstring(self.zip.read("META-INF/container.xml"))
        opf_path = next(e for e in container.iter() if _local(e.tag) == "rootfile").get("full-path")
        opf = ET.fromstring(self.zip.read(opf_path))
        base = posixpath.dirname(opf_path)

        manifest: dict[str, tuple[str, str, str]] = {}
        for item in opf.iter():
            if _local(item.tag) == "item":
                href = posixpath.normpath(
                    posixpath.join(base, urllib.parse.unquote(item.get("href", "")))
                )
                manifest[item.get("id")] = (href, item.get("media-type", ""), item.get("properties", ""))

        self.title = next((e.text for e in opf.iter() if _local(e.tag) == "title"), None)
        self.spine = [manifest[i.get("idref")][0] for i in opf.iter() if _local(i.tag) == "itemref"]
        self._manifest = manifest
        self._fragments: dict[int, Fragment] = {}

    @cached_property
    def toc(self) -> dict[str, str]:
        nav = next((h for h, _, p in self._manifest.values() if "nav" in p.split()), None)
        ncx = next((h for h, t, _ in self._manifest.values() if t == "application/x-dtbncx+xml"), None)
        entries: list[tuple[str, str]] = []
        if nav:
            root = ET.fromstring(_fix_entities(self.zip.read(nav).decode("utf-8", "replace")))
            for toc in root.iter():
                if _local(toc.tag) == "nav" and "toc" in (toc.get("{http://www.idpf.org/2007/ops}type") or ""):
                    for a in toc.iter():
                        if _local(a.tag) == "a" and a.get("href"):
                            entries.append((self._resolve(nav, a.get("href")), " ".join("".join(a.itertext()).split())))
        elif ncx:
            root = ET.fromstring(self.zip.read(ncx))
            for point in root.iter():
                if _local(point.tag) == "navpoint":
                    label = next((e.text for e in point.iter() if _local(e.tag) == "text"), "")
                    src = next((e.get("src") for e in point if _local(e.tag) == "content"), None)
                    if src:
                        entries.append((self._resolve(ncx, src), label or ""))
        toc: dict[str, str] = {}
        for href, label in entries:
            toc.setdefault(href, label)
        return toc

    def _resolve(self, relative_to: str, href: str) -> str:
        path = urllib.parse.unquote(href.split("#", 1)[0])
        return posixpath.normpath(posixpath.join(posixpath.dirname(relative_to), path))

    def fragment(self, index: int) -> Fragment:
        if index not in self._fragments:
            href = self.spine[index - 1]
            raw = self.zip.read(href).decode("utf-8", "replace")
            try:
                root = ET.fromstring(_fix_entities(raw))
                order = {id(e): i for i, e in enumerate(root.iter())}
                blocks = _blocks(_body(root), order)
            except ET.ParseError:
                root, order = None, {}
                text = " ".join(re.sub(r"<[^>]+>", " ", raw).split())
                blocks = [Block(text, 0, 0)] if text else []
            self._fragments[index] = Fragment(index, href, self.toc.get(href), blocks, root, order)
        return self._fragments[index]

    def fragments(self) -> list[Fragment]:
        return [self.fragment(i) for i in range(1, len(self.spine) + 1)]

    def title_for(self, index: int) -> str | None:
        for i in range(index, 0, -1):
            title = self.toc.get(self.spine[i - 1])
            if title:
                return title
        return None

    def locate_xpointer(self, xpointer: str) -> Position:
        match = XPOINTER.match(xpointer)
        if not match:
            raise ValueError(f"Not a KOReader xpointer: {xpointer}")
        frag = self.fragment(int(match.group(1)))
        if frag.root is None or not frag.blocks:
            return Position(frag.index, 0)

        el = _body(frag.root)
        segments = [s for s in match.group(2).split("/") if s]
        if segments and segments[0] == "body":
            segments = segments[1:]
        for segment in segments:
            seg = SEGMENT.match(segment)
            if not seg:
                break
            name, nth = seg.group(1).lower(), int(seg.group(2) or 1)
            matches = [c for c in el if _local(c.tag) == name]
            if len(matches) < nth:
                break
            el = matches[nth - 1]

        target = frag.order[id(el)]
        block = next((i for i, b in enumerate(frag.blocks) if b.end >= target), len(frag.blocks) - 1)
        return Position(frag.index, block)

    def locate_percent(self, percent: float) -> Position:
        frags = self.fragments()
        goal = sum(f.chars for f in frags) * max(0.0, min(percent, 100.0)) / 100
        seen = 0
        for frag in frags:
            for i, block in enumerate(frag.blocks):
                seen += len(block.text)
                if seen >= goal:
                    return Position(frag.index, i)
        return Position(len(frags), max(len(frags[-1].blocks) - 1, 0))

    def locate(self, spec: str) -> Position:
        if spec == "start":
            return Position(1, 0)
        if spec.endswith("%"):
            return self.locate_percent(float(spec[:-1]))
        if match := POSITION.match(spec):
            return self.clamp(Position(int(match.group(1)), int(match.group(2))))
        return self.locate_xpointer(spec)

    def chapter_start(self, pos: Position) -> Position:
        for i in range(pos.fragment, 0, -1):
            if self.toc.get(self.spine[i - 1]):
                return Position(i, 0)
        return Position(1, 0)

    def clamp(self, pos: Position) -> Position:
        fragment = max(1, min(pos.fragment, len(self.spine)))
        blocks = len(self.fragment(fragment).blocks)
        return Position(fragment, max(0, min(pos.block, max(blocks - 1, 0))))

    def end(self) -> Position:
        return self.clamp(Position(len(self.spine), 10**9))

    def chapters(self) -> list[Chapter]:
        chapters: list[Chapter] = []
        for frag in self.fragments():
            title = self.toc.get(frag.href)
            if title or not chapters:
                chapters.append(Chapter(title or "Front matter", str(Position(frag.index, 0)), 0, 0))
            chapters[-1].fragments += 1
            chapters[-1].chars += frag.chars
        return chapters

    def read(self, start: Position, end: Position, max_chars: int) -> tuple[list[Section], Position | None]:
        sections: list[Section] = []
        used = 0
        for index in range(start.fragment, end.fragment + 1):
            frag = self.fragment(index)
            lo = start.block if index == start.fragment else 0
            hi = end.block + 1 if index == end.fragment else len(frag.blocks)
            title = self.title_for(index)
            for b in range(lo, hi):
                text = frag.blocks[b].text
                if used and used + len(text) > max_chars:
                    return sections, Position(index, b)
                pos = str(Position(index, b))
                if sections and sections[-1].title == title:
                    sections[-1].text += "\n\n" + text
                    sections[-1].end = pos
                else:
                    sections.append(Section(title, pos, pos, text))
                used += len(text)
        return sections, None
