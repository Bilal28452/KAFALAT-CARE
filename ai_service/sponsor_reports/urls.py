from django.urls import path

from .views import (
    approve_monthly_sponsor_report,
    download_monthly_report_pdf,
    generate_monthly_sponsor_report_admin,
    generate_monthly_sponsor_report_item,
    monthly_sponsor_reports_admin,
    regenerate_monthly_sponsor_report_admin,
)


app_name = 'sponsor_reports'

urlpatterns = [
    path('', monthly_sponsor_reports_admin, name='manage_monthly_sponsor_reports'),
    path('generate/', generate_monthly_sponsor_report_admin, name='generate_monthly_sponsor_report'),
    path('generate/item/', generate_monthly_sponsor_report_item, name='generate_monthly_sponsor_report_item'),
    path('<int:pk>/regenerate/', regenerate_monthly_sponsor_report_admin, name='regenerate_monthly_sponsor_report'),
    path('<int:pk>/approve/', approve_monthly_sponsor_report, name='approve_monthly_sponsor_report'),
    path('<int:pk>/pdf/', download_monthly_report_pdf, name='monthly_sponsor_report_pdf'),
]
