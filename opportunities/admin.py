from django.contrib import admin

from .models import Category, Opportunity, Registration, Shift


class ShiftInline(admin.TabularInline):
    model = Shift
    extra = 0
    readonly_fields = ("confirmed_count",)  # only changed by services, never by hand


@admin.register(Opportunity)
class OpportunityAdmin(admin.ModelAdmin):
    list_display = ("title", "organisation", "status", "city", "start_datetime")
    list_filter = ("status", "category")
    search_fields = ("title", "organisation__name")
    inlines = [ShiftInline]


@admin.register(Registration)
class RegistrationAdmin(admin.ModelAdmin):
    list_display = ("volunteer", "opportunity", "status", "created_at")
    list_filter = ("status",)
    readonly_fields = ("status", "shift", "opportunity", "volunteer")


admin.site.register(Category)
