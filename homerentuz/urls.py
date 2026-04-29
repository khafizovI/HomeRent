from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path("admin/", admin.site.urls),
    path("accounts/telegram/", include("telegram_bot.urls")),
    path("accounts/", include("allauth.urls")),
    path("", include("rentals.urls")),
] + static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
