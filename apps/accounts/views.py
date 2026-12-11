# apps/accounts/views.py
#
# Login/logout are handled by django-allauth (see config/urls.py and
# apps.accounts.adapters) — this module only keeps the admin-only User
# Management UI.

from django.shortcuts import render, redirect, get_object_or_404
from django.contrib import messages
from django.contrib.auth.models import User
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import validate_email
from django.db import transaction
from apps.core.decorators import admin_required, not_carpenter

from .models import UserProfile


_VALID_ROLES     = {code for code, _ in UserProfile.ROLE_CHOICES}
_VALID_LANGUAGES = {code for code, _ in UserProfile.LANGUAGE_CHOICES}


def _save_role(user, role, language, company=None):
    """Role is applied through UserProfile.save(), which also keeps
    user.is_staff in sync (admin ⇔ is_staff). `company` is set only when
    given (on create) — a user never moves between companies."""
    profile, _ = UserProfile.objects.get_or_create(user=user)
    profile.role     = role
    profile.language = language
    if company is not None:
        profile.company = company
    profile.save()


def _clean_email(raw):
    """'' or a valid address (used for password-reset links); None if invalid."""
    email = (raw or '').strip()
    if not email:
        return ''
    try:
        validate_email(email)
    except ValidationError:
        return None
    return email


def _company_user_or_404(request, pk):
    """A user of the admin's own company — anyone else is a 404."""
    return get_object_or_404(User, pk=pk, profile__company=request.company)


def _form_context(**extra):
    return {
        'role_choices':     UserProfile.ROLE_CHOICES,
        'language_choices': UserProfile.LANGUAGE_CHOICES,
        **extra,
    }


@login_required
@not_carpenter
@admin_required
def user_list(request):
    users = (User.objects.select_related('profile')
             .filter(profile__company=request.company).order_by('username'))
    return render(request, 'accounts/user_list.html', {
        'page_title': 'User Management',
        'users': users,
    })


@login_required
@not_carpenter
@admin_required
def user_create(request):
    if request.method == 'POST':
        username = request.POST.get('username', '').strip()
        email    = _clean_email(request.POST.get('email'))
        password = request.POST.get('password', '').strip()
        role     = request.POST.get('role', UserProfile.ROLE_VIEWER)
        language = request.POST.get('language', 'en')

        if not username or not password:
            messages.error(request, 'Username and password are required.')
        elif email is None:
            messages.error(request, 'Please enter a valid email address, or leave it blank.')
        elif role not in _VALID_ROLES or language not in _VALID_LANGUAGES:
            messages.error(request, 'Invalid role or language.')
        elif User.objects.filter(username=username).exists():
            messages.error(request, f'Username "{username}" is already taken.')
        else:
            with transaction.atomic():
                user = User.objects.create_user(
                    username=username,
                    email=email,
                    password=password,
                    is_staff=(role == UserProfile.ROLE_ADMIN),
                )
                _save_role(user, role, language, company=request.company)
            messages.success(request, f'User "{user.username}" created successfully.')
            return redirect('accounts:user_list')

    return render(request, 'accounts/user_form.html', _form_context(
        page_title='Add User',
        form_action='Create User',
    ))


