import unittest
from unittest.mock import Mock, patch

from terminal import PAUSE, PROBE, QUICK, SLOW, Terminal, drawn, next_gap


class Rhythm(unittest.TestCase):
    def test_keys_start_fast_without_three_in_a_burst_then_slow_down(self):
        keys, gaps = [0.0], []
        for _ in range(5):
            gaps.append(next_gap(keys))
            keys.append(keys[-1] + gaps[-1])
        self.assertEqual(gaps, [QUICK, PAUSE, QUICK, SLOW, SLOW])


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
        Terminal.wait_drawn(self.term, drawn("/quit"), previous=1)
        self.assertEqual(self.term.screen.call_count, 2)

    def test_quit_command_counts_in_an_editor_or_a_palette(self):
        for screen in ("❯ /exit", "/ exit", "│ > exit   │"):
            self.assertTrue(drawn("/exit").search(screen), screen)
        self.assertTrue(drawn("(exit)").search("* (exit)"))
        self.assertFalse(drawn("/exit").search("Type exit to leave"))

    def test_stable_but_missing_command_is_not_ready(self):
        self.term.screen.return_value = "waiting for input"
        with (
            patch("terminal.time.monotonic", side_effect=range(20)),
            self.assertRaises(TimeoutError),
        ):
            Terminal.wait_drawn(self.term, "/quit", timeout=3)
