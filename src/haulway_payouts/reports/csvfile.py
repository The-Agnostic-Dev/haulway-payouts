import csv
import io
from collections.abc import Iterable, Sequence

RISKY = ("=", "+", "-", "@", "\t", "\r")


def safe(value: object) -> str:
    """Spreadsheets run cells that start with these signs. Numbers are left alone."""
    text = "" if value is None else str(value)
    if text.startswith(RISKY) and not text.lstrip("-").replace(".", "", 1).isdigit():
        return "'" + text
    return text


def to_csv(header: Sequence[str], rows: Iterable[Sequence[object]]) -> str:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\r\n")
    writer.writerow(header)
    for row in rows:
        writer.writerow([safe(cell) for cell in row])
    # Excel only reads UTF-8 with the mark in front.
    return "\ufeff" + out.getvalue()
