"""Date-time groups, as orders actually write them.

Every attribute the specification types `DTG` is filled from here, so that one grammar covers
`Tasking.DTG`, `PrelimOpsInfo.DTG`, `AreaDefining.DTG`, `UnitData.DTG` and the `FromDTG`/`ToDTG`
pair in `Grouping`, instead of each caller carrying its own regular expression. The corpus writes
a time in five different ways and the first version of this project recognised one of them:

    by 0100 hrs 11 Feb 2025                  clock + hrs + date
    by 0130 hrs on 11 Feb 2025               ... with "on" before the date
    not later than 0600Z 12 Apr 25           clock + time-zone letter + date
    PHASE 1 begins at 0500Z 24 May 25        ... introduced by the event it starts
    H-hour for A Company's assault is 0530Z 12 Apr 25     a named hour and its clock time
    Infiltrate NOT BEFORE last light 10 Feb 2025 hrs      a qualitative hour

Requiring the literal "hrs" missed every `Z`-suffixed time, which is how the five
five-paragraph orders write all of theirs: the `DTG` attribute came out empty on all of them.

Two decisions worth stating:

* **The value is the order's own words.** `by 0100 hrs 11 Feb 2025` yields `0100 hrs 11 Feb 2025`
  — the introducer is dropped because it is grammar, not data, and the rest is left exactly as
  written. No reformatting to a canonical DTG: the specification asks for the group, and a
  reader checking the record against the order has to find the same characters.
* **`TimingType` comes from the introducer, not the time.** The specification codes 1 = DTG and
  2 = NB, which is the difference between a deadline and an earliest-start. "NOT BEFORE last
  light" is a different instruction from "by last light" and the two must not collapse.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

MONTHS = ("jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec")

# A military time-zone suffix. J is not assigned to a zone, so it is excluded: it would otherwise
# swallow the "J" of a following word.
_ZONE = r"[A-IK-Za-ik-z]"
_MON = r"(?:" + "|".join(MONTHS) + r")[a-z]*\.?"
# "11 Feb 2025", "12 Apr 25", "24May25", "11/02/25"
_DATE = (r"(?:\d{1,2}\s*" + _MON + r"\s*\d{2,4}"
         r"|\d{1,2}\s*" + _MON
         + r"|\d{1,2}[/-]\d{1,2}[/-]\d{2,4})")
# "0100 hrs", "0600Z", "2330hrs", "0530 Z"
_CLOCK = r"\d{3,4}\s*(?:" + _ZONE + r"\b|hrs\b|hours\b|h\b)?"
# An hour named rather than given: first/last light, H-hour, H+2, D-Day, D+1.
_NAMED = (r"(?:first|last)\s+light"
          r"|h\s*-?\s*hour|h\s*[+-]\s*\d+"
          r"|d\s*-?\s*day|d\s*[+-]\s*\d+")

# The group itself: a clock time, a named hour, either followed by a date — or a date alone,
# which is a valid group for anything scheduled to a day rather than an hour.
#
# `posthrs` is the "hrs" an order writes AFTER the date instead of after the clock, as in
# "NOT BEFORE last light 10 Feb 2025 hrs". It is captured separately so that it can be dropped
# without also dropping the "hrs" in "0600 hrs", which is part of the time as written.
_CORE = re.compile(
    r"(?P<core>"
    r"(?:(?:(?P<named>" + _NAMED + r")(?:\s*,?\s*(?:at|on)?\s*(?P<named_clock>" + _CLOCK + r"))?"
    r"|(?P<clock>" + _CLOCK + r"))"
    r"(?:\s*(?:on|of)?\s*(?P<date>" + _DATE + r"))?"
    r"(?:\s+(?P<posthrs>hrs|hours)\b)?"
    r"|(?P<date_only>" + _DATE + r"))"
    r")", re.I)

# What precedes a group, and what it means. 2 is the specification's NB — an earliest start.
#
# "not later than 0600Z" is a deadline and "not before 0600Z" is an earliest start, so the
# introducer decides, not the time. A negated verb with "before" after it — "Do not cross the
# line of departure before 0600Z" — is the same instruction as "not before" written apart, and
# is read as one; a bare "before" is a deadline.
_INTRO = [
    (re.compile(r"(?:not\s+before|no\s+earlier\s+than|nb|neb|w\.?e\.?f\.?|with\s+effect\s+from)"
                r"[\s:]*$", re.I), 2),
    (re.compile(r"\bnot\b[^.]{0,48}?\bbefore[\s:]*$", re.I), 2),
    (re.compile(r"(?:earliest\s+by\s+not\s+later\s+than|ebnlt|not\s+later\s+than|no\s+later\s+than"
                r"|nlt|by|at|on|from|until|till|to|is|as|planned\s+as|begins\s+at|commences\s+at"
                r"|before|effective)[\s:]*$", re.I), 1),
]

_LEAD_FILLER = re.compile(r"^(?:at|on|of|by)\s+", re.I)


@dataclass(frozen=True)
class Dtg:
    text: str            # the group as the order writes it, introducer removed
    timing_type: int     # 1 = DTG (a deadline), 2 = NB (an earliest start)
    start: int           # offset of `text` in the source, for provenance
    end: int
    has_date: bool
    named: str           # "H-hour", "last light", ... where the order names the hour

    @property
    def labelled(self) -> str:
        """The group with its named hour in front, where the order names one away from the clock.

        "H-hour for A Company's assault is 0530Z 12 Apr 25" states two things about one time: that
        it is H-hour and that H-hour is 0530Z on 12 April. Both are in the paragraph, and a DTG of
        "0530Z 12 Apr 25" alone throws away the half that says what the time signifies.
        """
        if self.named and not re.match(re.escape(self.named), self.text, re.I):
            return f"{self.named} {self.text}".strip()
        return self.text


def _clean(raw: str, posthrs: str) -> str:
    out = raw.strip(" \t,;:.")
    if posthrs:
        out = re.sub(r"\s+" + re.escape(posthrs) + r"\s*$", "", out, flags=re.I)
    return " ".join(_LEAD_FILLER.sub("", out).split())


def _looks_real(m: re.Match) -> bool:
    """Reject a bare number that is not a time.

    "for 24 hours of operations" and "60-80 personnel" both contain digits; a clock time is four
    digits, or three with a unit, and a two-digit quantity with a noun after it is not one.
    """
    if m.group("named") or m.group("date_only"):
        return True
    clock = (m.group("clock") or m.group("named_clock") or "").strip()
    digits = re.match(r"\d+", clock)
    if not digits:
        return bool(m.group("date"))
    n = digits.group(0)
    if len(n) == 4:
        return True
    # three digits only count as a time when the order marks them as one
    return len(n) == 3 and bool(re.search(r"(?:hrs|hours|" + _ZONE + r")\b", clock, re.I))


def find_all(text: str) -> list[Dtg]:
    """Every date-time group in a span of text, in the order they appear."""
    out: list[Dtg] = []
    src = text or ""
    for m in _CORE.finditer(src):
        if not _looks_real(m):
            continue
        raw = m.group("core")
        cleaned = _clean(raw, m.group("posthrs") or "")
        if not cleaned:
            continue
        before = src[:m.start()]
        timing = next((code for rx, code in _INTRO if rx.search(before)), 1)
        # the offset of the cleaned text inside the source, for provenance and for ranges
        off = m.start() + raw.find(cleaned[:8]) if cleaned[:8] in raw else m.start()
        named = (m.group("named") or "").strip()
        out.append(Dtg(text=cleaned, timing_type=timing, start=off, end=m.end(),
                       has_date=bool(m.group("date") or m.group("date_only")),
                       named=" ".join(named.split())))
    return out


def first(text: str) -> Dtg | None:
    """The group a line states, preferring one that carries a date over a bare clock time.

    Where the line names an hour in one place and gives its clock time in another — "H-hour for
    A Company's assault is 0530Z 12 Apr 25" — the two are one fact, and the label is carried onto
    the time so that `labelled` can report both. The specification's DTG attribute has room for
    only one value, and "0530Z 12 Apr 25" alone loses the half that says what the time is.
    """
    found = find_all(text)
    if not found:
        return None
    best = next((d for d in found if d.has_date), found[0])
    if not best.named:
        label = next((d.named for d in found
                      if d.named and d.start < best.start and not d.has_date), "")
        if label:
            return Dtg(text=best.text, timing_type=best.timing_type, start=best.start,
                       end=best.end, has_date=best.has_date, named=label)
    return best


def after(text: str, clause: str) -> Dtg | None:
    """The first group that follows `clause` inside `text`.

    A compound sentence gives each half its own deadline: "establish roadblock at Area Flat by
    2330 hrs 10 Feb 25 and demolish bridge at Berm by 0030 hrs 11 Feb 25".
    """
    squash = lambda s: re.sub(r"[^a-z0-9]+", "", (s or "").lower())      # noqa: E731
    i = squash(text).find(squash(clause))
    if i < 0:
        return first(text)
    # map the squashed offset back to a source offset by counting alphanumerics
    want, count, pos = i + len(squash(clause)), 0, len(text)
    for j, ch in enumerate(text):
        if count >= want:
            pos = j
            break
        if ch.isalnum():
            count += 1
    found = [d for d in find_all(text) if d.start >= pos]
    return found[0] if found else first(text)


def span(text: str) -> tuple[Dtg | None, Dtg | None]:
    """A (from, to) pair where the line states a period rather than an instant.

    "from 0600Z to 1200Z 12 Apr 25", "0600Z until 1200Z". A line with one group has no period,
    and a line with two that are not introduced as a range is two separate times, not a range.
    """
    src = text or ""
    found = find_all(src)
    if len(found) < 2:
        return None, None
    for a, b in zip(found, found[1:]):
        between = src[a.end:b.start]
        if re.search(r"\b(?:to|until|till|through|thru|[-–—])\b|^\s*[-–—]\s*$", between, re.I):
            if re.search(r"\b(?:from|between|w\.?e\.?f\.?|with\s+effect\s+from)\b",
                         src[:a.start], re.I) or len(between.strip()) <= 12:
                return a, b
    return None, None
