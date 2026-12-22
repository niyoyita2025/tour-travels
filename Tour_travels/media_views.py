"""Serves uploaded files that are kept in the database (see storage.py)."""

from django.core.exceptions import SuspiciousFileOperation
from django.http import Http404, HttpResponse

from .storage import clean_name


def serve_uploaded_file(request, path):
    from .models import StoredFile

    try:
        name = clean_name(path)
    except SuspiciousFileOperation:
        raise Http404('No such file')
    stored = StoredFile.objects.filter(name=name).only('content_type', 'data', 'size').first()
    if stored is None:
        raise Http404('No such file')
    response = HttpResponse(bytes(stored.data), content_type=stored.content_type)
    response['Content-Length'] = str(stored.size)
    response['Cache-Control'] = 'public, max-age=86400'
    response['X-Content-Type-Options'] = 'nosniff'
    return response
