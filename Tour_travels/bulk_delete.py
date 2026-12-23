"""
Delete from a list: one item, the ticked items, the newest N, or everything the list shows.

Each list that offers deleting is registered in LISTS with who may use it, the items it shows (with the same
filters as the page, read from the posted form) and where to go back to. Clients only ever reach their own
notifications; every other list is for administrators. Each delete by an administrator is written to the
activity log.
"""

from django.contrib import messages
from django.contrib.auth.views import redirect_to_login
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.utils.http import url_has_allowed_host_and_scheme
from django.views.decorators.http import require_POST

from . import notifications
from .roles import is_admin_user

MAX_FIRST = 10000


def _notifications(request):
    items = request.user.notifications.all()
    return items.filter(is_read=False) if request.POST.get('show') == 'unread' else items


def _messages(request):
    from .models import Inquiry
    state = request.POST.get('state', 'open')
    items = Inquiry.objects.all()
    if state == 'open':
        return items.filter(is_resolved=False)
    if state == 'resolved':
        return items.filter(is_resolved=True)
    return items


def _activity(request):
    from .models import ActivityLog
    action = request.POST.get('action', '').strip()
    items = ActivityLog.objects.all()
    return items.filter(action__startswith=action) if action else items


def _emails(request):
    from .models import EmailLog
    status = request.POST.get('status', '')
    items = EmailLog.objects.all()
    return items.filter(status=status) if status in EmailLog.Status.values else items


def _reports(request):
    from ai_assistant.models import AnalyticsReport
    return AnalyticsReport.objects.all()


# kind: (items, page to go back to, one, many, administrators only)
LISTS = {
    'notifications': (_notifications, 'notifications', 'notification', 'notifications', False),
    'messages': (_messages, 'admin_inquiries', 'message', 'messages', True),
    'activity': (_activity, 'admin_activity', 'activity entry', 'activity entries', True),
    'emails': (_emails, 'email_center', 'email log entry', 'email log entries', True),
    'reports': (_reports, 'ai_reports', 'report', 'reports', True),
}


def _back(request, default):
    target = request.POST.get('next', '')
    if target and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()},
                                                 require_https=request.is_secure()):
        return redirect(target)
    return redirect(default)


@require_POST
def bulk_delete(request, kind):
    if kind not in LISTS:
        raise PermissionDenied
    items_for, back, one, many, staff_only = LISTS[kind]
    if not request.user.is_authenticated:
        return redirect_to_login(request.get_full_path())
    if staff_only and not is_admin_user(request.user):
        raise PermissionDenied

    items = items_for(request).order_by('-pk')
    scope = request.POST.get('scope', 'selected')
    first = request.POST.get('first', '').strip()
    if scope == 'all':
        chosen = items
    elif first.isdigit() and int(first) > 0:
        chosen = items.filter(pk__in=list(items.values_list('pk', flat=True)[:min(int(first), MAX_FIRST)]))
    else:
        ids = [int(i) for i in request.POST.getlist('ids') if i.isdigit()]
        chosen = items.filter(pk__in=ids)  # only items this list shows, so nothing else can be reached

    count = chosen.count()
    if not count:
        messages.info(request, f'Nothing was deleted: choose at least one {one} first.')
        return _back(request, back)
    chosen.delete()
    label = one if count == 1 else many
    if staff_only or is_admin_user(request.user):
        notifications.log_activity(request.user, f'{kind}.deleted', f'Deleted {count} {label}')
    messages.success(request, f'Deleted {count} {label}.')
    return _back(request, back)
