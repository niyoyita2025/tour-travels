"""
Administrator pages for visit times (dates, times and capacity) and the booking calendar.
All views here are administrator-only.
"""

from datetime import date, timedelta

from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import notifications, scheduling
from .calendar_service import build_month
from .forms import ScheduleRuleForm, TourScheduleBulkForm, TourScheduleForm, matching_dates
from .models import Booking, Destination, ScheduleRule, TourSchedule
from .views import staff_required


@staff_required
def admin_schedules(request):
    schedules = TourSchedule.objects.select_related('destination').annotate(
        booking_count=Count('bookings', filter=Q(bookings__status__in=['pending', 'confirmed'])),
    )
    place = request.GET.get('place', '')
    show = request.GET.get('show', 'upcoming')
    if place.isdigit():
        schedules = schedules.filter(destination_id=int(place))
    if show == 'upcoming':
        schedules = schedules.filter(date__gte=timezone.localdate())
    elif show == 'past':
        schedules = schedules.filter(date__lt=timezone.localdate()).order_by('-date', 'start_time')
    return render(request, 'admin/schedules.html', {
        'schedules': schedules[:300],
        'places': Destination.objects.order_by('name'),
        'place': place,
        'show': show,
    })


@staff_required
def admin_schedule_form(request, pk=None):
    schedule = get_object_or_404(TourSchedule, pk=pk) if pk is not None else None
    old = (schedule.date, schedule.start_time) if schedule else None
    if request.method == 'POST':
        form = TourScheduleForm(request.POST, instance=schedule)
        if form.is_valid():
            item = form.save()
            if old and old != (item.date, item.start_time):
                # Keep every booking's travel date in step with its slot, and tell each customer.
                Booking.objects.filter(schedule=item).update(travel_date=item.date)
                was = f'{old[0]:%d %b %Y} at {old[1]:%H:%M}'
                affected = Booking.objects.filter(
                    schedule=item, status__in=[Booking.Status.PENDING, Booking.Status.CONFIRMED],
                ).select_related('destination', 'schedule')
                for booking in affected:
                    notifications.schedule_changed(booking, was, actor=request.user)
                if affected:
                    messages.info(request, f'{len(affected)} customer(s) on this time were emailed about the change.')
            verb = 'Updated' if schedule else 'Added'
            notifications.log_activity(request.user, 'schedule.saved',
                                       f'{verb} visit time: {item} (capacity {item.capacity})')
            messages.success(request, f'{verb} visit time: {item.date:%d %b %Y} {item.start_time:%H:%M}, '
                                      f'capacity {item.capacity}.')
            return redirect('admin_schedules')
        messages.error(request, 'Please fix the highlighted fields.')
    else:
        form = TourScheduleForm(instance=schedule)
    return render(request, 'admin/schedule_form.html', {'form': form, 'schedule': schedule})


SPAN_DAYS = 30  # the range the add-dates form starts with
WEEKDAY_NAMES = ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun']
# Client details never appear on the calendar. They are removed before the page is built.
PRIVATE_BOOKING_FIELDS = ('email', 'phone')


def _create_dates(data):
    """Create every date on the chosen weekdays, at each start time. Dates that exist are kept as they are.

    All or nothing: if anything fails part way, nothing is left half-created. Returns (created, skipped).
    """
    created = skipped = 0
    with transaction.atomic():
        for day in matching_dates(data['start_date'], data['end_date'], data['weekdays']):
            for start in data['start_times']:
                _, was_created = TourSchedule.objects.get_or_create(
                    destination=data['destination'], date=day, start_time=start,
                    defaults={'capacity': data['capacity'], 'is_open': data['is_open']},
                )
                created += was_created
                skipped += not was_created
    return created, skipped


@staff_required
def admin_schedule_bulk(request):
    """Adds many dates from the calendar's form. A plain visit to this address shows the calendar."""
    if request.method != 'POST':
        return redirect('admin_calendar')
    form = TourScheduleBulkForm(request.POST)
    if form.is_valid():
        data = form.cleaned_data
        created, skipped = _create_dates(data)
        notifications.log_activity(request.user, 'schedule.bulk',
                                   f'Added {created} visit time(s) for {data["destination"].name}')
        text = f'Added {created} date(s) for {data["destination"].name}.'
        if skipped:
            text += f' {skipped} already existed and were left unchanged.'
        messages.success(request, text)
        return redirect(f"{reverse('admin_calendar')}?place={data['destination'].pk}"
                        f"&month={data['start_date']:%Y-%m}")
    messages.error(request, 'No dates were added. Please fix the highlighted fields.')
    today = timezone.localdate()
    year, month = _month_from_value(request.POST.get('start_date', '')[:7], today)
    return _calendar_page(request, _destination_from_value(request.POST.get('destination')), year, month, '', form)


@staff_required
@require_POST
def admin_schedule_toggle(request, pk):
    """Open or close one start time for new bookings. Bookings already made are not changed."""
    schedule = get_object_or_404(TourSchedule, pk=pk)
    schedule.is_open = not schedule.is_open
    schedule.save(update_fields=['is_open'])
    state = 'open' if schedule.is_open else 'closed'
    notifications.log_activity(request.user, 'schedule.toggled', f'{schedule} is now {state} for booking')
    messages.success(request, f'{schedule.start_time:%H:%M} on {schedule.date:%d %b} is now {state} for new bookings.')
    target = request.POST.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                 require_https=request.is_secure()):
        return redirect(target)
    return redirect('admin_calendar')


