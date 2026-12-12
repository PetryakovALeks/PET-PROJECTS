from rest_framework.permissions import BasePermission

from accounts.roles import can_access


def section(name):
    """Разрешение DRF, повторяющее ролевую модель веб-интерфейса."""
    class SectionPermission(BasePermission):
        def has_permission(self, request, view):
            return request.user.is_authenticated and can_access(request.user, name)
    return SectionPermission
