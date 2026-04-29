from django.urls import path
from . import views

urlpatterns = [
    path("", views.home, name="home"),
    path("rent/", views.rent, name="rent"),
    path("rent/map/", views.rent_map, name="rent_map"),
    path("rent/<int:pk>/", views.listing_detail, name="listing_detail"),
    path("rent/<int:pk>/message/", views.send_message, name="send_message"),
    path("rent/<int:pk>/viewing-request/", views.request_viewing, name="request_viewing"),
    path("rent/<int:pk>/report/", views.submit_report, name="submit_report"),
    path("about/", views.about, name="about"),
    path("post/", views.post_listing, name="post"),
    path("dashboard/", views.my_listings, name="dashboard"),
    path("dashboard/settings/", views.account_settings, name="account_settings"),
    path("dashboard/admin-chat/", views.admin_chat, name="admin_chat"),
    path("dashboard/admin-chat/<int:thread_id>/reply/", views.reply_admin_chat, name="reply_admin_chat"),
    path("dashboard/listings/<int:pk>/edit/", views.edit_listing, name="edit_listing"),
    path("dashboard/listings/<int:pk>/delete/", views.delete_listing, name="delete_listing"),
    path("dashboard/messages/<int:conversation_id>/reply/", views.reply_message, name="reply_message"),
    path("dashboard/viewings/<int:request_id>/update/", views.update_viewing_request, name="update_viewing_request"),
    path("wishlist/", views.wishlist, name="wishlist"),
    path("wishlist/<int:pk>/toggle/", views.toggle_wish, name="toggle_wish"),
]
