"""
Staff content management. Every item that appears on the public website can be added, edited, previewed,
published, unpublished and deleted here, without the Django admin.

Publishing workflow (models built on models.Publishable): Draft (saved, never shown), Published (visible),
Unpublished (hidden again, still stored). Lists have search and a status filter; deleting asks for
confirmation on its own page; gallery sections accept several photos at once.
"""

from django import forms
from django.contrib import messages
from django.core.exceptions import ValidationError
from django.db import models as dj_models
from django.db import transaction
from django.db.models import Q
from django.db.models.deletion import ProtectedError
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import NoReverseMatch, reverse
from django.views.decorators.http import require_POST
from PIL import Image

from .models import Publishable

from . import notifications, scheduling
from .destination_tours import auto_tours_blocking, ensure_destination_tour, remove_auto_tours
from .forms import (
    AboutSectionForm, CategoryForm, CoHostForm, ContactDetailForm, CultureItemForm, DestinationForm,
    DestinationPhotoForm, DetailBookForm, DetailLinkForm, DetailPhotoForm, DetailSectionForm, FAQForm,
    ReviewAdminForm, SiteSettingsForm, SocialLinkForm, TestimonialForm, TourPackageForm, TourPhotoForm,
)
from .models import (
    FAQ, AboutSection, Category, CoHost, ContactDetail, CultureItem, Destination, DestinationPhoto, DetailBook,
    DetailLink, DetailPhoto, DetailSection, Review, SiteSettings, SocialLink, Testimonial, TourPackage, TourPhoto,
)
from .views import staff_required

