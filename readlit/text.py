"""Sentence splitting tuned for fiction (dialogue, ellipses, honorifics)."""
from __future__ import annotations

import re
from dataclasses import dataclass

_ABBREV = {"mr", "mrs", "ms", "dr", "st", "jr", "sr", "vs", "etc", "prof", "lt", "sgt", "capt", "no"}
_BOUNDARY = re.compile(r"""([.!?…]+["'”’)\]]*)\s+(?=["'“‘(\[]?[A-Z0-9])""")
MAX_CHARS = 240


@dataclass
class Sentence:
    text: str
    paragraph: int


def _split_long(s: str) -> list[str]:
    if len(s) <= MAX_CHARS:
        return [s]
    parts, buf = [], ""
    for piece in re.split(r"(?<=[,;:—])\s+", s):
        if buf and len(buf) + len(piece) + 1 > MAX_CHARS:
            parts.append(buf)
            buf = piece
        else:
            buf = f"{buf} {piece}".strip()
    if buf:
        parts.append(buf)
    return parts


def split_sentences(paragraph: str) -> list[str]:
    paragraph = re.sub(r"\s+", " ", paragraph).strip()
    if not paragraph:
        return []
    out: list[str] = []
    start = 0
    for m in _BOUNDARY.finditer(paragraph):
        end = m.end(1)
        chunk = paragraph[start:end].strip()
        last_word = chunk.rstrip(".!?…\"'”’)]").rsplit(" ", 1)[-1].lower()
        if last_word in _ABBREV or (len(last_word) == 1 and last_word.isalpha()):
            continue
        out.append(chunk)
        start = m.end()
    tail = paragraph[start:].strip()
    if tail:
        out.append(tail)
    result: list[str] = []
    for s in out:
        result += _split_long(s)
    return result


def to_sentences(paragraphs: list[str]) -> list[Sentence]:
    out = []
    for i, p in enumerate(paragraphs):
        for s in split_sentences(p):
            out.append(Sentence(s, i))
    return out
