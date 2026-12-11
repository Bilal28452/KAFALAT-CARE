"""
URL configuration for kafalatsystem project.

The `urlpatterns` list routes URLs to views. For more information please see:
    https://docs.djangoproject.com/en/5.2/topics/http/urls/
Examples:
Function views
    1. Add an import:  from my_app import views
    2. Add a URL to urlpatterns:  path('', views.home, name='home')
Class-based views
    1. Add an import:  from other_app.views import Home
    2. Add a URL to urlpatterns:  path('', Home.as_view(), name='home')
Including another URLconf
    1. Import the include() function: from django.urls import include, path
    2. Add a URL to urlpatterns:  path('blog/', include('blog.urls'))
"""
from django.contrib import admin
from django.urls import path, include
from allauth.decorators import rate_limit
from accounts import views as account_views
from django.conf import settings
from django.conf.urls.static import static
from accounts.views.chatbot_views import (
    chatbot_conversation_detail,
    chatbot_conversations,
    chatbot_learning,
    chatbot_message,
)
from accounts.views.chatbot_document_views import chatbot_document_summary
from sponsorships.push_views import push_config, push_status, push_subscription, push_test, service_worker
from core.masked_app import masked_app

urlpatterns = [
    path('', account_views.index, name='home'),
    path('app/', masked_app, name='masked_app'),
    path('api/chatbot/message/', chatbot_message, name='chatbot_message'),
    path('api/chatbot/conversations/', chatbot_conversations, name='chatbot_conversations'),
    path('api/chatbot/conversations/<int:conversation_id>/', chatbot_conversation_detail, name='chatbot_conversation_detail'),
    path('api/chatbot/learning/', chatbot_learning, name='chatbot_learning'),
    path('api/chatbot/summarize-document/', chatbot_document_summary, name='chatbot_document_summary'),
    path('api/push/config/', push_config, name='push_config'),
    path('api/push/status/', push_status, name='push_status'),
    path('api/push/subscription/', push_subscription, name='push_subscription'),
    path('api/push/test/', push_test, name='push_test'),
    path('service-worker.js', service_worker, name='service_worker'),
    path('admin/login/', rate_limit(action='login')(admin.site.login), name='admin_site_login'),
    path('admin/', admin.site.urls),
    path('accounts/', include('accounts.urls')),
    path('accounts/social/', include('allauth.urls')),
    path('children/', include('children.urls')),
    path('donations/', include('donations.urls')),
    path('sponsorships/', include('sponsorships.urls')),
    path('payments/', include('payments.urls')),
    path('staff/', include('staff_management.urls')),
    path('meals/', include('meals.urls')),
    path('support/', include('support.urls')),
    path('reports/', include('reports.urls')),
    path(
        'ai/monthly-sponsor-reports/',
        include('ai_service.sponsor_reports.urls'),
    ),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