# Each section: model, form, what to show in the list, and help text.
# columns: (heading, attribute name on the object)
SECTIONS = {
    'destinations': {
        'model': Destination, 'form': DestinationForm, 'title': 'Destinations', 'singular': 'destination',
        'help': 'Places shown on the destinations page and the home page.',
        'columns': [('Name', 'name'), ('Location', 'location'), ('Featured', 'is_featured'),
                    ('Published', 'is_active')],
        'can_add': True,
    },
    'tours': {
        'model': TourPackage, 'form': TourPackageForm, 'title': 'Tours', 'singular': 'tour',
        'help': 'Tour packages, prices and details. Unpublished tours are hidden from customers.',
        'columns': [('Title', 'title'), ('Category', 'category'), ('Price (USD)', 'price'),
                    ('Featured', 'is_featured'), ('Published', 'is_active')],
        'can_add': True,
    },
    'destination_photos': {
        'model': DestinationPhoto, 'form': DestinationPhotoForm, 'title': 'Destination galleries',
        'singular': 'destination photo',
        'help': 'Extra photos shown in the gallery on each destination page. The main photo is set on the '
                'destination itself.',
        'columns': [('Destination', 'destination'), ('Caption', 'caption'), ('Order', 'order'),
                    ('Shown', 'is_active')],
        'can_add': True,
    },
    'tour_photos': {
        'model': TourPhoto, 'form': TourPhotoForm, 'title': 'Tour galleries', 'singular': 'tour photo',
        'help': 'Extra photos shown in the gallery on each tour page. The main photo is set on the tour itself.',
        'columns': [('Tour', 'package'), ('Caption', 'caption'), ('Order', 'order'), ('Shown', 'is_active')],
        'can_add': True,
    },
    'testimonials': {
        'model': Testimonial, 'form': TestimonialForm, 'title': 'Testimonials', 'singular': 'testimonial',
        'help': 'Quotes from past guests shown on the home page. Tour reviews written by customers are '
                'managed under Reviews.',
        'columns': [('Name', 'name'), ('From', 'origin'), ('Rating', 'rating'), ('Order', 'order'),
                    ('Published', 'is_active')],
        'can_add': True,
    },
    'categories': {
        'model': Category, 'form': CategoryForm, 'title': 'Categories', 'singular': 'category',
        'help': 'Groups used to filter tours.',
        'columns': [('Name', 'name'), ('Slug', 'slug')],
        'can_add': True,
    },
    'faqs': {
        'model': FAQ, 'form': FAQForm, 'title': 'FAQs', 'singular': 'question',
        'help': 'Questions and answers on the FAQ page. Lower order numbers appear first.',
        'columns': [('Question', 'question'), ('Order', 'order'), ('Published', 'is_active')],
        'can_add': True,
    },
    'culture': {
        'model': CultureItem, 'form': CultureItemForm, 'title': 'Culture cards', 'singular': 'culture card',
        'help': 'Cards in the "Discover the culture" section on the home page.',
        'columns': [('Icon', 'icon'), ('Title', 'title'), ('Order', 'order'), ('Published', 'is_active')],
        'can_add': True,
    },
    'social': {
        'model': SocialLink, 'form': SocialLinkForm, 'title': 'Social media', 'singular': 'social account',
        'help': 'Facebook, Instagram, X and other accounts. Each active account appears as an icon in the '
                'footer and opens in a new tab.',
        'columns': [('Platform', 'get_platform_display'), ('Label', 'display_label'), ('Link', 'url'),
                    ('Order', 'order'), ('Active', 'is_active')],
        'can_add': True,
    },
    'contact_details': {
        'model': ContactDetail, 'form': ContactDetailForm, 'title': 'Other contact details',
        'singular': 'contact detail',
        'help': 'Extra phone lines, emails, opening hours and offices shown on the Contact page.',
        'columns': [('Kind', 'get_kind_display'), ('Label', 'label'), ('Value', 'value'),
                    ('Order', 'order'), ('Active', 'is_active')],
        'can_add': True,
    },
    'about_sections': {
        'model': AboutSection, 'form': AboutSectionForm, 'title': 'About page sections',
        'singular': 'section',
        'help': 'Blocks of text, with an optional photo, shown on the About page in the order you set.',
        'columns': [('Heading', 'heading'), ('Photo', 'image'), ('Order', 'order'), ('Active', 'is_active')],
        'can_add': True,
    },
    'detail_photos': {
        'model': DetailPhoto, 'form': DetailPhotoForm, 'title': 'Details: photo gallery', 'singular': 'photo',
        'help': 'Photographs shown in the gallery on the Details page.',
        'columns': [('Caption', 'caption'), ('Photo', 'image'), ('Order', 'order'), ('Active', 'is_active')],
        'can_add': True,
    },
    'detail_books': {
        'model': DetailBook, 'form': DetailBookForm, 'title': 'Details: recommended books', 'singular': 'book',
        'help': 'Books to read before or after your visit. Each can link to where to find it.',
        'columns': [('Title', 'title'), ('Author', 'author'), ('Order', 'order'), ('Active', 'is_active')],
        'can_add': True,
    },
    'detail_links': {
        'model': DetailLink, 'form': DetailLinkForm, 'title': 'Details: useful links', 'singular': 'link',
        'help': 'External websites shown on the Details page. They open in a new tab.',
        'columns': [('Title', 'title'), ('Address', 'url'), ('Order', 'order'), ('Active', 'is_active')],
        'can_add': True,
    },
    'detail_sections': {
        'model': DetailSection, 'form': DetailSectionForm, 'title': 'Details: sections', 'singular': 'section',
        'help': 'Any other information for the Details page: a heading and its text.',
        'columns': [('Heading', 'heading'), ('Order', 'order'), ('Active', 'is_active')],
        'can_add': True,
    },
    'cohosts': {
        'model': CoHost, 'form': CoHostForm, 'title': 'Co-hosts', 'singular': 'co-host',
        'help': 'Partners shown in the footer with their logo and name. Hide a co-host with Active. '
                'When no co-host is active the footer section is hidden.',
        'columns': [('Name', 'name'), ('Order', 'order'), ('Active', 'is_active')],
        'can_add': True,
    },
    'reviews': {
        'model': Review, 'form': ReviewAdminForm, 'title': 'Reviews', 'singular': 'review',
        'help': 'Guest reviews. Untick Published to hide a review without deleting it. '
                'Customers write reviews from the tour page.',
        'columns': [('Tour', 'package'), ('Guest', 'user'), ('Rating', 'rating'), ('Published', 'is_published')],
        'can_add': False,
    },
}


def _section(key):
    if key not in SECTIONS:
        raise Http404
    return SECTIONS[key]


def _cell(obj, attr):
    value = getattr(obj, attr)
    if callable(value):
        value = value()
    if isinstance(value, bool):
        return 'Yes' if value else 'No'
    if value is None or value == '':
        return '—'
    return value


