from __future__ import annotations

import copy
import logging
import re
from datetime import timedelta
from urllib.parse import parse_qs, unquote, urlencode, urlparse

from django.contrib.auth import get_user_model, update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.core.paginator import Paginator
from django.db.models import CharField, DateTimeField, F, IntegerField, OuterRef, Q, Subquery, Value
from django.db.models.functions import Coalesce
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from telegram_bot.models import TelegramAccount, TelegramAuthSession
from telegram_bot.services import auth_session_payload, ensure_auth_session

from .models import ComplaintReport, Conversation, ListingPhoto, ListingPromotion, Message, OwnerVerificationDocument, Profile, PromotionPlan, RentalListing, SupportMessage, SupportThread, UserComment, ViewingRequest, Wish
from .utils import display_name_for_user

logger = logging.getLogger(__name__)
User = get_user_model()
FLOOR_OPTIONS = tuple(range(1, 33))
TASHKENT_BOUNDS = {"south": 41.17, "north": 41.45, "west": 69.08, "east": 69.45}


class TextBox(dict):
    def __getattr__(self, key):
        value = self.get(key, None)
        if isinstance(value, dict):
            return TextBox(value)
        if value is not None:
            return value
        return key.replace("_", " ").title()

    def get(self, key, default=None):
        value = super().get(key, default)
        return TextBox(value) if isinstance(value, dict) else value


BASE_TEXTS = {
    "loading_label": "Loading...",
    "brand_sub": "Direct rentals, no brokers",
    "nav_home": "Home",
    "nav_rent": "Rent",
    "nav_about": "About",
    "nav_wishlist": "Wishlist",
    "login": "Log in",
    "logout": "Log out",
    "signup": "Sign up",
    "post": "Post listing",
    "profile": "Profile",
    "view_rentals": "View rentals",
    "learn_more": "Learn more",
    "badge_verified_owner": "Verified owner",
    "comment_auth_hint": "Please log in or sign up before leaving a comment.",
    "comment_name_label": "Name",
    "comment_message_label": "Message",
    "comment_placeholder": "Share feedback...",
    "comment_submit": "Send feedback",
    "comment_success": "Thanks. Your comment was posted.",
    "recent_comments": "Recent comments",
    "anonymous_user": "Anonymous",
    "no_comments": "No comments yet.",
    "pagination_prev": "Previous",
    "pagination_next": "Next",
    "pagination_page": "Page",
    "browse_listings": "Browse listings",
    "available_title": "Available homes",
    "available_sub": "Filter by district, floor, budget, and verified owners.",
    "filters_title": "Filters",
    "filters_sub": "Narrow the list quickly.",
    "rent_search": "Search",
    "rent_search_placeholder": "District, metro, title...",
    "district": "District",
    "all_districts": "All districts",
    "rent_floor": "Floor",
    "rent_floor_placeholder": "Which floor",
    "price_range": "Price range",
    "rent_area": "Area",
    "rooms": "Rooms",
    "rent_any": "Any",
    "only_verified": "Verified owners only",
    "rent_sort_by": "Sort by",
    "rent_sort_newest": "Newest",
    "rent_sort_price_asc": "Price low to high",
    "rent_sort_price_desc": "Price high to low",
    "rent_sort_area_desc": "Largest area",
    "apply_filters": "Apply filters",
    "rent_map_title": "Map view",
    "rent_map_sub": "Open a geographic overview of current homes.",
    "rent_map_view": "Open map",
    "rent_map_page_sub": "Use your location to see nearby rentals first.",
    "rent_map_back_list": "Back to listings",
    "rent_map_choose_title": "Nearby options",
    "rent_map_choose_sub": "Pick a card to focus the marker.",
    "rent_map_loading": "Loading map listings...",
    "rent_map_open_listing": "Open listing",
    "no_results": "No listings matched these filters.",
    "save": "Save",
    "saved": "Saved",
    "detail_floor_badge": "Floor",
    "detail_view_on_map": "View on Google Maps",
    "detail_owner_contact": "Owner contact",
    "detail_moderation_note": "Moderation note",
    "detail_viewing_title": "Request a viewing",
    "detail_viewing_sub": "Choose a time and leave a short note for the owner.",
    "detail_request_viewing": "Request viewing",
    "detail_signin_title": "Sign in to continue",
    "detail_signin_sub": "Log in to request a viewing or report a listing.",
    "dashboard_pending": "Pending",
    "dashboard_approve": "Approved",
    "dashboard_decline": "Declined",
    "dashboard_preview": "Preview",
    "report_title": "Report listing",
    "report_sub": "Flag fake or misleading listings.",
    "report_success": "Your report was submitted.",
    "report_category": "Choose category",
    "report_category_fake": "Fake photos or listing",
    "report_category_fraud": "Fraud or scam",
    "report_category_abuse": "Abusive behavior",
    "report_category_incorrect": "Incorrect information",
    "report_category_other": "Other",
    "report_message": "Describe the issue",
    "report_submit": "Send report",
    "report_history": "Your reports",
    "report_status_open": "Open",
    "report_status_review": "In review",
    "report_status_resolved": "Resolved",
    "report_status_rejected": "Rejected",
    "my_listings": "Dashboard",
    "my_listings_title": "Manage your listings",
    "my_listings_sub": "Track moderation, verification, promotions, and support in one place.",
    "my_listings_updated": "Updated",
    "my_listings_empty": "You have no listings yet.",
    "my_listings_cta": "Post your first listing",
    "dashboard_summary_listings": "Listings",
    "dashboard_summary_listings_sub": "Homes currently linked to your account.",
    "dashboard_summary_viewings": "Viewing requests",
    "dashboard_summary_viewings_sub": "Requests sent to your listings.",
    "dashboard_summary_promotions": "Active promos",
    "dashboard_summary_promotions_sub": "Listings boosted to the top of search.",
    "dashboard_settings_title": "Account management",
    "dashboard_settings_sub": "Profile photo, password, and Telegram are managed on a separate page.",
    "dashboard_settings_button": "Open settings",
    "dashboard_listings_section": "Listings",
    "dashboard_pipeline_title": "Your inventory pipeline",
    "dashboard_pipeline_chip": "Owner workspace",
    "dashboard_verification_chip": "Verification",
    "verification_title": "Owner verification",
    "verification_sub": "Upload documents so accepted listings can earn the verified owner badge.",
    "verification_doc_type": "Document type",
    "verification_doc_passport": "Passport / ID",
    "verification_doc_property": "Ownership document",
    "verification_doc_contract": "Supporting contract",
    "verification_doc_listing": "Related listing",
    "verification_doc_optional_listing": "Optional listing",
    "verification_doc_file": "Document file",
    "verification_doc_note": "Note",
    "verification_upload": "Upload document",
    "verification_history": "Verification history",
    "verification_no_docs": "No verification documents yet.",
    "verification_status_pending": "Pending",
    "verification_status_approved": "Approved",
    "verification_status_rejected": "Rejected",
    "dashboard_status_accepted": "Accepted",
    "dashboard_status_declined": "Declined",
    "dashboard_owner_verified": "Owner verified",
    "dashboard_listing_views": "Views",
    "dashboard_listing_rooms": "rooms",
    "dashboard_listing_area": "m2",
    "dashboard_listing_floor": "Floor",
    "dashboard_promo_title": "Listing promotion",
    "dashboard_promo_sub": "Boost this verified listing to the top of search results.",
    "dashboard_promo_activate": "Activate",
    "dashboard_promo_buy": "Buy promo",
    "dashboard_promo_verify_first": "Verify owner first, then buy promotion.",
    "dashboard_promo_days": "days",
    "dashboard_promo_live_until": "Live until",
    "dashboard_promo_locked": "Only accepted listings with verified owners can be promoted.",
    "dashboard_promo_price_label": "UZS",
    "dashboard_promo_featured": "Promoted",
    "dashboard_edit": "Edit",
    "dashboard_delete": "Delete",
    "dashboard_support_chip": "Support",
    "dashboard_support_title": "Admin support chat",
    "dashboard_support_sub": "Message the admin team directly from inside the platform.",
    "dashboard_support_button": "Open support chat",
    "dashboard_support_none": "No support thread yet.",
    "dashboard_support_unread": "Unread",
    "admin_chat_title": "Admin support chat",
    "admin_chat_sub": "Stay in one thread with the admin team.",
    "admin_chat_back": "Back to dashboard",
    "admin_chat_thread_list": "Threads",
    "admin_chat_empty": "No support chat yet.",
    "admin_chat_no_messages": "No messages yet.",
    "admin_chat_placeholder": "Write your message",
    "admin_chat_send": "Send",
    "admin_chat_assigned": "Assigned admin",
    "admin_chat_unassigned": "Unassigned",
    "admin_chat_with_user": "Chat with user",
    "account_settings": "Account settings",
    "account_settings_title": "Account settings",
    "account_settings_sub": "Manage profile identity, password, and Telegram link.",
    "account_settings_back": "Back to dashboard",
    "dashboard_identity": "Identity",
    "dashboard_profile_photo": "Profile photo",
    "dashboard_choose_image": "Choose image",
    "dashboard_upload_note": "Upload a clear profile photo for trust.",
    "dashboard_save_avatar": "Save avatar",
    "dashboard_avatar_updated": "Avatar updated.",
    "dashboard_badge_avatar": "Avatar sync",
    "dashboard_badge_password": "Password security",
    "dashboard_full_name": "Full name",
    "dashboard_full_name_sub": "Change the name shown across your profile, chats, and listings.",
    "dashboard_save_name": "Save full name",
    "dashboard_name_updated": "Full name updated.",
    "dashboard_security": "Security",
    "dashboard_password_access": "Password and access",
    "dashboard_old_password": "Old password",
    "dashboard_new_password": "New password",
    "dashboard_new_password_confirm": "New password confirmation",
    "dashboard_save_password": "Save password",
    "dashboard_password_updated": "Password updated.",
    "auth_telegram_badge": "Telegram",
    "dashboard_telegram_title": "Telegram account",
    "dashboard_telegram_sub": "Link Telegram once to receive one-time codes and sign in faster next time.",
    "dashboard_telegram_open": "Open bot",
    "dashboard_telegram_ready": "Code is ready from the bot.",
    "dashboard_telegram_code": "Code from bot",
    "dashboard_telegram_code_placeholder": "Paste 6-digit code",
    "dashboard_telegram_link_button": "Link Telegram",
    "dashboard_telegram_unlink_button": "Unlink",
    "dashboard_telegram_linked": "Linked Telegram",
    "dashboard_telegram_not_linked": "Telegram account is not linked yet.",
    "dashboard_telegram_bot_missing": "Telegram bot is not configured yet.",
    "hero_title": "Trusted Tashkent rentals without broker noise",
    "hero_sub": "Browse verified homes and talk directly to owners.",
    "home_metric_verified_listings": "Active listings",
    "home_metric_happy_renters": "Happy renters",
    "home_metric_owner_rate": "Verified owners",
    "home_today_badge": "Live in Tashkent today",
    "home_live_marketplace": "Live marketplace",
    "home_live_title": "Fresh rental inventory with direct contact",
    "home_live_no_brokers": "No broker spam",
    "home_live_real_photos": "Photo-backed listings",
    "home_live_direct_contact": "Owner-first communication",
    "how_title": "How it works",
    "how_sub": "Move from search to keys in three steps.",
    "step1_title": "Search smart",
    "step1_text": "Use district, floor, room, and price filters.",
    "step2_title": "Check trust",
    "step2_text": "See verified owner badges and moderation notes.",
    "step3_title": "Move fast",
    "step3_text": "Request a viewing or call the owner directly.",
    "why_title": "Why HomeRentUz",
    "why_sub": "Trust, direct contact, and fewer fake listings.",
    "with_brokers": "Typical rental search",
    "with_platform": "With HomeRentUz",
    "why_items": {
        "commission": ("Extra middleman fees", "Broker chains increase cost and slow the deal."),
        "fake_photos": ("Unclear listing quality", "Old photos and weak moderation waste your time."),
        "no_contract": ("Unsafe handoff", "You often reach the final step without enough clarity."),
        "service_fee": ("Direct contact", "Talk to the owner without broker friction."),
        "verified": ("Verified owners", "Accepted listings can show owner verification status."),
        "safe_comm": ("Structured actions", "Viewings, saves, and reports stay organized."),
    },
    "popular_title": "Popular listings",
    "popular_sub": "Fresh accepted homes users open the most.",
    "feedback_title": "Community feedback",
    "feedback_sub": "Share quick feedback about the platform experience.",
    "home_community_voice": "Community voice",
    "home_comments_title": "What users say",
    "cta_title": "Ready to find the next place?",
    "cta_body": "Browse current homes or publish a verified listing today.",
    "about_title": "About HomeRentUz",
    "about_body": "HomeRentUz helps renters and owners connect directly with cleaner, moderated listings.",
    "mission_title": "Our mission",
    "mission_body": "Reduce broker noise and make rental search easier in Tashkent.",
    "benefit_nb": "No broker wall",
    "benefit_nb_text": "Direct contact flows reduce the usual handoff friction.",
    "benefit_vo": "Verified owners",
    "benefit_vo_text": "Owner verification can raise trust on accepted homes.",
    "benefit_sc": "Structured contact",
    "benefit_sc_text": "Viewings, reports, and support stay inside one product.",
    "stat_listings": "Listings",
    "stat_renters": "Renters",
    "stat_owners": "Verified owners",
    "post_kicker": "Owner listing",
    "post_page_title": "Post a rental listing",
    "post_page_sub": "Share a verified home with direct contact details and map location.",
    "post_form_title": "Listing details",
    "post_form_sub": "Fill the core details, location, floor, and photos.",
    "post_success": "Submitted",
    "post_response_time": "Usually reviewed within a day",
    "post_field_title": "Title",
    "post_field_district": "District",
    "post_field_metro": "Metro",
    "post_field_location": "Location (address or link)",
    "post_field_price": "Price",
    "post_field_rooms": "Rooms",
    "post_field_area": "Area (m2)",
    "post_field_total_floors": "How many floors in the building",
    "post_field_floor": "Which floor",
    "post_field_photos": "Photos",
    "post_field_desc": "Description",
    "post_field_contact": "Contact",
    "post_field_email": "Email",
    "post_floor_hint": "Choose the building height first, then pick the apartment floor below.",
    "post_floor_grid_empty": "Select the building height first to see floors.",
    "post_floor_select_placeholder": "How many floors",
    "post_floor_selected": "Selected floor",
    "post_live_title": "Photo upload",
    "post_live_sub": "Attach up to five original listing photos.",
    "post_photos_hint": "Upload up to 5 photos (JPG, PNG).",
    "post_upload_btn": "Upload photos",
    "post_live_confirm": "Confirm photos",
    "post_submit": "Submit listing",
    "post_map_choose": "Choose",
    "post_map_locate": "Find me",
    "post_map_pending": "Point selected. Press Choose to apply it.",
    "post_map_applied": "Location was applied to the form.",
    "post_map_locating": "Finding your current location...",
    "post_map_geo_error": "Location access failed.",
    "post_map_outside_tashkent": "Selected point is outside Tashkent.",
    "post_map_tashkent_focus": "Map starts in Tashkent. Pick the exact building.",
    "edit_listing_title": "Edit listing",
    "edit_listing_sub": "Update the details and send the listing back to review.",
    "edit_listing_saved": "Changes saved",
    "edit_save_changes": "Save changes",
    "edit_back_dashboard": "Back to dashboard",
    "wishlist_title": "Saved homes",
    "wishlist_empty": "You have not saved any homes yet.",
    "auth_title_signup": "Create your HomeRentUz account",
    "auth_sub_signup": "Register once and connect Telegram for smoother verification.",
    "auth_title_login": "Welcome back",
    "auth_sub_login": "Log in with password or use Telegram code.",
    "auth_perk_secure": "Telegram-backed verification",
    "auth_perk_post": "Post and manage listings",
    "auth_perk_sync": "One account across dashboard and support",
    "auth_name": "Name",
    "auth_name_placeholder": "Ibrohim",
    "auth_email": "Email",
    "auth_email_placeholder": "you@example.com",
    "auth_password": "Password",
    "auth_password_confirm": "Confirm password",
    "auth_submit_signup": "Create account",
    "auth_submit_login": "Log in",
    "auth_remember": "Remember me",
    "auth_forgot": "Forgot password?",
    "auth_or": "or",
    "auth_alt_login": "Already have an account?",
    "auth_alt_signup": "Need an account?",
    "auth_continue_google": "Continue with Google",
    "auth_telegram_title": "Telegram verification",
    "auth_telegram_sub_signup": "Open the bot, press Start, and enter the code here.",
    "auth_telegram_sub_login": "Open the bot to get a fresh login code.",
    "auth_telegram_open_bot": "Open Telegram bot",
    "auth_telegram_ready": "Code received. Enter it below.",
    "auth_telegram_bot_missing": "Telegram bot is not configured yet.",
    "auth_telegram_step_open": "Open bot",
    "auth_telegram_step_code": "Get code",
    "auth_telegram_step_finish": "Finish on web",
    "auth_telegram_code": "Telegram code",
    "auth_telegram_code_placeholder": "Enter 6-digit code",
    "auth_telegram_submit": "Log in with Telegram",
    "reset_telegram_title": "Reset with Telegram",
    "reset_telegram_only_help": "Password reset works only through a linked Telegram account.",
    "reset_telegram_perk_linked": "Use the Telegram account already linked to your profile.",
    "reset_telegram_perk_code": "Receive a short code from the bot.",
    "reset_telegram_perk_auto": "Set a new password and get logged in immediately.",
    "reset_telegram_sub": "Open the bot, get a code, and set the new password here.",
    "reset_telegram_note": "The bot sends a one-time code after you press Start.",
    "reset_telegram_ready": "Telegram code is ready.",
    "reset_telegram_button": "Reset password",
    "reset_step_email": "Email",
    "reset_step_open": "Open mail",
    "reset_step_new_password": "New password",
    "reset_check_email": "Check your email",
    "reset_email_sent": "Reset email sent",
    "reset_send_again": "Send again",
    "reset_delivery_title": "Delivery help",
    "reset_delivery_sub": "If the message does not arrive, request another link.",
    "reset_change_password": "Change password",
    "reset_save_password": "Save password",
    "reset_bad_link": "Invalid reset link",
    "reset_invalid_text": "This password reset link is no longer valid.",
    "reset_request_new_link": "Request a new reset link",
    "reset_security_note": "Security note",
    "reset_security_note_text": "Pick a unique password and do not reuse an old one.",
    "reset_strength_text": "Use at least 8 characters and mix letters, numbers, and symbols.",
    "reset_strong_title": "Set a strong password",
    "reset_strong_sub": "A stronger password protects your account and listings.",
    "reset_password_updated": "Password updated.",
    "reset_all_set": "All set",
    "reset_best_action_title": "Next best action",
    "reset_best_action_sub": "Log in and continue managing your rentals.",
    "reset_go_home": "Go home",
}

