import json

import pytest

from controllers.remote_access import (
    DEFAULT_CONTROL_URL,
    InvalidHostname,
    JsonObject,
    RemoteAccessError,
    RemoteAccessUnavailable,
    TailscaleClient,
    disable,
    enable,
    read_status,
    serve_config_for,
    sign_out,
    validate_hostname,
)

DNS_NAME = "athenacognis.tail1234.ts.net"
LOGIN_URL = "https://login.tailscale.com/a/abc"

Call = tuple[str, str, JsonObject | None]


class FakeTailscaled:
    """In-memory tailscaled answering LocalAPI calls."""

    def __init__(self, status: JsonObject, prefs: JsonObject, serve: JsonObject | None = None):
        """
        Hold the node state

        Args:
            status (JsonObject): ipnstate.Status answered
            prefs (JsonObject): ipn.Prefs answered
            serve (Optional[JsonObject]): serve config answered
        Returns:
            None: nothing
        """
        self.status = status
        self.prefs = prefs
        self.serve: JsonObject = serve or {}
        self.calls: list[Call] = []

    def __call__(self, method: str, path: str, body: bytes | None) -> tuple[int, bytes]:
        """
        Answer one request

        Args:
            method (str): HTTP method
            path (str): LocalAPI path
            body (Optional[bytes]): JSON body
        Returns:
            Tuple[int, bytes]: status code and body
        """
        payload = None if body is None else json.loads(body)
        self.calls.append((method, path, payload))
        answers: dict[tuple[str, str], JsonObject] = {
            ("GET", "/status?peers=false"): self.status,
            ("GET", "/prefs"): self.prefs,
            ("GET", "/serve-config"): self.serve,
        }
        return 200, json.dumps(answers.get((method, path), {})).encode()

    def writes(self) -> list[Call]:
        """
        List the non-GET calls

        Returns:
            List[Call]: write calls in order
        """
        return [call for call in self.calls if call[0] != "GET"]


def start_payload(fake: FakeTailscaled) -> JsonObject:
    """
    Body of the first write call (the start request)

    Args:
        fake (FakeTailscaled): fake tailscaled
    Returns:
        JsonObject: decoded body
    """
    payload = fake.writes()[0][2]
    assert payload is not None
    return payload


def running_status(cert_domains: list[str] | None = None) -> JsonObject:
    """
    Status of a signed-in, running node

    Args:
        cert_domains (Optional[List[str]]): HTTPS certificate domains
    Returns:
        JsonObject: ipnstate.Status
    """
    return {
        "BackendState": "Running",
        "HaveNodeKey": True,
        "Self": {"DNSName": f"{DNS_NAME}."},
        "CurrentTailnet": {"Name": "me@example.com"},
        "TailscaleIPs": ["100.64.0.1"],
        "CertDomains": [DNS_NAME] if cert_domains is None else cert_domains,
    }


def test_status_installs_https_proxy_when_running() -> None:
    fake = FakeTailscaled(running_status(), {"WantRunning": True, "Hostname": "athenacognis"})
    view = read_status(TailscaleClient(fake))
    assert view.url == f"https://{DNS_NAME}"
    assert view.enabled and view.https and view.reason == ""
    assert fake.writes() == [("POST", "/serve-config", serve_config_for(DNS_NAME, True))]


def test_status_skips_proxy_already_installed() -> None:
    fake = FakeTailscaled(
        running_status(), {"WantRunning": True}, serve_config_for(DNS_NAME, True)
    )
    read_status(TailscaleClient(fake))
    assert fake.writes() == []


def test_status_falls_back_to_http_without_certificates() -> None:
    fake = FakeTailscaled(running_status(cert_domains=[]), {"WantRunning": True})
    view = read_status(TailscaleClient(fake))
    assert view.url == f"http://{DNS_NAME}"
    assert view.reason
    assert serve_config_for(DNS_NAME, False)["TCP"] == {"80": {"HTTP": True}}


def test_status_disabled_by_default_on_fresh_node() -> None:
    fake = FakeTailscaled({"BackendState": "NeedsLogin", "AuthURL": ""}, {"WantRunning": False})
    view = read_status(TailscaleClient(fake))
    assert view.available and not view.enabled
    assert view.url == "" and view.login_url == ""
    assert fake.writes() == []


