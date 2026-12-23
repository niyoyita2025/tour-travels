"""
Step 2 of 3: move everything guests made on tours onto destinations. No booking, review or enquiry is lost.

Each tour maps to one destination (its "home"): the one it was made for, else the first it visits, else a new
unpublished destination with the tour's name. Bookings keep their date, hour, guests and status. The tour's
other places become the booking's extra places. Unbooked start times of all but one tour per destination are
dropped, because one destination has one timetable.
"""

from datetime import time

from django.db import migrations
from django.utils.text import slugify

HOLDING = ('pending', 'confirmed')
VISIT_HOURS = 3

OLD_POLICY = ('Your booking is a request until we confirm it. Pending requests hold your seats for a short time. '
              'You can cancel a booking from your account up to the notice period shown on your booking. '
              'Payment is arranged directly with us.')
NEW_POLICY = ('Your booking is a request until we confirm it. Pending requests hold your seats for a short time. '
              'You can cancel a booking from your account up to the notice period shown on your booking. '
              'The visit is free: you tip your guide at the end if you enjoyed it.')
OLD_NOTICE = ('Your booking is a request, not a confirmed reservation. We confirm availability, price and '
              'arrangements with you.')
NEW_NOTICE = ('Your booking is a request, not a confirmed reservation. We confirm availability and arrangements '
              'with you by email. The visit is free and tips are up to you.')
OLD_BOOK_ANSWER = ('Choose a tour, pick a date and number of guests, and submit the booking form. You will receive an '
                   'email with your booking reference. We confirm availability and arrangements before your visit.')
BOOK_ANSWER = ('Open a destination, choose a free start time and the number of guests, and submit the booking form. '
               'You receive an email with your booking reference, and we confirm before your visit.')
FREE_ANSWER = ('Yes. There is nothing to pay to book or to join. If you enjoy the visit, you can tip your guide at the '
               'end. You decide the amount.')
ABOUT = {
    'Choose a tour': ('Browse our tours or tell us your interests.', 'Choose a place',
                      'Browse the destinations and open the one you want to see first.'),
    'Pick a date and time': (
        'Open the booking calendar, choose a date, a starting time and how many hours you want.',
        'Pick a free hour', 'Choose a date and a free start time. You can add other places to the same visit.'),
}


def _home(tour, Destination):
    if tour.auto_for_id:
        return tour.auto_for
    first = tour.destinations.order_by('-is_active', 'pk').first()
    if first:
        return first
    base = slugify(tour.title)[:130] or 'place'
    slug, number = base, 2
    while Destination.objects.filter(slug=slug).exists():
        slug, number = f'{base}-{number}', number + 1
    return Destination.objects.create(
        name=tour.title[:120], slug=slug, summary=tour.summary, description=tour.description, is_active=False,
        image=tour.image.name if tour.image else '', image_url=tour.image_url)


def _merge_slot(slot, target, Booking):
    """Move a booked start time's bookings onto the same start time the destination already has."""
    for booking in Booking.objects.filter(schedule=slot):
        clash = booking.status in HOLDING and Booking.objects.filter(
            schedule=target, user_id=booking.user_id, status__in=HOLDING).exists()
        if clash:
            # The same guest holds this hour twice. Keep both bookings; this one no longer holds the slot.
            note = f'Start time: {slot.start_time:%H:%M}.'
            text = f'{booking.special_requests}\n{note}'.strip()
            Booking.objects.filter(pk=booking.pk).update(schedule=None, special_requests=text)
            continue
        if booking.status in HOLDING:
            target.seats_booked += booking.guests
            target.capacity = max(target.capacity, target.seats_booked)
        target.save()
        Booking.objects.filter(pk=booking.pk).update(schedule=target)
    slot.delete()


def _copy_settings(destination, tour):
    destination.min_guests = tour.min_guests
    destination.max_guests = max(tour.max_guests, tour.min_guests)
    destination.meeting_point = tour.start_location
    destination.visitor_info = destination.visitor_info or tour.travel_instructions
    if not destination.image and not destination.image_url:
        destination.image = tour.image.name if tour.image else ''
        destination.image_url = tour.image_url
    destination.save()