UZ_TEXTS = {
    "loading_label": "Yuklanmoqda...",
    "nav_home": "Bosh sahifa",
    "nav_rent": "Uy qidirish",
    "nav_about": "Biz haqimizda",
    "nav_wishlist": "Saqlanganlar",
    "login": "Kirish",
    "logout": "Chiqish",
    "signup": "Royxatdan otish",
    "post": "Elon joylash",
    "post_field_total_floors": "Nechi qavatli bino",
    "post_field_floor": "Qaysi etajda",
    "post_floor_select_placeholder": "Nechi qavatli bino",
    "post_floor_grid_empty": "Etaj bloklarini korish uchun avval uy qavatini tanlang.",
    "post_floor_hint": "Avval uy necha qavatli ekanini tanlang, keyin pastdagi bloklardan aniq etajni bosing.",
    "post_floor_selected": "Tanlangan etaj",
    "post_map_choose": "Tanlash",
    "post_map_locate": "Meni top",
    "post_map_pending": "Nuqta tanlandi. Tanlashni bosing.",
    "post_map_applied": "Lokatsiya elonga biriktirildi.",
    "post_map_locating": "Joylashuv topilmoqda...",
    "post_map_geo_error": "Joylashuvni olishda xatolik yuz berdi.",
    "post_map_outside_tashkent": "Toshkentdan tashqarida tanlandi.",
    "post_map_tashkent_focus": "Xarita Toshkent markazida ochiladi.",
    "detail_floor_badge": "Etaj",
    "comment_auth_hint": "Fikr qoldirish uchun avval kiring yoki royxatdan oting.",
    "dashboard_pending": "Kutilmoqda",
    "dashboard_approve": "Tasdiqlandi",
    "dashboard_decline": "Rad etildi",
    "dashboard_promo_title": "E'lon promociyasi",
    "dashboard_promo_sub": "Tasdiqlangan e'lonni qidiruvda tepaga chiqaring.",
    "dashboard_promo_activate": "Faollashtirish",
    "dashboard_promo_buy": "Promo sotib olish",
    "dashboard_promo_verify_first": "Avval owner verification qiling, keyin promo sotib olasiz.",
    "dashboard_promo_days": "kun",
    "dashboard_promo_live_until": "Amal qiladi",
    "dashboard_promo_locked": "Promo faqat accepted va verified owner e'lonlar uchun ochiladi.",
    "dashboard_promo_price_label": "so'm",
    "dashboard_promo_featured": "Promo",
    "dashboard_password_updated": "Parol yangilandi.",
}

RU_TEXTS = {"nav_home": "Glavnaya", "nav_rent": "Arenda", "login": "Voyti", "logout": "Vyiti", "signup": "Registratsiya", "detail_floor_badge": "Etazh", "dashboard_promo_buy": "Kupit promo", "dashboard_promo_verify_first": "Snachala proidite proverku owner.", "dashboard_promo_locked": "Promo dostupno tolko dlya accepted i verified owner obyavlenii."}

BASE_TEXTS.update(
    {
        "footer_copy": "Direct rentals, verified owners, and cleaner listing management for Tashkent.",
        "footer_about": "About",
        "footer_blog": "Blog",
        "footer_faq": "FAQ",
        "footer_legal": "Legal",
        "footer_privacy": "Privacy",
        "footer_terms": "Terms",
        "footer_agreement": "Agreement",
        "footer_contact": "Contact",
        "footer_rights": "All rights reserved.",
        "footer_made": "Built for renters",
        "rent_metro": "Metro",
        "post_highlight_fast": "Fast review",
        "post_highlight_secure": "Owner verification",
        "post_highlight_free": "Free posting",
        "reset_step_saved": "Saved",
    }
)