@staff_required
def content_index(request):
    sections = [
        {'key': key, 'title': cfg['title'], 'help': cfg['help'], 'count': cfg['model'].objects.count()}
        for key, cfg in SECTIONS.items()
    ]
    return render(request, 'content/index.html', {'sections': sections})


# Where each kind of item appears on the public website, for "View on site".
VIEW_ON_SITE = {
    'faqs': 'faq', 'testimonials': 'home', 'culture': 'home', 'social': 'home', 'cohosts': 'home',
    'contact_details': 'contact', 'about_sections': 'about', 'categories': 'packages',
    'detail_photos': 'details', 'detail_books': 'details', 'detail_links': 'details', 'detail_sections': 'details',
}
# Gallery sections: (parent field, label) for adding several photos at once.
GALLERIES = {'destination_photos': ('destination', 'Destination'), 'tour_photos': ('package', 'Tour')}
SEARCHABLE = (dj_models.CharField, dj_models.TextField, dj_models.EmailField, dj_models.URLField,
              dj_models.SlugField)


def _publishable(cfg):
    return issubclass(cfg['model'], Publishable)


def _public_url(section, obj):
    """The public page that shows this item, or ''."""
    if hasattr(obj, 'get_absolute_url'):
        return obj.get_absolute_url()
    for parent in ('destination', 'package'):
        if hasattr(obj, parent) and getattr(obj, parent, None) is not None:
            return getattr(obj, parent).get_absolute_url()
    name = VIEW_ON_SITE.get(section)
    try:
        return reverse(name) if name else ''
    except NoReverseMatch:
        return ''


def _search(model, query):
    """Match the words in `query` against the model's text fields and the names of its parents."""
    q = Q()
    for field in model._meta.get_fields():
        if isinstance(field, SEARCHABLE):
            q |= Q(**{f'{field.name}__icontains': query})
        elif isinstance(field, dj_models.ForeignKey) and field.name in ('destination', 'package', 'user'):
            target = {'destination': 'name', 'package': 'title', 'user': 'username'}[field.name]
            q |= Q(**{f'{field.name}__{target}__icontains': query})
    return q


@staff_required
def content_list(request, section):
    cfg = _section(section)
    model = cfg['model']
    objects = model.objects.all()
    query = request.GET.get('q', '').strip()
    if query:
        objects = objects.filter(_search(model, query)).distinct()
    status = request.GET.get('status', '')
    publishable = _publishable(cfg)
    if publishable and status in Publishable.STATUS_LABELS:
        objects = objects.filter(model.status_filter(status))
    rows = [{'obj': obj, 'values': [_cell(obj, attr) for _, attr in cfg['columns'] if attr != model.PUBLISH_FIELD]
             if publishable else [_cell(obj, attr) for _, attr in cfg['columns']],
             'public_url': _public_url(section, obj)} for obj in objects]
    columns = [label for label, attr in cfg['columns'] if not (publishable and attr == model.PUBLISH_FIELD)]
    counts = {}
    if publishable:
        counts = {key: model.objects.filter(model.status_filter(key)).count() for key in Publishable.STATUS_LABELS}
    return render(request, 'content/list.html', {
        'section': section,
        'cfg': cfg,
        'columns': columns,
        'rows': rows,
        'publishable': publishable,
        'query': query,
        'status': status,
        'status_labels': Publishable.STATUS_LABELS,
        'counts': counts,
        'total': model.objects.count(),
        'gallery': section in GALLERIES,
    })


def _apply_publish_action(item, action, posted_flag):
    """Set the item's visibility from the button pressed: publish, unpublish/draft, or keep.

    With no button name (older forms and scripts), the posted tick-box decides, as before.
    """
    flag = item.PUBLISH_FIELD
    if action == 'publish':
        setattr(item, flag, True)
    elif action in ('draft', 'unpublish'):
        setattr(item, flag, False)
    elif action == 'save':
        if item.pk is None:
            setattr(item, flag, False)  # a new item saved without publishing is a draft
    else:
        setattr(item, flag, posted_flag)


