"""
Роли пользователей АИС. Роль - это группа Django.
Доступ к разделам проверяется декоратором role_required.
"""
from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied

DIRECTOR = "Руководство"
RISK = "Риск-менеджер"
MANAGER = "Менеджер по работе с клиентами"
ANALYST = "Аналитик"
ALL_ROLES = [DIRECTOR, RISK, MANAGER, ANALYST]

# какие роли видят какой раздел
SECTIONS = {
    "dashboard": ALL_ROLES,
    "customers": [DIRECTOR, MANAGER, ANALYST],
    "churn": [DIRECTOR, MANAGER, ANALYST],
    "churn_model": [ANALYST],
    "credit": [DIRECTOR, RISK, ANALYST],
    "credit_model": [RISK, ANALYST],
    "kpi": [DIRECTOR, ANALYST],
    "reports": [DIRECTOR, RISK, ANALYST, MANAGER],
    # прогнозирование финансовых показателей (курсовая работа по СИИ)
    "finance": [DIRECTOR, RISK, ANALYST],
    "finance_model": [ANALYST],
}


def user_roles(user):
    if not user.is_authenticated:
        return set()
    if user.is_superuser:
        return set(ALL_ROLES)
    return set(user.groups.values_list("name", flat=True))


def can_access(user, section):
    return bool(user_roles(user) & set(SECTIONS.get(section, [])))


def role_required(section):
    """Пускает в раздел только пользователей с подходящей ролью."""
    def decorator(view):
        @wraps(view)
        @login_required
        def wrapper(request, *args, **kwargs):
            if not can_access(request.user, section):
                raise PermissionDenied("Недостаточно прав для этого раздела")
            return view(request, *args, **kwargs)
        return wrapper
    return decorator