UZ_TEXTS.update(
    {
        "brand_sub": "Maklersiz to'g'ridan-to'g'ri ijara",
        "profile": "Profil",
        "view_rentals": "Uylarni ko'rish",
        "learn_more": "Batafsil",
        "badge_verified_owner": "Tasdiqlangan egasi",
        "comment_name_label": "Ism",
        "comment_message_label": "Xabar",
        "comment_placeholder": "Fikringizni yozing...",
        "comment_submit": "Fikr yuborish",
        "comment_success": "Rahmat. Fikringiz joylandi.",
        "recent_comments": "So'nggi fikrlar",
        "anonymous_user": "Anonim",
        "no_comments": "Hali fikrlar yo'q.",
        "pagination_prev": "Oldingi",
        "pagination_next": "Keyingi",
        "pagination_page": "Sahifa",
        "browse_listings": "E'lonlarni ko'rish",
        "available_title": "Mavjud uylar",
        "available_sub": "Hudud, etaj, narx va tasdiqlangan egalar bo'yicha filterlang.",
        "filters_title": "Filterlar",
        "filters_sub": "Kerakli uyni tezroq toping.",
        "rent_search": "Qidirish",
        "rent_search_placeholder": "Hudud, metro, sarlavha...",
        "district": "Hudud",
        "all_districts": "Barcha hududlar",
        "rent_metro": "Metro",
        "rent_floor": "Etaj",
        "rent_floor_placeholder": "Qaysi etaj",
        "price_range": "Narx oralig'i",
        "rent_area": "Maydon",
        "rooms": "Xonalar",
        "rent_any": "Farqi yo'q",
        "only_verified": "Faqat tasdiqlangan egalar",
        "rent_sort_by": "Saralash",
        "rent_sort_newest": "Eng yangi",
        "rent_sort_price_asc": "Arzondan qimmatga",
        "rent_sort_price_desc": "Qimmatdan arzonga",
        "rent_sort_area_desc": "Eng katta maydon",
        "apply_filters": "Filterlash",
        "rent_map_title": "Xarita orqali ko'rish",
        "rent_map_sub": "Uylarni xaritada ko'ring.",
        "rent_map_view": "Xaritani ochish",
        "rent_map_page_sub": "Yaqin uylarni topish uchun lokatsiyadan foydalaning.",
        "rent_map_back_list": "Ro'yxatga qaytish",
        "rent_map_choose_title": "Yaqin variantlar",
        "rent_map_choose_sub": "Markerni fokus qilish uchun kartani tanlang.",
        "rent_map_loading": "Xarita e'lonlari yuklanmoqda...",
        "rent_map_open_listing": "E'lonni ochish",
        "no_results": "Bu filterlar bo'yicha e'lon topilmadi.",
        "save": "Saqlash",
        "saved": "Saqlangan",
        "detail_view_on_map": "Google Maps'da ko'rish",
        "detail_owner_contact": "Egasi kontakti",
        "detail_moderation_note": "Moderatsiya izohi",
        "detail_viewing_title": "Ko'rishga so'rov",
        "detail_viewing_sub": "Vaqt tanlang va egasiga qisqa izoh qoldiring.",
        "detail_request_viewing": "Ko'rishga so'rov yuborish",
        "detail_signin_title": "Davom etish uchun kiring",
        "detail_signin_sub": "Ko'rishga so'rov yoki shikoyat yuborish uchun login qiling.",
        "dashboard_preview": "Ko'rish",
        "dashboard_status_accepted": "Qabul qilindi",
        "dashboard_status_declined": "Rad etildi",
        "dashboard_owner_verified": "Egasi tasdiqlangan",
        "dashboard_listing_views": "Ko'rishlar",
        "dashboard_listing_rooms": "xona",
        "dashboard_listing_area": "m2",
        "dashboard_listing_floor": "Etaj",
        "dashboard_edit": "Tahrirlash",
        "dashboard_delete": "O'chirish",
        "dashboard_summary_listings": "E'lonlar",
        "dashboard_summary_listings_sub": "Accountingizga ulangan uylar.",
        "dashboard_summary_viewings": "Ko'rish so'rovlari",
        "dashboard_summary_viewings_sub": "E'lonlaringizga kelgan so'rovlar.",
        "dashboard_summary_promotions": "Aktiv promolar",
        "dashboard_summary_promotions_sub": "Qidiruvda tepaga chiqarilgan e'lonlar.",
        "dashboard_settings_title": "Account boshqaruvi",
        "dashboard_settings_sub": "Profil rasmi, parol va Telegram alohida sahifada boshqariladi.",
        "dashboard_settings_button": "Sozlamalarni ochish",
        "dashboard_listings_section": "E'lonlar",
        "dashboard_pipeline_title": "E'lonlaringiz paneli",
        "dashboard_pipeline_chip": "Owner workspace",
        "dashboard_verification_chip": "Verifikatsiya",
        "dashboard_support_chip": "Support",
        "dashboard_support_title": "Admin bilan chat",
        "dashboard_support_sub": "Platforma ichida adminlarga to'g'ridan-to'g'ri yozing.",
        "dashboard_support_button": "Support chatni ochish",
        "dashboard_support_none": "Hali support chat yo'q.",
        "dashboard_support_unread": "O'qilmagan",
        "verification_title": "Owner verifikatsiya",
        "verification_sub": "Accepted e'lonlarda verified owner badge chiqishi uchun hujjat yuklang.",
        "verification_doc_type": "Hujjat turi",
        "verification_doc_passport": "Passport / ID",
        "verification_doc_property": "Uy egaligi hujjati",
        "verification_doc_contract": "Qo'shimcha shartnoma",
        "verification_doc_listing": "Tegishli e'lon",
        "verification_doc_optional_listing": "Ixtiyoriy e'lon",
        "verification_doc_file": "Hujjat fayli",
        "verification_doc_note": "Izoh",
        "verification_upload": "Hujjat yuklash",
        "verification_history": "Verifikatsiya tarixi",
        "verification_no_docs": "Hali hujjatlar yo'q.",
        "verification_status_pending": "Kutilmoqda",
        "verification_status_approved": "Tasdiqlandi",
        "verification_status_rejected": "Rad etildi",
        "admin_chat_title": "Admin support chat",
        "admin_chat_sub": "Adminlar bilan bitta thread ichida yozishing.",
        "admin_chat_back": "Dashboardga qaytish",
        "admin_chat_thread_list": "Chatlar",
        "admin_chat_empty": "Hali support chat yo'q.",
        "admin_chat_no_messages": "Hali xabarlar yo'q.",
        "admin_chat_placeholder": "Xabaringizni yozing",
        "admin_chat_send": "Yuborish",
        "admin_chat_assigned": "Biriktirilgan admin",
        "admin_chat_unassigned": "Biriktirilmagan",
        "admin_chat_with_user": "User bilan chat",
        "my_listings": "Dashboard",
        "my_listings_title": "E'lonlaringizni boshqaring",
        "my_listings_sub": "Moderatsiya, verifikatsiya, promo va supportni bitta joyda kuzating.",
        "my_listings_updated": "Yangilandi",
        "my_listings_empty": "Hali e'loningiz yo'q.",
        "my_listings_cta": "Birinchi e'lonni joylash",
        "account_settings": "Account sozlamalari",
        "account_settings_title": "Account sozlamalari",
        "account_settings_sub": "Profil, parol va Telegram ulanishini boshqaring.",
        "account_settings_back": "Dashboardga qaytish",
        "dashboard_identity": "Shaxsiyat",
        "dashboard_profile_photo": "Profil rasmi",
        "dashboard_choose_image": "Rasm tanlash",
        "dashboard_upload_note": "Ishonch uchun aniqroq profil rasmini yuklang.",
        "dashboard_save_avatar": "Avatarni saqlash",
        "dashboard_avatar_updated": "Avatar yangilandi.",
        "dashboard_badge_avatar": "Avatar sync",
        "dashboard_badge_password": "Xavfsiz parol",
        "dashboard_full_name": "To'liq ism",
        "dashboard_full_name_sub": "Profil, chat va e'lonlarda chiqadigan ismni o'zgartiring.",
        "dashboard_save_name": "Ismni saqlash",
        "dashboard_name_updated": "To'liq ism yangilandi.",
        "dashboard_security": "Xavfsizlik",
        "dashboard_password_access": "Parol va kirish",
        "dashboard_old_password": "Eski parol",
        "dashboard_new_password": "Yangi parol",
        "dashboard_new_password_confirm": "Yangi parol tasdig'i",
        "dashboard_save_password": "Parolni saqlash",
        "auth_telegram_badge": "Telegram",
        "dashboard_telegram_title": "Telegram account",
        "dashboard_telegram_sub": "Bir martalik kodlar va tez login uchun Telegramni ulang.",
        "dashboard_telegram_open": "Botni ochish",
        "dashboard_telegram_ready": "Botdan kod tayyor.",
        "dashboard_telegram_code": "Botdan kod",
        "dashboard_telegram_code_placeholder": "6 xonali kodni kiriting",
        "dashboard_telegram_link_button": "Telegramni ulash",
        "dashboard_telegram_unlink_button": "Uzish",
        "dashboard_telegram_linked": "Ulangan Telegram",
        "dashboard_telegram_not_linked": "Telegram hali ulanmagan.",
        "dashboard_telegram_bot_missing": "Telegram bot hali sozlanmagan.",
        "hero_title": "Toshkentda maklersiz ishonchli ijara",
        "hero_sub": "Tasdiqlangan uylarni ko'ring va egalar bilan to'g'ridan-to'g'ri bog'laning.",
        "home_metric_verified_listings": "Aktiv e'lonlar",
        "home_metric_happy_renters": "Ijarachilar",
        "home_metric_owner_rate": "Tasdiqlangan egalar",
        "home_today_badge": "Bugun Toshkentda live",
        "home_live_marketplace": "Live marketplace",
        "home_live_title": "To'g'ridan-to'g'ri kontaktli yangi ijara e'lonlari",
        "home_live_no_brokers": "Makler spam yo'q",
        "home_live_real_photos": "Rasm bilan tasdiqlangan e'lonlar",
        "home_live_direct_contact": "Owner-first aloqa",
        "how_title": "Qanday ishlaydi",
        "how_sub": "Qidiruvdan kalitgacha 3 qadam.",
        "step1_title": "Aqlli qidiruv",
        "step1_text": "Hudud, etaj, xona va narx filterlaridan foydalaning.",
        "step2_title": "Ishonchni tekshiring",
        "step2_text": "Verified owner badge va moderatsiya izohlarini ko'ring.",
        "step3_title": "Tez harakat qiling",
        "step3_text": "Ko'rishga so'rov yuboring yoki egasi bilan bevosita bog'laning.",
        "why_title": "Nega HomeRentUz",
        "why_sub": "Ishonch, direct contact va kamroq fake e'lonlar.",
        "with_brokers": "Oddiy ijara qidiruvi",
        "with_platform": "HomeRentUz bilan",
        "why_items": {
            "commission": ("Ortiqcha vositachi to'lovi", "Makler zanjiri narxni oshiradi va kelishuvni sekinlashtiradi."),
            "fake_photos": ("E'lon sifati noaniq", "Eski rasmlar va sust moderatsiya vaqtni oladi."),
            "no_contract": ("Xavfsizligi past jarayon", "Oxirgi bosqichgacha aniq ma'lumot yetarli bo'lmaydi."),
            "service_fee": ("To'g'ridan-to'g'ri aloqa", "Ega bilan maklersiz gaplashing."),
            "verified": ("Tasdiqlangan egalar", "Accepted e'lonlarda owner verification ko'rinadi."),
            "safe_comm": ("Tartibli harakatlar", "Ko'rish so'rovlari, saqlash va reportlar bitta joyda."),
        },
        "popular_title": "Mashhur e'lonlar",
        "popular_sub": "Userlar eng ko'p ochayotgan yangi accepted uylar.",
        "feedback_title": "Community feedback",
        "feedback_sub": "Platforma haqida qisqa fikr qoldiring.",
        "home_community_voice": "Community voice",
        "home_comments_title": "Userlar fikri",
        "cta_title": "Keyingi uyni topishga tayyormisiz?",
        "cta_body": "Hozirgi uylarni ko'ring yoki verified e'lon joylang.",
        "about_title": "HomeRentUz haqida",
        "about_body": "HomeRentUz ijarachi va uy egalarini toza, moderatsiyadan o'tgan e'lonlar orqali bog'laydi.",
        "mission_title": "Missiyamiz",
        "mission_body": "Toshkentda ijara qidiruvini makler shovqinidan tozalash va osonlashtirish.",
        "benefit_nb": "Makler devori yo'q",
        "benefit_nb_text": "Direct contact jarayonni tezlashtiradi.",
        "benefit_vo": "Tasdiqlangan egalar",
        "benefit_vo_text": "Owner verification accepted uylar ishonchini oshiradi.",
        "benefit_sc": "Tartibli aloqa",
        "benefit_sc_text": "Ko'rish, report va support bitta product ichida.",
        "stat_listings": "E'lonlar",
        "stat_renters": "Ijarachilar",
        "stat_owners": "Tasdiqlangan egalar",
        "post_kicker": "Owner e'loni",
        "post_page_title": "Ijara e'loni joylash",
        "post_page_sub": "Uy ma'lumotlari, xarita lokatsiyasi va kontaktlarni kiriting.",
        "post_highlight_fast": "Tez review",
        "post_highlight_secure": "Owner verification",
        "post_highlight_free": "Bepul joylash",
        "post_form_title": "E'lon ma'lumotlari",
        "post_form_sub": "Asosiy ma'lumotlar, lokatsiya, etaj va rasmlarni to'ldiring.",
        "post_success": "Yuborildi",
        "post_response_time": "Odatda 1 kun ichida tekshiriladi",
        "post_field_title": "Sarlavha",
        "post_field_district": "Hudud",
        "post_field_metro": "Metro",
        "post_field_location": "Lokatsiya (manzil yoki havola)",
        "post_field_price": "Narx",
        "post_field_rooms": "Xonalar",
        "post_field_area": "Maydon (m2)",
        "post_field_photos": "Rasmlar",
        "post_field_desc": "Tavsif",
        "post_field_contact": "Kontakt",
        "post_field_email": "Email",
        "post_live_title": "Foto yuklash",
        "post_live_sub": "5 tagacha original rasm tanlang.",
        "post_photos_hint": "5 tagacha rasm yuklang (JPG, PNG).",
        "post_upload_btn": "Fayl yuklash",
        "post_live_confirm": "Fotoni tasdiqlash",
        "post_submit": "E'lonni yuborish",
        "edit_listing_title": "E'lonni tahrirlash",
        "edit_listing_sub": "Ma'lumotlarni yangilang va qayta reviewga yuboring.",
        "edit_listing_saved": "O'zgarishlar saqlandi",
        "edit_save_changes": "O'zgarishlarni saqlash",
        "edit_back_dashboard": "Dashboardga qaytish",
        "wishlist_title": "Saqlangan uylar",
        "wishlist_empty": "Hali hech qaysi uyni saqlamagansiz.",
        "auth_title_signup": "HomeRentUz accountingizni yarating",
        "auth_sub_signup": "Bir marta ro'yxatdan o'ting va qulay verifikatsiya uchun Telegramni ulang.",
        "auth_title_login": "Qaytganingiz bilan",
        "auth_sub_login": "Parol bilan kiring yoki Telegram koddan foydalaning.",
        "auth_perk_secure": "Telegram orqali verifikatsiya",
        "auth_perk_post": "E'lon joylash va boshqarish",
        "auth_perk_sync": "Dashboard va support uchun bitta account",
        "auth_name": "Ism",
        "auth_name_placeholder": "Ibrohim",
        "auth_email": "Email",
        "auth_email_placeholder": "you@example.com",
        "auth_password": "Parol",
        "auth_password_confirm": "Parol tasdig'i",
        "auth_submit_signup": "Account yaratish",
        "auth_submit_login": "Kirish",
        "auth_remember": "Eslab qolish",
        "auth_forgot": "Parolni unutdingizmi?",
        "auth_or": "yoki",
        "auth_alt_login": "Accountingiz bormi?",
        "auth_alt_signup": "Account kerakmi?",
        "auth_continue_google": "Google bilan davom etish",
        "auth_telegram_title": "Telegram verifikatsiya",
        "auth_telegram_sub_signup": "Botni oching, Start bosing va kodni shu yerga kiriting.",
        "auth_telegram_sub_login": "Yangi login kodi olish uchun botni oching.",
        "auth_telegram_open_bot": "Telegram botni ochish",
        "auth_telegram_ready": "Kod olindi. Pastga kiriting.",
        "auth_telegram_bot_missing": "Telegram bot hali sozlanmagan.",
        "auth_telegram_step_open": "Botni ochish",
        "auth_telegram_step_code": "Kod olish",
        "auth_telegram_step_finish": "Webda tugatish",
        "auth_telegram_code": "Telegram kod",
        "auth_telegram_code_placeholder": "6 xonali kodni kiriting",
        "auth_telegram_submit": "Telegram bilan kirish",
        "reset_telegram_title": "Telegram orqali parolni tiklash",
        "reset_telegram_only_help": "Parolni tiklash faqat ulangan Telegram orqali ishlaydi.",
        "reset_telegram_perk_linked": "Profilingizga ulangan Telegram accountdan foydalaning.",
        "reset_telegram_perk_code": "Botdan qisqa kod oling.",
        "reset_telegram_perk_auto": "Yangi parol qo'ying va avtomatik login bo'ling.",
        "reset_telegram_sub": "Botni oching, kod oling va yangi parolni shu yerda belgilang.",
        "reset_telegram_note": "Start bosilgandan keyin bot bir martalik kod yuboradi.",
        "reset_telegram_ready": "Telegram kod tayyor.",
        "reset_telegram_button": "Parolni tiklash",
        "reset_step_email": "Email",
        "reset_step_open": "Ochish",
        "reset_step_new_password": "Yangi parol",
        "reset_step_saved": "Saqlandi",
        "reset_check_email": "Emailni tekshiring",
        "reset_email_sent": "Reset email yuborildi",
        "reset_send_again": "Qayta yuborish",
        "reset_delivery_title": "Yetkazish bo'yicha yordam",
        "reset_delivery_sub": "Xabar kelmasa, yangi link so'rang.",
        "reset_change_password": "Parolni o'zgartirish",
        "reset_save_password": "Parolni saqlash",
        "reset_bad_link": "Reset link yaroqsiz",
        "reset_invalid_text": "Bu password reset link endi yaroqli emas.",
        "reset_request_new_link": "Yangi reset link so'rash",
        "reset_security_note": "Xavfsizlik eslatmasi",
        "reset_security_note_text": "Takrorlanmaydigan kuchli parol tanlang.",
        "reset_strength_text": "Kamida 8 ta belgi, harf, raqam va symbol ishlating.",
        "reset_strong_title": "Kuchli parol qo'ying",
        "reset_strong_sub": "Kuchli parol account va e'lonlaringizni himoya qiladi.",
        "reset_password_updated": "Parol yangilandi.",
        "reset_all_set": "Hammasi tayyor",
        "reset_best_action_title": "Keyingi eng yaxshi qadam",
        "reset_best_action_sub": "Login qilib ijara e'lonlarini boshqarishda davom eting.",
        "reset_go_home": "Bosh sahifaga",
        "report_title": "E'lon ustidan shikoyat",
        "report_sub": "Fake yoki noto'g'ri e'lonlarni belgilang.",
        "report_success": "Shikoyatingiz yuborildi.",
        "report_category": "Kategoriya tanlang",
        "report_category_fake": "Fake rasm yoki e'lon",
        "report_category_fraud": "Firibgarlik yoki scam",
        "report_category_abuse": "Qo'pol muomala",
        "report_category_incorrect": "Noto'g'ri ma'lumot",
        "report_category_other": "Boshqa",
        "report_message": "Muammoni yozing",
        "report_submit": "Shikoyat yuborish",
        "report_history": "Shikoyatlaringiz",
        "report_status_open": "Ochiq",
        "report_status_review": "Ko'rib chiqilmoqda",
        "report_status_resolved": "Hal qilindi",
        "report_status_rejected": "Rad etildi",
        "footer_copy": "Toshkent uchun maklersiz ijara, verified owner va toza e'lon boshqaruvi.",
        "footer_about": "Biz haqimizda",
        "footer_blog": "Blog",
        "footer_faq": "FAQ",
        "footer_legal": "Huquqiy",
        "footer_privacy": "Maxfiylik",
        "footer_terms": "Shartlar",
        "footer_agreement": "Kelishuv",
        "footer_contact": "Kontakt",
        "footer_rights": "Barcha huquqlar himoyalangan.",
        "footer_made": "Ijarachilar uchun yaratilgan",
    }
)

