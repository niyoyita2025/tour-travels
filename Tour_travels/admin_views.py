"""
Administrator pages beyond the overview: bookings, payments, customers,
administrator accounts, enquiries, activity log and broadcast notifications.

Every view here is protected by @staff_required (administrators only).
"""

from django.conf import settings
from django.contrib import messages
from django.contrib.auth import get_user_model
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import notifications, otp
from .bookings import BookingUnavailable, update_booking
from .forms import (
    AdminAccountForm, AdminBookingForm, AdminCustomerForm, BroadcastForm, BookingStatusForm, PaymentForm,
    PaymentStatusForm, ProfileForm,
)
from .models import ActivityLog, Booking, Inquiry, Payment, Review, UserProfile
from .views import _back, staff_required

User = get_user_model()


def _paginate(request, queryset, per_page=20):
    return Paginator(queryset, per_page).get_page(request.GET.get('page'))


# ---------- bookings ----------

@staff_required
def admin_bookings(request):
    """Every booking, filtered by status tab, by when (upcoming, today, past) and by a search."""
    today = timezone.localdate()
    bookings = Booking.objects.select_related('package', 'user', 'schedule', 'destination')
    q = request.GET.get('q', '').strip()
    status = request.GET.get('status', '')
    when = request.GET.get('when', '')
    if q:
        bookings = bookings.filter(Q(reference__icontains=q) | Q(full_name__icontains=q)
                                   | Q(email__icontains=q) | Q(phone__icontains=q) | Q(package__title__icontains=q))
    if when == 'upcoming':
        bookings = bookings.filter(travel_date__gte=today).order_by('travel_date', 'schedule__start_time')
    elif when == 'today':
        bookings = bookings.filter(travel_date=today).order_by('schedule__start_time')
    elif when == 'past':
        bookings = bookings.filter(travel_date__lt=today).order_by('-travel_date', '-schedule__start_time')
    counts = dict(bookings.order_by().values_list('status').annotate(total=Count('pk')))
    tabs = [{'value': '', 'label': 'All', 'count': sum(counts.values())}] + [
        {'value': value, 'label': label, 'count': counts.get(value, 0)} for value, label in Booking.Status.choices]
    if status in Booking.Status.values:
        bookings = bookings.filter(status=status)
    return render(request, 'admin/bookings.html', {
        'page': _paginate(request, bookings),
        'q': q,
        'status': status,
        'when': when,
        'tabs': tabs,
        'pending_count': counts.get(Booking.Status.PENDING, 0),
        'today': today,
        'status_choices': Booking.Status.choices,
    })


def whatsapp_digits(phone):
    """A phone number as wa.me expects it: digits only, with the country code (Rwanda's 250 for a leading 0)."""
    digits = ''.join(ch for ch in (phone or '') if ch.isdigit())
    if digits.startswith('00'):
        digits = digits[2:]
    elif digits.startswith('0'):
        digits = '250' + digits[1:]
    return digits if len(digits) >= 9 else ''


# ---------- payments ----------

@staff_required
def admin_payments(request):
    """Every booking with its manual payment status, balance and recorded amounts."""
    bookings = Booking.objects.select_related('package', 'user').exclude(status=Booking.Status.CANCELLED)
    status = request.GET.get('status', '')
    if status in Booking.PaymentStatus.values:
        bookings = bookings.filter(payment_status=status)
    q = request.GET.get('q', '').strip()
    if q:
        bookings = bookings.filter(Q(reference__icontains=q) | Q(full_name__icontains=q))
    return render(request, 'admin/payments.html', {
        'page': _paginate(request, bookings),
        'status': status,
        'q': q,
        'status_choices': Booking.PaymentStatus.choices,
        'payment_status_form': PaymentStatusForm(),
        'recorded_total': Payment.objects.aggregate(s=Sum('amount'))['s'] or 0,
        'status_counts': [(value, label, Booking.objects.filter(payment_status=value).count())
                          for value, label in Booking.PaymentStatus.choices],
    })


@staff_required
@require_POST
def admin_record_payment(request, pk):
    """Record a payment received directly (cash or at the office). It is confirmed immediately."""
    booking = get_object_or_404(Booking.objects.select_related('package', 'user'), pk=pk)
    form = PaymentForm(request.POST, booking=booking)
    if form.is_valid():
        payment = form.save(commit=False)
        payment.booking = booking
        payment.recorded_by = request.user
        payment.save()
        notifications.payment_recorded(payment, actor=request.user)
        messages.success(request, f'Recorded USD {payment.amount} for {booking.reference}.')
    else:
        messages.error(request, ' '.join(e for errs in form.errors.values() for e in errs))
    return redirect('booking_detail', reference=booking.reference)


