# apps/core/testing.py
#
# Test helpers for multi-tenancy. Every business row needs a company and
# every user a profile.company, so tests create them through these.

from django.contrib.auth.models import User

from apps.core.models import Company

DEFAULT_TEST_COMPANY = 'Test Company'


def make_company(name=DEFAULT_TEST_COMPANY, **kwargs):
    company, _ = Company.objects.get_or_create(name=name, defaults=kwargs)
    return company


def tc():
    """The default test company (created on first use)."""
    return make_company()


def make_user(username, password=None, company=None, **kwargs):
    """User.objects.create_user + profile.company (default test company)."""
    user = User.objects.create_user(username=username, password=password, **kwargs)
    profile = user.profile
    profile.company = company or tc()
    profile.save()
    return user
