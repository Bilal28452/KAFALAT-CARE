from django.urls import path

from . import views


urlpatterns = [
    path('', views.ticket_list, name='support_ticket_list'),
    path('mark-all-read/', views.support_mark_all_read, name='support_mark_all_read'),
    path('tickets/new/', views.ticket_create, name='support_ticket_create'),
    path('tickets/<int:pk>/', views.ticket_thread, name='support_ticket_thread'),
    path('tickets/<int:pk>/close/', views.ticket_close, name='support_ticket_close'),
    path('admin/', views.admin_inbox, name='support_admin_inbox'),
    path('admin/tickets/<int:pk>/', views.admin_ticket, name='support_admin_ticket'),
]
