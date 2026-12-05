# apps/core/middleware.py

from django.core.exceptions import PermissionDenied


def _company_of(user):
    if user is None or not user.is_authenticated:
        return None
    profile = getattr(user, 'profile', None)
    company = getattr(profile, 'company', None) if profile is not None else None
    if company is not None and not company.active:
        return None
    return company


# Paths a logged-in user without a company can still reach (log out,
# the platform superuser's Django admin).
_COMPANYLESS_ALLOWED_PREFIXES = ('/accounts/logout/', '/static/', '/media/')


class CompanyMiddleware:
    """
    Sets request.company to the logged-in user's Company (None for
    anonymous users). A logged-in user with no (active) company is
    refused everywhere except logout and — for superusers — the Django
    admin. The public carpenter link has no user: those views take the
    company from the submission instead.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        request.company = _company_of(user)

        if (user is not None and user.is_authenticated and request.company is None
                and not request.path.startswith(_COMPANYLESS_ALLOWED_PREFIXES)
                and not self._is_superuser_admin(request, user)):
            raise PermissionDenied
        return self.get_response(request)

    @staticmethod
    def _is_superuser_admin(request, user):
        from django.conf import settings
        return user.is_superuser and request.path.startswith('/' + settings.DJANGO_ADMIN_URL)
