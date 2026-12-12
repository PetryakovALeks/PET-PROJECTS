"""
Проверка всех страниц и API на реальной базе bank_ais.
Запуск: python manage.py smoke_test   (нужен пользователь analyst из init_roles)
"""
from django.contrib.auth.models import User
from django.core.management.base import BaseCommand
from django.test import Client
from django.test.utils import override_settings

URLS = ["/", "/kpi/", "/clients/", "/clients/1/", "/clients/?risk=HIGH", "/churn/", "/churn/risk/",
        "/churn/contact/new/?client=2", "/churn/campaigns/", "/churn/model/", "/churn/what-if/", "/credit/",
        "/credit/loans/", "/credit/loans/1/", "/credit/loans/17/", "/credit/model/", "/kpi/?kpi=LOAN_PORTFOLIO&branch=2",
        "/clients/2/", "/churn/risk/?risk=ALL&group=branch", "/credit/calculator/?amount=600000&rate=18&term=12&start=2026-10-15",
        "/reports/", "/reports/risk.xlsx", "/reports/kpi.xlsx", "/reports/portfolio.xlsx",
        "/reports/management.docx", "/api/summary/", "/api/churn/risk/", "/api/kpi/", "/api/kpi/forecast/", "/api/clients/",
        "/api/loans/1/schedule/"]

# что должен видеть менеджер по работе с клиентами (200) и что ему закрыто (403)
MANAGER = {"/clients/": 200, "/churn/risk/": 200, "/credit/": 403, "/churn/model/": 403, "/api/loans/": 403,
           "/credit/model/": 403, "/kpi/": 403}


class Command(BaseCommand):
    help = "Открыть все страницы приложения и проверить коды ответов"

    @override_settings(ALLOWED_HOSTS=["testserver", "*"])
    def handle(self, *args, **opts):
        ok = True
        c = Client()
        c.force_login(User.objects.get(username="analyst"))
        for url in URLS:
            r = c.get(url)
            good = r.status_code == 200
            ok &= good
            self.stdout.write(f"{'OK ' if good else 'ERR'} {r.status_code} {url}")
        c.force_login(User.objects.get(username="manager"))
        for url, code in MANAGER.items():
            r = c.get(url)
            good = r.status_code == code
            ok &= good
            self.stdout.write(f"{'OK ' if good else 'ERR'} {r.status_code} (manager) {url}")
        anon = Client().get("/")
        ok &= anon.status_code == 302
        self.stdout.write(f"{'OK ' if anon.status_code == 302 else 'ERR'} {anon.status_code} (без входа) / -> вход")
        self.stdout.write(self.style.SUCCESS("Все проверки пройдены") if ok else self.style.ERROR("Есть ошибки"))