RU_TEXTS.update(
    {
        "loading_label": "Zagruzka...",
        "brand_sub": "Arenda napryamuyu, bez maklerov",
        "nav_about": "O nas",
        "nav_wishlist": "Izbrannoe",
        "logout": "Vyiti",
        "post": "Razmestit",
        "profile": "Profil",
        "view_rentals": "Smotret zhile",
        "learn_more": "Podrobnee",
        "badge_verified_owner": "Proverennyi vladelets",
        "comment_auth_hint": "Voidite ili zaregistriruites, chtoby ostavit otzyv.",
        "comment_name_label": "Imya",
        "comment_message_label": "Soobshchenie",
        "comment_placeholder": "Ostavte otzyv...",
        "comment_submit": "Otpravit otzyv",
        "comment_success": "Spasibo. Otzyv opublikovan.",
        "recent_comments": "Poslednie otzyvy",
        "anonymous_user": "Anonim",
        "no_comments": "Otzyvov poka net.",
        "pagination_prev": "Nazad",
        "pagination_next": "Vpered",
        "pagination_page": "Stranitsa",
        "browse_listings": "Smotret obyavleniya",
        "available_title": "Dostupnye doma",
        "available_sub": "Filtr po raionu, etazhu, byudzhetu i proverennym vladeltsam.",
        "filters_title": "Filtry",
        "filters_sub": "Bystro suzte spisok.",
        "rent_search": "Poisk",
        "rent_search_placeholder": "Raion, metro, nazvanie...",
        "district": "Raion",
        "all_districts": "Vse raiony",
        "rent_metro": "Metro",
        "rent_floor": "Etazh",
        "rent_floor_placeholder": "Kakoi etazh",
        "price_range": "Diapazon tsen",
        "rent_area": "Ploshchad",
        "rooms": "Komnaty",
        "rent_any": "Lyuboi",
        "only_verified": "Tolko proverennye vladeltsy",
        "rent_sort_by": "Sortirovka",
        "rent_sort_newest": "Novye",
        "rent_sort_price_asc": "Deshevle snachala",
        "rent_sort_price_desc": "Dorozhe snachala",
        "rent_sort_area_desc": "Bolshaya ploshchad",
        "apply_filters": "Primenyat",
        "rent_map_title": "Karta",
        "rent_map_sub": "Smotrite obyavleniya na karte.",
        "rent_map_view": "Otkryt kartu",
        "rent_map_page_sub": "Ispolzujte lokatsiyu dlya blizhaishih variantov.",
        "rent_map_back_list": "Nazad k spisku",
        "rent_map_choose_title": "Blizhaishie varianty",
        "rent_map_choose_sub": "Vyberite kartu, chtoby sfokusirovat marker.",
        "rent_map_loading": "Zagruzka obyavlenii na karte...",
        "rent_map_open_listing": "Otkryt obyavlenie",
        "no_results": "Po etim fil'tram nichego ne naideno.",
        "save": "Sohranit",
        "saved": "Sohraneno",
        "detail_view_on_map": "Smotret v Google Maps",
        "detail_owner_contact": "Kontakt vladeltsa",
        "detail_moderation_note": "Primechanie moderatsii",
        "detail_viewing_title": "Zapros na prosmotr",
        "detail_viewing_sub": "Vyberite vremya i ostavte kratkoe primechanie.",
        "detail_request_viewing": "Otpravit zapros",
        "detail_signin_title": "Voidite, chtoby prodolzhit",
        "detail_signin_sub": "Login nuzhen dlya zaprosa prosmotra ili reporta.",
        "dashboard_pending": "Ozhidaet",
        "dashboard_approve": "Odobreno",
        "dashboard_decline": "Otkloneno",
        "dashboard_preview": "Prosmotr",
        "dashboard_status_accepted": "Prinyato",
        "dashboard_status_declined": "Otkloneno",
        "dashboard_owner_verified": "Vladelets proveren",
        "dashboard_listing_views": "Prosmotry",
        "dashboard_listing_rooms": "komnaty",
        "dashboard_listing_area": "m2",
        "dashboard_listing_floor": "Etazh",
        "dashboard_promo_title": "Promo obyavleniya",
        "dashboard_promo_sub": "Podnimite proverennyi listing v poiske.",
        "dashboard_promo_activate": "Aktivirovat",
        "dashboard_promo_days": "dnei",
        "dashboard_promo_live_until": "Aktivno do",
        "dashboard_promo_price_label": "sum",
        "dashboard_promo_featured": "Promo",
        "dashboard_edit": "Izmenit",
        "dashboard_delete": "Udalit",
        "my_listings": "Dashboard",
        "my_listings_title": "Upravlenie obyavleniyami",
        "my_listings_sub": "Moderatsiya, verifikatsiya, promo i support v odnom meste.",
        "my_listings_updated": "Obnovleno",
        "my_listings_empty": "U vas poka net obyavlenii.",
        "my_listings_cta": "Razmestit pervoe obyavlenie",
        "dashboard_summary_listings": "Obyavleniya",
        "dashboard_summary_listings_sub": "Doma, privyazannye k akkauntu.",
        "dashboard_summary_viewings": "Zaprosy prosmotra",
        "dashboard_summary_viewings_sub": "Zaprosy po vashim obyavleniyam.",
        "dashboard_summary_promotions": "Aktivnye promo",
        "dashboard_summary_promotions_sub": "Obyavleniya podnyaty v poiske.",
        "dashboard_settings_title": "Upravlenie akkauntom",
        "dashboard_settings_sub": "Foto profilya, parol i Telegram v otdelnoi stranitse.",
        "dashboard_settings_button": "Otkryt nastroiki",
        "dashboard_listings_section": "Obyavleniya",
        "dashboard_pipeline_title": "Panel obyavlenii",
        "dashboard_pipeline_chip": "Owner workspace",
        "dashboard_verification_chip": "Verifikatsiya",
        "verification_title": "Verifikatsiya vladeltsa",
        "verification_sub": "Zagruzite dokumenty dlya badge verified owner.",
        "verification_doc_type": "Tip dokumenta",
        "verification_doc_passport": "Passport / ID",
        "verification_doc_property": "Dokument sobstvennosti",
        "verification_doc_contract": "Dopolnitelnyi dogovor",
        "verification_doc_listing": "Svyazannoe obyavlenie",
        "verification_doc_optional_listing": "Neobyazatelnoe obyavlenie",
        "verification_doc_file": "Fail dokumenta",
        "verification_doc_note": "Primechanie",
        "verification_upload": "Zagruzit dokument",
        "verification_history": "Istoriya verifikatsii",
        "verification_no_docs": "Dokumentov poka net.",
        "verification_status_pending": "Ozhidaet",
        "verification_status_approved": "Odobreno",
        "verification_status_rejected": "Otkloneno",
        "dashboard_support_chip": "Support",
        "dashboard_support_title": "Chat s adminom",
        "dashboard_support_sub": "Napishite adminam pryamo iz platformy.",
        "dashboard_support_button": "Otkryt support chat",
        "dashboard_support_none": "Support chata poka net.",
        "dashboard_support_unread": "Neprochitano",
        "admin_chat_title": "Admin support chat",
        "admin_chat_sub": "Pishite adminam v odnom thread.",
        "admin_chat_back": "Nazad v dashboard",
        "admin_chat_thread_list": "Chaty",
        "admin_chat_empty": "Support chata poka net.",
        "admin_chat_no_messages": "Soobshchenii poka net.",
        "admin_chat_placeholder": "Vashe soobshchenie",
        "admin_chat_send": "Otpravit",
        "admin_chat_assigned": "Naznachennyi admin",
        "admin_chat_unassigned": "Ne naznachen",
        "admin_chat_with_user": "Chat s userom",
        "account_settings": "Nastroiki akkaunta",
        "account_settings_title": "Nastroiki akkaunta",
        "account_settings_sub": "Upravlyayte profilem, parolem i Telegram.",
        "account_settings_back": "Nazad v dashboard",
        "dashboard_identity": "Lichnost",
        "dashboard_profile_photo": "Foto profilya",
        "dashboard_choose_image": "Vybrat foto",
        "dashboard_upload_note": "Zagruzite chetkoe foto profilya.",
        "dashboard_save_avatar": "Sohranit avatar",
        "dashboard_avatar_updated": "Avatar obnovlen.",
        "dashboard_badge_avatar": "Avatar sync",
        "dashboard_badge_password": "Bezopasnyi parol",
        "dashboard_full_name": "Polnoe imya",
        "dashboard_full_name_sub": "Izmenite imya v profile, chatah i listingah.",
        "dashboard_save_name": "Sohranit imya",
        "dashboard_name_updated": "Polnoe imya obnovleno.",
        "dashboard_security": "Bezopasnost",
        "dashboard_password_access": "Parol i vhod",
        "dashboard_old_password": "Staryi parol",
        "dashboard_new_password": "Novyi parol",
        "dashboard_new_password_confirm": "Podtverzhdenie novogo parolya",
        "dashboard_save_password": "Sohranit parol",
        "dashboard_password_updated": "Parol obnovlen.",
        "auth_telegram_badge": "Telegram",
        "dashboard_telegram_title": "Telegram akkaunt",
        "dashboard_telegram_sub": "Privyazhite Telegram dlya kodov i bystrogo vhoda.",
        "dashboard_telegram_open": "Otkryt bot",
        "dashboard_telegram_ready": "Kod gotov v bote.",
        "dashboard_telegram_code": "Kod iz bota",
        "dashboard_telegram_code_placeholder": "Vvedite 6-znachnyi kod",
        "dashboard_telegram_link_button": "Privyazat Telegram",
        "dashboard_telegram_unlink_button": "Otvyazat",
        "dashboard_telegram_linked": "Privyazannyi Telegram",
        "dashboard_telegram_not_linked": "Telegram poka ne privyazan.",
        "dashboard_telegram_bot_missing": "Telegram bot poka ne nastroyen.",
        "hero_title": "Nadezhnaya arenda v Tashkente bez maklerov",
        "hero_sub": "Smotrite proverennye doma i svyazyvaites s vladeltsami napryamuyu.",
        "home_metric_verified_listings": "Aktivnye listingi",
        "home_metric_happy_renters": "Arendatory",
        "home_metric_owner_rate": "Proverennye vladeltsy",
        "home_today_badge": "Live v Tashkente segodnya",
        "home_live_marketplace": "Live marketplace",
        "home_live_title": "Svezhie listingi s pryamym kontaktom",
        "home_live_no_brokers": "Bez makler-spama",
        "home_live_real_photos": "Listing s foto",
        "home_live_direct_contact": "Kontakt s owner",
        "how_title": "Kak eto rabotaet",
        "how_sub": "Ot poiska do klyuchei za tri shaga.",
        "step1_title": "Umnyi poisk",
        "step1_text": "Filtry po raionu, etazhu, komnatam i tsene.",
        "step2_title": "Proverte doverie",
        "step2_text": "Smotrite verified owner badge i primechaniya moderatsii.",
        "step3_title": "Deistvuite bystro",
        "step3_text": "Zaprosite prosmotr ili svyazhites s vladeltsem.",
        "why_title": "Pochemu HomeRentUz",
        "why_sub": "Doverie, pryamoi kontakt i menshe fake listingov.",
        "with_brokers": "Obychnyi poisk arendy",
        "with_platform": "S HomeRentUz",
        "why_items": {
            "commission": ("Lishnie posredniki", "Maklery povyshayut stoimost i zamedlyayut sdelku."),
            "fake_photos": ("Neponyatnoe kachestvo", "Starye foto i slabaya moderatsiya tratyat vremya."),
            "no_contract": ("Nebezopasnyi handoff", "K finalnomu etapu chasto net yasnosti."),
            "service_fee": ("Pryamoi kontakt", "Govorit s owner bez maklerov."),
            "verified": ("Proverennye vladeltsy", "Accepted listingi mogut imet owner verification."),
            "safe_comm": ("Strukturnye deistviya", "Prosmotry, izbrannoe i reporty v odnom meste."),
        },
        "popular_title": "Populyarnye obyavleniya",
        "popular_sub": "Svezhie accepted doma, kotorye chasto otkryvayut.",
        "feedback_title": "Otzyvy soobshchestva",
        "feedback_sub": "Ostavte korotkii otzyv o platforme.",
        "home_community_voice": "Community voice",
        "home_comments_title": "Chto govoryat usery",
        "cta_title": "Gotovy naiti sleduyushchii dom?",
        "cta_body": "Smotrite doma ili opublikuyte verified listing.",
        "about_title": "O HomeRentUz",
        "about_body": "HomeRentUz soedinyaet arendatorov i vladeltsev cherez chistye moderated listingi.",
        "mission_title": "Nasha missiya",
        "mission_body": "Ubrat makler-shum i uprostit arendu v Tashkente.",
        "benefit_nb": "Bez maklerov",
        "benefit_nb_text": "Pryamoi kontakt uskorayet protsess.",
        "benefit_vo": "Proverennye vladeltsy",
        "benefit_vo_text": "Owner verification povyshaet doverie.",
        "benefit_sc": "Strukturnyi kontakt",
        "benefit_sc_text": "Prosmotry, reporty i support v odnom produkte.",
        "stat_listings": "Obyavleniya",
        "stat_renters": "Arendatory",
        "stat_owners": "Proverennye vladeltsy",
        "post_kicker": "Owner listing",
        "post_page_title": "Razmestit obyavlenie ob arende",
        "post_page_sub": "Ukazhite dannye doma, kartu i kontakty.",
        "post_highlight_fast": "Bystryi review",
        "post_highlight_secure": "Owner verification",
        "post_highlight_free": "Besplatno",
        "post_form_title": "Dannye obyavleniya",
        "post_form_sub": "Zapolnite osnovnye dannye, lokatsiyu, etazh i foto.",
        "post_success": "Otpravleno",
        "post_response_time": "Obychno proverka v techenie dnya",
        "post_field_title": "Nazvanie",
        "post_field_district": "Raion",
        "post_field_metro": "Metro",
        "post_field_location": "Lokatsiya (adres ili ssylka)",
        "post_field_price": "Tsena",
        "post_field_rooms": "Komnaty",
        "post_field_area": "Ploshchad (m2)",
        "post_field_total_floors": "Skolko etazhei v zdanii",
        "post_field_floor": "Na kakom etazhe",
        "post_field_photos": "Foto",
        "post_field_desc": "Opisanie",
        "post_field_contact": "Kontakt",
        "post_field_email": "Email",
        "post_floor_hint": "Snachala vyberite etazhnost zdaniya, potom kvartirnyi etazh.",
        "post_floor_grid_empty": "Snachala vyberite etazhnost zdaniya.",
        "post_floor_select_placeholder": "Skolko etazhei",
        "post_floor_selected": "Vybrannyi etazh",
        "post_live_title": "Zagruzka foto",
        "post_live_sub": "Vyberite do 5 originalnyh foto.",
        "post_photos_hint": "Do 5 foto (JPG, PNG).",
        "post_upload_btn": "Zagruzit fail",
        "post_live_confirm": "Podtverdit foto",
        "post_submit": "Otpravit obyavlenie",
        "post_map_choose": "Vybrat",
        "post_map_locate": "Naiti menya",
        "post_map_pending": "Tochka vybrana. Nazhmite Vybrat.",
        "post_map_applied": "Lokatsiya primenena.",
        "post_map_locating": "Opredelyaem lokatsiyu...",
        "post_map_geo_error": "Ne udalos poluchit lokatsiyu.",
        "post_map_outside_tashkent": "Vybrannaya tochka vne Tashkenta.",
        "post_map_tashkent_focus": "Karta otkryvaetsya v centre Tashkenta.",
        "edit_listing_title": "Izmenit obyavlenie",
        "edit_listing_sub": "Obnovite dannye i otpravte listing na review.",
        "edit_listing_saved": "Izmeneniya sohraneny",
        "edit_save_changes": "Sohranit izmeneniya",
        "edit_back_dashboard": "Nazad v dashboard",
        "wishlist_title": "Izbrannye doma",
        "wishlist_empty": "Vy poka nichego ne sohranili.",
        "auth_title_signup": "Sozdat akkaunt HomeRentUz",
        "auth_sub_signup": "Zaregistriruites i privyazhite Telegram.",
        "auth_title_login": "S vozvrashcheniem",
        "auth_sub_login": "Voidite po parolyu ili cherez Telegram kod.",
        "auth_perk_secure": "Telegram-verifikatsiya",
        "auth_perk_post": "Razmeshchenie i upravlenie listingami",
        "auth_perk_sync": "Odin akkaunt dlya dashboard i support",
        "auth_name": "Imya",
        "auth_name_placeholder": "Ibrohim",
        "auth_email": "Email",
        "auth_email_placeholder": "you@example.com",
        "auth_password": "Parol",
        "auth_password_confirm": "Podtverzhdenie parolya",
        "auth_submit_signup": "Sozdat akkaunt",
        "auth_submit_login": "Voiti",
        "auth_remember": "Zapomnit",
        "auth_forgot": "Zabyli parol?",
        "auth_or": "ili",
        "auth_alt_login": "Est akkaunt?",
        "auth_alt_signup": "Nuzhen akkaunt?",
        "auth_continue_google": "Prodolzhit s Google",
        "auth_telegram_title": "Telegram verifikatsiya",
        "auth_telegram_sub_signup": "Otkroite bota, nazhmite Start i vvedite kod zdes.",
        "auth_telegram_sub_login": "Otkroite bota dlya novogo login-koda.",
        "auth_telegram_open_bot": "Otkryt Telegram bot",
        "auth_telegram_ready": "Kod poluchen. Vvedite ego nizhe.",
        "auth_telegram_bot_missing": "Telegram bot poka ne nastroyen.",
        "auth_telegram_step_open": "Otkryt bot",
        "auth_telegram_step_code": "Poluchit kod",
        "auth_telegram_step_finish": "Zavershit na web",
        "auth_telegram_code": "Telegram kod",
        "auth_telegram_code_placeholder": "Vvedite 6-znachnyi kod",
        "auth_telegram_submit": "Voiti cherez Telegram",
        "reset_telegram_title": "Sbros parolya cherez Telegram",
        "reset_telegram_only_help": "Sbros parolya rabotaet tolko cherez privyazannyi Telegram.",
        "reset_telegram_perk_linked": "Ispolzujte Telegram, privyazannyi k profilyu.",
        "reset_telegram_perk_code": "Poluchite korotkii kod iz bota.",
        "reset_telegram_perk_auto": "Zadaite novyi parol i srazu voidite.",
        "reset_telegram_sub": "Otkroite bota, poluchite kod i zadaite novyi parol.",
        "reset_telegram_note": "Bot otpravit odnorazovyi kod posle Start.",
        "reset_telegram_ready": "Telegram kod gotov.",
        "reset_telegram_button": "Sbrosit parol",
        "reset_step_email": "Email",
        "reset_step_open": "Otkryt",
        "reset_step_new_password": "Novyi parol",
        "reset_step_saved": "Sohraneno",
        "reset_check_email": "Proverte email",
        "reset_email_sent": "Email otpravlen",
        "reset_send_again": "Otpravit snova",
        "reset_delivery_title": "Pomoshch s dostavkoi",
        "reset_delivery_sub": "Esli pismo ne prishlo, zaprosite novuyu ssylku.",
        "reset_change_password": "Izmenit parol",
        "reset_save_password": "Sohranit parol",
        "reset_bad_link": "Nevernaya ssylka",
        "reset_invalid_text": "Eta ssylka sbrosa bolshe ne deistvuet.",
        "reset_request_new_link": "Zaprosit novuyu ssylku",
        "reset_security_note": "Bezopasnost",
        "reset_security_note_text": "Vyberite unikalnyi parol.",
        "reset_strength_text": "Minimum 8 simvolov, bukvy, tsifry i simvoly.",
        "reset_strong_title": "Zadaite silnyi parol",
        "reset_strong_sub": "Silnyi parol zashchishchaet akkaunt i listingi.",
        "reset_password_updated": "Parol obnovlen.",
        "reset_all_set": "Gotovo",
        "reset_best_action_title": "Sleduyushchii shag",
        "reset_best_action_sub": "Voidite i prodolzhaite upravlyat arendoi.",
        "reset_go_home": "Na glavnuyu",
        "report_title": "Report listinga",
        "report_sub": "Otmette fake ili nevernye listingi.",
        "report_success": "Report otpravlen.",
        "report_category": "Vyberite kategoriyu",
        "report_category_fake": "Fake foto ili listing",
        "report_category_fraud": "Moshennichestvo",
        "report_category_abuse": "Gruboe povedenie",
        "report_category_incorrect": "Nevernaya informatsiya",
        "report_category_other": "Drugoe",
        "report_message": "Opishite problemu",
        "report_submit": "Otpravit report",
        "report_history": "Vashi reporty",
        "report_status_open": "Otkryt",
        "report_status_review": "Na proverke",
        "report_status_resolved": "Reshen",
        "report_status_rejected": "Otklonen",
        "footer_copy": "Arenda v Tashkente bez maklerov, verified owners i chistoe upravlenie listingami.",
        "footer_about": "O nas",
        "footer_blog": "Blog",
        "footer_faq": "FAQ",
        "footer_legal": "Legal",
        "footer_privacy": "Privacy",
        "footer_terms": "Usloviya",
        "footer_agreement": "Soglashenie",
        "footer_contact": "Kontakt",
        "footer_rights": "Vse prava zashchishcheny.",
        "footer_made": "Sdelano dlya arendatorov",
    }
)
_TEXT_CACHE: dict[str, TextBox] = {}


