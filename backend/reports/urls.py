from django.urls import path

from . import views

app_name = 'reports'

urlpatterns = [
    path('<slug:report_slug>/', views.report_detail, name='report_detail'),
    path('<slug:report_slug>/download/<str:export_format>/', views.report_download, name='report_download'),
]