@staff_required
def content_form(request, section, pk=None):
    cfg = _section(section)
    if pk is None and not cfg['can_add']:
        messages.error(request, f'New {cfg["title"].lower()} are created by customers. You can edit or hide them here.')
        return redirect('content_list', section=section)
    obj = get_object_or_404(cfg['model'], pk=pk) if pk is not None else None
    publishable = _publishable(cfg)
    flag = cfg['model'].PUBLISH_FIELD if publishable else None
    if request.method == 'POST':
        form = cfg['form'](request.POST, request.FILES, instance=obj)
        if flag:
            form.fields.pop(flag, None)  # visibility comes from the Draft / Publish buttons
        if form.is_valid():
            item = form.save(commit=False)
            action = request.POST.get('action', '')
            if flag:
                _apply_publish_action(item, action, request.POST.get(flag) in ('on', 'true', '1', 'True'))
            item.save()
            form.save_m2m()
            verb = 'Updated' if obj else 'Created'
            notifications.log_activity(request.user, f'content.{section}.saved', f'{verb} {cfg["singular"]}: {item}')
            extra = ''
            if section == 'destinations' and obj is None:
                # Every new destination gets its own bookable tour, with open dates, straight away.
                tour = ensure_destination_tour(item)
                extra = f' Its bookable tour "{tour.title}" is ready with open dates.'
            if section == 'tours' and obj is None and scheduling.use_hourly_timetable(item):
                # A new tour opens hourly start times straight away; each hour goes to the first group to book it.
                extra = ' It is open for booking every hour from 08:00 to 17:00.'
            state = f' Status: {item.publish_status_label}.' if flag else ''
            messages.success(request, f'{verb} {cfg["singular"]}: {item}.{state}{extra}')
            if action == 'preview':
                url = _public_url(section, item)
                if url:
                    return redirect(url)
            return redirect('content_list', section=section)
        messages.error(request, 'Please fix the highlighted fields and try again.')
    else:
        form = cfg['form'](instance=obj)
        if flag:
            form.fields.pop(flag, None)
    return render(request, 'content/form.html', {
        'section': section, 'cfg': cfg, 'form': form, 'obj': obj, 'publishable': publishable,
        'public_url': _public_url(section, obj) if obj else '',
        'gallery': section in GALLERIES,
    })


@staff_required
@require_POST
def content_publish(request, section, pk):
    """Publish or unpublish one item from its list."""
    cfg = _section(section)
    if not _publishable(cfg):
        raise Http404
    obj = get_object_or_404(cfg['model'], pk=pk)
    publish = request.POST.get('publish') == '1'
    setattr(obj, obj.PUBLISH_FIELD, publish)
    obj.save()
    notifications.log_activity(request.user, f'content.{section}.{"published" if publish else "unpublished"}',
                               f'{"Published" if publish else "Unpublished"} {cfg["singular"]}: {obj}')
    if publish:
        messages.success(request, f'Published "{obj}". It is now visible on the website.')
    else:
        messages.success(request, f'Unpublished "{obj}". It is hidden from visitors and still saved.')
    return redirect(request.POST.get('next') or reverse('content_list', args=[section]))


class MultipleFileInput(forms.ClearableFileInput):
    allow_multiple_selected = True


class MultipleFileField(forms.FileField):
    """A file field that accepts several files and returns them as a list."""

    def __init__(self, *args, **kwargs):
        kwargs.setdefault('widget', MultipleFileInput(attrs={'multiple': True, 'accept': 'image/*'}))
        super().__init__(*args, **kwargs)

    def clean(self, data, initial=None):
        if isinstance(data, (list, tuple)):
            return [super(MultipleFileField, self).clean(item, initial) for item in data]
        return [super().clean(data, initial)] if data else []


