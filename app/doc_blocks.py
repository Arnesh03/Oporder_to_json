"""Segment an Op Order into numbered, addressable paragraphs.

Everything downstream of this module refers to a paragraph by its block id, so the id is the
unit of provenance: a value in the record points at the block it was read from, and a block
knows which table cells it produced. Nothing else in the pipeline needs to know how a .docx
stores an outline.

A block carries its heading path rather than a nesting depth, because the tables are selected
by where a paragraph sits in the order — "EXECUTION > A Company > Tasks" feeds Tasking, the
identical sentence under "Grouping" feeds Grouping. The path is reconstructed from the Word
outline: `Heading` is a top-level section, `Heading2` a subsection, and a bold list paragraph
that reads "Grouping." or "Tasks." is a label inside a unit's block.
"""
from __future__ import annotations

import re
import zipfile
from pathlib import Path
from typing import Any

# A bold list paragraph whose text is one of these introduces the rest of a unit's block.
_LABELS = ("grouping", "tasks", "task", "mission", "general")

_P_RE = re.compile(r"<w:p[ >].*?</w:p>", re.S)
_T_RE = re.compile(r"<w:t[^>]*>(.*?)</w:t>", re.S)
_TAG_RE = re.compile(r"<[^>]+>")
_STYLE_RE = re.compile(r'<w:pStyle w:val="([^"]+)"')
_NUMID_RE = re.compile(r'<w:numId w:val="([^"]+)"')


def _unescape(s: str) -> str:
    return (s.replace("&amp;", "&").replace("&lt;", "<").replace("&gt;", ">")
             .replace("&quot;", '"').replace("&apos;", "'"))


def _paragraphs(path: Path) -> list[dict]:
    """(text, style, numId, bold) per non-empty paragraph of a .docx, in document order."""
    with zipfile.ZipFile(path) as z:
        xml = z.read("word/document.xml").decode("utf-8", errors="ignore")
    out = []
    for raw in _P_RE.findall(xml):
        text = _unescape(_TAG_RE.sub("", "".join(_T_RE.findall(raw)))).strip()
        text = " ".join(text.split())
        if not text:
            continue
        style = (_STYLE_RE.search(raw) or [None, ""])[1] if _STYLE_RE.search(raw) else ""
        num = _NUMID_RE.search(raw)
        out.append({
            "text": text,
            "style": style,
            "num": num.group(1) if num else "",
            "bold": "<w:b/>" in raw or "<w:b " in raw,
        })
    return out


def _lines_from_text(text: str) -> list[dict]:
    """The same shape from a .txt order, one paragraph per non-empty line."""
    return [{"text": " ".join(line.split()), "style": "", "num": "", "bold": False}
            for line in text.splitlines() if line.strip()]


# ── orders that number their outline instead of styling it ────
#
# The five-paragraph order is written "1. Situation", "a. Enemy Forces.", with the sub-paragraph's
# label and its first sentence in one paragraph. Word records no outline for any of it, so the
# structure has to be read from the numbering, which is as reliable here as pStyle is in OO33.

_NUM_SECTION = re.compile(r"^(\d+)\s*[.)]\s+(.{2,60})$")
_LETTER_SUB = re.compile(r"^\(?([a-z])\)?\s*[.)]\s+(.+)$")
_SECTION_WORDS = re.compile(
    r"^(?:situation|mission|execution|service\s+support|sustainment|administration"
    r"|command\s+and\s+(?:signal|electronics)|command|signal|terrain|coordinating)", re.I)
_UNIT_LINE = re.compile(
    r"^((?:\d+\s+)?(?:[A-Z][\w'’-]*\s+)*?"
    r"(?:Company|Coy|Platoon|Pl|Battalion|Bn|Troop|Section|Battery|Bty|Squadron|Sqn)"
    r"(?:\s*\([^)]*\))?)\s*[.:]\s*$")


