from django.conf import settings
from django.contrib import admin
from django.urls import include, path, re_path

from Tour_travels.media_views import serve_uploaded_file

urlpatterns = [
    path('admin/', admin.site.urls),
    # IoT sensors: administrator pages, the device endpoint, and the AI assistant and analytics.
    path('manage/iot/', include('iot.urls')),
    path('api/iot/', include('iot.api_urls')),
    path('manage/ai/', include('ai_assistant.admin_urls')),
    path('assistant/', include('ai_assistant.urls')),
    path('', include('Tour_travels.urls')),
]

if settings.DEBUG or settings.SERVE_MEDIA:
    # Uploaded images (logo, favicon, galleries, backgrounds, co-host logos) are kept in the database, so they
    # survive redeploys; this serves them from there. See Tour_travels/storage.py.
    urlpatterns += [
        re_path(r'^%s(?P<path>.*)$' % settings.MEDIA_URL.lstrip('/'), serve_uploaded_file),
    ]

handler404 = 'Tour_travels.views.page_not_found'
handler403 = 'Tour_travels.views.permission_denied'
