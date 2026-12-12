from django.urls import path

from . import views

app_name = "churn"
urlpatterns = [
    path("", views.index, name="index"),
    path("risk/", views.risk_list, name="risk_list"),
    path("contact/new/", views.contact_new, name="contact_new"),
    path("campaigns/", views.campaigns, name="campaigns"),
    path("model/", views.model, name="model"),
    path("what-if/", views.whatif, name="whatif"),
]
