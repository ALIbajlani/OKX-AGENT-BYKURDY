"""OKX refuses a request under Python's default client name, so every direct question carries the project's own."""

import urllib.request

import okx_agent


def test_every_direct_request_names_the_program_and_nothing_else(monkeypatch):
    sent = {}

    class Handler(urllib.request.HTTPSHandler):
        def https_open(self, request):
            sent.update(request.header_items())
            raise urllib.request.URLError("no network in a test")

    # The tests take the installed opener away, so that none reaches the network: it is put back for this one question.
    opener = okx_agent.OPENER
    monkeypatch.setattr(urllib.request, "_opener", opener)
    monkeypatch.setattr(opener, "handle_open", {**opener.handle_open, "https": [Handler()]})
    try:
        urllib.request.urlopen("https://www.okx.com/api/v5/public/time", timeout=1)
    except urllib.request.URLError:
        pass
    assert sent["User-agent"] == okx_agent.CLIENT == "okx-agent"
    assert set(sent) <= {"User-agent", "Host", "Connection", "Accept-encoding"}
