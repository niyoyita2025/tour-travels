"""
Review requests: once a visit has taken place, each guest who booked it is asked to review it.

`send_due_review_requests()` looks at confirmed or completed bookings whose travel date has passed and that have
not been asked about yet. A guest is asked once per place, even if they booked it more than once, and never if they
have already reviewed it. The request is an in-app notification plus an email with a link to the review form.
It runs from:

* `python manage.py send_review_requests` (for a scheduled job), and
* ReminderMiddleware (see reminders.run_if_due), at most once every CHECK_EVERY seconds while the site gets visits.
"""

import logging
from datetime import timedelta

from django.db import transaction
from django.utils import timezone

logger = logging.getLogger(__name__)

BATCH = 25  # at most this many emails per run, so a visit is never held up for long
# Only places that ended within this many days are asked about. Older places are never asked, so switching this
# on does not email every past guest at once.
LOOKBACK_DAYS = 14


def send_due_review_requests(now=None):
    """Send the review requests that are due. Returns how many emails Gmail accepted."""
    from . import notifications
    from .models import Booking, Review, SiteSettings

    if not SiteSettings.load().send_review_requests:
        return 0
    now = now or timezone.now()
    today = timezone.localdate(now)
    candidates = (Booking.objects
                  .filter(status__in=[Booking.Status.CONFIRMED, Booking.Status.COMPLETED],
                          review_requested_at__isnull=True,
                          travel_date__lt=today,
                          travel_date__gte=today - timedelta(days=LOOKBACK_DAYS))
                  .select_related('destination', 'user')
                  .order_by('travel_date', 'pk'))
    sent = 0
    for booking in candidates[:BATCH * 4]:
        if sent >= BATCH:
            break
        with transaction.atomic():
            # Claim the booking first, so two runs at once never ask the same guest twice.
            claimed = Booking.objects.filter(pk=booking.pk, review_requested_at__isnull=True).update(review_requested_at=now)
        if not claimed:
            continue
        already_asked = Booking.objects.filter(user=booking.user, destination=booking.destination,
                                               review_requested_at__isnull=False).exclude(pk=booking.pk).exists()
        already_reviewed = Review.objects.filter(user=booking.user, destination=booking.destination).exists()
        if already_asked or already_reviewed:
            continue  # this guest was asked about this place already, or has reviewed it
        if notifications.review_request(booking):
            sent += 1
        else:
            Booking.objects.filter(pk=booking.pk).update(review_requested_at=None)  # try again on the next run
    return sent
