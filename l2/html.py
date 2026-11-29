"""Links from NPC HTML windows.

The server accepts a bypass only if it is present in the last window (the Mobius
scope cache, HtmlUtil): exactly the text after `bypass ` or `bypass -h `. Here we
extract links together with their captions, so logic can choose by meaning, not by position.
"""

from __future__ import annotations

import re
from dataclasses import dataclass

_A = re.compile(r'<a\s[^>]*action\s*=\s*"(bypass|link)\s+(?:-h\s+)?([^"]+)"[^>]*>(.*?)</a>', re.I | re.S)
_BUTTON = re.compile(r'<button\s[^>]*?(?:value\s*=\s*"([^"]*)")?[^>]*action\s*=\s*"(bypass|link)\s+(?:-h\s+)?([^"]+)"',
                     re.I | re.S)
_TAG = re.compile(r"<[^>]+>")


@dataclass
class Link:
    kind: str  # bypass | link
    command: str
    text: str


def links(html: str) -> list[Link]:
    out = [Link(k.lower(), cmd.strip(), _TAG.sub("", text).strip()) for k, cmd, text in _A.findall(html)]
    for value, k, cmd in _BUTTON.findall(html):
        out.append(Link(k.lower(), cmd.strip(), (value or "").strip()))
    return out


def find(html: str, *, command: str | None = None, contains: str | None = None, text: str | None = None) -> Link | None:
    """First link: command — exact match, contains — substring of the command, text — substring of the caption."""
    for ln in links(html):
        if command is not None and ln.command != command:
            continue
        if contains is not None and contains not in ln.command:
            continue
        if text is not None and text.lower() not in ln.text.lower():
            continue
        return ln
    return None


def plain(html: str) -> str:
    return re.sub(r"\s+", " ", _TAG.sub(" ", html)).strip()
