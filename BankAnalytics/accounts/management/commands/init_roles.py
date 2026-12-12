"""
Создаёт группы-роли и демонстрационных пользователей.
Запуск: python manage.py init_roles
Пароль демо-пользователей можно задать ключом --password (по умолчанию Bank2026!).
"""
from django.contrib.auth.models import Group, User
from django.core.management.base import BaseCommand

from accounts.roles import ALL_ROLES, ANALYST, DIRECTOR, MANAGER, RISK

DEMO_USERS = [
    ("director", "Ирина", "Руководитель", DIRECTOR),
    ("risk", "Артём", "Гончаренко", RISK),
    ("manager", "Ирина", "Коваленко", MANAGER),
    ("analyst", "Екатерина", "Литвинова", ANALYST),
]


class Command(BaseCommand):
    help = "Создать роли и демо-пользователей"

    def add_arguments(self, parser):
        parser.add_argument("--password", default="Bank2026!")

    def handle(self, *args, **opts):
        for name in ALL_ROLES:
            Group.objects.get_or_create(name=name)
        for username, first, last, role in DEMO_USERS:
            user, created = User.objects.get_or_create(username=username,
                                                       defaults={"first_name": first, "last_name": last})
            if created:
                user.set_password(opts["password"])
                user.save()
            user.groups.set([Group.objects.get(name=role)])
            self.stdout.write(f"{'создан' if created else 'обновлён'}: {username} ({role})")
        self.stdout.write(self.style.SUCCESS("Роли готовы"))
