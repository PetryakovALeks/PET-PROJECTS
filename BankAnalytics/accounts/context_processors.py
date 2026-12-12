from . import roles


def user_roles(request):
    """Передаёт в шаблоны роли пользователя, признаки доступа к разделам меню
    и дату, на которую рассчитаны аналитические данные (показывается в меню)."""
    u = request.user
    data_date = None
    if u.is_authenticated:
        try:
            from bank.db import last_features_date
            data_date = last_features_date()
        except Exception:  # база недоступна - страница всё равно должна открыться
            data_date = None
    return {
        "roles": sorted(roles.user_roles(u)),
        "access": {s: roles.can_access(u, s) for s in roles.SECTIONS},
        "data_date": data_date,
    }
