from django.conf import settings
from django.conf.urls.static import static
from django.contrib import admin
from django.contrib.auth import views as auth_views
from django.urls import path

from accounts import views as acc
from accounts.forms import EmailLoginForm
from ai import views as ai
from ai import voice
from core import api, staff
from opportunities import views as opp
from organisations import views as org

urlpatterns = [
    # Public
    path("", opp.home, name="home"),
    path("opportunities/", opp.opportunity_list, name="opportunity_list"),
    path("opportunities/<int:pk>/", opp.opportunity_detail, name="opportunity_detail_short"),
    path("opportunities/<int:pk>/join/", opp.join, name="join"),
    path("opportunities/<int:pk>/report/", opp.report_listing, name="report_listing"),
    path("opportunities/<int:pk>/<slug:slug>/", opp.opportunity_detail, name="opportunity_detail"),
    path("organisations/<int:pk>/", opp.organisation_public, name="organisation_public"),
    path("search/", ai.search_page, name="ai_search"),
    path("location/", opp.set_location, name="set_location"),
    path("privacy/", opp.privacy, name="privacy"),

    # Accounts
    path("accounts/login/", auth_views.LoginView.as_view(authentication_form=EmailLoginForm, redirect_authenticated_user=True), name="login"),
    path("accounts/logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("accounts/signup/", acc.signup_volunteer, name="signup"),
    path("accounts/signup/organisation/", acc.signup_organisation, name="signup_org"),
    path("accounts/welcome/", acc.after_login, name="after_login"),
    path("accounts/verify/<str:token>/", acc.verify_email, name="verify_email"),
    path("accounts/verify-resend/", acc.resend_verification, name="resend_verification"),
    path("accounts/password-reset/", auth_views.PasswordResetView.as_view(template_name="account/password_reset.html",
                                                                         email_template_name="account/password_reset_email.txt"), name="password_reset"),
    path("accounts/password-reset/sent/", auth_views.PasswordResetDoneView.as_view(template_name="account/password_reset_done.html"), name="password_reset_done"),
    path("accounts/reset/<uidb64>/<token>/", auth_views.PasswordResetConfirmView.as_view(template_name="account/password_reset_confirm.html"), name="password_reset_confirm"),
    path("accounts/reset/done/", auth_views.PasswordResetCompleteView.as_view(template_name="account/password_reset_complete.html"), name="password_reset_complete"),
    path("accounts/profile/", acc.profile, name="profile"),
    path("accounts/export/", acc.export_data, name="export_data"),
    path("accounts/delete/", acc.delete_account, name="delete_account"),

    # Volunteer
    path("me/", opp.volunteer_dashboard, name="volunteer_dashboard"),
    path("me/thank-you/<int:pk>/", opp.registration_done, name="registration_done"),
    path("me/registrations/<int:pk>/cancel/", opp.cancel_registration, name="cancel_registration"),
    path("me/registrations/<int:pk>/calendar.ics", opp.registration_ics, name="registration_ics"),
    path("notifications/", opp.notifications, name="notifications"),

    # Organisation
    path("org/", org.dashboard, name="org_dashboard"),
    path("org/profile/", org.profile, name="org_profile"),
    path("org/opportunities/new/", org.opportunity_create, name="org_opportunity_new"),
    path("org/opportunities/draft/", org.opportunity_draft, name="org_opportunity_draft"),
    path("org/opportunities/<int:pk>/", org.opportunity_manage, name="org_opportunity"),
    path("org/opportunities/<int:pk>/edit/", org.opportunity_edit, name="org_opportunity_edit"),
    path("org/opportunities/<int:pk>/action/", org.opportunity_action, name="org_opportunity_action"),
    path("org/opportunities/<int:pk>/volunteers.csv", org.volunteers_csv, name="org_volunteers_csv"),
    path("org/registrations/<int:pk>/", org.registration_action, name="org_registration_action"),

    # Administrators
    path("staff/", staff.home, name="staff_home"),
    path("staff/organisations/", staff.organisations, name="staff_orgs"),
    path("staff/organisations/<int:pk>/", staff.organisation_action, name="staff_org_action"),
    path("staff/users/", staff.users, name="staff_users"),
    path("staff/users/<int:pk>/", staff.user_action, name="staff_user_action"),
    path("staff/categories/", staff.categories, name="staff_categories"),
    path("staff/opportunities/", staff.opportunities, name="staff_opportunities"),
    path("staff/reports/", staff.reports, name="staff_reports"),
    path("staff/audit/", staff.audit_log, name="staff_audit"),
    path("staff/emails/", staff.emails, name="staff_emails"),
    path("django-admin/", admin.site.urls),

    # JSON API
    path("api/opportunities", api.opportunities),
    path("api/opportunities/<int:pk>", api.opportunity_detail),
    path("api/opportunities/<int:pk>/register", api.register),
    path("api/categories", api.categories),
    path("api/ai/search", ai.search_api, name="ai_search_api"),
    path("api/ai/transcribe", voice.transcribe, name="ai_transcribe"),
    path("api/profile", api.profile),
    path("api/volunteer/dashboard", api.volunteer_dashboard),
    path("api/volunteer/registrations", api.volunteer_registrations),
    path("api/registrations/<int:pk>/cancel", api.cancel_registration),
    path("api/organisations", api.organisations_create),
    path("api/organisations/me", api.organisations_me),
    path("api/organisations/opportunities", api.org_opportunities),
    path("api/organisations/opportunities/<int:pk>", api.org_opportunity_update),
    path("api/organisations/opportunities/<int:pk>/volunteers", api.org_opportunity_volunteers),
    path("api/notifications", api.notifications),
    path("api/notifications/read", api.notifications_read),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
