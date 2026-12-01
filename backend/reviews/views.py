import csv
from collections import defaultdict

from django.db import connection
from django.http import HttpResponse
from rest_framework.decorators import api_view, parser_classes
from rest_framework.parsers import MultiPartParser
from rest_framework.response import Response

from . import analysis, llm
from .importer import ImportError_, import_reviews
from .models import AnalysisRun, Review, ReviewTheme


def latest_run():
    return AnalysisRun.objects.order_by("-id").first()


def filtered_labels(request):
    """ReviewTheme rows narrowed by the dashboard filters (?city=&platform=&rating=&month=YYYY-MM)."""
    qs = ReviewTheme.objects.select_related("review", "sub_theme__theme")
    q = request.query_params
    if q.get("city"):
        qs = qs.filter(review__city=q["city"])
    if q.get("platform"):
        qs = qs.filter(review__platform=q["platform"])
    if q.get("rating"):
        qs = qs.filter(review__rating=q["rating"])
    if q.get("month"):
        try:
            y, m = q["month"].split("-")
            qs = qs.filter(review__date__year=int(y), review__date__month=int(m))
        except ValueError:
            pass
    return qs


@api_view(["GET"])
def health(request):
    connection.ensure_connection()
    return Response({"status": "ok", "llm_configured": llm.is_configured()})


@api_view(["POST"])
@parser_classes([MultiPartParser])
def import_view(request):
    f = request.FILES.get("file")
    if not f:
        return Response({"error": "Upload a CSV in the multipart field 'file'."}, status=400)
    try:
        inserted = import_reviews(f.read())
    except ImportError_ as e:
        return Response({"error": str(e)}, status=400)
    run = AnalysisRun.objects.create(total=Review.objects.count())
    analysis.start(run.id)
    return Response({"inserted": inserted, "run_id": run.id}, status=202)


@api_view(["GET"])
def status_view(request):
    run = latest_run()
    return Response({
        "llm_configured": llm.is_configured(),
        "reviews": Review.objects.count(),
        "run": None if not run else {"status": run.status, "total": run.total, "processed": run.processed, "error": run.error},
    })


@api_view(["GET"])
def export_labels(request):
    run = latest_run()
    if run is None:
        return Response({"error": "No reviews imported yet."}, status=404)
    if run.status in (AnalysisRun.PENDING, AnalysisRun.RUNNING):
        return Response({"status": run.status, "processed": run.processed, "total": run.total}, status=202)
    if run.status != AnalysisRun.DONE:
        return Response({"status": run.status, "error": run.error}, status=503)
    resp = HttpResponse(content_type="text/csv")
    w = csv.writer(resp)
    w.writerow(["review_id", "theme", "sub_theme", "sentiment"])
    labelled = set()
    for rt in ReviewTheme.objects.select_related("review", "sub_theme__theme").order_by("review__review_id", "id"):
        labelled.add(rt.review_id)
        w.writerow([rt.review.review_id, rt.sub_theme.theme.name, rt.sub_theme.name, rt.sentiment])
    for r in Review.objects.exclude(id__in=labelled):
        w.writerow([r.review_id, "NONE", "NONE", "neutral"])
    return resp


def _bucket():
    return {"reviews": set(), "positive": 0, "negative": 0, "neutral": 0}


def _out(b):
    return {"count": len(b["reviews"]), "positive": b["positive"], "negative": b["negative"], "neutral": b["neutral"]}


@api_view(["GET"])
def themes_view(request):
    """Themes -> sub-themes with distinct review counts and sentiment split, under the active filters."""
    themes = defaultdict(_bucket)
    subs = defaultdict(lambda: defaultdict(_bucket))
    ids = {}
    for rt in filtered_labels(request):
        t, s = rt.sub_theme.theme, rt.sub_theme
        ids[t.name] = t.id
        for b in (themes[t.name], subs[t.name][(s.id, s.name)]):
            b["reviews"].add(rt.review_id)
            b[rt.sentiment] += 1
    out = []
    for name, b in themes.items():
        out.append({"id": ids[name], "name": name, **_out(b), "sub_themes": sorted(
            [{"id": sid, "name": sname, **_out(sb)} for (sid, sname), sb in subs[name].items()],
            key=lambda x: -x["count"])})
    out.sort(key=lambda x: -x["count"])
    run = latest_run()
    return Response({
        "run_status": run.status if run else None,
        "themes": out,
        "filters": {
            "cities": sorted(Review.objects.values_list("city", flat=True).distinct()),
            "platforms": sorted(Review.objects.values_list("platform", flat=True).distinct()),
            "months": sorted({d.strftime("%Y-%m") for d in Review.objects.values_list("date", flat=True)}),
        },
    })


@api_view(["GET"])
def reviews_view(request):
    """The reviews behind a number: ?theme_id= or ?sub_theme_id= plus the same filters."""
    qs = filtered_labels(request)
    if request.query_params.get("sub_theme_id"):
        qs = qs.filter(sub_theme_id=request.query_params["sub_theme_id"])
    elif request.query_params.get("theme_id"):
        qs = qs.filter(sub_theme__theme_id=request.query_params["theme_id"])
    by_review = {}
    for rt in qs.order_by("-review__date", "review__review_id"):
        r = rt.review
        item = by_review.setdefault(r.id, {
            "review_id": r.review_id, "date": r.date.isoformat(), "city": r.city, "platform": r.platform,
            "rating": r.rating, "text": r.text, "labels": []})
        item["labels"].append({"theme": rt.sub_theme.theme.name, "sub_theme": rt.sub_theme.name, "sentiment": rt.sentiment})
    items = list(by_review.values())
    return Response({"count": len(items), "results": items[:200]})


@api_view(["GET"])
def trend_view(request):
    """Feature: 'what changed'. Negative mentions per theme per month, and the change vs. the previous month."""
    per = defaultdict(lambda: defaultdict(lambda: {"negative": 0, "positive": 0}))
    months = set()
    for rt in filtered_labels(request):
        m = rt.review.date.strftime("%Y-%m")
        months.add(m)
        cell = per[rt.sub_theme.theme.name][m]
        if rt.sentiment in ("negative", "positive"):
            cell[rt.sentiment] += 1
    months = sorted(months)
    out = []
    for name, d in per.items():
        series = [d[m]["negative"] for m in months]
        last, prev = (series[-1], series[-2]) if len(series) >= 2 else (series[-1] if series else 0, 0)
        out.append({"theme": name, "negative_by_month": series, "latest": last, "previous": prev, "change": last - prev})
    out.sort(key=lambda x: -x["change"])
    return Response({"months": months, "themes": out})
