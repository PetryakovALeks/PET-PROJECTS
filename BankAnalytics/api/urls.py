from django.urls import include, path
from rest_framework.routers import DefaultRouter

from . import views

router = DefaultRouter()
router.register("clients", views.ClientViewSet, basename="client")
router.register("loans", views.LoanViewSet, basename="loan")

urlpatterns = [
    path("summary/", views.summary, name="api-summary"),
    path("churn/risk/", views.churn_risk, name="api-churn-risk"),
    path("kpi/", views.kpi, name="api-kpi"),
    path("kpi/forecast/", views.kpi_forecast, name="api-kpi-forecast"),
    path("", include(router.urls)),
]
