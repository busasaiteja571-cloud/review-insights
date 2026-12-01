from django.urls import path

from . import views

urlpatterns = [
    path("health", views.health),
    path("import", views.import_view),
    path("status", views.status_view),
    path("export/labels.csv", views.export_labels),
    path("themes", views.themes_view),
    path("reviews", views.reviews_view),
    path("trend", views.trend_view),
]
