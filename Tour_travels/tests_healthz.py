"""The keep-alive page that UptimeRobot requests every few minutes (views.healthz)."""

from unittest import mock

from django.db import DatabaseError
from django.test import TestCase


class HealthzTests(TestCase):
    def test_answers_ok_when_the_database_is_reachable(self):
        response = self.client.get('/healthz/')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.content, b'ok')
        self.assertEqual(response['Content-Type'], 'text/plain')
        self.assertEqual(response['Cache-Control'], 'no-store')

    def test_needs_no_sign_in_and_answers_head_requests(self):
        self.assertEqual(self.client.head('/healthz/').status_code, 200)

    def test_reports_503_when_the_database_is_down(self):
        with mock.patch('Tour_travels.views.connection.cursor', side_effect=DatabaseError('down')):
            response = self.client.get('/healthz/')
        self.assertEqual(response.status_code, 503)
