"""
The booking flow: calendar → choose a date and time → sign in or register → booking form.

A visitor who is not signed in can browse the calendar and pick a slot. Their choice
is kept in the session ("booking intent"), so registering or signing in returns them
to the same place, date and time. Availability is rechecked at every step, and again
inside the database transaction that saves the booking (see bookings.py).
"""

import re
from datetime import datetime
from urllib.parse import urlencode

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_GET

from . import notifications, scheduling
from .bookings import BookingUnavailable, check_slot_open, create_booking, expire_stale_holds
from .calendar_service import availability_payload, build_month
from .forms import BookingForm
from .models import MAX_EXTRA_PLACES, Booking, Destination, ScheduleRule, TourSchedule, UserProfile

SUMMARY_FIELDS = ['schedule', 'guests', 'duration_hours', 'extra_places', 'full_name', 'email', 'phone', 'country',
                  'special_requests']
INTENT_KEY = 'booking_intent'
INTENT_MAX_AGE_SECONDS = 2 * 60 * 60  # a remembered choice is kept for two hours
MONTH_RE = re.compile(r'^(\d{4})-(\d{2})$')


# ---------- remembering the visitor's choice across sign-in ----------

def save_intent(request, schedule, guests, extra_places=()):
    request.session[INTENT_KEY] = {
        'schedule': schedule.pk,
        'slug': schedule.destination.slug,
        'guests': guests,
        'extra_places': _place_ids(extra_places),
        'saved_at': timezone.now().timestamp(),
    }


def _place_ids(values):
    """Only whole numbers, and only a few: these come from the address bar or a form."""
    return [value for value in values if value.isdigit()][:MAX_EXTRA_PLACES]


def read_intent(request):
    data = request.session.get(INTENT_KEY)
    if not data:
        return None
    if timezone.now().timestamp() - data.get('saved_at', 0) > INTENT_MAX_AGE_SECONDS:
        clear_intent(request)
        return None
    return data


def clear_intent(request):
    request.session.pop(INTENT_KEY, None)


# ---------- helpers ----------

def _slot_for(destination, schedule_id):
    """The slot the visitor chose, which must belong to this place. Anything else is a 404."""
    try:
        pk = int(schedule_id)
    except (TypeError, ValueError):
        raise Http404
    return get_object_or_404(TourSchedule.objects.select_related('destination'), pk=pk, destination=destination)


def _parse_guests(value, default=1):
    try:
        return max(int(value), 1)
    except (TypeError, ValueError):
        return default


def _group_size(request, destination):
    """How many guests the visitor is booking for, kept within the place's smallest and largest group."""
    guests = _parse_guests(request.GET.get('guests'), default=destination.min_guests)
    return min(max(guests, destination.min_guests), destination.max_guests)


def _month_from_request(request):
    """Year and month to show: from ?date=, else ?month=, else this month. Never before this month."""
    today = timezone.localdate()
    selected = request.GET.get('date', '')
    try:
        day = datetime.strptime(selected, '%Y-%m-%d').date()
        return day.year, day.month
    except ValueError:
        pass
    match = MONTH_RE.match(request.GET.get('month', ''))
    if match:
        year, month = int(match.group(1)), int(match.group(2))
        if 1 <= month <= 12 and (year, month) >= (today.year, today.month):
            return year, month
    return today.year, today.month


# ---------- the calendar ----------

@require_GET
def visit_calendar(request, slug):
    destination = get_object_or_404(Destination, slug=slug, is_active=True)
    expire_stale_holds()
    scheduling.top_up(destination)  # there are always dates ahead
    year, month = _month_from_request(request)
    cal = build_month(year, month, destination)

    guests = _group_size(request, destination)
    selected_day = None
    selected_iso = request.GET.get('date', '')
    today = timezone.localdate()
    for week in cal['weeks']:
        for day in week:
            if day['iso'] == selected_iso and day['in_month'] and day['date'] >= today:
                selected_day = day

    suggested = None
    if selected_day is not None:
        # Mark the times that fit this group, and suggest the earliest of them.
        for slot in selected_day['slots']:
            slot['fits'] = slot['bookable'] and slot['remaining'] >= guests
            if slot.get('book_url'):
                slot['book_url'] += f'&guests={guests}'
            if slot['fits'] and suggested is None:
                suggested = slot

    return render(request, 'calendar.html', {
        'destination': destination,
        'cal': cal,
        'selected_day': selected_day,
        'guests': guests,
        'guest_options': range(destination.min_guests, destination.max_guests + 1),
        'suggested': suggested,
        'rule': ScheduleRule.objects.filter(destination=destination).first(),
        'availability_url': reverse('visit_availability', args=[destination.slug]),
        'weekday_names': ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
        'hold_hours': settings.BOOKING_HOLD_HOURS,
        'cancel_hours': settings.CANCELLATION_NOTICE_HOURS,
    })


@require_GET
def visit_availability(request, slug):
    """Live availability for the calendar. Refreshed by the page every few seconds."""
    destination = get_object_or_404(Destination, slug=slug, is_active=True)
    expire_stale_holds()
    year, month = _month_from_request(request)
    return JsonResponse(availability_payload(year, month, destination))


# ---------- choosing a slot, signing in, and the booking form ----------

