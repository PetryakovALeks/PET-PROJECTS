from django.urls import path

from . import views

app_name = "reports"
urlpatterns = [
    path("", views.index, name="index"),
    path("risk.xlsx", views.risk_excel, name="risk_excel"),
    path("kpi.xlsx", views.kpi_excel, name="kpi_excel"),
    path("portfolio.xlsx", views.portfolio_excel, name="portfolio_excel"),
    path("management.docx", views.management_word, name="management_word"),
]
