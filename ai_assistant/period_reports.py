"""
Daily, weekly and monthly reports for administrators.

A report covers one calendar period (a day, a Monday-to-Sunday week, or a month) and compares it with the
period before. It is built from the website's own records:

* visits    - bookings whose visit date falls in the period, by status, time of day and place
* guide     - how many of the period's visit times (09:00 and 14:00 each day) were booked
* bookings  - booking requests made during the period
* messages, new client accounts and reviews received during the period

Visits are listed by booking reference only: reports never hold customer names, e-mail addresses or phone
numbers, so they can be exported and shared safely. The written summary is made by fixed rules from the
numbers (see summarise); when an administrator has switched on the language model and the server has a key,
the model may reword that summary, keeping every number.
"""

import calendar as pycal
from collections import defaultdict
from datetime import date, timedelta

from django.contrib.auth import get_user_model
from django.utils import timezone

from Tour_travels.models import Booking, Destination, Inquiry, Review, TourSchedule

PERIODS = {'day': 'Daily', 'week': 'Weekly', 'month': 'Monthly'}
DEMAND = (Booking.Status.PENDING, Booking.Status.CONFIRMED, Booking.Status.COMPLETED)
STATUS_LABELS = dict(Booking.Status.choices)
MORNING_ENDS = 12  # visits starting before 12:00 count as morning visits


def period_range(period, anchor):
    """The first and last date of the day, week (Monday to Sunday) or month that contains `anchor`."""
    if period == 'week':
        start = anchor - timedelta(days=anchor.weekday())
        return start, start + timedelta(days=6)
    if period == 'month':
        return anchor.replace(day=1), anchor.replace(day=pycal.monthrange(anchor.year, anchor.month)[1])
    return anchor, anchor


def previous_anchor(period, start):
    return start - timedelta(days=1)


def period_label(period, start, end):
    if period == 'day':
        return start.strftime('%A %d %B %Y')
    if period == 'week':
        return f'Week of {start:%d %b} to {end:%d %b %Y}'
    return start.strftime('%B %Y')


def _aware_range(start, end):
    tz = timezone.get_current_timezone()
    first = timezone.make_aware(timezone.datetime.combine(start, timezone.datetime.min.time()), tz)
    after = timezone.make_aware(timezone.datetime.combine(end + timedelta(days=1), timezone.datetime.min.time()), tz)
    return first, after


def _change(now, before):
    """Percentage change from the previous period, or None when there is nothing to compare with."""
    if not before:
        return None
    return round((now - before) / before * 100)


def _counts(start, end):
    """The headline numbers for one period. Used for the period itself and for the one before it."""
    first, after = _aware_range(start, end)
    visits = list(Booking.objects.filter(travel_date__range=(start, end)).select_related('schedule'))
    live = [b for b in visits if b.status in DEMAND]
    return {
        'visits': len(live),
        'guests': sum(b.guests for b in live),
        'cancelled': sum(1 for b in visits if b.status in (Booking.Status.CANCELLED, Booking.Status.EXPIRED)),
        'new_bookings': Booking.objects.filter(created_at__gte=first, created_at__lt=after).count(),
        'messages': Inquiry.objects.filter(created_at__gte=first, created_at__lt=after).count(),
        'new_clients': get_user_model().objects.filter(is_staff=False, date_joined__gte=first,
                                                       date_joined__lt=after).count(),
    }


def _guide_times(start, end):
    """Visit times the guide offered in the period: one per date and start time, whatever the place."""
    return set(TourSchedule.objects.filter(date__range=(start, end), group_only=True)
               .values_list('date', 'start_time').distinct())


