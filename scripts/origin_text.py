"""Origin 2024 COM may emit an extra stroke above each text run."""
import re

# Match only the Origin text transform and the immediately following stroke.
_STROKE = re.compile(
    rb"1 0 0 1 (?P<x>[-\d.]+) (?P<y>[-\d.]+) cm\n1 0 0 -1 0 0 cm\n"
    rb"(?P<rot>0 1 -1 0 0 0 cm\n)?0 w\n[\d. ]+sc\n(?:[\d. ]+SC\n)?BT\n/Font\d+ (?P<size>[\d.]+) Tf\n"
    rb"(?:[^\n]+ Tj\n)+ET\nQ\n(?:[\d.]+ w\n)?(?:0 J\n)?(?:[\d. ]+SC\n)?"
    rb"(?P<line>([-\d.]+) ([-\d.]+) m\n([-\d.]+) ([-\d.]+) l\nS)\n"
)


def overline_spans(stream):
    for match in _STROKE.finditer(stream):
        x, y, size = (float(match[k]) for k in ("x", "y", "size"))
        x0, y0, x1, y1 = map(float, match.groups()[-4:])
        if match["rot"]:
            offset = x - x0
            aligned = abs(y - y0) < 1 and abs(x1 - x0) < 0.2 and y1 < y0
        else:
            offset = y - y0
            aligned = abs(x - x0) < 1 and abs(y1 - y0) < 0.2 and x1 > x0
        if aligned and 0.72 * size <= offset <= 1.08 * size:
            yield match.span("line")


def clean_export(source, target, spec):
    """Only process freshly generated Origin PDFs. Preserve all text operators."""
    import os
    import pymupdf

    count = 0
    if not spec.extra.get("preserve_overlines"):
        with pymupdf.open(source) as doc:
            page = doc[0]
            original = page.get_text()
            for ref in page.get_contents():
                stream = doc.xref_stream(ref)
                spans = list(overline_spans(stream))
                if not spans:
                    continue
                parts = []
                start = 0
                for left, right in spans:
                    parts.append(stream[start:left])
                    start = right
                parts.append(stream[start:])
                doc.update_stream(ref, b"".join(parts))
                count += len(spans)
            if count:
                clean = os.path.join(os.path.dirname(source), "clean.pdf")
                doc.save(clean, deflate=True)
                with pymupdf.open(clean) as result:
                    if result[0].get_text() != original:
                        raise ValueError("Origin PDF text changed during overline cleanup")
                source = clean
    os.replace(source, target)
    return count