def _merge(a: dict, b: dict) -> dict:
    for key, value in b.items():
        if isinstance(value, dict) and isinstance(a.get(key), dict):
            _merge(a[key], value)
        else:
            a[key] = value
    return a


def _texts(lang: str) -> TextBox:
    if lang not in _TEXT_CACHE:
        data = copy.deepcopy(BASE_TEXTS)
        if lang == "uz":
            _merge(data, copy.deepcopy(UZ_TEXTS))
        elif lang == "ru":
            _merge(data, copy.deepcopy(RU_TEXTS))
        _TEXT_CACHE[lang] = TextBox(data)
    return _TEXT_CACHE[lang]


def _lang(request) -> str:
    lang = request.GET.get("lang") or request.POST.get("lang") or getattr(request, "session", {}).get("lang") or "en"
    if lang not in {"en", "uz", "ru"}:
        lang = "en"
    if hasattr(request, "session"):
        request.session["lang"] = lang
    return lang


def _query_string(source, exclude: set[str] | None = None, updates: dict | None = None) -> str:
    params = source.copy()
    for key in exclude or set():
        params.pop(key, None)
    for key, value in (updates or {}).items():
        if value in (None, "", False):
            params.pop(key, None)
        else:
            params[key] = value
    encoded = params.urlencode()
    return f"?{encoded}" if encoded else ""


