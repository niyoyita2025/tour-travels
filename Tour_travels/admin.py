from django.contrib import admin
from django.db import transaction

from . import scheduling
from .forms import TourScheduleForm

from .models import (
    FAQ, AboutSection, ActivityLog, BackgroundImage, Booking, CoHost, ContactDetail, CultureItem,
    Destination, DetailBook, DetailLink, DetailPhoto, DetailSection, DetailsPage, Inquiry, Notification,
    Review, ScheduleRule, SiteSettings, SocialLink, TourSchedule,
)


@admin.register(Destination)
class DestinationAdmin(admin.ModelAdmin):
    list_display = ('name', 'location', 'is_featured', 'is_active')
    list_editable = ('is_featured', 'is_active')
    list_filter = ('is_featured', 'is_active')
    search_fields = ('name', 'location', 'description')

    def save_model(self, request, obj, form, change):
        super().save_model(request, obj, form, change)
        if not change:
            scheduling.open_hours(obj)  # every new destination can be booked straight away


@admin.register(Booking)
class BookingAdmin(admin.ModelAdmin):
    list_display = ('reference', 'full_name', 'destination', 'travel_date', 'guests', 'status', 'created_at')
    list_filter = ('status', 'travel_date')
    search_fields = ('reference', 'full_name', 'email', 'destination__name')
    readonly_fields = ('reference', 'created_at', 'updated_at')
    filter_horizontal = ('extra_places',)


@admin.register(BackgroundImage)
class BackgroundImageAdmin(admin.ModelAdmin):
    list_display = ('section', 'image', 'updated_at')


@admin.register(DetailsPage)
class DetailsPageAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return False

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        from django.shortcuts import redirect
        from django.urls import reverse
        return redirect(reverse('admin:Tour_travels_detailspage_change', args=[DetailsPage.load().pk]))


@admin.register(SocialLink)
class SocialLinkAdmin(admin.ModelAdmin):
    list_display = ('platform', 'label', 'url', 'order', 'is_active')
    list_editable = ('order', 'is_active')


@admin.register(ContactDetail)
class ContactDetailAdmin(admin.ModelAdmin):
    list_display = ('kind', 'label', 'value', 'order', 'is_active')
    list_editable = ('order', 'is_active')


@admin.register(AboutSection)
class AboutSectionAdmin(admin.ModelAdmin):
    list_display = ('heading', 'order', 'is_active')
    list_editable = ('order', 'is_active')


@admin.register(DetailPhoto)
class DetailPhotoAdmin(admin.ModelAdmin):
    list_display = ('caption', 'order', 'is_active')
    list_editable = ('order', 'is_active')


@admin.register(DetailBook)
class DetailBookAdmin(admin.ModelAdmin):
    list_display = ('title', 'author', 'order', 'is_active')
    list_editable = ('order', 'is_active')


@admin.register(DetailLink)
class DetailLinkAdmin(admin.ModelAdmin):
    list_display = ('title', 'url', 'order', 'is_active')
    list_editable = ('order', 'is_active')


@admin.register(DetailSection)
class DetailSectionAdmin(admin.ModelAdmin):
    list_display = ('heading', 'order', 'is_active')
    list_editable = ('order', 'is_active')


@admin.register(CoHost)
class CoHostAdmin(admin.ModelAdmin):
    list_display = ('name', 'order', 'is_active')
    list_editable = ('order', 'is_active')
    search_fields = ('name',)


@admin.register(Review)
class ReviewAdmin(admin.ModelAdmin):
    list_display = ('destination', 'user', 'rating', 'is_published', 'created_at')
    list_filter = ('rating', 'is_published')
    list_editable = ('is_published',)


@admin.register(SiteSettings)
class SiteSettingsAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        return not SiteSettings.objects.exists()

    def has_delete_permission(self, request, obj=None):
        return False

    def changelist_view(self, request, extra_context=None):
        obj = SiteSettings.load()
        from django.shortcuts import redirect
        from django.urls import reverse
        return redirect(reverse('admin:Tour_travels_sitesettings_change', args=[obj.pk]))


@admin.register(CultureItem)
class CultureItemAdmin(admin.ModelAdmin):
    list_display = ('title', 'icon', 'order', 'is_active')
    list_editable = ('order', 'is_active')


@admin.register(Inquiry)
class InquiryAdmin(admin.ModelAdmin):
    list_display = ('name', 'email', 'destination', 'is_resolved', 'created_at')
    list_filter = ('is_resolved',)
    list_editable = ('is_resolved',)
    search_fields = ('name', 'email', 'message')


@admin.register(ActivityLog)
class ActivityLogAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'action', 'description', 'actor')
    list_filter = ('action',)
    search_fields = ('description', 'action')

    def has_add_permission(self, request):
        return False

    def has_change_permission(self, request, obj=None):
        return False


@admin.register(Notification)
class NotificationAdmin(admin.ModelAdmin):
    list_display = ('title', 'recipient', 'is_read', 'created_at')
    list_filter = ('is_read',)


@admin.register(TourSchedule)
class TourScheduleAdmin(admin.ModelAdmin):
    form = TourScheduleForm  # same capacity checks as the staff dashboard
    list_display = ('destination', 'date', 'start_time', 'capacity', 'seats_booked', 'is_open')
    list_filter = ('is_open', 'destination', 'date')
    list_editable = ('is_open',)
    readonly_fields = ('seats_booked',)
    search_fields = ('destination__name',)


@admin.register(ScheduleRule)
class ScheduleRuleAdmin(admin.ModelAdmin):
    """Destination timetables. Saving here opens the start times at once, as the Automatic timetables page does."""
    list_display = ('destination', 'default_start', 'last_start', 'interval_hours', 'tour_hours', 'daily_capacity')
    fields = ('destination', 'default_start', 'last_start', 'interval_hours', 'tour_hours', 'operating_days',
              'daily_capacity', 'days_ahead')
    search_fields = ('destination__name',)

    def save_model(self, request, obj, form, change):
        with transaction.atomic():
            super().save_model(request, obj, form, change)
            scheduling.sync_rule(obj.destination)


@admin.register(FAQ)
class FAQAdmin(admin.ModelAdmin):
    list_display = ('question', 'order', 'is_active')
    list_editable = ('order', 'is_active')
