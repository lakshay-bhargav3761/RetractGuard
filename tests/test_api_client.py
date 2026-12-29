"""Timeouts, retries and failures of the external scholarly services."""
import pytest
import requests

from src import api_client
from src.data_pipeline import UpstreamUnavailableError, fetch_publication_records


class Reply:
    def __init__(self, status, payload=None, headers=None):
        self.status_code, self.payload, self.headers, self.text = status, payload, headers or {}, str(payload)

    def json(self):
        if self.payload is None:
            raise ValueError("not JSON")
        return self.payload


@pytest.fixture
def replies(monkeypatch):
    """Queue what the service answers; the last answer repeats. Returns the list of calls."""
    calls = []

    def install(*queue):
        def get(self, url, **kwargs):
            calls.append((url, kwargs))
            answer = queue[min(len(calls), len(queue)) - 1]
            if isinstance(answer, Exception):
                raise answer
            return answer
        monkeypatch.setattr(requests.Session, "get", get)
        return calls
    return install


def fetch(**kwargs):
    return api_client.request_json("https://service.test/x", api_name="test", max_retries=2, **kwargs)


def test_a_timeout_is_retried_and_then_succeeds(replies):
    calls = replies(requests.Timeout(), Reply(200, {"ok": 1}))
    assert fetch() == ({"ok": 1}, 200, None) and len(calls) == 2


def test_repeated_timeouts_end_with_a_readable_error(replies):
    calls = replies(requests.Timeout())
    payload, status, error = fetch(timeout=3)
    assert payload is None and status == 0 and "timed out after 3s" in error and len(calls) == 3
    assert calls[0][1]["timeout"] == 3


@pytest.mark.parametrize("answer, attempts", [(Reply(500), 3), (Reply(429, headers={"Retry-After": "1"}), 3), (Reply(400), 1), (Reply(404), 1)])
def test_only_temporary_failures_are_retried(replies, answer, attempts):
    calls = replies(answer)
    payload, status, error = fetch()
    assert payload is None and status == answer.status_code and error and len(calls) == attempts


def test_unreadable_answers_are_failures(replies):
    replies(Reply(200, None))
    assert fetch()[0] is None


def test_every_source_failing_is_not_reported_as_a_missing_paper(replies, monkeypatch):
    monkeypatch.setattr(api_client, "read_cache", lambda *a, **k: None)
    replies(requests.Timeout())
    with pytest.raises(UpstreamUnavailableError):
        fetch_publication_records("10.5555/timeout-example")