def _parse_int(value):
    try:
        return int(str(value).strip())
    except (TypeError, ValueError):
        return None


def _parse_float(value):
    try:
        return float(str(value).strip())
    except (TypeError, ValueError):
        return None


def _extract_coordinates(raw_value: str | None):
    raw = (raw_value or "").strip()
    if not raw:
        return None
    matches = re.findall(r"(-?\d+(?:\.\d+)?)", raw)
    if len(matches) >= 2:
        lat, lng = _parse_float(matches[0]), _parse_float(matches[1])
        if lat is not None and lng is not None and -90 <= lat <= 90 and -180 <= lng <= 180:
            return lat, lng
    parsed = urlparse(raw)
    for key in ("q", "query", "ll"):
        values = parse_qs(parsed.query).get(key)
        if values:
            coords = _extract_coordinates(values[0])
            if coords:
                return coords
    return None


def _format_location_label(value: str) -> str:
    text = re.sub(r"[+/,_-]+", " ", unquote((value or "").strip()))
    text = re.sub(r"\s+", " ", text).strip(" /,")
    return " ".join(word.capitalize() for word in text.split()) if text else ""


def _humanize_location(raw_location: str | None, latitude=None, longitude=None, resolve_remote: bool = False) -> str:
    del resolve_remote
    raw = (raw_location or "").strip()
    if not raw:
        return f"{latitude:.6f}, {longitude:.6f}" if latitude is not None and longitude is not None else ""
    parsed = urlparse(raw)
    if parsed.scheme in {"http", "https"}:
        params = parse_qs(parsed.query)
        for key in ("q", "query"):
            values = params.get(key)
            if values:
                candidate = values[0]
                coords = _extract_coordinates(candidate)
                return f"{coords[0]:.6f}, {coords[1]:.6f}" if coords and not re.search(r"[A-Za-z]", candidate) else _format_location_label(candidate)
        path = unquote(parsed.path)
        for pattern in (r"/search/([^/@]+)", r"/place/([^/@]+)"):
            match = re.search(pattern, path)
            if match:
                return _format_location_label(match.group(1))
    coords = _extract_coordinates(raw)
    return f"{coords[0]:.6f}, {coords[1]:.6f}" if coords and not re.search(r"[A-Za-z]", raw) else _format_location_label(raw)


def _parse_datetime_local(raw_value: str | None):
    raw = (raw_value or "").strip()
    if not raw:
        return None
    try:
        parsed = timezone.datetime.fromisoformat(raw)
    except ValueError:
        return None
    return timezone.make_aware(parsed, timezone.get_current_timezone()) if timezone.is_naive(parsed) else parsed


def _relative_time(value, lang: str) -> str:
    if value is None:
        return ""
    seconds = max(int((timezone.now() - value).total_seconds()), 0)
    if seconds < 60:
        return {"uz": "hozirgina", "ru": "tolko chto", "en": "just now"}[lang]
    minutes = seconds // 60
    if minutes < 60:
        return f"{minutes} daqiqa oldin" if lang == "uz" else f"{minutes} min nazad" if lang == "ru" else f"{minutes} minutes ago"
    hours = minutes // 60
    if hours < 24:
        return f"{hours} soat oldin" if lang == "uz" else f"{hours} ch nazad" if lang == "ru" else f"{hours} hours ago"
    days = hours // 24
    return f"{days} kun oldin" if lang == "uz" else f"{days} dney nazad" if lang == "ru" else f"{days} days ago"


def _is_within_tashkent(latitude, longitude) -> bool:
    return latitude is not None and longitude is not None and TASHKENT_BOUNDS["south"] <= latitude <= TASHKENT_BOUNDS["north"] and TASHKENT_BOUNDS["west"] <= longitude <= TASHKENT_BOUNDS["east"]


def _parse_floor_selection(total_raw, floor_raw, lang: str):
    total_floors, floor = _parse_int(total_raw), _parse_int(floor_raw)
    errors = []
    if total_floors is None and floor is None:
        return None, None, errors
    if total_floors is None or floor is None:
        return total_floors, floor, [{"uz": "Bino qavatlari va xonadon etajini birga tanlang.", "ru": "Ukazhite etazh doma i etazh kvartiry vmeste.", "en": "Choose both the building height and the apartment floor."}[lang]]
    if total_floors < 1 or total_floors > 32:
        errors.append({"uz": "Bino qavatlari 1 dan 32 gacha bolishi kerak.", "ru": "Etazhnost dolzhna byt ot 1 do 32.", "en": "Building floors must stay between 1 and 32."}[lang])
    if floor < 1:
        errors.append({"uz": "Etaj 1 dan boshlangan bolishi kerak.", "ru": "Etazh dolzhen nachinatsya s 1.", "en": "Floor must be at least 1."}[lang])
    if floor > total_floors:
        errors.append({"uz": "Etaj bino qavatidan yuqori bololmaydi.", "ru": "Etazh ne mozhet byt vyshe etazhnosti doma.", "en": "Floor cannot be higher than the building height."}[lang])
    return total_floors, floor, errors


def _live_promotion_subquery(now=None):
    current = now or timezone.now()
    return ListingPromotion.objects.filter(listing=OuterRef("pk"), status=ListingPromotion.STATUS_ACTIVE, ends_at__gt=current).order_by("-tier_rank", "-started_at", "-created_at")


def _with_live_promotion(queryset, now=None):
    live = _live_promotion_subquery(now)
    return queryset.annotate(
        active_promo_rank=Coalesce(Subquery(live.values("tier_rank")[:1], output_field=IntegerField()), Value(0)),
        active_promo_started=Subquery(live.values("started_at")[:1], output_field=DateTimeField()),
        active_promo_name=Coalesce(Subquery(live.values("plan_name")[:1], output_field=CharField()), Value("", output_field=CharField())),
        active_promo_ends_at=Subquery(live.values("ends_at")[:1], output_field=DateTimeField()),
    )


def _apply_listing_sort(queryset, sort: str):
    ordering = [F("active_promo_rank").desc(), F("active_promo_started").desc(nulls_last=True)]
    if sort == "price_asc":
        ordering += ["price", "-created_at"]
    elif sort == "price_desc":
        ordering += ["-price", "-created_at"]
    elif sort == "area_desc":
        ordering += ["-area", "-created_at"]
    else:
        ordering.append("-created_at")
    return queryset.order_by(*ordering)


def _approved_listings_queryset():
    return _with_live_promotion(RentalListing.objects.filter(status=RentalListing.STATUS_ACCEPTED).select_related("owner").prefetch_related("photos"))


def _decorate_listing(listing: RentalListing):
    listing.image = listing.main_image
    listing.promotion_name = getattr(listing, "active_promo_name", "") or ""
    listing.promotion_ends_at = getattr(listing, "active_promo_ends_at", None)
    if listing.latitude is not None and listing.longitude is not None:
        listing.map_query = f"{listing.latitude:.6f},{listing.longitude:.6f}"
    else:
        listing.map_query = listing.location or f"{listing.district} {listing.metro}".strip()
    return listing


def _wished_ids(user) -> set[int]:
    return set(Wish.objects.filter(user=user).values_list("listing_id", flat=True)) if getattr(user, "is_authenticated", False) else set()


def _filtered_listings_queryset(request):
    filters = {
        "q": (request.GET.get("q", "") or "").strip(),
        "district": (request.GET.get("district", "") or "").strip(),
        "floor": (request.GET.get("floor", "") or "").strip(),
        "min_price": (request.GET.get("minPrice", "") or "").strip(),
        "max_price": (request.GET.get("maxPrice", "") or "").strip(),
        "min_area": (request.GET.get("minArea", "") or "").strip(),
        "max_area": (request.GET.get("maxArea", "") or "").strip(),
        "rooms": (request.GET.get("rooms", "") or "").strip(),
        "verified_only": request.GET.get("verifiedOnly") in {"1", "on", "true"},
        "sort": (request.GET.get("sort", "") or "newest").strip() or "newest",
    }
    queryset = _approved_listings_queryset()
    if filters["q"]:
        q = filters["q"]
        queryset = queryset.filter(Q(title__icontains=q) | Q(district__icontains=q) | Q(metro__icontains=q) | Q(location__icontains=q) | Q(description__icontains=q))
    if filters["district"]:
        queryset = queryset.filter(district__icontains=filters["district"])
    if filters["floor"] and _parse_int(filters["floor"]):
        queryset = queryset.filter(floor=_parse_int(filters["floor"]))
    if _parse_int(filters["min_price"]) is not None:
        queryset = queryset.filter(price__gte=_parse_int(filters["min_price"]))
    if _parse_int(filters["max_price"]) is not None:
        queryset = queryset.filter(price__lte=_parse_int(filters["max_price"]))
    if _parse_int(filters["min_area"]) is not None:
        queryset = queryset.filter(area__gte=_parse_int(filters["min_area"]))
    if _parse_int(filters["max_area"]) is not None:
        queryset = queryset.filter(area__lte=_parse_int(filters["max_area"]))
    if filters["rooms"] and _parse_int(filters["rooms"]):
        room_value = _parse_int(filters["rooms"])
        queryset = queryset.filter(rooms__gte=4) if room_value >= 4 else queryset.filter(rooms=room_value)
    if filters["verified_only"]:
        queryset = queryset.filter(verified_owner=True)
    return _apply_listing_sort(queryset, filters["sort"]), filters


def _build_stats():
    accepted = RentalListing.objects.filter(status=RentalListing.STATUS_ACCEPTED)
    total = accepted.count()
    return {"verified_listings": total, "happy_renters": 5000, "verified_owners_percent": round(accepted.filter(verified_owner=True).count() / total * 100) if total else 0}


def _comments_context(request, lang: str, comment_error: str = ""):
    comments_page = Paginator(UserComment.objects.order_by("-created_at"), 4).get_page(request.GET.get("comment_page"))
    comments = list(comments_page.object_list)
    for comment in comments:
        comment.relative_created_at = _relative_time(comment.created_at, lang)
    return {"comments": comments, "comments_page": comments_page, "comments_page_query": _query_string(request.GET, {"comment_page", "commented"}).lstrip("?"), "comment_submitted": request.GET.get("commented") == "1", "comment_error": comment_error}


def _handle_comment_post(request, lang: str):
    if request.method != "POST" or request.POST.get("comment_form") != "1":
        return None, ""
    if not request.user.is_authenticated:
        return None, {"uz": "Fikr qoldirish uchun avval kiring yoki royxatdan oting.", "ru": "Pered komentariem nuzhno voiti ili zaregistrirovatsya.", "en": "Please log in or sign up before leaving a comment."}[lang]
    message = (request.POST.get("message", "") or "").strip()
    if len(message) < 3:
        return None, {"uz": "Izoh kamida 3 ta belgidan iborat bolishi kerak.", "ru": "Kommentariy dolzhen soderzhat hotya by 3 simvola.", "en": "Comment must be at least 3 characters long."}[lang]
    UserComment.objects.create(name=(request.POST.get("name", "") or "").strip(), message=message[:1000])
    return redirect(f"{request.path}?{urlencode({'lang': lang, 'commented': 1})}"), ""


def home(request):
    lang = _lang(request)
    redirect_response, comment_error = _handle_comment_post(request, lang)
    if redirect_response:
        return redirect_response
    popular = list(_apply_listing_sort(_approved_listings_queryset(), "newest")[:3])
    for listing in popular:
        _decorate_listing(listing)
    context = {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "stats": _build_stats(), "popular": popular, "wished_ids": _wished_ids(request.user)}
    context.update(_comments_context(request, lang, comment_error))
    return render(request, "home.html", context)


def about(request):
    lang = _lang(request)
    redirect_response, comment_error = _handle_comment_post(request, lang)
    if redirect_response:
        return redirect_response
    context = {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "stats": _build_stats()}
    context.update(_comments_context(request, lang, comment_error))
    return render(request, "about.html", context)


def rent(request):
    lang = _lang(request)
    queryset, filters = _filtered_listings_queryset(request)
    page_obj = Paginator(queryset, 9).get_page(request.GET.get("page"))
    listings = list(page_obj.object_list)
    for listing in listings:
        _decorate_listing(listing)
    return render(request, "rent.html", {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "filters": filters, "listings": listings, "page_obj": page_obj, "total": queryset.count(), "page_query": _query_string(request.GET, {"page"}).lstrip("?"), "map_query": _query_string(request.GET, {"page"}), "wished_ids": _wished_ids(request.user)})


def rent_map(request):
    lang = _lang(request)
    queryset, _filters = _filtered_listings_queryset(request)
    listings = list(queryset[:60])
    for listing in listings:
        _decorate_listing(listing)
    map_listings = [{"id": listing.pk, "title": listing.title, "image": listing.image, "price": listing.price, "district": listing.district, "location": listing.location, "lat": listing.latitude, "lng": listing.longitude, "query": listing.location or f"{listing.district} {listing.metro}".strip(), "url": reverse("listing_detail", args=[listing.pk]) + f"?lang={lang}"} for listing in listings]
    return render(request, "rent_map.html", {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "listings": listings, "map_listings": map_listings, "total": queryset.count(), "list_query": _query_string(request.GET, {"page"})})


