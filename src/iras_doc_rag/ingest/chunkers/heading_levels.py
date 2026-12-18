"""Heading levels for Docling documents, worked out from the guides' numbering.

Docling finds headings in a PDF but marks every one as level 1, so a chunk's heading
path is only its nearest heading. IRAS guides number their sections consistently, so the
level can be read from the heading text instead:

  "5 Qualifying Conditions ..."      level 1   (numbered section)
  "Annex E - GST Category Codes ..."  level 1   (annex)
  "3.1 Completed properties"          level 2   (one dot = level 2, two dots = level 3)
  "How to account for GST?"           level 2   (unnumbered heading inside a section)
  "Example 3"                         level 3   (worked example under the heading above)
  "Table of Contents", cover titles   level 1   (front matter, before the first section)

Limitation: unnumbered headings are all level 2, so one nested under another unnumbered
heading (e.g. "For completed properties" under "How to account for GST on sub-sale ...")
becomes its sibling instead of its child.
"""

import re

from docling_core.types.doc import DoclingDocument, SectionHeaderItem

_NUMBERED = re.compile(r"^(\d{1,2}(?:\.\d{1,2})*)\s+[A-Za-z(\"']")
_ANNEX = re.compile(r"^Annex\s+[A-Z]\b")
_EXAMPLE = re.compile(r"^Example\s+\d+\b")


def heading_level(text: str, inside_section: bool) -> int:
    """Level of one heading. `inside_section` is True once the first numbered section
    or annex has started; before that, headings are front matter."""
    text = text.strip()
    if match := _NUMBERED.match(text):
        return match.group(1).count(".") + 1
    if _ANNEX.match(text) or not inside_section:
        return 1
    if _EXAMPLE.match(text):
        return 3
    return 2


def with_heading_levels(doc: DoclingDocument) -> DoclingDocument:
    """A copy of `doc` with each heading's level set from its numbering."""
    doc = doc.model_copy(deep=True)
    inside_section = False
    for item, _ in doc.iterate_items():
        if isinstance(item, SectionHeaderItem):
            item.level = heading_level(item.text, inside_section)
            if _NUMBERED.match(item.text.strip()) or _ANNEX.match(item.text.strip()):
                inside_section = True
    return doc
