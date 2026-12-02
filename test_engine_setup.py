import time
import unittest
from unittest.mock import patch

import server


class EngineSetupTests(unittest.TestCase):
    def setUp(self):
        self.original = dict(server.preparation)
        server.preparation.update(status='idle', workflow='', message='')

    def tearDown(self):
        server.preparation.update(self.original)

    def test_unknown_workflow_is_rejected(self):
        with self.assertRaises(ValueError):
            server.prepare_engine('unknown')

    def test_repeated_click_reuses_running_preparation(self):
        server.preparation.update(status='running', workflow='h3-light')
        with patch.object(server.threading, 'Thread') as thread:
            self.assertEqual(server.prepare_engine('h3-light')['status'], 'running')
            thread.assert_not_called()

    def test_missing_install_reports_actionable_error(self):
        with patch.object(server, 'workflows', return_value=[dict(id='h3-light', ready=False, detail='Missing model')]), patch.object(server, 'initialize_templates'), patch.object(server, 'write') as write:
            server.prepare_engine('h3-light')
            deadline = time.monotonic() + 3
            while server.preparation['status'] == 'running' and time.monotonic() < deadline:
                time.sleep(.01)
            self.assertEqual(server.preparation['status'], 'error')
            self.assertIn('Missing model', server.preparation['message'])
            write.assert_not_called()

    def test_prepared_engine_can_queue_while_generating(self):
        server.preparation.update(status='ready', workflow='h3-light')
        with patch.object(server, 'active', {'jid': 'existing'}):
            self.assertEqual(server.prepare_engine('h3-light')['status'], 'ready')


if __name__ == '__main__':
    unittest.main()
