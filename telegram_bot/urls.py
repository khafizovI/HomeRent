from django.urls import path

from . import views

app_name = "telegram_bot"

urlpatterns = [
    path("login/", views.telegram_login_with_code, name="login"),
    path("password-reset/", views.telegram_password_reset_with_code, name="password_reset"),
    path("dashboard/link/", views.telegram_link_dashboard, name="dashboard_link"),
    path("dashboard/unlink/", views.telegram_unlink_dashboard, name="dashboard_unlink"),
]