def _owned_listings_queryset(user):
    return RentalListing.objects.filter(Q(owner=user) | Q(owner__isnull=True, email__iexact=user.email))


def _support_admin_user(user):
    qs = User.objects.filter(is_staff=True)
    if getattr(user, "is_staff", False):
        qs = qs.exclude(pk=user.pk)
    return qs.order_by("id").first()


def _support_summary(thread: SupportThread, current_user):
    last_message = thread.messages.select_related("sender").order_by("-created_at").first()
    return {
        "id": thread.pk,
        "user_name": display_name_for_user(thread.user),
        "admin_name": display_name_for_user(thread.admin) if thread.admin_id else "",
        "updated_at": timezone.localtime(thread.updated_at).strftime("%d %b %H:%M"),
        "last_message_preview": last_message.body[:100] if last_message else "",
        "unread_count": thread.messages.filter(is_read=False).exclude(sender=current_user).count(),
    }


def _support_detail(thread: SupportThread, current_user):
    thread.messages.filter(is_read=False).exclude(sender=current_user).update(is_read=True)
    messages = []
    for item in thread.messages.select_related("sender").order_by("created_at"):
        messages.append(
            {
                "id": item.pk,
                "body": item.body,
                "is_self": item.sender_id == current_user.id,
                "sender_is_staff": bool(item.sender.is_staff),
                "sender_name": display_name_for_user(item.sender),
                "created_at_label": timezone.localtime(item.created_at).strftime("%d %b %H:%M"),
            }
        )
    return {
        "id": thread.pk,
        "user_name": display_name_for_user(thread.user),
        "admin_name": display_name_for_user(thread.admin) if thread.admin_id else "",
        "updated_at": timezone.localtime(thread.updated_at).strftime("%d %b %H:%M"),
        "messages": messages,
        "reply_url": reverse("reply_admin_chat", args=[thread.pk]),
    }


def _account_settings_redirect(lang: str, **params):
    return redirect(f"{reverse('account_settings')}?{urlencode({'lang': lang, **params})}")


def _contact_payload(contact: str):
    value = (contact or "").strip()
    if not value:
        return {"label": "", "href": "", "type": "plain"}
    if value.startswith("@"):
        return {"label": value, "href": f"https://t.me/{value[1:]}", "type": "telegram"}
    tg_match = re.search(r"(?:https?://)?t\.me/([A-Za-z0-9_]+)", value, re.IGNORECASE)
    if tg_match:
        username = tg_match.group(1)
        return {"label": f"@{username}", "href": f"https://t.me/{username}", "type": "telegram"}
    digits = re.sub(r"[^\d+]", "", value)
    return {"label": value, "href": f"tel:{digits}", "type": "phone"} if digits else {"label": value, "href": "", "type": "plain"}


def listing_detail(request, pk: int):
    lang = _lang(request)
    listing = get_object_or_404(RentalListing.objects.select_related("owner").prefetch_related("photos"), pk=pk, status=RentalListing.STATUS_ACCEPTED)
    viewed_key = f"listing-viewed-{listing.pk}"
    if not request.session.get(viewed_key):
        RentalListing.objects.filter(pk=listing.pk).update(view_count=F("view_count") + 1)
        request.session[viewed_key] = True
        listing.refresh_from_db(fields=["view_count"])
    photos = [photo.display_url for photo in listing.photos.all()] or [listing.main_image]
    is_listing_owner = request.user.is_authenticated and listing.owner_id == request.user.id
    viewing_requests = list(ViewingRequest.objects.filter(listing=listing, requester=request.user).order_by("-created_at")) if request.user.is_authenticated and not is_listing_owner else []
    user_reports = list(ComplaintReport.objects.filter(listing=listing, reporter=request.user).order_by("-created_at")) if request.user.is_authenticated and not is_listing_owner else []
    map_query = f"{listing.latitude:.6f},{listing.longitude:.6f}" if listing.latitude is not None and listing.longitude is not None else listing.location or ""
    context = {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "listing": listing, "photos": photos, "description": listing.description.strip(), "contact": listing.contact, "email": listing.email, "contact_info": _contact_payload(listing.contact), "map_query": map_query, "owner_user": listing.owner, "is_listing_owner": is_listing_owner, "viewing_requests": viewing_requests, "user_reports": user_reports, "report_success": request.GET.get("reported") == "1"}
    return render(request, "listing_detail.html", context)


@login_required
def wishlist(request):
    lang = _lang(request)
    listings = []
    for wish in Wish.objects.filter(user=request.user).select_related("listing").prefetch_related("listing__photos"):
        if wish.listing.status == RentalListing.STATUS_ACCEPTED:
            listings.append(_decorate_listing(wish.listing))
    return render(request, "wishlist.html", {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "listings": listings})


@login_required
def toggle_wish(request, pk: int):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    listing = get_object_or_404(RentalListing, pk=pk, status=RentalListing.STATUS_ACCEPTED)
    wish, created = Wish.objects.get_or_create(user=request.user, listing=listing)
    if not created:
        wish.delete()
    return redirect(request.META.get("HTTP_REFERER") or reverse("rent"))


@login_required
def account_settings(request):
    lang = _lang(request)
    profile, _ = Profile.objects.get_or_create(user=request.user)
    telegram_account = TelegramAccount.objects.filter(user=request.user).first()
    telegram_link = auth_session_payload(ensure_auth_session(request, TelegramAuthSession.PURPOSE_LINK, request.user))
    context = {
        "lang": lang,
        "lang_query": f"?lang={lang}",
        "path": request.path,
        "t": _texts(lang),
        "profile": profile,
        "telegram_account": telegram_account,
        "telegram_link": telegram_link,
        "password_form": PasswordChangeForm(user=request.user),
        "avatar_success": request.GET.get("avatar_updated") == "1",
        "avatar_error": {"uz": "Avatar yuklash uchun rasm tanlang.", "ru": "Vyberite izobrazhenie dlya avatara.", "en": "Choose an image to upload as avatar."}[lang] if request.GET.get("avatar_error") == "1" else "",
        "name_success": request.GET.get("name_updated") == "1",
        "name_error": {"uz": "Toliq ismni kiriting.", "ru": "Ukazhite polnoe imya.", "en": "Enter a full name."}[lang] if request.GET.get("name_error") == "1" else "",
        "password_success": request.GET.get("password_changed") == "1",
        "full_name_value": "",
    }
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "change_password":
            context["password_form"] = PasswordChangeForm(user=request.user, data=request.POST)
            if context["password_form"].is_valid():
                context["password_form"].save()
                update_session_auth_hash(request, context["password_form"].user)
                return _account_settings_redirect(lang, password_changed=1)
        elif action == "upload_avatar":
            avatar = request.FILES.get("avatar")
            if avatar:
                profile.avatar = avatar
                profile.save()
                return _account_settings_redirect(lang, avatar_updated=1)
            return _account_settings_redirect(lang, avatar_error=1)
        elif action == "update_profile_name":
            full_name = (request.POST.get("full_name", "") or "").strip()
            if not full_name:
                return _account_settings_redirect(lang, name_error=1)
            request.user.first_name = full_name
            request.user.last_name = ""
            request.user.save(update_fields=["first_name", "last_name"])
            return _account_settings_redirect(lang, name_updated=1)
    return render(request, "account_settings.html", context)


@login_required
def my_listings(request):
    lang = _lang(request)

    def _dashboard_redirect(**params):
        return redirect(f"{reverse('dashboard')}?{urlencode({'lang': lang, **params})}")

    RentalListing.objects.filter(owner__isnull=True, email__iexact=request.user.email).update(owner=request.user)
    listings_qs = _with_live_promotion(_owned_listings_queryset(request.user).prefetch_related("photos"))
    promotion_plans = list(PromotionPlan.objects.filter(is_active=True).order_by("tier_rank", "price_uzs"))
    listings = [{"id": item.pk, "title": item.title, "price": item.price, "district": item.district, "status": item.get_status_display(), "status_code": item.status, "updated": item.created_at, "main_image": item.main_image, "view_count": item.view_count, "rooms": item.rooms, "area": item.area, "floor": item.floor, "total_floors": item.total_floors, "verified_owner": item.verified_owner, "moderation_note": item.moderation_note, "owner_verification_note": item.owner_verification_note, "can_preview": item.status == RentalListing.STATUS_ACCEPTED, "can_promote": item.status == RentalListing.STATUS_ACCEPTED and item.verified_owner, "promotion_name": getattr(item, "active_promo_name", "") or "", "promotion_ends_at": getattr(item, "active_promo_ends_at", None), "promotion_tier_rank": getattr(item, "active_promo_rank", 0) or 0} for item in listings_qs.order_by("-created_at")]
    viewing_request_count = ViewingRequest.objects.filter(listing__in=listings_qs).count()
    active_promo_count = sum(1 for item in listings if item["promotion_name"])
    verification_docs = list(OwnerVerificationDocument.objects.filter(user=request.user).select_related("listing", "reviewed_by").order_by("-created_at"))
    if request.user.is_staff:
        support_threads_qs = SupportThread.objects.filter(Q(admin=request.user) | Q(admin__isnull=True))
        support_thread = support_threads_qs.select_related("user", "admin").order_by("-updated_at").first()
        support_unread_count = SupportMessage.objects.filter(thread__in=support_threads_qs, is_read=False).exclude(sender=request.user).count()
    else:
        support_thread = SupportThread.objects.filter(user=request.user).select_related("user", "admin").order_by("-updated_at").first()
        support_unread_count = support_thread.messages.filter(is_read=False).exclude(sender=request.user).count() if support_thread else 0
    verification_success = request.GET.get("verification_uploaded") == "1"
    verification_submission_message = {"uz": "Sizning malumotlaringiz qabul qilindi. Admin tekshiruvdan song korib chiqadi.", "ru": "Dannye polucheny. Admin proverit ih.", "en": "Your details were received."}[lang]
    verification_error = {"uz": "Document file va type majburiy.", "ru": "Nuzhny tip dokumenta i fail.", "en": "Verification file and type are required."}[lang] if request.GET.get("verification_error") == "1" else ""
    support_error = {"uz": "Savolingizni yozing.", "ru": "Vvedite vash vopros.", "en": "Write your question."}[lang] if request.GET.get("support_error") == "1" else ""
    promo_success = request.GET.get("promo_success") == "1"
    promo_message = "Promo faollashtirildi." if promo_success else ""
    promo_error = ""
    if request.GET.get("promo_error") == "plan":
        promo_error = {"uz": "Tanlangan promo plan topilmadi.", "ru": "Vybrannyi promo plan ne naiden.", "en": "Selected promotion plan was not found."}[lang]
    elif request.GET.get("promo_error") == "not_eligible":
        promo_error = {"uz": "Promo faqat accepted va verified owner uylar uchun ochiladi.", "ru": "Promo dostupno tolko dlya accepted i verified listingov.", "en": "Only accepted listings with verified owners can be promoted."}[lang]
    if request.method == "POST":
        action = request.POST.get("action")
        if action == "upload_verification_document":
            document_file = request.FILES.get("document_file")
            document_type = (request.POST.get("document_type", "") or "").strip()
            listing_id = (request.POST.get("listing_id", "") or "").strip()
            related_listing = get_object_or_404(listings_qs, pk=listing_id) if listing_id else None
            if document_file and document_type in {OwnerVerificationDocument.TYPE_PASSPORT, OwnerVerificationDocument.TYPE_PROPERTY, OwnerVerificationDocument.TYPE_CONTRACT}:
                OwnerVerificationDocument.objects.create(user=request.user, listing=related_listing, document_type=document_type, document_file=document_file, note=(request.POST.get("note", "") or "").strip()[:1200])
                return _dashboard_redirect(verification_uploaded=1)
            return _dashboard_redirect(verification_error=1)
        if action == "activate_promotion":
            listing = get_object_or_404(listings_qs, pk=(request.POST.get("listing_id", "") or "").strip())
            plan = PromotionPlan.objects.filter(pk=(request.POST.get("plan_id", "") or "").strip(), is_active=True).first()
            if plan is None:
                return _dashboard_redirect(promo_error="plan")
            if listing.status != RentalListing.STATUS_ACCEPTED or not listing.verified_owner:
                return _dashboard_redirect(promo_error="not_eligible")
            now = timezone.now()
            ListingPromotion.objects.filter(listing=listing, status=ListingPromotion.STATUS_ACTIVE, ends_at__gt=now).update(status=ListingPromotion.STATUS_CANCELLED, ends_at=now, updated_at=now)
            ListingPromotion.objects.create(listing=listing, owner=request.user, plan=plan, plan_name=plan.name, duration_days=plan.duration_days, price_paid_uzs=plan.price_uzs, tier_rank=plan.tier_rank, started_at=now, ends_at=now + timedelta(days=plan.duration_days))
            return _dashboard_redirect(promo_success=1)
        if action == "start_support_message" and not request.user.is_staff:
            body = (request.POST.get("message", "") or "").strip()
            if not body:
                return _dashboard_redirect(support_error=1)
            admin_user = _support_admin_user(request.user)
            thread, _ = SupportThread.objects.get_or_create(user=request.user, defaults={"admin": admin_user})
            if thread.admin_id is None and admin_user is not None:
                thread.admin = admin_user
                thread.save(update_fields=["admin", "updated_at"])
            SupportMessage.objects.create(thread=thread, sender=request.user, body=body[:2000])
            thread.save(update_fields=["updated_at"])
            return redirect(reverse("admin_chat") + f"?lang={lang}")
    context = {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "listings": listings, "viewing_request_count": viewing_request_count, "active_promo_count": active_promo_count, "promotion_plans": promotion_plans, "verification_docs": verification_docs, "support_thread": support_thread, "support_unread_count": support_unread_count, "verification_success": verification_success, "verification_submission_message": verification_submission_message, "verification_error": verification_error, "promo_success": promo_success, "promo_message": promo_message, "promo_error": promo_error, "support_error": support_error, "verification_document_types": OwnerVerificationDocument.TYPE_CHOICES}
    return render(request, "my_listings.html", context)


