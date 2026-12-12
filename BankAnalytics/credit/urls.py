from django.urls import path

from . import views

app_name = "credit"
urlpatterns = [
    path("", views.portfolio, name="portfolio"),
    path("loans/", views.loans, name="loans"),
    path("loans/<int:pk>/", views.loan, name="loan"),
    path("calculator/", views.calculator, name="calculator"),
    path("model/", views.model, name="model"),
]
