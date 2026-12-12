"""Маршруты проекта BankAnalytics."""
from django.contrib import admin
from django.urls import include, path

urlpatterns = [
    path("admin/", admin.site.urls),
    path("", include("accounts.urls")),
    path("", include("dashboard.urls")),
    path("clients/", include("customers.urls")),
    path("churn/", include("churn.urls")),
    path("credit/", include("credit.urls")),
    path("reports/", include("reports.urls")),
    path("finance/", include("finforecast.urls")),
    path("api/", include("api.urls")),
]

admin.site.site_header = "BankAnalytics - администрирование"
admin.site.site_title = "BankAnalytics"
