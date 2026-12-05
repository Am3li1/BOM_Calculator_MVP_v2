# apps/core/forms.py

from django import forms

from apps.core.constants import INDIA_STATES
from .models import SystemConfig


class CompanySettingsForm(forms.ModelForm):
    """The company's own details, printed on quotations and invoices."""

    class Meta:
        model = SystemConfig
        fields = ['company_name', 'company_address', 'company_state', 'company_gstin']
        labels = {
            'company_name': 'Name on quotations / invoices',
            'company_address': 'Address',
            'company_state': 'State',
            'company_gstin': 'GSTIN',
        }
        widgets = {
            'company_name': forms.TextInput(attrs={'class': 'form-control'}),
            'company_address': forms.Textarea(attrs={'class': 'form-control', 'rows': 3}),
            'company_state': forms.Select(choices=[(s, s) for s in INDIA_STATES],
                                          attrs={'class': 'form-select'}),
            'company_gstin': forms.TextInput(attrs={'class': 'form-control'}),
        }
