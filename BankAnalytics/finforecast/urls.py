from django.urls import path

from . import views

app_name = "finforecast"
urlpatterns = [
    path("", views.indicators, name="indicators"),
    path("forecast/", views.forecast, name="forecast"),
    path("models/", views.models, name="models"),
]
