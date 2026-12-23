"""
The travel assistant's answers.

Every fact in a reply is read from the website database when the question is asked: destinations, visit
length, open dates and the booking policy. Visits are free and guests tip their guide if they wish. Where the website has no information, the assistant says so and points to the contact page.
It never guesses a place or an availability.

Questions about other people's bookings are refused, and customer details are never read.
"""

import re
from dataclasses import dataclass, field

from django.conf import settings
from django.urls import reverse

from Tour_travels.calendar_service import effective_remaining, upcoming_bookable_slots
from Tour_travels.models import MAX_EXTRA_PLACES, VISIT_HOURS, Destination, SiteSettings

from . import llm
from .models import AssistantConfig

MAX_QUESTION = 500
POLICY_URL = '/policies/booking-policy/'
SUGGESTIONS = [
    'Which destinations can I visit?',
    'Which dates are open?',
    'Is the visit free?',
    'How long is a visit?',
    'How do I book?',
]
NAME_STOP_WORDS = {'visit', 'kigali', 'rwanda', 'with', 'the', 'center', 'centre'}


@dataclass
class Reply:
    text: str
    intent: str
    links: list = field(default_factory=list)  # (label, path on this website)
    suggestions: list = field(default_factory=list)


GREETING = re.compile(r'^\s*(hi|hello|hey|good (morning|afternoon|evening)|muraho|bonjour|jambo)\b', re.I)
CUSTOMER_WORDS = re.compile(r'\b(customers?|clients?|guests?|bookings?|reservations?)\b', re.I)
ASKING_FOR_DETAILS = re.compile(r'\b(names?|e-?mails?|phones?|numbers?|all|everyone|everybody|list|details|who)\b', re.I)
OWN_WORDS = re.compile(r'\b(my|mine)\b', re.I)

RULES = [
    ('tips', re.compile(r'\b(tips?|tipping|price\w*|cost\w*|how much|fees?|usd|dollars?|pay\w*|refund\w*)\b'
                        r'|\bfree (of charge|visits?|tours?)\b|\b(is|are) (it|they|the (visit|tour)s?) (really )?free\b', re.I)),
    ('availability', re.compile(
        r'\b(availab\w*|open dates?|free dates?|dates?|when|seats?|slots?|vacanc\w*|still (open|free))\b', re.I)),
    ('booking', re.compile(
        r'\b(book\w*|reserv\w*|how .* work|cancel\w*)\b', re.I)),
    ('duration', re.compile(r'\b(how long|duration|how many (days|hours)|length|lasts?)\b', re.I)),
    ('recommend', re.compile(
        r'\b(recommend\w*|suggest\w*|suitable|best|which (tour|one)|what (tour|should)|'
        r'for (a |my )?(family|kids|children|couple|friends|group)|interested in|prefer\w*|i like)\b', re.I)),
    ('destinations', re.compile(
        r'\b(destinations?|places?|visit\w*|sites?|where|memorial|markets?|neighbou?rhoods?|attractions?)\b', re.I)),
    ('destinations', re.compile(r'\b(tours?|packages?|experiences?|offers?|what do you (offer|have))\b', re.I)),
    ('contact', re.compile(r'\b(contact|phone|call|whatsapp|e-?mail|reach|talk to|speak)\b', re.I)),
]


def _intent(text):
    if GREETING.search(text):
        return 'greeting'
    # Anything about other people's bookings is refused. A client asking about their own bookings is pointed
    # to their bookings page, after signing in.
    if CUSTOMER_WORDS.search(text) and ASKING_FOR_DETAILS.search(text):
        return 'own' if OWN_WORDS.search(text) else 'private'
    for name, pattern in RULES:
        if pattern.search(text):
            return name
    return None


def _active_places():
    return list(Destination.objects.filter(is_active=True).order_by('name'))


def _named_place(text, places):
    """The destination the visitor named, if any. Matches on distinctive words from its name."""
    lowered = text.lower()
    best, best_score = None, 0
    for place in places:
        words = [w for w in re.findall(r'[a-z0-9]+', place.name.lower()) if len(w) > 3 and w not in NAME_STOP_WORDS]
        score = sum(1 for word in words if word in lowered)
        if score > best_score:
            best, best_score = place, score
    return best


def _greeting(text, config):
    return Reply(f'{config.greeting} Try asking about places, open dates or tips.', 'greeting',
                 suggestions=SUGGESTIONS)


def _private(text, config):
    return Reply('I can only share public information about our destinations and open dates. '
                 'For anything about a booking, sign in to your account, or contact us.', 'private',
                 links=[('Contact us', reverse('contact'))], suggestions=SUGGESTIONS)


def _own(text, config):
    return Reply('To see your own bookings, sign in and open My bookings. I cannot show details of other people\'s '
                 'bookings.', 'own', links=[('My bookings', reverse('booking_history'))])


def _destinations(text, config):
    places = list(Destination.objects.filter(is_active=True).order_by('name')[:10])
    if not places:
        return Reply('We have no destinations published on the website at the moment. Please contact us for details.',
                     'destinations', links=[('Contact us', reverse('contact'))])
    lines = []
    for place in places:
        blurb = place.summary or place.description
        blurb = blurb if len(blurb) <= 140 else blurb[:137].rstrip() + '…'
        lines.append(f'- {place.name} ({place.location}): {blurb}')
    return Reply('Destinations you can visit:\n' + '\n'.join(lines), 'destinations',
                 links=[('All destinations', reverse('destinations'))], suggestions=SUGGESTIONS)