def build(period, anchor):
    """Every number the report shows, as plain values ready to be saved as JSON."""
    if period not in PERIODS:
        period = 'day'
    start, end = period_range(period, anchor)
    prev_start, prev_end = period_range(period, previous_anchor(period, start))
    first, after = _aware_range(start, end)

    now, before = _counts(start, end), _counts(prev_start, prev_end)
    comparison = [
        {'key': key, 'label': label, 'value': now[key], 'previous': before[key], 'change': _change(now[key], before[key])}
        for key, label in (('visits', 'Visits'), ('guests', 'Guests'), ('new_bookings', 'Booking requests'),
                           ('cancelled', 'Cancelled or expired'), ('messages', 'Messages'), ('new_clients', 'New clients'))
    ]

    visits = list(Booking.objects.filter(travel_date__range=(start, end))
                  .select_related('destination', 'schedule').prefetch_related('extra_places')
                  .order_by('travel_date', 'schedule__start_time', 'reference'))
    live = [b for b in visits if b.status in DEMAND]

    statuses = defaultdict(int)
    for booking in visits:
        statuses[booking.status] += 1
    status_rows = [{'status': value, 'label': STATUS_LABELS[value], 'count': statuses[value]}
                   for value, _ in Booking.Status.choices if statuses[value]]

    morning = sum(1 for b in live if b.schedule_id and b.schedule.start_time.hour < MORNING_ENDS)
    offered = _guide_times(start, end)
    booked = {(b.travel_date, b.schedule.start_time) for b in live if b.schedule_id}
    usage = round(len(booked & offered) / len(offered) * 100) if offered else 0

    places = defaultdict(lambda: {'name': '', 'visits': 0, 'guests': 0, 'as_extra': 0})
    for booking in live:
        row = places[booking.destination_id]
        row['name'] = booking.destination.name
        row['visits'] += 1
        row['guests'] += booking.guests
        for extra in booking.extra_places.all():
            places[extra.pk]['name'] = extra.name
            places[extra.pk]['as_extra'] += 1
    place_rows = sorted(places.values(), key=lambda r: (-r['visits'], -r['as_extra'], r['name']))

    days = []
    by_day = defaultdict(list)
    for booking in live:
        by_day[booking.travel_date].append(booking)
    offered_by_day = defaultdict(int)
    for day, _ in offered:
        offered_by_day[day] += 1
    day = start
    while day <= end:
        todays = by_day.get(day, [])
        days.append({'date': day.isoformat(), 'label': day.strftime('%a %d %b'), 'visits': len(todays),
                     'guests': sum(b.guests for b in todays), 'offered': offered_by_day.get(day, 0),
                     'free': max(offered_by_day.get(day, 0) - len({b.schedule.start_time for b in todays if b.schedule_id}), 0)})
        day += timedelta(days=1)

    visit_rows = [{
        'reference': b.reference, 'date': b.travel_date.isoformat(), 'day': b.travel_date.strftime('%a %d %b'),
        'start': b.schedule.start_time.strftime('%H:%M') if b.schedule_id else '',
        'place': b.destination.name, 'extras': [p.name for p in b.extra_places.all()],
        'guests': b.guests, 'status': b.status, 'status_label': STATUS_LABELS[b.status],
    } for b in visits]

    messages = Inquiry.objects.filter(created_at__gte=first, created_at__lt=after)
    reviews = list(Review.objects.filter(created_at__gte=first, created_at__lt=after).values_list('rating', flat=True))
    next_start, next_end = period_range(period, end + timedelta(days=1))
    coming = Booking.objects.filter(travel_date__range=(next_start, next_end), status__in=DEMAND)

    data = {
        'period': period, 'period_name': PERIODS[period],
        'start': start.isoformat(), 'end': end.isoformat(), 'label': period_label(period, start, end),
        'previous_label': period_label(period, prev_start, prev_end),
        'generated_at': timezone.localtime().strftime('%d %b %Y, %H:%M'),
        'totals': now, 'comparison': comparison,
        'statuses': status_rows,
        'guide': {'offered': len(offered), 'booked': len(booked & offered), 'usage': usage,
                  'morning': morning, 'afternoon': len(live) - morning},
        'places': place_rows,
        'days': days if period != 'day' else [],
        'visits': visit_rows,
        'messages': {'received': messages.count(), 'answered': messages.filter(is_resolved=True).count(),
                     'waiting_now': Inquiry.objects.filter(is_resolved=False).count()},
        'reviews': {'count': len(reviews), 'average': round(sum(reviews) / len(reviews), 1) if reviews else None},
        'pending_now': Booking.objects.filter(status=Booking.Status.PENDING).count(),
        'next_period': {'label': period_label(period, next_start, next_end), 'visits': coming.count(),
                        'guests': sum(coming.values_list('guests', flat=True))},
        'destinations_total': Destination.objects.filter(is_active=True).count(),
    }
    data['highlights'], data['actions'] = summarise(data)
    return data