class GalleryUploadForm(forms.Form):
    photos = MultipleFileField(required=False,
                               help_text='Choose one or more JPG, PNG or WebP photos, up to 5 MB each.')
    caption = forms.CharField(max_length=200, required=False,
                              help_text='Optional. Used for every photo; edit each one afterwards if needed.')
    publish = forms.BooleanField(required=False, initial=True, label='Publish the photos straight away')

    def __init__(self, *args, parent_field, parent_label, parent_queryset, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields = {parent_field: forms.ModelChoiceField(queryset=parent_queryset, label=parent_label),
                       **self.fields}
        for field in self.fields.values():
            css = 'check' if isinstance(field.widget, forms.CheckboxInput) else 'input'
            field.widget.attrs.setdefault('class', css)


@staff_required
def content_gallery_upload(request, section):
    """Add several gallery photos at once to one destination or tour."""
    if section not in GALLERIES:
        raise Http404
    cfg = _section(section)
    model = cfg['model']
    parent_field, parent_label = GALLERIES[section]
    parent_qs = model._meta.get_field(parent_field).related_model.objects.all()
    form_kwargs = {'parent_field': parent_field, 'parent_label': parent_label, 'parent_queryset': parent_qs}
    if request.method == 'POST':
        form = GalleryUploadForm(request.POST, request.FILES, **form_kwargs)
        files = request.FILES.getlist('photos')
        if form.is_valid() and files:
            parent = form.cleaned_data[parent_field]
            added, refused = 0, []
            start = model.objects.filter(**{parent_field: parent}).count()
            for index, upload in enumerate(files):
                try:
                    Image.open(upload).verify()  # a real image, not just a renamed file
                    upload.seek(0)
                    photo = model(**{parent_field: parent}, image=upload, caption=form.cleaned_data['caption'],
                                  order=start + index, is_active=form.cleaned_data['publish'])
                    photo.full_clean(exclude=['caption'])
                    photo.save()
                    added += 1
                except (ValidationError, OSError, SyntaxError, ValueError):
                    refused.append(upload.name)
            if added:
                notifications.log_activity(request.user, f'content.{section}.uploaded',
                                           f'Added {added} photo(s) to {parent}')
                messages.success(request, f'Added {added} photo{"s" if added != 1 else ""} to "{parent}".')
            if refused:
                messages.error(request, 'Not added (not a JPG, PNG or WebP image, or larger than 5 MB): '
                                        + ', '.join(refused))
            return redirect(f'{reverse("content_list", args=[section])}?q={parent}')
        if not files:
            form.add_error('photos', 'Choose at least one photo.')
        messages.error(request, 'Please fix the highlighted fields.')
    else:
        form = GalleryUploadForm(**form_kwargs, initial={'publish': True})
    return render(request, 'content/gallery_upload.html', {'section': section, 'cfg': cfg, 'form': form})


@staff_required
def content_delete(request, section, pk):
    """GET shows a confirmation page; POST deletes."""
    cfg = _section(section)
    obj = get_object_or_404(cfg['model'], pk=pk)
    name = str(obj)
    if request.method != 'POST':
        return render(request, 'content/confirm_delete.html', {
            'section': section, 'cfg': cfg, 'obj': obj, 'publishable': _publishable(cfg)})
    if section == 'destinations':
        # Tours are never changed by deleting a destination. Only the automatic tour made for it goes with it,
        # and only when nobody has booked it and it visits no other place. Anything else refuses the deletion.
        blocking = auto_tours_blocking(obj)
        if blocking:
            count = len(blocking)
            messages.error(request, f'"{name}" is visited by {count} tour{"s" if count != 1 else ""} that must stay '
                                    '(they have bookings or other places), so it cannot be deleted. Unpublish it '
                                    'to hide it. Its tours stay as they are.')
            return redirect('content_list', section=section)
    try:
        with transaction.atomic():
            if section == 'destinations':
                remove_auto_tours(obj)
            obj.delete()
    except ProtectedError:
        messages.error(request, f'"{name}" cannot be deleted because bookings use it. '
                                'Unpublish it to hide it instead.')
    else:
        notifications.log_activity(request.user, f'content.{section}.deleted', f'Deleted {cfg["singular"]}: {name}')
        messages.success(request, f'Deleted "{name}".')
    return redirect('content_list', section=section)


@staff_required
def site_settings_edit(request):
    site = SiteSettings.load()
    if request.method == 'POST':
        form = SiteSettingsForm(request.POST, request.FILES, instance=site)
        if form.is_valid():
            form.save()
            notifications.log_activity(request.user, 'content.site_settings', 'Website text and settings updated')
            messages.success(request, 'Website text and settings saved. The changes are live.')
            return redirect('site_settings')
        messages.error(request, 'Please fix the highlighted fields and try again.')
    else:
        form = SiteSettingsForm(instance=site)
    return render(request, 'content/site_settings.html', {'form': form})
