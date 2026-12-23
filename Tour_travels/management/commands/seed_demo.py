"""
Load the Explore Rwanda landing-page content into the database.

Safe to run more than once: records are matched by slug and updated in place.
The texts and FAQ answers are samples; edit them in the admin before launch.
"""

from django.core.management.base import BaseCommand

from Tour_travels import scheduling
from Tour_travels.models import (
    FAQ, AboutSection, CultureItem, Destination, DetailsPage, SiteSettings,
)

ABOUT_SECTIONS = [
    ('Choose a place', 'Browse the destinations and open the one you want to see first.'),
    ('Pick a free hour', 'Choose a date and a free start time. You can add other places to the same visit.'),
    ('Meet your guide', 'We confirm by email. Your guide shows you around for about 3 hours.'),
    ('Tip if you enjoyed it', 'The visit is free. At the end you give your guide the tip you feel is right.'),
]

CULTURE = [
    ('🗣️', 'Language', 'Kinyarwanda is the national language. Try “Muraho” for hello and “Murakoze” for thank you.'),
    ('🥘', 'Traditional food', 'Learn about foods such as isombe, ibitoke, beans and sweet potatoes.'),
    ('🥁', 'Dance & music', 'Discover Intore, a well-known Rwandan dance tradition with coordinated movement and music.'),
    ('🤝', 'Community', 'Explore values of hospitality, respect, community responsibility and national unity.'),
]

U = 'https://images.unsplash.com/'

DESTINATIONS = [
    ('kigali-genocide-memorial', 'Kigali Genocide Memorial', 'Gisozi, Kigali',
     'A place of remembrance and education honouring victims of the 1994 Genocide against the Tutsi.',
     U + 'photo-1590736969955-71cc94901144?auto=format&fit=crop&w=700&q=80', True),
    ('belgian-peacekeepers-memorial', 'Belgian Peacekeepers Memorial', 'Camp Kigali, Kigali',
     'Learn about the ten Belgian UN peacekeepers killed at Camp Kigali on 7 April 1994.',
     U + 'photo-1500530855697-b586d89ba3ee?auto=format&fit=crop&w=700&q=80', False),
    ('imbuga-city-walk', 'Imbuga City Walk', 'City centre, Kigali',
     'Enjoy a pedestrian-friendly public space for walking, relaxing and seeing the modern city.',
     U + 'photo-1519501025264-65ba15a82390?auto=format&fit=crop&w=700&q=80', True),
    ('nyamirambo', 'Nyamirambo', 'Nyamirambo, Kigali',
     'Explore a lively neighbourhood known for local shops, food, fashion and community life.',
     U + 'photo-1516026672322-bc52d61a55d5?auto=format&fit=crop&w=700&q=80', True),
    ('mu-marangi-biryogo', 'Mu Marangi – Biryogo', 'Biryogo, Kigali',
     'Experience colourful pedestrian streets, local food businesses and a lively atmosphere.',
     U + 'photo-1517248135467-4c7edcad34c4?auto=format&fit=crop&w=700&q=80', False),
    ('kimironko-market', 'Kimironko Market', 'Kimironko, Kigali',
     'Discover fresh produce, colourful fabrics, clothing and the energy of local trading.',
     U + 'photo-1488459716781-31db52582fe9?auto=format&fit=crop&w=700&q=80', False),
    ('niyo-arts-center', 'Niyo Arts Center', 'Kigali',
     'Discover contemporary African art, creative expression and community initiatives.',
     U + 'photo-1579783902614-a3fb3927b6a5?auto=format&fit=crop&w=700&q=80', False),
    ('fazenda-sengha', 'Fazenda Sengha', 'Mount Kigali, Kigali',
     'Enjoy outdoor recreation, horse riding and views around Mount Kigali.',
     U + 'photo-1473448912268-2022ce9509d8?auto=format&fit=crop&w=700&q=80', False),
]

FAQS = [
    ('How do I book a visit?',
     'Open a destination, choose a free start time and the number of guests, and submit the booking form. You '
     'receive an email with your booking reference, and we confirm before your visit.'),
    ('Is the visit really free?',
     'Yes. There is nothing to pay to book or to join. If you enjoy the visit, you can tip your guide at the '
     'end. You decide the amount.'),
    ('Can I see more than one place?',
     'Yes. When you book one place you can add others, and your guide takes you to them on the same visit, '
     'which lasts about 3 hours.'),
    ('Can I cancel my booking?',
     'Yes. You can cancel a pending or confirmed booking from your booking page before the travel date. '
     'Please contact us for any changes close to your travel date.'),
    ('Do I need to speak Kinyarwanda?',
     'No. Our guides speak English and French. Learning a few Kinyarwanda greetings, such as “Muraho” '
     '(hello) and “Murakoze” (thank you), is always appreciated.'),
    ('Are memorial visits appropriate for children?',
     'Memorial sites deal with difficult history. Please tell us about your group when booking so your '
     'guide can help you plan a respectful visit.'),
]


class Command(BaseCommand):
    help = 'Load the sample destinations and FAQs from the landing page.'

    def handle(self, *args, **options):
        for slug, name, location, description, photo, featured in DESTINATIONS:
            destination, _ = Destination.objects.update_or_create(
                slug=slug,
                defaults={'name': name, 'location': location, 'description': description,
                          'image_url': photo, 'is_featured': featured, 'is_active': True},
            )
            scheduling.open_hours(destination)  # guests can book it straight away

        for order, (question, answer) in enumerate(FAQS, start=1):
            FAQ.objects.update_or_create(question=question, defaults={'answer': answer, 'order': order})

        for order, (icon, title, text) in enumerate(CULTURE, start=1):
            CultureItem.objects.update_or_create(
                title=title, defaults={'icon': icon, 'text': text, 'order': order, 'is_active': True})

        for order, (heading, body) in enumerate(ABOUT_SECTIONS, start=1):
            AboutSection.objects.update_or_create(
                heading=heading, defaults={'body': body, 'order': order, 'is_active': True})

        SiteSettings.load()  # creates the settings row with the landing-page text as defaults
        DetailsPage.load()   # creates the Details page with its default introduction

        self.stdout.write(self.style.SUCCESS(
            f'Loaded {len(DESTINATIONS)} destinations and {len(FAQS)} FAQs.'))