# ---------- customers ----------

@staff_required
def admin_customers(request):
    users = User.objects.annotate(booking_count=Count('bookings')).order_by('-date_joined')
    q = request.GET.get('q', '').strip()
    role = request.GET.get('role', '')
    if q:
        users = users.filter(Q(username__icontains=q) | Q(email__icontains=q)
                             | Q(first_name__icontains=q) | Q(last_name__icontains=q))
    if role == 'admin':
        users = users.filter(is_staff=True)
    elif role == 'client':
        users = users.filter(is_staff=False)
    return render(request, 'admin/customers.html', {
        'page': _paginate(request, users),
        'q': q,
        'role': role,
    })


@staff_required
def admin_customer_detail(request, pk):
    customer = get_object_or_404(User, pk=pk)
    profile, _ = UserProfile.objects.get_or_create(user=customer)
    if request.method == 'POST':
        form = AdminCustomerForm(request.POST, instance=customer)
        profile_form = ProfileForm(request.POST, instance=profile)
        if form.is_valid() and profile_form.is_valid():
            if customer == request.user and not form.cleaned_data['is_active']:
                form.add_error('is_active', 'You cannot deactivate your own account.')
            else:
                form.save()
                profile_form.save()
                notifications.log_activity(request.user, 'customer.updated', f'Updated account {customer.username}')
                messages.success(request, f'Saved changes to {customer.username}.')
                return redirect('admin_customer_detail', pk=customer.pk)
    else:
        form = AdminCustomerForm(instance=customer)
        profile_form = ProfileForm(instance=profile)
    return render(request, 'admin/customer_detail.html', {
        'customer': customer,
        'form': form,
        'profile_form': profile_form,
        'bookings': customer.bookings.select_related('package')[:50],
        'review_count': Review.objects.filter(user=customer).count(),
    })


@staff_required
@require_POST
def admin_customer_role(request, pk):
    """Grant or remove administrator access. Only an administrator can do this."""
    customer = get_object_or_404(User, pk=pk)
    action = request.POST.get('action')
    if customer == request.user:
        messages.error(request, 'You cannot change your own administrator access.')
    elif action == 'grant':
        customer.is_staff = True
        customer.save(update_fields=['is_staff'])
        notifications.log_activity(request.user, 'admin.granted', f'Administrator access granted to {customer.username}')
        notifications.notify_user(customer, 'Administrator access granted',
                                  'You can now sign in at the administrator sign-in page.', reverse('admin_dashboard'))
        messages.success(request, f'{customer.username} is now an administrator.')
    elif action == 'revoke':
        customer.is_staff = False
        customer.save(update_fields=['is_staff'])
        notifications.log_activity(request.user, 'admin.revoked', f'Administrator access removed from {customer.username}')
        messages.success(request, f'{customer.username} is now a client account.')
    else:
        messages.error(request, 'Unknown role action.')
    return redirect('admin_customer_detail', pk=customer.pk)


@staff_required
@require_POST
def admin_customer_reset(request, pk):
    """Email the customer a six-digit password reset code on the administrator's behalf.

    The email links to the "I have a code" page, where the customer enters their email, then the code,
    then a new password. The code lasts PASSWORD_RESET_TIMEOUT, since the customer did not ask for it.
    """
    customer = get_object_or_404(User, pk=pk)
    lifetime = settings.PASSWORD_RESET_TIMEOUT
    if not customer.email:
        messages.error(request, 'This account has no email address.')
    elif not customer.is_active:
        messages.error(request, 'This account is deactivated. Activate it before sending a reset code.')
    else:
        try:
            otp.issue_code(customer, otp.RESET, lifetime_seconds=lifetime, staff_reset=True,
                           link_url=request.build_absolute_uri(reverse('password_reset_have_code')))
        except otp.ResendTooSoon as wait:
            messages.info(request, f'A code was sent a moment ago. You can send another in {wait.seconds} seconds.')
        except otp.TooManyCodes:
            messages.error(request, 'Too many codes were sent to this account in the last hour. Try again later.')
        except otp.DeliveryFailed:
            messages.error(request, 'The email could not be sent, so no code is on its way. '
                                    'The server log names the reason (usually the Gmail app password).')
        else:
            notifications.log_activity(request.user, 'customer.password_reset',
                                       f'Reset code emailed to {customer.username}')
            messages.success(request, f'A six-digit reset code was emailed to {customer.email}. '
                                      f'It works for {lifetime // 60} minutes.')
    return redirect('admin_customer_detail', pk=customer.pk)