@login_required
def admin_chat(request):
    lang = _lang(request)
    selected_thread_id = int(request.GET.get("thread")) if (request.GET.get("thread") or "").isdigit() else None
    if not request.user.is_staff:
        admin_user = _support_admin_user(request.user)
        selected_thread, _ = SupportThread.objects.get_or_create(user=request.user, defaults={"admin": admin_user})
        if selected_thread.admin_id is None and admin_user is not None:
            selected_thread.admin = admin_user
            selected_thread.save(update_fields=["admin", "updated_at"])
        if selected_thread_id is None:
            selected_thread_id = selected_thread.pk
        thread_items = list(SupportThread.objects.filter(user=request.user).select_related("user", "admin").order_by("-updated_at"))
    else:
        thread_items = list(SupportThread.objects.filter(Q(admin=request.user) | Q(admin__isnull=True)).select_related("user", "admin").order_by("-updated_at"))
    selected_thread_obj = next((thread for thread in thread_items if thread.pk == selected_thread_id), thread_items[0] if thread_items else None)
    threads = [_support_summary(thread, request.user) for thread in thread_items]
    selected_thread = _support_detail(selected_thread_obj, request.user) if selected_thread_obj else None
    return render(request, "admin_chat.html", {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "threads": threads, "selected_thread": selected_thread, "support_messages": selected_thread["messages"] if selected_thread else []})


@login_required
def reply_admin_chat(request, thread_id: int):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    lang = _lang(request)
    thread = get_object_or_404(SupportThread.objects.select_related("user", "admin"), pk=thread_id)
    if request.user.id != thread.user_id and not request.user.is_staff:
        return HttpResponseForbidden("Forbidden")
    if request.user.is_staff and thread.admin_id is None:
        thread.admin = request.user
        thread.save(update_fields=["admin", "updated_at"])
    redirect_url = reverse("admin_chat") + f"?lang={lang}" + (f"&thread={thread.pk}" if request.user.is_staff else "")
    body = (request.POST.get("message", "") or "").strip()
    if not body:
        return redirect(redirect_url)
    SupportMessage.objects.create(thread=thread, sender=request.user, body=body[:2000])
    thread.save(update_fields=["updated_at"])
    return redirect(redirect_url)


def post_listing(request):
    lang = _lang(request)
    submitted = request.GET.get("submitted") == "1"
    form_data = request.POST.dict() if request.method == "POST" else {}
    form_data.setdefault("latitude", "")
    form_data.setdefault("longitude", "")
    form_data.setdefault("total_floors", "")
    form_data.setdefault("floor", "")
    uploaded_files = request.FILES.getlist("photo_files") if request.method == "POST" else []
    selected_files = uploaded_files[:5]
    validation_errors: list[str] = []
    submission_message = {"uz": "Sizning malumotlaringiz qabul qilindi. Admin tekshiruvdan song elon qabul yoki rad etiladi.", "ru": "Dannye polucheny. Posle proverki admin odobrit ili otklonit obyavlenie.", "en": "Your details were received. After review, admins will accept or reject the listing."}[lang]
    if request.method == "POST":
        if not selected_files:
            validation_errors.append({"uz": "Davom etish uchun kamida bitta rasm yuklang.", "ru": "Zagruzite hotya by odno foto.", "en": "Upload at least one photo to continue."}[lang])
        total_floors, floor, floor_errors = _parse_floor_selection(form_data.get("total_floors"), form_data.get("floor"), lang)
        validation_errors.extend(floor_errors)
        raw_location = (form_data.get("location", "") or "").strip()
        latitude = _parse_float(form_data.get("latitude"))
        longitude = _parse_float(form_data.get("longitude"))
        if latitude is None or longitude is None:
            coords = _extract_coordinates(raw_location)
            if coords:
                latitude, longitude = coords
        if not validation_errors and not _is_within_tashkent(latitude, longitude):
            validation_errors.append(_texts(lang).post_map_outside_tashkent)
        if not validation_errors:
            listing = RentalListing.objects.create(
                title=(form_data.get("title", "") or "").strip(),
                owner=request.user if request.user.is_authenticated else None,
                district=(form_data.get("district", "") or "").strip(),
                metro=(form_data.get("metro", "") or "").strip(),
                location=_humanize_location(raw_location, latitude, longitude, resolve_remote=True),
                latitude=latitude,
                longitude=longitude,
                price=_parse_int(form_data.get("price")) or 0,
                area=_parse_int(form_data.get("area")) or 0,
                rooms=_parse_int(form_data.get("rooms")) or 1,
                total_floors=total_floors,
                floor=floor,
                photo_url="",
                description=(form_data.get("description", "") or "").strip(),
                contact=(form_data.get("contact", "") or "").strip(),
                email=((form_data.get("email", "") or (request.user.email if request.user.is_authenticated else ""))).strip(),
                verified_owner=False,
                status=RentalListing.STATUS_PENDING,
            )
            for photo_file in selected_files:
                ListingPhoto.objects.create(listing=listing, image=photo_file, image_name=getattr(photo_file, "name", "") or "")
            return redirect(f"{reverse('post')}?{urlencode({'lang': lang, 'submitted': 1})}")
    return render(request, "post_listing.html", {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "submitted": submitted, "submission_message": submission_message, "form_data": form_data, "uploaded_files": [f.name for f in selected_files], "floor_options": FLOOR_OPTIONS, "validation_errors": validation_errors})


@login_required
def send_message(request, pk: int):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    lang = _lang(request)
    listing = get_object_or_404(RentalListing, pk=pk, status=RentalListing.STATUS_ACCEPTED)
    if not listing.owner_id or listing.owner_id == request.user.id:
        return redirect(reverse("listing_detail", args=[pk]) + f"?lang={lang}")
    body = (request.POST.get("message", "") or "").strip()
    if len(body) < 3:
        return redirect(reverse("listing_detail", args=[pk]) + f"?lang={lang}")
    conversation, _ = Conversation.objects.get_or_create(listing=listing, renter=request.user, owner=listing.owner)
    Message.objects.create(conversation=conversation, sender=request.user, body=body[:2000])
    conversation.last_message_at = timezone.now()
    conversation.save(update_fields=["last_message_at"])
    return redirect(reverse("dashboard") + f"?{urlencode({'lang': lang, 'conversation': conversation.pk})}")


@login_required
def reply_message(request, conversation_id: int):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    lang = _lang(request)
    conversation = get_object_or_404(Conversation.objects.select_related("owner", "renter"), pk=conversation_id)
    if request.user.id not in {conversation.owner_id, conversation.renter_id}:
        return HttpResponseForbidden("Forbidden")
    body = (request.POST.get("message", "") or "").strip()
    if not body:
        return redirect(reverse("dashboard") + f"?{urlencode({'lang': lang, 'conversation': conversation.pk})}")
    Message.objects.create(conversation=conversation, sender=request.user, body=body[:2000])
    conversation.last_message_at = timezone.now()
    conversation.save(update_fields=["last_message_at"])
    return redirect(reverse("dashboard") + f"?{urlencode({'lang': lang, 'conversation': conversation.pk})}")


@login_required
def request_viewing(request, pk: int):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    listing = get_object_or_404(RentalListing, pk=pk, status=RentalListing.STATUS_ACCEPTED)
    if listing.owner_id == request.user.id:
        return redirect(reverse("listing_detail", args=[pk]) + f"?lang={_lang(request)}")
    requested_for = _parse_datetime_local(request.POST.get("requested_for"))
    if requested_for is None or requested_for <= timezone.now():
        return redirect(reverse("listing_detail", args=[pk]) + f"?lang={_lang(request)}")
    ViewingRequest.objects.create(listing=listing, requester=request.user, requested_for=requested_for, note=(request.POST.get("note", "") or "").strip()[:1000])
    return redirect(reverse("listing_detail", args=[pk]) + f"?lang={_lang(request)}")


@login_required
def submit_report(request, pk: int):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    listing = get_object_or_404(RentalListing, pk=pk, status=RentalListing.STATUS_ACCEPTED)
    if listing.owner_id == request.user.id:
        return redirect(reverse("listing_detail", args=[pk]) + f"?lang={_lang(request)}")
    category = (request.POST.get("category", "") or "").strip()
    message = (request.POST.get("message", "") or "").strip()
    if category not in {ComplaintReport.CATEGORY_FAKE, ComplaintReport.CATEGORY_FRAUD, ComplaintReport.CATEGORY_ABUSE, ComplaintReport.CATEGORY_INCORRECT, ComplaintReport.CATEGORY_OTHER} or len(message) < 10:
        return redirect(reverse("listing_detail", args=[pk]) + f"?lang={_lang(request)}")
    ComplaintReport.objects.create(reporter=request.user, listing=listing, reported_user=listing.owner, category=category, message=message[:1500])
    logger.info("Complaint report created for listing %s by user %s", listing.pk, request.user.pk)
    return redirect(reverse("listing_detail", args=[pk]) + f"?lang={_lang(request)}&reported=1")


@login_required
def update_viewing_request(request, request_id: int):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    viewing_request = get_object_or_404(ViewingRequest.objects.select_related("listing"), pk=request_id)
    if viewing_request.listing.owner_id != request.user.id:
        return HttpResponseForbidden("Forbidden")
    status = request.POST.get("status")
    if status not in {ViewingRequest.STATUS_APPROVED, ViewingRequest.STATUS_DECLINED, ViewingRequest.STATUS_PENDING}:
        return redirect(reverse("dashboard") + f"?lang={_lang(request)}")
    viewing_request.status = status
    viewing_request.owner_response = (request.POST.get("owner_response", "") or "").strip()[:255]
    viewing_request.save(update_fields=["status", "owner_response"])
    return redirect(reverse("dashboard") + f"?lang={_lang(request)}")


@login_required
def edit_listing(request, pk: int):
    lang = _lang(request)
    listing = get_object_or_404(_owned_listings_queryset(request.user), pk=pk)
    form_data = request.POST.dict() if request.method == "POST" else {"title": listing.title, "district": listing.district, "metro": listing.metro, "location": listing.location, "price": listing.price, "area": listing.area, "rooms": listing.rooms, "total_floors": "" if listing.total_floors is None else str(listing.total_floors), "floor": "" if listing.floor is None else str(listing.floor), "description": listing.description, "contact": listing.contact, "email": listing.email, "latitude": "" if listing.latitude is None else str(listing.latitude), "longitude": "" if listing.longitude is None else str(listing.longitude)}
    saved = False
    validation_errors: list[str] = []
    if request.method == "POST":
        raw_location = (request.POST.get("location", "") or "").strip()
        total_floors, floor, validation_errors = _parse_floor_selection(request.POST.get("total_floors"), request.POST.get("floor"), lang)
        if not validation_errors:
            latitude, longitude = _parse_float(request.POST.get("latitude")), _parse_float(request.POST.get("longitude"))
            if latitude is None or longitude is None:
                coords = _extract_coordinates(raw_location)
                if coords:
                    latitude, longitude = coords
            if not _is_within_tashkent(latitude, longitude):
                validation_errors.append(_texts(lang).post_map_outside_tashkent)
            else:
                listing.title = (request.POST.get("title", "") or "").strip()
                listing.district = (request.POST.get("district", "") or "").strip()
                listing.metro = (request.POST.get("metro", "") or "").strip()
                listing.location = _humanize_location(raw_location, latitude, longitude, resolve_remote=True)
                listing.price = _parse_int(request.POST.get("price")) or listing.price
                listing.area = _parse_int(request.POST.get("area")) or listing.area
                listing.rooms = _parse_int(request.POST.get("rooms")) or listing.rooms
                listing.total_floors = total_floors
                listing.floor = floor
                listing.description = (request.POST.get("description", "") or "").strip()
                listing.contact = (request.POST.get("contact", "") or "").strip()
                listing.email = (request.POST.get("email", "") or "").strip()
                listing.latitude = latitude
                listing.longitude = longitude
                listing.owner = request.user
                listing.status = RentalListing.STATUS_PENDING
                listing.save()
                saved = True
    return render(request, "edit_listing.html", {"lang": lang, "lang_query": f"?lang={lang}", "path": request.path, "t": _texts(lang), "listing": listing, "form_data": form_data, "floor_options": FLOOR_OPTIONS, "validation_errors": validation_errors, "saved": saved})


@login_required
def delete_listing(request, pk: int):
    if request.method != "POST":
        return HttpResponseNotAllowed(["POST"])
    get_object_or_404(_owned_listings_queryset(request.user), pk=pk).delete()
    return redirect(reverse("dashboard") + f"?lang={_lang(request)}")
