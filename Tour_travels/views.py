from urllib.parse import quote
from functools import wraps

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.auth import get_user_model
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import DatabaseError, connection
from django.db.models import Count, Q
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import notifications, review_insights, scheduling
from .forms import (
    BookingStatusForm, InquiryForm, ReviewForm,
)
from .models import (
    FAQ, MAX_EXTRA_PLACES, VISIT_HOURS, AboutSection, ActivityLog, Booking, ContactDetail, CultureItem, Destination,
    Inquiry, Review, SiteSettings, Testimonial,
)
from .bookings import BookingUnavailable, expire_stale_holds, set_booking_status
from .calendar_service import booking_months, booking_statistics, hours_by_day
from .roles import is_admin_user


# ---------- access control ----------

def staff_required(view):
    """
    Administrator-only views (the Admin Dashboard and everything under /manage/).

    * Anonymous visitors are sent to the administrator sign-in page.
    * Signed-in clients get a 403 Forbidden page. They never see admin controls.
    """
    @wraps(view)
    def wrapper(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect_to_login(request.get_full_path(), login_url=reverse('login'))
        if not is_admin_user(request.user):
            raise PermissionDenied
        return view(request, *args, **kwargs)
    return wrapper


def _customer_booking(request, reference):
    """Booking the current user may view: their own, or any booking for an administrator."""
    qs = Booking.objects.select_related('destination', 'user').prefetch_related('extra_places')
    if is_admin_user(request.user):
        return get_object_or_404(qs, reference=reference)
    return get_object_or_404(qs, reference=reference, user=request.user)


# ---------- public pages ----------

def healthz(request):
    """A tiny page for UptimeRobot. Its database query keeps the web service and the database awake.

    It answers 503 when the database cannot be reached, so the monitor reports the outage.
    """
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
    except DatabaseError:
        response = HttpResponse('database unavailable', status=503, content_type='text/plain')
    else:
        response = HttpResponse('ok', content_type='text/plain')
    response['Cache-Control'] = 'no-store'  # every ping must reach the server, or it falls asleep
    return response


def page_not_found(request, exception=None):
    return render(request, '404.html', status=404)


def permission_denied(request, exception=None):
    return render(request, '403.html', status=403)


def home(request):
    destinations = Destination.objects.filter(is_active=True).order_by('-is_featured', 'name')[:8]
    return render(request, 'home.html', {
        'destinations': destinations,
        'culture_items': CultureItem.objects.filter(is_active=True),
        'testimonials': Testimonial.objects.filter(is_active=True)[:6],
        'visit_hours': VISIT_HOURS,
        'form': InquiryForm(),
    })


def about(request):
    return render(request, 'about.html', {'sections': AboutSection.objects.filter(is_active=True)})


def faq(request):
    return render(request, 'faq.html', {'faqs': FAQ.objects.filter(is_active=True)})


def destination_list(request):
    q = request.GET.get('q', '').strip()
    destinations = Destination.objects.filter(is_active=True)
    if q:
        destinations = destinations.filter(Q(name__icontains=q) | Q(location__icontains=q) | Q(description__icontains=q))
    page = Paginator(destinations, 9).get_page(request.GET.get('page'))
    return render(request, 'destinations.html', {'page': page, 'q': q, 'visit_hours': VISIT_HOURS})


RATING_LABELS = [(5, 'Excellent'), (4, 'Good'), (3, 'Average'), (2, 'Poor'), (1, 'Terrible')]
REVIEW_SORTS = {'recent': '-created_at', 'highest': '-rating', 'lowest': 'rating'}


def _published_or_preview(request, model, queryset=None, **lookup):
    """The published item, or, for an administrator only, an unpublished one shown as a preview.

    Visitors get "not found" for drafts and unpublished items. A preview sets request.preview_item so the
    page shows a banner saying it is not public.
    """
    obj = get_object_or_404(queryset if queryset is not None else model, **lookup)
    if not obj.is_live:
        if not is_admin_user(request.user):
            raise Http404
        request.preview_item = obj
    return obj


def visited(user, destination):
    """True once the guest's confirmed visit that included this place (as the main place or an extra) has begun."""
    return Booking.objects.filter(
        Q(destination=destination) | Q(extra_places=destination), user=user,
        status__in=[Booking.Status.CONFIRMED, Booking.Status.COMPLETED],
        travel_date__lte=timezone.localdate()).exists()


def _own_visits(request, destination):
    """What the signed-in guest can see about their own visits here: open bookings and whether to offer a review."""
    if not request.user.is_authenticated:
        return {'my_bookings': [], 'can_review': False, 'user_has_reviewed': False, 'review_form': None}
    mine = request.user.bookings.filter(destination=destination)
    reviewed = destination.reviews.filter(user=request.user).exists()
    can_review = not reviewed and visited(request.user, destination)
    return {
        'my_bookings': (mine.filter(status__in=[Booking.Status.PENDING, Booking.Status.CONFIRMED]).prefetch_related('extra_places')
                        .select_related('schedule').order_by('travel_date')),
        'can_review': can_review,
        'user_has_reviewed': reviewed,
        'review_form': ReviewForm() if can_review else None,
    }


def destination_detail(request, slug):
    """An attraction page guests can book from: photos, About, free start times, the area, and guest reviews."""
    destination = _published_or_preview(request, Destination, slug=slug)
    if destination.is_live:
        expire_stale_holds()
        scheduling.top_up(destination)  # there are always dates ahead
    # Every date with start times in the next two months, for the booking calendar.
    booking_days = hours_by_day(destination, days=62, look_ahead=62, include_full=True) if destination.is_live else []
    free_days = [day for day in booking_days if day['free_count']]

    reviews = destination.reviews.filter(is_published=True).select_related('user')
    counts = dict(reviews.order_by().values_list('rating').annotate(n=Count('id')))
    total = sum(counts.values())
    average = round(sum(r * n for r, n in counts.items()) / total, 1) if total else None
    breakdown = [{'stars': stars, 'label': label, 'count': counts.get(stars, 0),
                  'percent': round(100 * counts.get(stars, 0) / total) if total else 0}
                 for stars, label in RATING_LABELS]
    sort = request.GET.get('sort', 'recent')
    if sort not in REVIEW_SORTS:
        sort = 'recent'
    # "All reviews": search, star filters and sorting, all from the address so every view can be linked to.
    review_query = request.GET.get('q', '').strip()[:80]
    stars = sorted({int(s) for s in request.GET.getlist('stars') if s in {'1', '2', '3', '4', '5'}}, reverse=True)
    shown = reviews
    if review_query:
        shown = shown.filter(Q(comment__icontains=review_query) | Q(title__icontains=review_query))
    if stars:
        shown = shown.filter(rating__in=stars)
    page = Paginator(shown.select_related('user__profile').order_by(REVIEW_SORTS[sort], '-created_at'), 10) \
        .get_page(request.GET.get('page'))
    page.object_list = review_insights.attach_details(page.object_list)
    highlights = list(reviews.filter(rating__gte=4).order_by('-rating', '-created_at')[:3])
    # "About your guide": the newest reviews from every place, after the guide's own card.
    carousel = review_insights.attach_details(
        Review.objects.filter(is_published=True, destination__is_active=True)
        .select_related('user__profile', 'destination').order_by('-created_at')[:12])
    filter_query = '&'.join([f'q={quote(review_query)}'] * bool(review_query) + [f'stars={s}' for s in stars])

    others = Destination.objects.filter(is_active=True).exclude(pk=destination.pk)
    area = destination.location.split(',')[-1].strip() or destination.location
    nearby = list(others.filter(location__icontains=area).order_by('-is_featured', 'name')[:4])
    popular = list(others.exclude(pk__in=[d.pk for d in nearby]).order_by('-is_featured', 'name')[:8])
    rule = getattr(destination, 'schedule_rule', None)
    visit_hours = rule.tour_hours if rule else VISIT_HOURS

    return render(request, 'destination_detail.html', {
        'destination': destination,
        'photos': list(destination.photos.filter(is_active=True)),
        'booking_days': free_days,
        'booking_months': booking_months(booking_days),
        'weekday_names': ['Mon', 'Tue', 'Wed', 'Thu', 'Fri', 'Sat', 'Sun'],
        'visit_hours': visit_hours,
        'max_extra_places': MAX_EXTRA_PLACES,
        'review_page': page,
        'review_sort': sort,
        'review_total': total,
        'review_average': average,
        'breakdown': breakdown,
        'highlights': highlights,
        'review_query': review_query,
        'review_stars': stars,
        'review_filter_query': filter_query,
        'review_shown': page.paginator.count,
        'mentions': review_insights.popular_mentions(
            [f'{t}. {c}' for t, c in reviews.values_list('title', 'comment')[:300]]),
        'guide': review_insights.guide_card(SiteSettings.load()),
        'carousel': carousel,
        'all_reviews_total': Review.objects.filter(is_published=True, destination__is_active=True).count(),
        'nearby': nearby,
        'popular': popular,
        'questions': [f'How long is a visit to {destination.name}?',
                      f'When can I visit {destination.name}?',
                      'How do tips work?'],
        **_own_visits(request, destination),
    })


def old_tour_link(request, slug='', rest=''):
    """Tour pages are gone: guests book a destination directly. Old links (emails, bookmarks) land on the place."""
    for candidate in (slug, slug.removeprefix('visit-')):
        destination = Destination.objects.filter(slug=candidate, is_active=True).first() if candidate else None
        if destination:
            return redirect(destination, permanent=True)
    return redirect('destinations')


def contact(request):
    if request.method == 'POST':
        form = InquiryForm(request.POST)
        if form.is_valid():
            inquiry = form.save()
            notifications.inquiry_received(inquiry)
            messages.success(request, 'Thank you! Your message has been sent. We will reply by email soon.')
            return redirect('contact')
    else:
        initial = {}
        if request.user.is_authenticated:
            initial = {'name': request.user.get_full_name(), 'email': request.user.email}
        destination_slug = request.GET.get('place')
        if destination_slug:
            chosen = Destination.objects.filter(slug=destination_slug, is_active=True).first()
            if chosen:
                initial['destination'] = chosen.pk
        form = InquiryForm(initial=initial)
    return render(request, 'contact.html', {
        'form': form,
        'contact_details': ContactDetail.objects.filter(is_active=True),
    })


# ---------- accounts ----------
# Sign-up, sign-in and password recovery live in accounts_views.py.

# The signed-in person's profile lives in profile_views.py.


@login_required
def dashboard(request):
    if is_admin_user(request.user):
        return redirect('admin_dashboard')  # administrators use their own dashboard
    bookings = request.user.bookings.select_related('destination').prefetch_related('extra_places')
    today = timezone.localdate()
    context = {
        'bookings': bookings[:5],
        'total_bookings': bookings.count(),
        'upcoming_count': bookings.filter(travel_date__gte=today).exclude(
            status=Booking.Status.CANCELLED).count(),
        'review_count': request.user.reviews.count(),
        'recent_notifications': request.user.notifications.all()[:5],
    }
    return render(request, 'dashboard.html', context)


@login_required
def booking_history(request):
    bookings = request.user.bookings.select_related('destination').prefetch_related('extra_places')
    status = request.GET.get('status', '')
    if status in Booking.Status.values:
        bookings = bookings.filter(status=status)
    page = Paginator(bookings, 10).get_page(request.GET.get('page'))
    return render(request, 'booking_history.html', {
        'page': page,
        'status': status,
        'status_choices': Booking.Status.choices,
    })


# ---------- booking flow ----------

@login_required
def booking_detail(request, reference):
    booking = _customer_booking(request, reference)
    return render(request, 'booking_detail.html', {
        'booking': booking,
        'extra_places': booking.extra_places.all(),
        'booking_status_choices': Booking.Status.choices,
    })


@login_required
@require_POST
def cancel_booking(request, reference):
    booking = _customer_booking(request, reference)
    if booking.user_id != request.user.id:
        raise Http404
    if not booking.can_cancel:
        messages.error(request, 'This booking can no longer be cancelled online. Please contact us.')
    else:
        try:
            set_booking_status(booking, Booking.Status.CANCELLED)  # releases the seats for other clients
        except BookingUnavailable as exc:
            messages.error(request, str(exc))
        else:
            notifications.booking_cancelled_by_customer(booking)
            messages.success(request, f'Booking {booking.reference} has been cancelled.')
    return redirect('booking_detail', reference=booking.reference)


@login_required
@require_POST
def review_create(request, slug):
    destination = get_object_or_404(Destination, slug=slug, is_active=True)
    if not visited(request.user, destination):
        messages.error(request, 'You can review a place once you have visited it with us.')
        return redirect('destination_detail', slug=slug)
    if destination.reviews.filter(user=request.user).exists():
        messages.info(request, 'You have already reviewed this place.')
        return redirect('destination_detail', slug=slug)
    form = ReviewForm(request.POST)
    if form.is_valid():
        review = form.save(commit=False)
        review.destination = destination
        review.user = request.user
        review.save()
        messages.success(request, 'Thank you for your review!')
    else:
        messages.error(request, 'Please choose a rating and write a short comment.')
    return redirect('destination_detail', slug=slug)


# ---------- staff dashboard ----------

@staff_required
def admin_dashboard(request):
    expire_stale_holds()
    bookings = Booking.objects.select_related('destination', 'user__profile').prefetch_related('extra_places')
    context = {
        'booking_count': bookings.count(),
        'pending_bookings': bookings.filter(status=Booking.Status.PENDING).count(),
        'open_inquiries': Inquiry.objects.filter(is_resolved=False).select_related('destination')[:5],
        'recent_bookings': bookings.select_related('schedule')[:6],
        'today': timezone.localdate(),
        'review_count': Review.objects.count(),
        'status_form': BookingStatusForm(),
        'confirmed_count': bookings.filter(status=Booking.Status.CONFIRMED).count(),
        'client_count': get_user_model().objects.filter(is_staff=False).count(),
        'admin_count': get_user_model().objects.filter(is_staff=True).count(),
        'destination_count': Destination.objects.count(),
        'open_inquiry_count': Inquiry.objects.filter(is_resolved=False).count(),
        'recent_activity': ActivityLog.objects.select_related('actor')[:8],
    }
    context.update(booking_statistics())
    return render(request, 'admin_dashboard.html', context)


def _back(request, default):
    """Return to the page the admin came from, if it is on this site."""
    from django.utils.http import url_has_allowed_host_and_scheme
    target = request.POST.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                 require_https=request.is_secure()):
        return redirect(target)
    return redirect(default)


@staff_required
@require_POST
def admin_booking_status(request, pk):
    booking = get_object_or_404(Booking.objects.select_related('destination', 'schedule'), pk=pk)
    new_status = request.POST.get('status')
    if new_status not in Booking.Status.values:
        messages.error(request, 'Invalid booking status.')
        return _back(request, reverse('admin_dashboard'))
    old = booking.status
    try:
        booking = set_booking_status(booking, new_status)  # keeps the place's seat count correct
    except BookingUnavailable as exc:
        messages.error(request, str(exc))
    else:
        if booking.status != old:
            notifications.booking_status_changed(booking, actor=request.user)
        messages.success(request, f'Booking {booking.reference} is now {booking.get_status_display().lower()}.')
    return _back(request, reverse('admin_dashboard'))


@staff_required
@require_POST
def admin_inquiry_resolve(request, pk):
    inquiry = get_object_or_404(Inquiry, pk=pk)
    inquiry.is_resolved = True
    inquiry.save(update_fields=['is_resolved'])
    notifications.log_activity(request.user, 'inquiry.resolved', f'Enquiry from {inquiry.name} resolved')
    messages.success(request, f'Inquiry from {inquiry.name} marked as resolved.')
    return _back(request, reverse('admin_inquiries'))
