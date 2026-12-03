from django.contrib import admin
from django.contrib.auth.admin import UserAdmin

from .models import User, VolunteerProfile


@admin.register(User)
class AppUserAdmin(UserAdmin):
    list_display = ("email", "role", "is_active", "email_verified_at", "date_joined")
    list_filter = ("role", "is_active")
    fieldsets = UserAdmin.fieldsets + (("Platform", {"fields": ("role", "email_verified_at", "notify_reminders", "notify_updates", "notify_new_volunteers")}),)


admin.site.register(VolunteerProfile)