def test_status_unavailable_when_socket_missing() -> None:
    def broken(method: str, path: str, body: bytes | None) -> tuple[int, bytes]:
        raise RemoteAccessUnavailable("no socket")

    view = read_status(TailscaleClient(broken))
    assert not view.available and view.reason


def test_enable_fresh_node_starts_browser_login() -> None:
    fake = FakeTailscaled(
        {"BackendState": "NeedsLogin", "HaveNodeKey": False, "AuthURL": LOGIN_URL},
        {"WantRunning": False, "ControlURL": "", "Config": {"PrivateNodeKey": "x"}},
    )
    view = enable(TailscaleClient(fake), "Athena-Home")
    assert fake.writes()[0][:2] == ("POST", "/start")
    prefs = start_payload(fake)["UpdatePrefs"]
    assert isinstance(prefs, dict)
    assert prefs["WantRunning"] is True and prefs["Hostname"] == "athena-home"
    assert prefs["ControlURL"] == DEFAULT_CONTROL_URL and "Config" not in prefs
    assert fake.writes()[1][:2] == ("POST", "/login-interactive")
    assert view.login_url == ""  # fake prefs stay WantRunning=False


def test_enable_with_auth_key_skips_browser_login() -> None:
    fake = FakeTailscaled({"BackendState": "NeedsLogin", "HaveNodeKey": False}, {})
    enable(TailscaleClient(fake), "athena", " tskey-auth-123 ")
    paths = [call[1] for call in fake.writes()]
    assert paths == ["/start"]
    assert start_payload(fake)["AuthKey"] == "tskey-auth-123"


def test_enable_signed_in_node_only_edits_prefs() -> None:
    fake = FakeTailscaled({"BackendState": "Stopped", "HaveNodeKey": True}, {})
    enable(TailscaleClient(fake), "athena")
    assert fake.writes() == [
        (
            "PATCH",
            "/prefs",
            {"WantRunning": True, "WantRunningSet": True, "Hostname": "athena", "HostnameSet": True},
        )
    ]


def test_disable_and_sign_out_stop_the_node() -> None:
    fake = FakeTailscaled({"BackendState": "Stopped"}, {"WantRunning": False})
    disable(TailscaleClient(fake))
    sign_out(TailscaleClient(fake))
    stop = ("PATCH", "/prefs", {"WantRunning": False, "WantRunningSet": True})
    assert fake.writes() == [stop, stop, ("POST", "/logout", None)]


@pytest.mark.parametrize("name", ["bad_name", "-athena", "a" * 64, "é"])
def test_validate_hostname_rejects_non_dns_labels(name: str) -> None:
    with pytest.raises(InvalidHostname):
        validate_hostname(name)


def test_validate_hostname_defaults_when_empty() -> None:
    assert validate_hostname("  ") == "athenacognis"


def test_refused_request_raises() -> None:
    def refuse(method: str, path: str, body: bytes | None) -> tuple[int, bytes]:
        return 403, b"access denied"

    with pytest.raises(RemoteAccessError, match="403 access denied"):
        TailscaleClient(refuse).status()


def test_status_asks_login_again_when_url_missing() -> None:
    fake = FakeTailscaled({"BackendState": "NeedsLogin", "AuthURL": ""}, {"WantRunning": True})
    read_status(TailscaleClient(fake))
    assert fake.writes() == [("POST", "/login-interactive", None)]


def test_status_keeps_pending_login_url() -> None:
    fake = FakeTailscaled({"BackendState": "NeedsLogin", "AuthURL": LOGIN_URL}, {"WantRunning": True})
    view = read_status(TailscaleClient(fake))
    assert view.login_url == LOGIN_URL
    assert fake.writes() == []


def test_null_serve_config_reads_as_empty() -> None:
    def null_answer(method: str, path: str, body: bytes | None) -> tuple[int, bytes]:
        return 200, b"null"

    assert TailscaleClient(null_answer).serve_config() == {}
