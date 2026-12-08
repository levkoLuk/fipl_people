"""Тесты сезонного новогоднего оформления."""

from datetime import date

from django.test import SimpleTestCase, TestCase, override_settings
from django.urls import reverse

from config.theme import is_christmas_period


class ChristmasPeriodTests(SimpleTestCase):
    @override_settings(CHRISTMAS_THEME_START=(12, 15), CHRISTMAS_THEME_END=(1, 14))
    def test_period_wraps_new_year(self):
        for day in (
            date(2026, 12, 15),
            date(2026, 12, 31),
            date(2027, 1, 1),
            date(2027, 1, 14),
        ):
            with self.subTest(day=day):
                self.assertTrue(is_christmas_period(day))

        for day in (date(2026, 12, 14), date(2027, 1, 15)):
            with self.subTest(day=day):
                self.assertFalse(is_christmas_period(day))

    @override_settings(CHRISTMAS_THEME_START=(3, 1), CHRISTMAS_THEME_END=(3, 31))
    def test_period_within_one_month(self):
        self.assertTrue(is_christmas_period(date(2026, 3, 1)))
        self.assertTrue(is_christmas_period(date(2026, 3, 31)))
        self.assertFalse(is_christmas_period(date(2026, 2, 28)))
        self.assertFalse(is_christmas_period(date(2026, 4, 1)))

    @override_settings(CHRISTMAS_THEME_START=None, CHRISTMAS_THEME_END=None)
    def test_blank_settings_disable_theme(self):
        self.assertFalse(is_christmas_period(date(2026, 12, 25)))


class ChristmasTemplateTests(TestCase):
    @override_settings(CHRISTMAS_THEME_START=(1, 1), CHRISTMAS_THEME_END=(12, 31))
    def test_home_page_loads_seasonal_styles(self):
        response = self.client.get(reverse("home"))
        self.assertContains(response, 'class="theme-christmas"')
        self.assertContains(response, "css/christmas.css")

    @override_settings(CHRISTMAS_THEME_START=None, CHRISTMAS_THEME_END=None)
    def test_home_page_keeps_default_design(self):
        response = self.client.get(reverse("home"))
        self.assertNotContains(response, 'class="theme-christmas"')
        self.assertNotContains(response, "css/christmas.css")