@login_required
@not_carpenter
@admin_required
def user_edit(request, pk):
    edited_user = _company_user_or_404(request, pk)

    if request.method == 'POST':
        is_self   = edited_user == request.user
        username  = request.POST.get('username', '').strip()
        email     = _clean_email(request.POST.get('email'))
        role      = request.POST.get('role', UserProfile.ROLE_VIEWER)
        language  = request.POST.get('language', 'en')
        # The Active checkbox is rendered disabled on your own account, and
        # disabled inputs aren't submitted — so your own account is always
        # kept active rather than read from the form.
        is_active = True if is_self else request.POST.get('is_active') == 'on'

        if not username:
            messages.error(request, 'Username is required.')
        elif email is None:
            messages.error(request, 'Please enter a valid email address, or leave it blank.')
        elif role not in _VALID_ROLES or language not in _VALID_LANGUAGES:
            messages.error(request, 'Invalid role or language.')
        elif is_self and role != UserProfile.ROLE_ADMIN:
            # Prevent admins from locking themselves out
            messages.error(request, 'You cannot remove your own Admin role.')
        elif User.objects.filter(username=username).exclude(pk=pk).exists():
            messages.error(request, f'Username "{username}" is already taken.')
        else:
            with transaction.atomic():
                edited_user.username  = username
                edited_user.email     = email
                edited_user.is_staff  = role == UserProfile.ROLE_ADMIN
                edited_user.is_active = is_active
                edited_user.save()
                _save_role(edited_user, role, language)
            messages.success(request, f'User "{edited_user.username}" updated.')
            return redirect('accounts:user_list')

    profile, _ = UserProfile.objects.get_or_create(user=edited_user)
    return render(request, 'accounts/user_form.html', _form_context(
        page_title=f'Edit User — {edited_user.username}',
        form_action='Save Changes',
        edited_user=edited_user,
        current_role=profile.role,
        current_language=profile.language,
    ))


@login_required
@not_carpenter
@admin_required
def user_change_password(request, pk):
    edited_user = _company_user_or_404(request, pk)

    if request.method == 'POST':
        password  = request.POST.get('password', '').strip()
        password2 = request.POST.get('password2', '').strip()

        if not password:
            messages.error(request, 'Password cannot be empty.')
        elif password != password2:
            messages.error(request, 'Passwords do not match.')
        elif len(password) < 8:
            messages.error(request, 'Password must be at least 8 characters.')
        else:
            edited_user.set_password(password)
            edited_user.save()
            messages.success(
                request,
                f'Password changed for "{edited_user.username}".'
            )
            return redirect('accounts:user_list')

    return render(request, 'accounts/user_password_form.html', {
        'page_title': f'Change Password — {edited_user.username}',
        'edited_user': edited_user,
    })

# ── Public company sign-up ──────────────────────────────────────────

SIGNUP_LIMIT_PER_HOUR = 5


def _signup_throttled(request):
    """At most SIGNUP_LIMIT_PER_HOUR sign-ups per IP per hour (best-effort,
    per cache backend) — the page is public."""
    from django.core.cache import cache
    key = 'company-signup:%s' % request.META.get('REMOTE_ADDR', '')
    count = cache.get(key, 0)
    if count >= SIGNUP_LIMIT_PER_HOUR:
        return True
    cache.set(key, count + 1, 60 * 60)
    return False


def company_signup(request):
    """
    Creates a new, completely empty company (no categories, products,
    resources, suppliers or BOM) and its first Admin, then logs them in.
    Public — no login. See CLAUDE.md "Multi-tenancy".
    """
    from django.contrib.auth import login
    from apps.core.models import Company, SystemConfig
    from .forms import CompanySignupForm

    if request.user.is_authenticated:
        # Carpenters get 403 like everywhere outside their area; anyone
        # else already belongs to a company.
        from django.core.exceptions import PermissionDenied
        from apps.core.roles import is_carpenter
        if is_carpenter(request.user):
            raise PermissionDenied
        return redirect('core:dashboard')

    if request.method == 'POST':
        form = CompanySignupForm(request.POST)
        if form.is_valid():
            if _signup_throttled(request):
                messages.error(request, 'Too many sign-ups from this network. Please try again later.')
            else:
                data = form.cleaned_data
                with transaction.atomic():
                    company = Company.objects.create(name=data['company_name'])
                    SystemConfig.objects.create(company=company, company_name=company.name)
                    user = User.objects.create_user(
                        username=data['username'],
                        email=data['email'],
                        password=data['password'],
                        is_staff=True,
                    )
                    _save_role(user, UserProfile.ROLE_ADMIN, 'en', company=company)
                login(request, user, backend='django.contrib.auth.backends.ModelBackend')
                messages.success(request, f'Welcome! "{company.name}" is ready — start by adding resources and products.')
                return redirect('core:dashboard')
    else:
        form = CompanySignupForm()

    return render(request, 'accounts/signup.html', {'form': form})
