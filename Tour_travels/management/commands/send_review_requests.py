from django.core.management.base import BaseCommand

from Tour_travels.review_requests import send_due_review_requests


class Command(BaseCommand):
    help = 'Ask guests to review tours that have taken place and that they have not reviewed yet.'

    def handle(self, *args, **options):
        sent = send_due_review_requests()
        self.stdout.write(self.style.SUCCESS(f'Sent {sent} review request(s).'))
