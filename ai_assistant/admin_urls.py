from django.urls import path

from . import views

# Mounted at /manage/ai/ (administrators only).
urlpatterns = [
    path('analytics/', views.analytics_page, name='ai_analytics'),
    path('reports/', views.reports_page, name='ai_reports'),
    path('reports/<int:pk>/', views.report_detail, name='ai_report_detail'),
    path('reports/<int:pk>/download.<str:kind>', views.report_export, name='ai_report_export'),
    path('reports/<int:pk>/delete/', views.report_delete, name='ai_report_delete'),
    path('assistant/', views.assistant_settings, name='ai_assistant_settings'),
]
