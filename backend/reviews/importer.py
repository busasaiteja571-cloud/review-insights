import csv
import io
from datetime import date

from .models import Review

REQUIRED = {"review_id", "date", "city", "platform", "rating", "review_text"}


class ImportError_(ValueError):
    pass


def parse_csv(raw: bytes):
    """Return a list of dicts, validating headers. Raises ImportError_ on bad input."""
    text = raw.decode("utf-8-sig", errors="replace")
    reader = csv.DictReader(io.StringIO(text))
    headers = {(h or "").strip() for h in (reader.fieldnames or [])}
    missing = REQUIRED - headers
    if missing:
        raise ImportError_(f"Missing columns: {', '.join(sorted(missing))}")
    rows = []
    for i, r in enumerate(reader, start=2):
        r = {(k or "").strip(): (v or "").strip() for k, v in r.items()}
        if not r["review_id"]:
            raise ImportError_(f"Row {i}: empty review_id")
        try:
            d = date.fromisoformat(r["date"])
        except ValueError:
            raise ImportError_(f"Row {i}: bad date '{r['date']}' (expected YYYY-MM-DD)")
        try:
            rating = int(r["rating"]) if r["rating"] else None
        except ValueError:
            rating = None
        rows.append(dict(review_id=r["review_id"], date=d, city=r["city"], platform=r["platform"].lower(),
                         rating=rating, text=r["review_text"]))
    return rows


def import_reviews(raw: bytes) -> int:
    """Insert reviews; rows whose review_id already exists are skipped. Returns number inserted."""
    rows = parse_csv(raw)
    seen = set(Review.objects.values_list("review_id", flat=True))
    fresh = []
    for r in rows:
        if r["review_id"] not in seen:
            seen.add(r["review_id"])
            fresh.append(Review(**r))
    Review.objects.bulk_create(fresh)
    return len(fresh)