@staff_required
def admin_create_admin(request):
    if request.method == 'POST':
        form = AdminAccountForm(request.POST)
        if form.is_valid():
            admin = form.save(commit=False)
            admin.is_staff = True
            admin.is_superuser = False
            admin.save()
            notifications.log_activity(request.user, 'admin.created', f'Administrator account created: {admin.username}')
            messages.success(request, f'Administrator account {admin.username} created.')
            return redirect('admin_customers', )
    else:
        form = AdminAccountForm()
    return render(request, 'admin/admin_create.html', {'form': form})


# ---------- enquiries ----------

@staff_required
def admin_inquiries(request):
    inquiries = Inquiry.objects.select_related('package')
    state = request.GET.get('state', 'open')
    counts = {
        'open': Inquiry.objects.filter(is_resolved=False).count(),
        'resolved': Inquiry.objects.filter(is_resolved=True).count(),
    }
    counts['all'] = counts['open'] + counts['resolved']
    if state == 'open':
        inquiries = inquiries.filter(is_resolved=False)
    elif state == 'resolved':
        inquiries = inquiries.filter(is_resolved=True)
    page = _paginate(request, inquiries)
    for inquiry in page:
        inquiry.whatsapp = whatsapp_digits(inquiry.phone)
    return render(request, 'admin/inquiries.html', {
        'page': page,
        'state': state,
        'counts': counts,
    })


@staff_required
@require_POST
def admin_inquiry_reopen(request, pk):
    inquiry = get_object_or_404(Inquiry, pk=pk)
    inquiry.is_resolved = False
    inquiry.save(update_fields=['is_resolved'])
    messages.success(request, f'Enquiry from {inquiry.name} reopened.')
    return _back(request, reverse('admin_inquiries'))


# ---------- activity ----------

@staff_required
def admin_activity(request):
    logs = ActivityLog.objects.select_related('actor')
    action = request.GET.get('action', '').strip()
    if action:
        logs = logs.filter(action__startswith=action)
    return render(request, 'admin/activity.html', {
        'page': _paginate(request, logs, per_page=30),
        'action': action,
    })


# ---------- broadcast notifications ----------

@staff_required
def admin_broadcast(request):
    if request.method != 'POST':
        return redirect(f"{reverse('notifications')}?compose=1#compose")  # the form lives on the notifications page
    form = BroadcastForm(request.POST)
    if form.is_valid():
        from .models import Notification
        clients = User.objects.filter(is_staff=False, is_active=True)
        Notification.objects.bulk_create([
            Notification(recipient=client, title=form.cleaned_data['title'][:160],
                         message=form.cleaned_data['message'])
            for client in clients
        ])
        notifications.log_activity(request.user, 'notification.broadcast',
                                   f'Sent "{form.cleaned_data["title"]}" to {clients.count()} client(s)')
        messages.success(request, f'Notification sent to {clients.count()} client(s).')
    else:
        messages.error(request, 'Please give the notification a title and a message.')
    return redirect('notifications')


# ---------- booking changes (administrators) ----------

@staff_required
def admin_booking_edit(request, pk):
    """Change a booking's slot, guests, duration or the client's details. Seats and time are re-checked."""
    booking = get_object_or_404(Booking.objects.select_related('package', 'schedule', 'user'), pk=pk)
    if request.method == 'POST':
        form = AdminBookingForm(request.POST, package=booking.package, current=booking.schedule_id)
        if form.is_valid():
            data = form.cleaned_data
            try:
                update_booking(
                    booking, schedule=data['schedule'], guests=data['guests'],
                    duration_hours=data['duration_hours'], full_name=data['full_name'], email=data['email'],
                    phone=data['phone'], country=data['country'], special_requests=data['special_requests'],
                    destination=data.get('destination'),
                )
            except BookingUnavailable as exc:
                form.add_error(None, str(exc))
            else:
                notifications.booking_updated(booking, actor=request.user)
                messages.success(request, f'Booking {booking.reference} updated. The client has been notified.')
                return redirect('booking_detail', reference=booking.reference)
    else:
        form = AdminBookingForm(package=booking.package, current=booking.schedule_id, initial={
            'schedule': booking.schedule_id, 'guests': booking.guests,
            'duration_hours': booking.duration_hours, 'full_name': booking.full_name,
            'email': booking.email, 'phone': booking.phone, 'country': booking.country,
            'special_requests': booking.special_requests,
            'destination': booking.destination_id,
        })
    return render(request, 'admin/booking_edit.html', {'booking': booking, 'form': form})
