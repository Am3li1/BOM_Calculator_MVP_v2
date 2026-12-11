# apps/accounts/forms.py

from django import forms
from django.contrib.auth.models import User
from django.contrib.auth.password_validation import validate_password

from apps.core.models import Company


class CompanySignupForm(forms.Form):
    """Public "Create a company account" form — see company_signup."""

    company_name = forms.CharField(max_length=255, label='Company name')
    username = forms.CharField(max_length=150, label='Your username')
    email = forms.EmailField(required=False, label='Email (optional)')
    password = forms.CharField(widget=forms.PasswordInput, label='Password')
    password2 = forms.CharField(widget=forms.PasswordInput, label='Confirm password')

    def clean_company_name(self):
        name = ' '.join(self.cleaned_data['company_name'].split())
        if not name:
            raise forms.ValidationError('Company name is required.')
        if Company.objects.filter(name__iexact=name).exists():
            raise forms.ValidationError('A company with this name already exists.')
        return name

    def clean_username(self):
        username = self.cleaned_data['username'].strip()
        # One login page for everyone, so usernames are unique site-wide.
        if User.objects.filter(username__iexact=username).exists():
            raise forms.ValidationError('This username is already taken.')
        User.username_validator(username)
        return username

    def clean(self):
        cleaned = super().clean()
        password, password2 = cleaned.get('password'), cleaned.get('password2')
        if password and password2 and password != password2:
            self.add_error('password2', 'Passwords do not match.')
        elif password:
            try:
                validate_password(password, User(username=cleaned.get('username', '')))
            except forms.ValidationError as e:
                self.add_error('password', e)
        return cleaned


from allauth.account.forms import ResetPasswordForm


class UsernameEmailResetPasswordForm(ResetPasswordForm):
    """
    "Forgot password?" asks for the username AND the email. The reset link
    is emailed only when both belong to the same active account, and it
    resets that account only — even if several users share the email.
    The page never says whether they matched (same "check your email"
    either way; unknown addresses get no email — settings.py).
    """

    username = forms.CharField(max_length=150, label='Username')
    field_order = ['username', 'email']

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields['username'].widget.attrs.update({'autocomplete': 'username', 'autofocus': True})
        self.fields['email'].label = 'Email'
        self.fields['email'].widget.attrs.pop('autofocus', None)

    def clean(self):
        cleaned = super().clean()
        username = (cleaned.get('username') or '').strip().lower()
        # self.users = active accounts with this email (set in clean_email).
        self.users = [u for u in getattr(self, 'users', [])
                      if u.get_username().lower() == username]
        return cleaned