def _trend(row, noun):
    if row['change'] is None:
        return ''
    if row['change'] == 0:
        return f' The same number of {noun} as the period before.'
    word = 'up' if row['change'] > 0 else 'down'
    return f' That is {word} {abs(row["change"])}% on the period before ({row["previous"]}).'


def summarise(data):
    """Rule-based findings and next steps. Every sentence comes straight from a number in `data`."""
    totals, guide = data['totals'], data['guide']
    compare = {row['key']: row for row in data['comparison']}
    highlights, actions = [], []

    if totals['visits']:
        highlights.append(f'{totals["visits"]} visit(s) with {totals["guests"]} guest(s).'
                          + _trend(compare['visits'], 'visits'))
    else:
        highlights.append('No visits took place or are booked in this period.'
                          + (f' The period before had {compare["visits"]["previous"]}.' if compare['visits']['previous'] else ''))
    if guide['offered']:
        highlights.append(f'The guide was booked for {guide["booked"]} of {guide["offered"]} visit times ({guide["usage"]}%).')
        if totals['visits']:
            highlights.append(f'{guide["morning"]} morning and {guide["afternoon"]} afternoon visit(s).')
    if data['places']:
        top = data['places'][0]
        highlights.append(f'Most visited place: {top["name"]} ({top["visits"]} visit(s), {top["guests"]} guest(s)).')
        extras = sum(row['as_extra'] for row in data['places'])
        if extras:
            highlights.append(f'Guests added {extras} extra place(s) to their visits.')
    if totals['new_bookings']:
        highlights.append(f'{totals["new_bookings"]} booking request(s) were made.' + _trend(compare['new_bookings'], 'requests'))
    if totals['cancelled']:
        highlights.append(f'{totals["cancelled"]} visit(s) were cancelled or expired.')
    if data['messages']['received']:
        highlights.append(f'{data["messages"]["received"]} message(s) received, {data["messages"]["answered"]} answered.')
    if totals['new_clients']:
        highlights.append(f'{totals["new_clients"]} new client account(s).')
    if data['reviews']['count']:
        highlights.append(f'{data["reviews"]["count"]} new review(s), average {data["reviews"]["average"]} out of 5.')
    busiest = max(data['days'], key=lambda d: d['visits'], default=None)
    if busiest and busiest['visits']:
        highlights.append(f'Busiest day: {busiest["label"]} ({busiest["visits"]} visit(s)).')

    if data['pending_now']:
        actions.append(f'Confirm or cancel the {data["pending_now"]} booking request(s) still waiting.')
    if data['messages']['waiting_now']:
        actions.append(f'Reply to the {data["messages"]["waiting_now"]} message(s) still waiting.')
    if guide['offered'] and guide['usage'] < 30:
        actions.append('Fewer than a third of visit times were booked: share the destinations on social media '
                       'or with hotels to bring in more guests.')
    if guide['offered'] and guide['usage'] >= 80:
        actions.append('Most visit times were booked: consider opening more days so guests are not turned away.')
    if totals['cancelled'] and totals['cancelled'] >= max(totals['visits'], 1):
        actions.append('As many visits were cancelled or expired as went ahead: confirm requests sooner '
                       'and remind guests before their visit.')
    upcoming = data['next_period']
    actions.append(f'Coming up ({upcoming["label"]}): {upcoming["visits"]} visit(s) booked for {upcoming["guests"]} guest(s).')
    return highlights, actions


def text(data):
    """The report as plain text: the stored body, and the summary the language model may reword."""
    lines = [f'{data["period_name"]} report: {data["label"]}', '', 'Highlights']
    lines += [f'- {line}' for line in data['highlights']]
    lines += ['', 'Next steps'] + [f'- {line}' for line in data['actions']]
    return '\n'.join(lines)


def parse_anchor(value):
    try:
        return date.fromisoformat(value)
    except (TypeError, ValueError):
        return timezone.localdate()
