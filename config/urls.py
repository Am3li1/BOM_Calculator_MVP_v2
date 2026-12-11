# config/urls.py

from django.contrib import admin
from django.urls import path, include, re_path
from django.conf import settings
from django.conf.urls.static import static

from allauth.account import views as allauth_views
from allauth.account.views import LoginView, LogoutView
from django.http import Http404

from apps.products import api as products_api


def _if_reset_enabled(view):
    """Password-reset pages exist only when email can be sent
    (settings.PASSWORD_RESET_ENABLED)."""
    def wrapped(request, *args, **kwargs):
        if not settings.PASSWORD_RESET_ENABLED:
            raise Http404
        return view(request, *args, **kwargs)
    return wrapped


# Multi-tenancy: the Django admin lists every company's rows, so only
# platform superusers may use it. Company admins (is_staff) work in the app.
def _superuser_only(request):
    return request.user.is_active and request.user.is_superuser


admin.site.has_permission = _superuser_only

urlpatterns = [
    path(settings.DJANGO_ADMIN_URL, admin.site.urls),

    # Auth — django-allauth. Mounted individually (not via allauth.urls)
    # so only the flows we want exist: login, logout and password reset.
    # allauth's own signup stays closed (company sign-up is accounts:signup).
    path('accounts/login/', LoginView.as_view(), name='account_login'),
    path('accounts/logout/', LogoutView.as_view(), name='account_logout'),
    # Forgot password — allauth's emailed one-time link (rate-limited, does
    # not reveal which emails exist). Off unless EMAIL_HOST is configured.
    path('accounts/password/reset/', _if_reset_enabled(allauth_views.password_reset),
         name='account_reset_password'),
    path('accounts/password/reset/done/', _if_reset_enabled(allauth_views.password_reset_done),
         name='account_reset_password_done'),
    re_path(r'^accounts/password/reset/key/(?P<uidb36>[0-9A-Za-z]+)-(?P<key>.+)/$',
            _if_reset_enabled(allauth_views.password_reset_from_key),
            name='account_reset_password_from_key'),
    path('accounts/password/reset/key/done/', _if_reset_enabled(allauth_views.password_reset_from_key_done),
         name='account_reset_password_from_key_done'),
    path('accounts/3rdparty/', include('allauth.socialaccount.urls')),
    path('accounts/google/', include('allauth.socialaccount.providers.google.urls')),

    # Our apps
    path('', include('apps.core.urls')),            # dashboard at /
    path('accounts/', include('apps.accounts.urls')), # user management
    path('products/', include('apps.products.urls')),
    path('resources/', include('apps.resources.urls')),
    path('bom/', include('apps.bom.urls')),
    path('imports/', include('apps.imports.urls')),
    path('costing/', include('apps.costing.urls')),
    path('suppliers/', include('apps.suppliers.urls')),
    path('quotations/', include('apps.quotations.urls')),
    path('carpenter/', include('apps.carpenter.urls')),
    # Cross-system API — read-only, shared-secret auth, called by the
    # separate Elite Furniture Mart project over Tailscale (see
    # apps/products/api.py for details).
    path('api/products/<str:product_code>/cost/', products_api.product_cost_api, name='product_cost_api'),
]

# Serve uploaded files (Excel files) during development
if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)