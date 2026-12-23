"""
What the destination pages show about guest reviews, besides the reviews themselves:

* reviewer_details  - for each reviewer: where they are from and how many reviews they have written here
* popular_mentions  - the words and short phrases guests use most, for the "Popular mentions" chips
* guide_card        - the card that opens the "About your guide" carousel: name, photo, overall rating

Everything comes from reviews written on this website.
"""

import re
from collections import Counter

from django.db.models import Avg, Count

STOP_WORDS = set('''
a about above after again all also am an and any are as at be because been before being below between both but by
can could did do does doing down during each even ever every few for from further get got had has have having he her
here hers him his how i if in into is it its itself just let like made make me more most much my no nor not now of
off on once one only or other our ours out over own really same she should so some such than that the their them
then there these they this those through to too under until up us very was way we well went were what when where
which while who whom why will with would you your yours visit visited day time trip tour first last next
'''.split())
WORD = re.compile(r"[a-zA-Z][a-zA-Z'-]+")


def reviewer_details(reviews):
    """{user_id: {'place': 'Rwanda', 'contributions': 2, 'photo': url}} for the authors of `reviews`."""
    from .models import Booking, Review

    user_ids = {review.user_id for review in reviews}
    if not user_ids:
        return {}
    counts = dict(Review.objects.filter(user_id__in=user_ids, is_published=True)
                  .values_list('user_id').annotate(n=Count('id')))
    countries = {}
    for user_id, country in (Booking.objects.filter(user_id__in=user_ids).exclude(country='')
                             .order_by('-created_at').values_list('user_id', 'country')):
        countries.setdefault(user_id, country)
    details = {}
    for review in reviews:
        profile = getattr(review.user, 'profile', None)
        details[review.user_id] = {
            'place': (profile.country if profile and profile.country else '') or countries.get(review.user_id, ''),
            'contributions': counts.get(review.user_id, 1),
            'photo': profile.photo_url if profile else '',
        }
    return details


def attach_details(reviews):
    """Put each review's author details on it as review.author, and return the list."""
    reviews = list(reviews)
    details = reviewer_details(reviews)
    for review in reviews:
        review.author = details.get(review.user_id, {'place': '', 'contributions': 1, 'photo': ''})
    return reviews


def popular_mentions(texts, limit=10):
    """The two-word phrases and words that appear in the most reviews (each review counts once)."""
    phrases, words = Counter(), Counter()
    for text in texts:
        seen_words, seen_phrases = set(), set()
        # Phrases never run across a full stop or comma: "great guide. Beautiful city" gives no "guide beautiful".
        for part in re.split(r'[.,;:!?()\n]+', text or ''):
            tokens = [w.lower().strip("'-") for w in WORD.findall(part)]
            seen_words |= {w for w in tokens if w not in STOP_WORDS and len(w) > 3}
            seen_phrases |= {f'{a} {b}' for a, b in zip(tokens, tokens[1:])
                             if a not in STOP_WORDS and b not in STOP_WORDS and len(a) > 2 and len(b) > 2}
        words.update(seen_words)
        phrases.update(seen_phrases)
    least = 2 if len(texts) > 3 else 1
    chosen = [p for p, n in phrases.most_common() if n >= least][:limit // 2]
    for word, n in words.most_common():
        if len(chosen) >= limit or n < least:
            break
        if not any(word in phrase.split() for phrase in chosen):
            chosen.append(word)
    return chosen


def guide_card(site):
    """The guide (or company) card: overall rating across every place, and when the first place was added."""
    from .models import Destination, Review

    published = Review.objects.filter(is_published=True, destination__is_active=True)
    stats = published.aggregate(avg=Avg('rating'), total=Count('id'))
    first = Destination.objects.order_by('created_at').first()
    cover = next((d.photo_url for d in Destination.objects.filter(is_active=True).order_by('-is_featured', 'name')
                  if d.photo_url), '')
    address = (site.contact_address or 'Kigali, Rwanda') if site else 'Kigali, Rwanda'
    return {
        'name': (site.hosted_by_name or site.site_name) if site else 'Your local guide',
        'photo': (site.hosted_by_logo.url if site and site.hosted_by_logo else '') or cover,
        'average': round(stats['avg'], 1) if stats['avg'] else None,
        'total': stats['total'],
        'place': address.replace('_', ', ').strip(' ,'),
        'since': first.created_at if first else None,
    }
