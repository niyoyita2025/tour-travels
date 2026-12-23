"""The Destinations menu link and page, the dark/light mode, and Google Translate."""

from django.contrib.staticfiles import finders
from django.test import TestCase
from django.urls import reverse

from .tests import DataMixin


class NavigationTests(DataMixin, TestCase):
    def test_the_menu_has_destinations_and_no_tours_link(self):
        html = self.client.get(reverse('home')).content.decode()
        self.assertIn('class="nav-destinations"', html)
        self.assertIn(f'href="{reverse("destinations")}"', html)
        self.assertNotIn('nav-tours', html)
        self.assertNotIn('href="/tours/', html)


class ThemeAndTranslateTests(DataMixin, TestCase):
    def test_every_page_has_the_dark_light_toggle_and_the_theme_script(self):
        html = self.client.get(reverse('home')).content.decode()
        self.assertIn('id="themeToggle"', html)
        self.assertIn("localStorage.getItem('er-theme')", html)
        self.assertIn('prefers-color-scheme: dark', html)
        self.assertIn('css/theme.css', html)
        self.assertIn('data-theme="light"', html)

    def test_dark_theme_stylesheet_is_available(self):
        path = finders.find('css/theme.css')
        self.assertIsNotNone(path)
        with open(path, encoding='utf-8') as css:
            self.assertIn('html[data-theme="dark"]', css.read())

    def test_every_page_offers_google_translate_with_the_supported_languages(self):
        for name in ['home', 'destinations', 'contact']:
            with self.subTest(page=name):
                html = self.client.get(reverse(name)).content.decode()
                self.assertIn('id="google_translate_element"', html)
                self.assertIn('translate.google.com/translate_a/element.js', html)
                self.assertIn("includedLanguages: 'en,rw,fr,sw'", html)

    def test_translate_banner_is_hidden_so_the_layout_does_not_shift(self):
        with open(finders.find('css/theme.css'), encoding='utf-8') as css:
            self.assertIn('goog-te-banner-frame', css.read())

    def test_theme_and_translate_are_also_on_the_dashboards(self):
        self.client.force_login(self.user)
        html = self.client.get(reverse('dashboard')).content.decode()
        self.assertIn('id="themeToggle"', html)
        self.assertIn('google_translate_element', html)
        self.assertIn('has-dashboard', html)