def book_destination(request, slug):
    destination = get_object_or_404(Destination, slug=slug, is_active=True)
    expire_stale_holds()

    if request.method == 'POST':
        return _submit_booking(request, destination)
    scheduling.top_up(destination)

    schedule_id = request.GET.get('schedule')
    if not schedule_id:
        messages.info(request, 'Choose a date and time first.')
        return redirect('visit_calendar', slug=destination.slug)

    schedule = _slot_for(destination, schedule_id)
    try:
        check_slot_open(schedule)
    except BookingUnavailable as exc:
        messages.error(request, str(exc))
        return redirect(f"{reverse('visit_calendar', args=[destination.slug])}?date={schedule.date.isoformat()}")

    guests = _group_size(request, destination)
    if not request.user.is_authenticated:
        save_intent(request, schedule, guests, request.GET.getlist('extra_places'))
        return redirect('booking_start')

    intent = read_intent(request)
    if intent and intent.get('schedule') == schedule.pk and 'guests' not in request.GET:
        guests = min(max(_parse_guests(intent.get('guests')), destination.min_guests), destination.max_guests)
    guests = min(guests, max(schedule.seats_remaining, 1))

    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    form = BookingForm(
        initial={
            'guests': guests,
            'full_name': request.user.get_full_name(),
            'email': request.user.email,
            'phone': profile.phone,
            'country': profile.country,
            'extra_places': _place_ids(request.GET.getlist('extra_places')),
        },
        schedule=schedule,
    )
    return render(request, 'booking_form.html', {'form': form, 'destination': destination, 'schedule': schedule})


def _submit_booking(request, destination):
    schedule = _slot_for(destination, request.POST.get('schedule'))
    if not request.user.is_authenticated:
        save_intent(request, schedule, _parse_guests(request.POST.get('guests')),
                    request.POST.getlist('extra_places'))
        return redirect('booking_start')

    form = BookingForm(
        request.POST,
        instance=Booking(user=request.user, destination=destination, travel_date=schedule.date),
        schedule=schedule,
    )
    if form.is_valid() and request.POST.get('confirm') != '1':
        # Step 2: show the summary before anything is saved.
        return render(request, 'booking_summary.html', {
            'destination': destination,
            'schedule': schedule,
            'data': form.cleaned_data,
            'change_query': urlencode({'schedule': schedule.pk, 'guests': form.cleaned_data['guests'],
                                       'extra_places': [p.pk for p in form.cleaned_data['extra_places']]}, doseq=True),
            'hidden': [(name, value) for name in SUMMARY_FIELDS for value in request.POST.getlist(name)],
        })
    if form.is_valid():
        try:
            booking = create_booking(
                user=request.user,
                schedule=schedule,
                guests=form.cleaned_data['guests'],
                duration_hours=form.cleaned_data['duration_hours'],
                extra_places=form.cleaned_data['extra_places'],
                full_name=form.cleaned_data['full_name'],
                email=form.cleaned_data['email'],
                phone=form.cleaned_data['phone'],
                country=form.cleaned_data['country'],
                special_requests=form.cleaned_data['special_requests'],
            )
        except BookingUnavailable as exc:
            form.add_error(None, str(exc))
        else:
            clear_intent(request)
            if notifications.booking_received(booking):
                messages.success(request, f'Booking request {booking.reference} received. '
                                          f'A confirmation email was sent to {booking.email}.')
            else:
                # The booking is saved either way. Only claim an email when the mail server accepted it.
                messages.warning(request, f'Booking request {booking.reference} received. We could not send '
                                          'the confirmation email right now, but your booking is saved and '
                                          'shown below.')
            return redirect('booking_detail', reference=booking.reference)
    return render(request, 'booking_form.html', {'form': form, 'destination': destination, 'schedule': schedule})


def booking_start(request):
    """Shown to a visitor who picked a slot but is not signed in: create an account or sign in."""
    intent = read_intent(request)
    if not intent:
        return redirect('destinations')
    if request.user.is_authenticated:
        return redirect('booking_resume')
    schedule = TourSchedule.objects.select_related('destination').filter(pk=intent['schedule']).first()
    if schedule is None or not schedule.is_bookable:
        clear_intent(request)
        messages.error(request, 'That date is no longer available. Please choose another.')
        return redirect('destinations')
    return render(request, 'booking_start.html', {
        'schedule': schedule,
        'destination': schedule.destination,
        'guests': min(intent['guests'], max(schedule.seats_remaining, 1)),
    })


@login_required
def booking_resume(request):
    """
    After registering or signing in, return to the chosen place and date.
    Availability is checked again, because the slot may have filled meanwhile.
    """
    intent = read_intent(request)
    if not intent:
        messages.info(request, 'Your previous selection has expired. Please choose a date again.')
        return redirect('destinations')
    schedule = TourSchedule.objects.select_related('destination').filter(pk=intent['schedule']).first()
    if schedule is None:
        clear_intent(request)
        return redirect('destinations')
    calendar_url = f"{reverse('visit_calendar', args=[schedule.destination.slug])}?date={schedule.date.isoformat()}"
    try:
        check_slot_open(schedule)
    except BookingUnavailable as exc:
        clear_intent(request)
        messages.error(request, f'{exc} Your other details are safe; choose another date to continue.')
        return redirect(calendar_url)
    if schedule.seats_remaining == 0:
        clear_intent(request)
        messages.error(request, 'This date was fully booked while you were signing in. Please choose another.')
        return redirect(calendar_url)
    guests = min(_parse_guests(intent.get('guests')), schedule.seats_remaining)
    messages.info(request, f'Welcome back. Your selection is restored: {schedule.date:%d %B %Y} '
                           f'at {schedule.start_time:%H:%M}.')
    query = urlencode({'schedule': schedule.pk, 'guests': guests,
                       'extra_places': intent.get('extra_places', [])}, doseq=True)
    return redirect(f"{reverse('book_destination', args=[schedule.destination.slug])}?{query}")
