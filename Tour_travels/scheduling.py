"""
Automatic timetables. A place with a ScheduleRule gets its start times made for it:

* generate_window  opens the next `days_ahead` days on the rule's operating days, at every start
                   time from default_start to last_start, every interval_hours. Each start time
                   takes one group (group_only), and the group size is the place's max_guests.
* sync_rule        runs after an administrator saves the rule: unbooked times that no longer match
                   the rule are removed, capacities are aligned, and the window is opened again.
* top_up           keeps a place bookable when visitors open its calendar.
* first_fitting_slot  the earliest start time on a date that can take a group of this size now.
* use_hourly_timetable  the website's standard timetable: two visits a day, starting at 09:00 and 14:00,
                   each taken by the first group that books it. A visit lasts up to VISIT_HOURS, and the start
                   times it covers are closed everywhere (there is one guide).
* open_hours       makes a destination bookable: called when one is added.

Booked times are never removed or changed here. Conflicts, daily capacity and seats are still
decided by bookings.py inside a transaction when a booking is saved.
"""

from datetime import time, timedelta

from django.db import transaction
from django.utils import timezone

from .calendar_service import effective_remaining, schedules_in_range
from .models import VISIT_HOURS, ScheduleRule, TourSchedule


HOURLY_FIRST_START = time(9, 0)    # the morning visit
HOURLY_LAST_START = time(14, 0)    # the afternoon visit
HOURLY_INTERVAL_HOURS = 5          # 09:00, then 14:00: two visits a day
HOURLY_DAYS_AHEAD = 30


def rule_for(destination):
    return ScheduleRule.objects.filter(destination=destination).first()


def generate_window(destination, rule=None, today=None):
    """Open the rule's dates ahead. Times already in the database are left as they are. Returns how many were added."""
    rule = rule or rule_for(destination)
    if rule is None:
        return 0
    now = timezone.localtime()
    today = today or now.date()
    weekdays = rule.weekdays
    starts = rule.start_times()
    rows = []
    for offset in range(rule.days_ahead):
        day = today + timedelta(days=offset)
        if day.weekday() not in weekdays:
            continue
        for start in starts:
            if day == now.date() and start <= now.time():
                continue  # that start time has already passed today
            rows.append(TourSchedule(destination=destination, date=day, start_time=start,
                                     capacity=destination.max_guests, group_only=True))
    if not rows:
        return 0
    before = TourSchedule.objects.filter(destination=destination).count()
    with transaction.atomic():
        TourSchedule.objects.bulk_create(rows, ignore_conflicts=True)
    return TourSchedule.objects.filter(destination=destination).count() - before


def prune_unbooked(destination, rule=None, today=None):
    """
    Remove future timetable times that nobody has booked and that no longer match the rule
    (another start time, or a day the place no longer runs). With no rule, every unbooked
    future timetable time is removed. Returns how many were removed.
    """
    today = today or timezone.localdate()
    candidates = (TourSchedule.objects
                  .filter(destination=destination, group_only=True, date__gte=today, bookings__isnull=True)
                  .only('pk', 'date', 'start_time'))
    keep_times = set(rule.start_times()) if rule else set()
    weekdays = rule.weekdays if rule else set()
    stale = [
        slot.pk for slot in candidates
        if rule is None or slot.start_time not in keep_times or slot.date.weekday() not in weekdays
    ]
    if stale:
        TourSchedule.objects.filter(pk__in=stale).delete()
    return len(stale)


def sync_rule(destination):
    """Bring the timetable in line with the place's rule after an administrator saves it. Returns (added, removed)."""
    rule = rule_for(destination)
    removed = prune_unbooked(destination, rule)
    TourSchedule.objects.filter(destination=destination, group_only=True, seats_booked__lte=destination.max_guests) \
        .update(capacity=destination.max_guests)
    added = generate_window(destination, rule)
    return added, removed


def turn_off(destination):
    """Stop automatic timetabling: unbooked future times are removed and the rule is deleted."""
    removed = prune_unbooked(destination, None)
    ScheduleRule.objects.filter(destination=destination).delete()
    return removed


def top_up(destination):
    """Open the next window of times when the timetable has run short. Called when visitors open the calendar."""
    rule = rule_for(destination)
    if rule is None:
        return 0
    horizon = timezone.localdate() + timedelta(days=rule.days_ahead // 2)
    if TourSchedule.objects.filter(destination=destination, group_only=True, date__gte=horizon).exists():
        return 0
    return generate_window(destination, rule)


def first_fitting_slot(destination, travel_date, guests):
    """The earliest start time on this date that can take a group of `guests` now, or None."""
    slots = schedules_in_range(travel_date, travel_date, destination)
    for slot in sorted(slots, key=lambda s: s.start_time):
        if (slot.is_bookable and not slot.reserved_by_time
                and effective_remaining(slot) >= guests):
            return slot
    return None


def use_hourly_timetable(destination, today=None):
    """
    Give a place the standard hourly timetable (see the module notes) unless it already has its own.
    Unbooked shared sessions on upcoming dates are removed; dates that already have bookings keep them.
    Returns True when the timetable was added.
    """
    if rule_for(destination) is not None:
        return False
    today = today or timezone.localdate()
    starts = (HOURLY_LAST_START.hour - HOURLY_FIRST_START.hour) // HOURLY_INTERVAL_HOURS + 1
    with transaction.atomic():
        ScheduleRule.objects.create(
            destination=destination, default_start=HOURLY_FIRST_START, last_start=HOURLY_LAST_START,
            interval_hours=HOURLY_INTERVAL_HOURS, tour_hours=VISIT_HOURS, days_ahead=HOURLY_DAYS_AHEAD,
            daily_capacity=max(starts * destination.max_guests, 1))
        TourSchedule.objects.filter(destination=destination, group_only=False, date__gte=today,
                                    bookings__isnull=True).delete()
    sync_rule(destination)
    return True


def open_hours(destination):
    """Make a destination bookable straight away. One that already has a timetable only gets its next dates."""
    if not use_hourly_timetable(destination):
        generate_window(destination)