def _outline(paras: list[dict]) -> list[dict]:
    """Decide each paragraph's outline role from its numbering, then from its Word style.

    Numbering is checked first because it is the more reliable of the two: the five-paragraph
    orders in this corpus style their section headings Heading3 and their title Heading2, so
    reading depth from the style name alone makes the title a section and the sections
    subsections. "1. Situation" is unambiguous whatever style it carries.

    A sub-paragraph that carries text after its label stays a body paragraph — the text is data —
    but its label is recorded, so routing sees which sub-paragraph it belongs to.
    """
    out: list[dict] = []
    for par in paras:
        text, style = par["text"], str(par.get("style") or "")
        par = dict(par, heading="")
        m = _NUM_SECTION.match(text)
        if m and _SECTION_WORDS.match(m.group(2)):
            out.append({**par, "style": "Heading", "heading": m.group(2).strip(" .")})
            continue
        m = _LETTER_SUB.match(text)
        if m:
            name, _, tail = m.group(2).partition(".")
            if len(name.split()) <= 7 and name[:1].isupper():
                out.append({**par, "heading": name.strip(),
                            "style": "Heading2" if not tail.strip() else "Heading2Body"})
                continue
        m = _UNIT_LINE.match(text)
        if m:
            out.append({**par, "style": "Heading2", "heading": " ".join(m.group(1).split())})
            continue
        if style in ("Heading", "Heading1", "Title"):
            out.append({**par, "style": "Heading"})
        elif style.startswith("Heading"):
            out.append({**par, "style": "Heading2"})
        else:
            out.append({**par, "style": ""})
    return out


def _label_of(text: str) -> str:
    """'Grouping.' and 'Tasks.' head the two halves of a unit's block; 'Grouping. Orders later.'
    is both the label and its only content."""
    head = re.split(r"[.:]", text, 1)[0].strip().lower()
    return head if head in _LABELS else ""


def segment(source: str | Path) -> list[dict[str, Any]]:
    """Blocks in document order.

    Each block is {id, idx, text, kind, section, subsection, label, path}:
      kind       section | subsection | label | body
      section    the enclosing ALL-CAPS heading (SITUATION, EXECUTION, ...)
      subsection the enclosing Heading2 (Enemy, Own, General, A Company, ...)
      label      Grouping / Tasks, where the order uses one inside a unit's block
    """
    p = Path(source)
    paras = _paragraphs(p) if p.suffix.lower() == ".docx" and p.exists() else _lines_from_text(
        p.read_text(encoding="utf-8", errors="ignore") if p.exists() else str(source))
    paras = _outline(paras)

    blocks: list[dict[str, Any]] = []
    section = subsection = label = ""
    for i, par in enumerate(paras):
        text, style = par["text"], par["style"]
        name = par.get("heading") or text
        if style == "Heading":
            section, subsection, label, kind = name, "", "", "section"
        elif style == "Heading2":
            subsection, label, kind = name, "", "subsection"
        elif style == "Heading2Body":
            # the label and its first sentence share a paragraph: a new sub-paragraph, and data
            subsection, label, kind = name, "", "body"
        else:
            lbl = _label_of(text) if par["bold"] else ""
            if lbl:
                label, kind = lbl, "label"
            else:
                kind = "body"
        if kind == "section" and not section:
            section = name
        path = " › ".join(x for x in (section, subsection, label.title() if label else "") if x)
        blocks.append({
            "id": f"p{i:03d}", "idx": i, "text": text, "kind": kind,
            "section": section, "subsection": subsection, "label": label,
            "path": path or "(front matter)", "num": par["num"],
        })
    return blocks


def body_blocks(blocks: list[dict]) -> list[dict]:
    """Blocks that can carry data. A heading names a part of the order; it is not data itself,
    except where the order puts the label and its content in one paragraph ('Grouping. Orders
    later.'), which `segment` keeps as the block's full text."""
    out = []
    for b in blocks:
        if b["kind"] == "body":
            out.append(b)
        elif b["kind"] == "label" and len(b["text"].split()) > 2:
            out.append(b)
    return out


def groups(blocks: list[dict]) -> list[dict]:
    """Consecutive body blocks sharing one heading path, as one extraction unit.

    A unit's Tasks list is read in one call rather than one call per bullet: the bullets are
    siblings and the model needs them together to number the rows, and a short section is still
    a short prompt. Provenance stays per paragraph because each field is matched back to the
    paragraph that contains it.
    """
    out: list[dict] = []
    for b in body_blocks(blocks):
        if out and out[-1]["path"] == b["path"]:
            out[-1]["blocks"].append(b)
        else:
            out.append({"path": b["path"], "section": b["section"], "subsection": b["subsection"],
                        "label": b["label"], "blocks": [b]})
    for g in out:
        g["text"] = "\n".join(f"[{x['id']}] {x['text']}" for x in g["blocks"])
        g["ids"] = [x["id"] for x in g["blocks"]]
    return out
