"""Regression guards for the partial-page polling scripts.

When a session expires, the HTML partial routes answer with a 303 to the
login page, so ``response.ok`` is true and the poller would happily inject
the login form into the status area. The scripts must detect the redirect
before the ``response.ok`` check and send the whole page to the login
screen.
"""

from conftest import login


def test_status_poll_redirects_to_login_on_session_loss(client):
    login(client)
    script = client.get("/static/status.js").text
    assert "response.redirected" in script
    assert "/login?next=%2Fstatus" in script
    guard = script.index("response.redirected")
    ok_check = script.index("if (!response.ok)")
    assert guard < ok_check


def test_overview_poll_redirects_to_login_on_session_loss(client):
    login(client)
    script = client.get("/static/overview.js").text
    assert "response.redirected" in script
    assert "/login?next=%2Foverview" in script
    guard = script.index("response.redirected")
    ok_check = script.index("if (!response.ok)")
    assert guard < ok_check
