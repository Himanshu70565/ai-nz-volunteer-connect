from django.contrib import admin

from .models import Organisation


@admin.register(Organisation)
class OrganisationAdmin(admin.ModelAdmin):
    list_display = ("name", "city", "verification_status", "created_at")
    list_filter = ("verification_status",)
    readonly_fields = ("verified_by", "verified_at")