@staff_required
@require_POST
def admin_schedule_delete(request, pk):
    schedule = get_object_or_404(TourSchedule, pk=pk)
    label = str(schedule)
    try:
        schedule.delete()
    except ProtectedError:
        messages.error(request, f'"{label}" has bookings, so it cannot be deleted. '
                                'Close the slot instead so no new clients can book it.')
    else:
        notifications.log_activity(request.user, 'schedule.deleted', f'Deleted visit time: {label}')
        messages.success(request, f'Deleted "{label}".')
    return redirect('admin_schedules')


@staff_required
def admin_scheduling(request):
    """Every place, with its automatic timetable where it has one."""
    rules = {rule.destination_id: rule for rule in ScheduleRule.objects.all()}
    rows = [{'destination': destination, 'rule': rules.get(destination.pk)}
            for destination in Destination.objects.order_by('name')]
    return render(request, 'admin/scheduling.html', {'rows': rows})


@staff_required
def admin_scheduling_edit(request, destination_id):
    """Set a place's timetable: start times, interval, visit length, operating days, capacity and group sizes."""
    destination = get_object_or_404(Destination, pk=destination_id)
    rule = ScheduleRule.objects.filter(destination=destination).first() or ScheduleRule(destination=destination)
    if request.method == 'POST':
        form = ScheduleRuleForm(request.POST, instance=rule, destination=destination)
        if form.is_valid():
            with transaction.atomic():
                rule = form.save()
                added, removed = scheduling.sync_rule(destination)
            notifications.log_activity(
                request.user, 'schedule.rule',
                f'Saved the timetable for {destination.name}: {len(rule.start_times())} start times a day, '
                f'{added} opened, {removed} removed')
            messages.success(request, f'Timetable saved for "{destination.name}". {added} new start time(s) opened'
                                      f' and {removed} unbooked time(s) that no longer fit were removed.')
            return redirect('admin_scheduling')
        messages.error(request, 'Please fix the highlighted fields.')
    else:
        form = ScheduleRuleForm(instance=rule, destination=destination)
    saved = rule.pk is not None
    return render(request, 'admin/scheduling_form.html', {
        'form': form,
        'destination': destination,
        'rule': rule if saved else None,
        'times': rule.start_times() if saved else [],
    })


@staff_required
@require_POST
def admin_scheduling_off(request, destination_id):
    """Stop automatic dates for a place. Booked times are kept; unbooked future times are removed."""
    destination = get_object_or_404(Destination, pk=destination_id)
    with transaction.atomic():
        removed = scheduling.turn_off(destination)
    notifications.log_activity(request.user, 'schedule.rule_off', f'Stopped the automatic timetable for {destination.name}')
    messages.success(request, f'Automatic dates stopped for "{destination.name}". {removed} unbooked time(s) removed; '
                              'booked times were kept.')
    return redirect('admin_scheduling')


def _destination_from_value(value):
    if value and str(value).isdigit():
        return Destination.objects.filter(pk=int(value)).first()
    return None


def _month_from_value(value, today):
    """(year, month) from 'YYYY-MM'. Anything missing, invalid or in the past shows the current month."""
    try:
        year, month = (int(part) for part in value.split('-'))
        if 1 <= month <= 12 and (year, month) >= (today.year, today.month):
            return year, month
    except (AttributeError, ValueError):
        pass
    return today.year, today.month


def _bulk_defaults(destination, start):
    return {
        'destination': destination.pk if destination else None,
        'start_date': start,
        'end_date': start + timedelta(days=SPAN_DAYS - 1),
        'weekdays': [str(day) for day in range(7)],
        'start_times': ['09:00', '17:00'],  # morning and evening sessions
        'capacity': 2,
        'is_open': True,
    }


def _calendar_page(request, destination, year, month, selected_iso, form):
    today = timezone.localdate()
    cal = build_month(year, month, destination, today, with_bookings=True)
    selected_day = next((d for w in cal['weeks'] for d in w if d['iso'] == selected_iso and d['in_month']), None)
    if selected_day is not None:
        for booking in selected_day['bookings']:
            for field in PRIVATE_BOOKING_FIELDS:
                booking.pop(field, None)
    return render(request, 'admin/calendar.html', {
        'cal': cal,
        'places': Destination.objects.order_by('name'),
        'place': destination,
        'place_query': f'place={destination.pk}&' if destination else '',
        'selected_day': selected_day,
        'weekday_names': WEEKDAY_NAMES,
        'form': form,
    })


@staff_required
def admin_calendar(request):
    """The booking calendar: each month's dates and bookings, with the form for adding many dates."""
    today = timezone.localdate()
    place_value = request.GET.get('place', '')
    destination = _destination_from_value(place_value)
    if place_value and destination is None:
        raise Http404
    year, month = _month_from_value(request.GET.get('month', ''), today)
    start = today if (year, month) == (today.year, today.month) else date(year, month, 1)
    form = TourScheduleBulkForm(initial=_bulk_defaults(destination, start))
    return _calendar_page(request, destination, year, month, request.GET.get('date', ''), form)
