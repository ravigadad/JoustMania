import unittest
from types import SimpleNamespace
from unittest import mock

from werkzeug.datastructures import MultiDict

import hotspot_fallback
import webui


class HotspotFallbackWaitSettingTest(unittest.TestCase):
    def settings_page(self, supported):
        ns = SimpleNamespace(status={}, settings={
            'color_lock_choices': {2: ['Magenta', 'Green'], 3: ['Orange', 'Turquoise', 'Purple'],
                                   4: ['Yellow', 'Green', 'Blue', 'Purple']},
            'sensitivity': 2, 'red_on_kill': True, 'random_team_size': 4, 'force_all_start': False,
            'hotspot_fallback_wait_seconds': 180})
        client = webui.WebUI(ns=ns).app.test_client()
        with mock.patch.object(webui, 'access_point') as access_point:
            access_point.status.return_value = {'supported': supported}
            return client.get('/settings').data.decode()

    def test_settings_page_offers_each_choice_and_selects_the_saved_one(self):
        page = self.settings_page(supported=True)
        for seconds, label in webui.HOTSPOT_FALLBACK_WAIT_CHOICES:
            self.assertIn(f'value="{seconds}"', page)
        self.assertIn('selected value="180"', page)

    def test_settings_page_leaves_the_choice_out_where_the_hotspot_is_unsupported(self):
        self.assertNotIn('hotspot_fallback_wait_seconds', self.settings_page(supported=False))

    def test_form_passes_the_posted_choice_to_the_saved_settings(self):
        form = webui.SettingsForm(MultiDict({'hotspot_fallback_wait_seconds': '300'}))
        self.assertEqual(form.data['hotspot_fallback_wait_seconds'], 300)

    def test_form_saves_the_default_when_the_choice_is_not_posted(self):
        form = webui.SettingsForm(MultiDict({}))
        self.assertEqual(form.data['hotspot_fallback_wait_seconds'], hotspot_fallback.DEFAULT_FALLBACK_WAIT_SECONDS)


if __name__ == "__main__":
    unittest.main()
