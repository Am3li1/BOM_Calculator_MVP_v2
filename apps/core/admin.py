from django.contrib import admin

from .models import Company, SystemConfig


@admin.register(Company)
class CompanyAdmin(admin.ModelAdmin):
    list_display = ['name', 'active', 'created_at']
    search_fields = ['name']


@admin.register(SystemConfig)
class SystemConfigAdmin(admin.ModelAdmin):
    list_display = ['company_name', 'company', 'updated_at']