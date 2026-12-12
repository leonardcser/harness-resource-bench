import unittest
from unittest.mock import Mock, patch

from terminal import PROBE, QUIT, Terminal


class Editor(unittest.TestCase):
    def setUp(self):
        self.term = Mock(spec=Terminal)
        self.term.exited.return_value = False
        self.term.stop_event = Mock()

    def test_redraws_do_not_hide_deletion(self):
        self.term.screen.side_effect = [PROBE, "", PROBE, "tick 1", "tick 2"]
        with patch("terminal.time.monotonic", side_effect=range(20)):
            Terminal.wait_drawn(self.term, PROBE, visible=False, quiet=1)
        self.assertEqual(self.term.screen.call_count, 5)
        self.term.screen.assert_called_with(history=0)

    def test_quit_needs_new_input_not_an_existing_hint(self):
        self.term.screen.side_effect = ["/quit", "/quit\n/ quit"]
        Terminal.wait_drawn(self.term, QUIT, previous=1)
        self.assertEqual(self.term.screen.call_count, 2)

    def test_stable_but_missing_command_is_not_ready(self):
        self.term.screen.return_value = "waiting for input"
        with (
            patch("terminal.time.monotonic", side_effect=range(20)),
            self.assertRaises(TimeoutError),
        ):
            Terminal.wait_drawn(self.term, "/quit", timeout=3)
