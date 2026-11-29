from rest_framework.permissions import BasePermission

from .models import User


class HasRole(BasePermission):
    """Allow only logged-in, active users whose role is in allowed_roles."""
    allowed_roles = ()

    def has_permission(self, request, view) -> bool:   # pyright: ignore[reportIncompatibleMethodOverride]
        user = request.user
        if not user or not user.is_authenticated or not user.is_active:
            return False
        return getattr(user, "role", None) in self.allowed_roles


class IsAdmin(HasRole):
    allowed_roles = (User.Role.ADMIN,)


class IsAuditorOrAdmin(HasRole):
    allowed_roles = (User.Role.ADMIN, User.Role.AUDITOR)


class IsTechnicianOrAdmin(HasRole):
    allowed_roles = (User.Role.ADMIN, User.Role.TECHNICIAN)