"""Theme discovery + tagging. Runs in a background thread so /api/import returns immediately.

Pass A (discover): look at a sample of reviews and let the LLM propose themes/sub-themes. Nothing is hard-coded,
so topics that appear only in new data get found and named.
Pass B (tag): label every review in small batches against that taxonomy (multi-label, with sentiment).
"""
import logging
import threading

from django.db import close_old_connections, transaction

from . import llm
from .models import AnalysisRun, Review, ReviewTheme, SubTheme, Theme

log = logging.getLogger(__name__)
BATCH = 15
SAMPLE = 150
SENTIMENTS = {"positive", "negative", "neutral"}

DISCOVER_SYSTEM = """You analyse app-store reviews for a food-delivery app and build a theme taxonomy.
Return JSON: {"themes":[{"name":"...","sub_themes":["...","..."]}]}.
Rules: 5-10 broad themes (e.g. "Delivery"), each with 2-5 specific sub-themes (e.g. "Delivery Time").
Use short, business-friendly names. Cover every recurring topic in the reviews, including unusual ones.
Do not create themes for vague praise/complaints with no topic."""

TAG_SYSTEM = """You label food-delivery app reviews using a given taxonomy.
For each review return every (theme, sub_theme) it discusses, with the customer's sentiment about THAT topic
(positive / negative / neutral). A review can have several labels (e.g. cold food AND rude rider = 2 labels).
Use the taxonomy names exactly. If a review clearly discusses a topic the taxonomy lacks, add a new
theme/sub_theme with a clear name. If a review has no real content (e.g. "ok", "👍", "asdf"), return an empty list.
Return JSON: {"results":[{"id":"<review_id>","labels":[{"theme":"...","sub_theme":"...","sentiment":"negative"}]}]}
Include every review id you were given."""


def start(run_id):
    t = threading.Thread(target=_run, args=(run_id,), daemon=True)
    t.start()
    return t


def _run(run_id):
    close_old_connections()
    run = AnalysisRun.objects.get(pk=run_id)
    try:
        run.status = AnalysisRun.RUNNING
        run.total = Review.objects.count()
        run.save()
        if not llm.is_configured():
            run.status, run.error = AnalysisRun.NO_KEY, "No LLM key configured. Set one of the *_API_KEY variables in .env."
            run.save()
            return
        analyse(run)
        run.status = AnalysisRun.DONE
        run.save()
    except Exception as e:  # surface the failure in the UI instead of dying silently
        log.exception("analysis failed")
        run.status, run.error = AnalysisRun.FAILED, str(e)[:1000]
        run.save()
    finally:
        close_old_connections()


def analyse(run):
    reviews = list(Review.objects.all())
    taxonomy = discover(reviews)
    ReviewTheme.objects.all().delete()
    for i in range(0, len(reviews), BATCH):
        batch = reviews[i:i + BATCH]
        save_labels(batch, tag_batch(batch, taxonomy))
        run.processed = min(i + BATCH, len(reviews))
        run.save(update_fields=["processed"])


def discover(reviews):
    step = max(1, len(reviews) // SAMPLE)
    sample = [r for r in reviews[::step] if len(r.text) > 15][:SAMPLE]
    text = "\n".join(f"- {r.text[:220]}" for r in sample)
    data = llm.ask_json(DISCOVER_SYSTEM, f"Reviews:\n{text}")
    tax = {}
    for t in data.get("themes", []):
        name = str(t.get("name", "")).strip()
        if name and name.upper() != "NONE":
            tax[name] = [str(s).strip() for s in t.get("sub_themes", []) if str(s).strip()]
    if not tax:
        raise llm.LLMError("LLM returned no themes")
    return tax


def tag_batch(batch, taxonomy):
    tax_text = "\n".join(f"{t}: {', '.join(subs)}" for t, subs in taxonomy.items())
    body = "\n".join(f"[{r.review_id}] {r.text}" for r in batch)
    data = llm.ask_json(TAG_SYSTEM, f"Taxonomy:\n{tax_text}\n\nReviews:\n{body}")
    results = {str(x.get("id")): x.get("labels") or [] for x in data.get("results", [])}
    missing = [r for r in batch if r.review_id not in results]
    if missing and len(missing) < len(batch):  # the model skipped some ids: ask once more for just those
        results.update(tag_batch(missing, taxonomy))
    return results


@transaction.atomic
def save_labels(batch, results):
    for r in batch:
        for lab in results.get(r.review_id, []):
            theme = str(lab.get("theme", "")).strip()
            sub = str(lab.get("sub_theme", "")).strip() or theme
            sent = str(lab.get("sentiment", "")).lower().strip()
            if not theme or theme.upper() == "NONE":
                continue
            t, _ = Theme.objects.get_or_create(name=theme)
            s, _ = SubTheme.objects.get_or_create(theme=t, name=sub)
            ReviewTheme.objects.get_or_create(review=r, sub_theme=s, defaults={"sentiment": sent if sent in SENTIMENTS else "neutral"})