def move_tours(apps, schema_editor):
    get = lambda name: apps.get_model('Tour_travels', name)  # noqa: E731
    Destination, Tour, Slot, Rule = get('Destination'), get('TourPackage'), get('TourSchedule'), get('ScheduleRule')
    Booking, Review, Inquiry = get('Booking'), get('Review'), get('Inquiry')
    Photo, TourPhoto = get('DestinationPhoto'), get('TourPhoto')

    grouped, homes = {}, {}
    for tour in Tour.objects.order_by('pk'):
        home = _home(tour, Destination)
        homes[tour.pk] = home
        grouped.setdefault(home.pk, []).append(tour)

    for home_id, tours in grouped.items():
        # The tour made for this place leads: its timetable and group sizes become the destination's.
        tours.sort(key=lambda t: (t.auto_for_id != home_id, not t.is_active, t.pk))
        lead = tours[0]
        _copy_settings(homes[lead.pk], lead)

        rules = [rule for tour in tours for rule in Rule.objects.filter(package=tour)]
        for rule in rules[1:]:
            rule.delete()
        if rules:
            rule = rules[0]
            rule.destination_id = home_id
            if (rule.default_start, rule.last_start, rule.interval_hours, rule.tour_hours) == (time(8), time(17), 1, 1):
                rule.tour_hours = VISIT_HOURS  # the standard timetable: hourly starts, now a three-hour visit
            rule.save()

        Slot.objects.filter(package=lead).update(destination_id=home_id)
        for tour in tours[1:]:
            booked = set(Booking.objects.filter(schedule__package=tour).values_list('schedule_id', flat=True))
            Slot.objects.filter(package=tour).exclude(pk__in=booked).delete()
            for slot in Slot.objects.filter(pk__in=booked):
                same = Slot.objects.filter(destination_id=home_id, date=slot.date, start_time=slot.start_time).first()
                if same is None:
                    Slot.objects.filter(pk=slot.pk).update(destination_id=home_id)
                else:
                    _merge_slot(slot, same, Booking)

        for tour in tours:
            others = set(tour.destinations.exclude(pk=home_id).values_list('pk', flat=True))
            for booking in Booking.objects.filter(package=tour):
                extra = set(others)
                if booking.destination_id and booking.destination_id != home_id:
                    extra.add(booking.destination_id)
                booking.extra_places.add(*extra)
                Booking.objects.filter(pk=booking.pk).update(destination_id=home_id)
            for photo in TourPhoto.objects.filter(package=tour):
                Photo.objects.create(destination_id=home_id, image=photo.image.name, caption=photo.caption,
                                     order=100 + photo.order, is_active=photo.is_active,
                                     published_at=photo.published_at)
            Inquiry.objects.filter(package=tour).update(destination_id=home_id)

        # A guest reviews a place once. Two tour reviews of the same place become one with both comments.
        kept = {}
        for review in Review.objects.filter(package__in=tours).order_by('-created_at', '-pk'):
            newest = kept.get(review.user_id)
            if newest is None:
                review.destination_id = home_id
                review.save()
                kept[review.user_id] = review
            else:
                newest.comment = f'{newest.comment}\n\n{review.comment}'
                newest.save()
                review.delete()

    # Places that never had a tour can be booked too. Their start times open on the next deploy step or first visit.
    for destination in Destination.objects.exclude(pk__in=grouped):
        Rule.objects.create(destination=destination, package=None, default_start=time(8), last_start=time(17),
                            interval_hours=1, tour_hours=VISIT_HOURS, days_ahead=30,
                            daily_capacity=10 * destination.max_guests)


def update_texts(apps, schema_editor):
    """Site texts still at their old default say how a free visit works. Texts staff wrote themselves are kept."""
    get = lambda name: apps.get_model('Tour_travels', name)  # noqa: E731
    Site, FAQ, About = get('SiteSettings'), get('FAQ'), get('AboutSection')
    Site.objects.filter(booking_policy_text=OLD_POLICY).update(booking_policy_text=NEW_POLICY)
    Site.objects.filter(booking_notice=OLD_NOTICE).update(booking_notice=NEW_NOTICE)
    FAQ.objects.filter(question='How do I book a tour?', answer=OLD_BOOK_ANSWER).update(
        question='How do I book a visit?', answer=BOOK_ANSWER)
    # Nothing is paid any more, so these two are replaced whatever they say.
    FAQ.objects.filter(question='How do I pay?').update(question='Is the visit really free?', answer=FREE_ANSWER)
    About.objects.filter(heading='Confirm and pay').update(
        heading='Tip if you enjoyed it',
        body='The visit is free. At the end you give your guide the tip you feel is right.')
    for heading, (old, new_heading, new_body) in ABOUT.items():
        About.objects.filter(heading=heading, body=old).update(heading=new_heading, body=new_body)
    get('BackgroundImage').objects.filter(section='tours_page').delete()


def drop_payment_notifications(apps, schema_editor):
    """Visits are free now, so old "Payment status" messages are taken out of people's inboxes."""
    Notification = apps.get_model('Tour_travels', 'Notification')
    Notification.objects.filter(title__startswith='Payment').delete()
    Notification.objects.filter(link__contains='/payments').delete()


class Migration(migrations.Migration):

    dependencies = [('Tour_travels', '0020_destination_booking_fields')]

    operations = [
        # A new timetable for a place that never had a tour has no tour to point at.
        # Going back recreates empty tour tables only (for tests); the moved data stays on the destinations.
        migrations.RunPython(move_tours, migrations.RunPython.noop),
        migrations.RunPython(update_texts, migrations.RunPython.noop),
        migrations.RunPython(drop_payment_notifications, migrations.RunPython.noop),
    ]
