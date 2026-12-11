import http.client
import json
import select
import unittest
from contextlib import closing

from agents import AGENTS
from model import Model
from workload import PROBE_PROMPT


class GeminiProbeTest(unittest.TestCase):
    def test_holds_generation_but_not_token_count(self):
        model = Model(AGENTS["antigravity-cli"], 0, 0, probe=True)
        self.addCleanup(model.close)
        model.ready.clear()
        body = json.dumps(
            {"contents": [{"role": "user", "parts": [{"text": PROBE_PROMPT}]}]}
        )
        route = "/v1beta/models/gemini-4-neon"
        with closing(
            http.client.HTTPConnection("127.0.0.1", model.port, timeout=2)
        ) as client:
            client.request("POST", route + ":countTokens", body)
            reply = client.getresponse()
            self.assertEqual(reply.status, 200)
            self.assertGreater(json.loads(reply.read())["totalTokens"], 0)
            self.assertFalse(model.received.is_set())

            client.request("POST", route + ":streamGenerateContent?alt=sse", body)
            self.assertTrue(model.received.wait(2))
            self.assertIsNotNone(model.first_request)
            self.assertFalse(select.select([client.sock], [], [], 0)[0])
