"""Exercise the real REST contract with an injected offline transport."""

import json
import os
import unittest
from unittest.mock import Mock, patch

from deal_review.vertex import VertexError, VertexReviewer


QUESTION = "What debt service coverage ratio does the signed loan require?"
EVIDENCE = [
    {"id": "S1", "text": "The minimum debt service coverage ratio is 1.25x."},
    {"id": "S2", "text": "The minimum cash reserve is $100,000."},
]
CITATION = {"source_id": "S1", "quote": EVIDENCE[0]["text"]}
EMPTY = {"source_id": "", "quote": ""}
CONFIG = {
    "GOOGLE_CLOUD_PROJECT": "synthetic-project",
    "VERTEX_LOCATION": "global",
    "GEMINI_MODEL": "gemini-test",
}


def envelope(text, finish="STOP"):
    return {"candidates": [{"finishReason": finish, "content": {"parts": [{"text": text}]}}]}


class VertexTests(unittest.TestCase):
    def setUp(self):
        self.post = Mock(return_value=envelope(json.dumps(CITATION)))
        self.reviewer = VertexReviewer("synthetic-project", "global", "gemini-test", self.post)

    def test_request_envelope_and_exact_citation(self):
        self.assertEqual(self.reviewer.select(QUESTION, EVIDENCE), CITATION)
        self.post.assert_called_once()
        url, body = self.post.call_args.args
        self.assertEqual(
            url,
            "https://aiplatform.googleapis.com/v1/projects/synthetic-project/"
            "locations/global/publishers/google/models/gemini-test:generateContent",
        )
        data = json.loads(body["contents"][0]["parts"][0]["text"])
        self.assertEqual(data, {"question": QUESTION, "evidence": EVIDENCE})
        config = body["generationConfig"]
        self.assertEqual(config["responseMimeType"], "application/json")
        self.assertEqual(config["responseSchema"]["required"], ["source_id", "quote"])
        self.assertNotIn("tools", body)

    def test_regional_host_and_abstention(self):
        self.post.return_value = envelope(json.dumps(EMPTY))
        reviewer = VertexReviewer("synthetic-project", "us-central1", "gemini-test", self.post)
        self.assertEqual(reviewer.select(QUESTION, EVIDENCE), EMPTY)
        url = self.post.call_args.args[0]
        self.assertTrue(url.startswith("https://us-central1-aiplatform.googleapis.com/"))
        self.assertIn("/locations/us-central1/", url)

    def test_config_is_explicit_and_paths_are_constrained(self):
        with patch.dict(os.environ, CONFIG, clear=True):
            self.assertEqual(VertexReviewer.from_env().model, "gemini-test")
        for field, value in [
            ("GOOGLE_CLOUD_PROJECT", "other/project"),
            ("VERTEX_LOCATION", "example.org"),
            ("GEMINI_MODEL", "gemini-test?x=1"),
            ("GEMINI_MODEL", ""),
        ]:
            with self.subTest(field=field, value=value), patch.dict(
                os.environ, CONFIG | {field: value}, clear=True
            ), self.assertRaises(VertexError):
                VertexReviewer.from_env()

    def test_empty_or_ambiguous_evidence_never_reaches_provider(self):
        self.assertEqual(self.reviewer.select(QUESTION, []), EMPTY)
        for rows in (EVIDENCE * 2, [EVIDENCE[0] | {"metadata": "omit"}]):
            with self.assertRaises(VertexError):
                self.reviewer.select(QUESTION, rows)
        self.post.assert_not_called()

    def test_no_retry_or_transport_error_disclosure(self):
        self.post.side_effect = TimeoutError("sensitive diagnostic")
        with self.assertRaisesRegex(VertexError, "^Vertex request failed$"):
            self.reviewer.select(QUESTION, EVIDENCE)
        self.post.assert_called_once()

    def test_partial_fabricated_and_malformed_citations_fail_closed(self):
        for text in [
            "plain text",
            '{"source_id":"","source_id":"","quote":""}',
            json.dumps(CITATION | {"quote": "1.25x"}),
            json.dumps(CITATION | {"source_id": "S2"}),
            json.dumps(CITATION | {"source_id": "S3"}),
            json.dumps(CITATION | {"extra": "text"}),
            json.dumps({"source_id": "S1", "quote": ""}),
            json.dumps({"source_id": "", "quote": "unsupported"}),
            "null",
        ]:
            self.post.return_value = envelope(text)
            with self.subTest(text=text), self.assertRaisesRegex(VertexError, "^Invalid Vertex response$"):
                self.reviewer.select(QUESTION, EVIDENCE)

    def test_blocked_incomplete_or_multiple_candidates_are_rejected(self):
        text = json.dumps(CITATION)
        for payload in [
            {},
            {"candidates": []},
            envelope(text, "SAFETY"),
            envelope(text, "MAX_TOKENS"),
            envelope(text) | {"promptFeedback": {"blockReason": "PROHIBITED_CONTENT"}},
            {"candidates": envelope(text)["candidates"] * 2},
        ]:
            self.post.return_value = payload
            with self.subTest(payload=payload), self.assertRaises(VertexError):
                self.reviewer.select(QUESTION, EVIDENCE)

    def test_real_authorized_session_against_stubbed_http(self):
        # The CI environment installs Google Auth. Core tests also work without it.
        try:
            from google.auth.credentials import AnonymousCredentials
            from requests import Response
        except ImportError:
            self.skipTest("Install requirements-dev.txt for the transport contract")
        reply = Response()
        reply.status_code = 200
        reply._content = json.dumps(envelope(json.dumps(CITATION))).encode()
        with patch("google.auth.default", return_value=(AnonymousCredentials(), None)), patch(
            "requests.adapters.HTTPAdapter.send", return_value=reply
        ) as send:
            reviewer = VertexReviewer("synthetic-project", "global", "gemini-test")
            self.assertEqual(reviewer.select(QUESTION, EVIDENCE), CITATION)
        send.assert_called_once()
        self.assertEqual(send.call_args.kwargs["timeout"], (3, 20))