def _tips(text, config):
    return Reply('The visit is free: there is nothing to pay to book or to join. If you enjoy it, you can tip your '
                 'guide at the end. You decide the amount.', 'tips',
                 links=[('All destinations', reverse('destinations'))], suggestions=SUGGESTIONS)


def _duration(text, config):
    named = _named_place(text, _active_places())
    rule = getattr(named, 'schedule_rule', None) if named else None
    hours = rule.tour_hours if rule else VISIT_HOURS
    start = f'A visit to {named.name}' if named else 'A visit'
    return Reply(f'{start} lasts about {hours} hours. You can add up to {MAX_EXTRA_PLACES} other places to the same '
                 'visit when you book. If you would like more or less time, tell us in the booking form and we agree '
                 'it with you.', 'duration',
                 links=[(named.name, named.get_absolute_url())] if named else
                 [('All destinations', reverse('destinations'))])


def _availability(text, config):
    places = _active_places()
    named = _named_place(text, places)
    chosen = [named] if named else places[:6]
    if not chosen:
        return Reply('No destinations are published, so there are no dates to show. Please contact us.', 'availability',
                     links=[('Contact us', reverse('contact'))])
    lines, links = [], []
    for place in chosen:
        slots = upcoming_bookable_slots(place, limit=3)
        links.append((f'Calendar: {place.name}', reverse('visit_calendar', args=[place.slug])))
        if slots:
            described = '; '.join(f'{s.date:%a %d %b} at {s.start_time:%H:%M} (room for {effective_remaining(s)} guests)'
                                  for s in slots)
            lines.append(f'- {place.name}: {described}')
        else:
            lines.append(f'- {place.name}: no open dates in the next 120 days.')
    return Reply('Open dates, as the booking calendar shows them now (seats change as people book):\n'
                 + '\n'.join(lines), 'availability', links=links, suggestions=SUGGESTIONS)


def _booking(text, config):
    site = SiteSettings.load()
    steps = ('How to book:\n'
             '1. Open a destination and choose a free date and start time.\n'
             '2. Choose the number of guests, and any other places you want to see on the same visit.\n'
             '3. Sign in or create an account. Your choice is kept while you do.\n'
             '4. Check your details and send the request.\n\n'
             f'Your request holds its seats for {settings.BOOKING_HOLD_HOURS} hours until we confirm it by email. '
             'The visit is free. You can tip your guide at the end.')
    policy = (site.booking_policy_text or '').strip()
    if policy:
        steps += '\n\nBooking and cancellation policy: ' + policy
    return Reply(steps, 'booking', links=[('Booking and cancellation policy', POLICY_URL),
                                          ('Browse destinations', reverse('destinations'))])


def _recommend(text, config):
    places = _active_places()
    if not places:
        return Reply('No destinations are published at the moment, so there is nothing to recommend yet.', 'recommend',
                     links=[('Contact us', reverse('contact'))])
    picks = sorted(places, key=lambda p: (not p.is_featured, p.name))[:3]
    lines = [f'- {p.name} ({p.location}), groups of {p.min_guests} to {p.max_guests}' for p in picks]
    return Reply('Here are places many guests start with:\n' + '\n'.join(lines)
                 + f'\nYou can see more than one on the same visit, which lasts about {VISIT_HOURS} hours.',
                 'recommend', links=[(p.name, p.get_absolute_url()) for p in picks], suggestions=SUGGESTIONS)


def _contact(text, config):
    site = SiteSettings.load()
    parts = []
    if site.contact_email:
        parts.append(f'Email: {site.contact_email}')
    if site.contact_phone:
        parts.append(f'Phone: {site.contact_phone}')
    if site.whatsapp_number:
        parts.append(f'WhatsApp: +{site.whatsapp_number}')
    text_out = ('You can reach us at:\n' + '\n'.join(parts)) if parts else 'Please use our contact form.'
    return Reply(text_out, 'contact', links=[('Send us a message', reverse('contact'))])


def _fallback(text, config):
    return Reply('I can help with destinations, open dates, visit length, tips and booking. '
                 'Try one of these questions:', 'fallback', suggestions=SUGGESTIONS)


HANDLERS = {
    'greeting': _greeting, 'private': _private, 'own': _own, 'destinations': _destinations,
    'tips': _tips, 'duration': _duration, 'availability': _availability, 'booking': _booking,
    'recommend': _recommend, 'contact': _contact,
}


def answer(question, config=None):
    """The rule-based answer. Every fact in it comes from the database at this moment."""
    config = config or AssistantConfig.load()
    text = (question or '').strip()[:MAX_QUESTION]
    if not text:
        return Reply('Please type a question about our destinations or bookings.', 'empty',
                     suggestions=SUGGESTIONS)
    intent = _intent(text)
    handler = HANDLERS.get(intent, _fallback)
    return handler(text, config)


def respond(question):
    """The reply shown to a visitor. A language model may reword it, but only when an administrator has allowed it."""
    config = AssistantConfig.load()
    reply = answer(question, config)
    if config.use_llm and reply.intent not in ('empty', 'private') and llm.can_use():
        phrased = llm.phrase(question, reply.text, config.model_name)
        if phrased:
            reply.text = phrased
    return reply
