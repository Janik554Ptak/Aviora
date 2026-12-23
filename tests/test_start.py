"""Spustenie servera appky."""
import unittest

from tests import common  # noqa: F401
from app import main
from server import server


class Start(unittest.TestCase):
    def test_busy_port_is_not_shared(self):
        first = main.serve(0, server)
        self.addCleanup(first.server_close)
        second = main.serve(first.server_port, server)
        self.addCleanup(second.server_close)
        self.assertNotEqual(first.server_port, second.server_port)
