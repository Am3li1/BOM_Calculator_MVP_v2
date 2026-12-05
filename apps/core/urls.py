# apps/core/urls.py

from django.urls import path
from . import views

app_name = 'core'

urlpatterns = [
    path('', views.dashboard, name='dashboard'),
    path('settings/', views.company_settings, name='company_settings'),
    path('settings/markup-tiers/add/', views.markup_tier_add, name='markup_tier_add'),
    path('settings/markup-tiers/<int:pk>/toggle/', views.markup_tier_toggle, name='markup_tier_toggle'),
]
