"""Remote access through Tailscale: drive the tailscaled container over its LocalAPI socket."""

import http.client
import json
import logging
import os
import re
import socket
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

# Socket of the tailscale container, shared with this one through a volume (docker-compose.yml).
SOCKET_PATH = Path(os.environ.get("TAILSCALE_SOCKET", "/var/run/tailscale/tailscaled.sock"))
# Where the tailnet address forwards to: the front container (nginx, which proxies /api here).
PROXY_TARGET = os.environ.get("TAILSCALE_PROXY_TARGET", "http://front:80")
# tailscaled only answers requests carrying this exact Host header.
LOCALAPI_HOST = "local-tailscaled.sock"
LOCALAPI_PREFIX = "/localapi/v0"
DEFAULT_CONTROL_URL = "https://controlplane.tailscale.com"
REQUEST_TIMEOUT_SECONDS = 10.0
HTTPS_PORT = 443
HTTP_PORT = 80
DEFAULT_HOSTNAME = "athenacognis"
# DNS label: lowercase letters, digits and inner hyphens, 63 characters at most.
HOSTNAME_PATTERN = re.compile(r"^[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?$")
STATE_RUNNING = "Running"
STATE_NEEDS_LOGIN = "NeedsLogin"
STATE_NEEDS_MACHINE_AUTH = "NeedsMachineAuth"
PERSIST_FIELD = "Config"
HTTP_OK_MIN = 200
HTTP_OK_MAX = 299

UNAVAILABLE_REASON = (
    "Tailscale container not reachable. Rebuild and restart the app (docker compose up -d --build)."
)
NO_HTTPS_REASON = (
    "HTTPS certificates are off in your tailnet: served over plain HTTP (still encrypted by "
    "Tailscale). Enable MagicDNS and HTTPS in the Tailscale admin console, DNS page, for "
    "passkeys and app install."
)
MACHINE_AUTH_REASON = "Approve this device in the Tailscale admin console (Machines page)."

LOGGER = logging.getLogger(__name__)

JsonObject = dict[str, object]
# (method, path, body) -> (status code, response body). Replaced by a fake in tests.
Transport = Callable[[str, str, bytes | None], tuple[int, bytes]]


class RemoteAccessError(RuntimeError):
    """tailscaled refused a request or answered something unreadable."""


class RemoteAccessUnavailable(RemoteAccessError):
    """tailscaled socket missing or not answering."""


class InvalidHostname(ValueError):
    """Device name not usable as a DNS label."""


@dataclass(frozen=True)
class RemoteAccessStatus:
    """Remote access state shown in Settings."""

    available: bool
    enabled: bool
    state: str
    hostname: str
    url: str
    login_url: str
    tailnet: str
    https: bool
    reason: str
    addresses: list[str] = field(default_factory=list)


class UnixHTTPConnection(http.client.HTTPConnection):
    """HTTP connection over a unix socket."""

    def __init__(self, socket_path: Path, timeout: float) -> None:
        """
        Prepare a connection to a unix socket

        Args:
            socket_path (Path): socket file
            timeout (float): seconds per operation
        Returns:
            None: nothing
        """
        super().__init__(LOCALAPI_HOST, timeout=timeout)
        self.socket_path = socket_path

    def connect(self) -> None:
        """
        Open the unix socket

        Returns:
            None: nothing
        """
        unix_socket = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        unix_socket.settimeout(self.timeout)
        unix_socket.connect(str(self.socket_path))
        self.sock = unix_socket


def socket_transport(method: str, path: str, body: bytes | None) -> tuple[int, bytes]:
    """
    Send one LocalAPI request over the tailscaled socket

    Args:
        method (str): HTTP method
        path (str): path below /localapi/v0, e.g. "/status"
        body (Optional[bytes]): JSON body
    Returns:
        Tuple[int, bytes]: status code and response body
    Raises:
        RemoteAccessUnavailable: socket missing or not answering
    """
    connection = UnixHTTPConnection(SOCKET_PATH, REQUEST_TIMEOUT_SECONDS)
    headers = {"Host": LOCALAPI_HOST, "Content-Type": "application/json"}
    try:
        connection.request(method, f"{LOCALAPI_PREFIX}{path}", body=body, headers=headers)
        response = connection.getresponse()
        return response.status, response.read()
    except (OSError, http.client.HTTPException) as error:
        raise RemoteAccessUnavailable(f"tailscaled unreachable: {error}") from error
    finally:
        connection.close()


class TailscaleClient:
    """Typed calls of the tailscaled LocalAPI."""

    def __init__(self, transport: Transport = socket_transport) -> None:
        """
        Bind the client to a transport

        Args:
            transport (Transport): sends requests, the unix socket by default
        Returns:
            None: nothing
        """
        self.transport = transport

    def call(self, method: str, path: str, payload: JsonObject | None = None) -> bytes:
        """
        Send a request and check its status

        Args:
            method (str): HTTP method
            path (str): path below /localapi/v0
            payload (Optional[JsonObject]): JSON body
        Returns:
            bytes: response body
        Raises:
            RemoteAccessError: non-2xx answer
        """
        body = None if payload is None else json.dumps(payload).encode()
        status, content = self.transport(method, path, body)
        if not HTTP_OK_MIN <= status <= HTTP_OK_MAX:
            detail = content.decode(errors="replace").strip()
            raise RemoteAccessError(f"tailscaled {method} {path}: {status} {detail}")
        return content

    def call_json(self, method: str, path: str, payload: JsonObject | None = None) -> JsonObject:
        """
        Send a request and decode its JSON object answer

        Args:
            method (str): HTTP method
            path (str): path below /localapi/v0
            payload (Optional[JsonObject]): JSON body
        Returns:
            JsonObject: decoded answer
        Raises:
            RemoteAccessError: non-2xx answer or not a JSON object
        """
        content = self.call(method, path, payload)
        try:
            decoded = json.loads(content or b"{}")
        except json.JSONDecodeError as error:
            raise RemoteAccessError(f"tailscaled {path}: invalid JSON") from error
        # Unset objects (e.g. no serve config yet) come back as null.
        if decoded is None:
            return {}
        if not isinstance(decoded, dict):
            raise RemoteAccessError(f"tailscaled {path}: expected a JSON object")
        return decoded

    def status(self) -> JsonObject:
        """
        Read the node status (without peers)

        Returns:
            JsonObject: ipnstate.Status
        """
        return self.call_json("GET", "/status?peers=false")

    def prefs(self) -> JsonObject:
        """
        Read the node preferences

        Returns:
            JsonObject: ipn.Prefs
        """
        return self.call_json("GET", "/prefs")

    def edit_prefs(self, masked: JsonObject) -> None:
        """
        Change some preferences

        Args:
            masked (JsonObject): ipn.MaskedPrefs, each field with its "<Field>Set": true
        Returns:
            None: nothing
        """
        self.call("PATCH", "/prefs", masked)

    def start(self, prefs: JsonObject, auth_key: str) -> None:
        """
        Start the backend with full preferences and an optional auth key

        Args:
            prefs (JsonObject): complete ipn.Prefs
            auth_key (str): pre-authorized key, empty for an interactive login
        Returns:
            None: nothing
        """
        self.call("POST", "/start", {"AuthKey": auth_key, "UpdatePrefs": prefs})

    def login_interactive(self) -> None:
        """
        Ask the control server for a browser login URL (then found in status AuthURL)

        Returns:
            None: nothing
        """
        self.call("POST", "/login-interactive")

    def logout(self) -> None:
        """
        Sign the node out of the tailnet and forget its key

        Returns:
            None: nothing
        """
        self.call("POST", "/logout")

    def serve_config(self) -> JsonObject:
        """
        Read the serve (reverse proxy) configuration

        Returns:
            JsonObject: ipn.ServeConfig, empty when none
        """
        return self.call_json("GET", "/serve-config")

    def set_serve_config(self, config: JsonObject) -> None:
        """
        Replace the serve (reverse proxy) configuration

        Args:
            config (JsonObject): ipn.ServeConfig
        Returns:
            None: nothing
        """
        self.call("POST", "/serve-config", config)


def text_of(data: JsonObject, key: str) -> str:
    """
    Read a string field

    Args:
        data (JsonObject): JSON object
        key (str): field
    Returns:
        str: value, empty when missing or not a string
    """
    value = data.get(key)
    return value if isinstance(value, str) else ""


def object_of(data: JsonObject, key: str) -> JsonObject:
    """
    Read an object field

    Args:
        data (JsonObject): JSON object
        key (str): field
    Returns:
        JsonObject: value, empty when missing or not an object
    """
    value = data.get(key)
    return value if isinstance(value, dict) else {}


def strings_of(data: JsonObject, key: str) -> list[str]:
    """
    Read a list-of-strings field

    Args:
        data (JsonObject): JSON object
        key (str): field
    Returns:
        List[str]: string items, empty when missing
    """
    value = data.get(key)
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def validate_hostname(hostname: str) -> str:
    """
    Normalize and check a device name

    Args:
        hostname (str): name typed in Settings
    Returns:
        str: lowercase name
    Raises:
        InvalidHostname: not a DNS label
    """
    name = hostname.strip().lower() or DEFAULT_HOSTNAME
    if not HOSTNAME_PATTERN.match(name):
        raise InvalidHostname(
            "Device name: lowercase letters, digits and hyphens, 63 characters at most."
        )
    return name


def serve_config_for(dns_name: str, https: bool, target: str = PROXY_TARGET) -> JsonObject:
    """
    Build the serve configuration forwarding the node address to the app

    Args:
        dns_name (str): node MagicDNS name, without trailing dot
        https (bool): serve HTTPS on 443 (tailnet certificates on), else HTTP on 80
        target (str): URL proxied to
    Returns:
        JsonObject: ipn.ServeConfig
    """
    port = HTTPS_PORT if https else HTTP_PORT
    listener: JsonObject = {"HTTPS": True} if https else {"HTTP": True}
    return {
        "TCP": {str(port): listener},
        "Web": {f"{dns_name}:{port}": {"Handlers": {"/": {"Proxy": target}}}},
    }


def node_url(dns_name: str, https: bool) -> str:
    """
    Address to open on other devices

    Args:
        dns_name (str): node MagicDNS name, without trailing dot
        https (bool): HTTPS served
    Returns:
        str: URL, empty when the name is unknown
    """
    if not dns_name:
        return ""
    return f"https://{dns_name}" if https else f"http://{dns_name}"


def ensure_serve(client: TailscaleClient, dns_name: str, https: bool) -> None:
    """
    Install the serve configuration when it differs from the expected one

    Args:
        client (TailscaleClient): LocalAPI client
        dns_name (str): node MagicDNS name, without trailing dot
        https (bool): serve HTTPS
    Returns:
        None: nothing
    """
    expected = serve_config_for(dns_name, https)
    if client.serve_config() == expected:
        return
    LOGGER.info("Tailscale: serving %s", node_url(dns_name, https))
    client.set_serve_config(expected)


def state_reason(state: str, enabled: bool, https: bool) -> str:
    """
    Explain what the user must do in the current state

    Args:
        state (str): tailscaled BackendState
        enabled (bool): node wants to run
        https (bool): tailnet certificates available
    Returns:
        str: hint, empty when nothing to do
    """
    if not enabled:
        return ""
    if state == STATE_NEEDS_MACHINE_AUTH:
        return MACHINE_AUTH_REASON
    if state == STATE_RUNNING and not https:
        return NO_HTTPS_REASON
    return ""


def build_status(status: JsonObject, prefs: JsonObject) -> RemoteAccessStatus:
    """
    Combine tailscaled status and preferences into the Settings view

    Args:
        status (JsonObject): ipnstate.Status
        prefs (JsonObject): ipn.Prefs
    Returns:
        RemoteAccessStatus: state shown in Settings
    """
    state = text_of(status, "BackendState")
    enabled = prefs.get("WantRunning") is True
    https = bool(strings_of(status, "CertDomains"))
    running = state == STATE_RUNNING
    dns_name = text_of(object_of(status, "Self"), "DNSName").rstrip(".") if running else ""
    tailnet = text_of(object_of(status, "CurrentTailnet"), "Name") if running else ""
    login_url = text_of(status, "AuthURL") if enabled and state == STATE_NEEDS_LOGIN else ""
    return RemoteAccessStatus(
        available=True,
        enabled=enabled,
        state=state,
        hostname=text_of(prefs, "Hostname") or DEFAULT_HOSTNAME,
        url=node_url(dns_name, https),
        login_url=login_url,
        tailnet=tailnet,
        https=https,
        reason=state_reason(state, enabled, https),
        addresses=strings_of(status, "TailscaleIPs") if running else [],
    )


def unavailable_status() -> RemoteAccessStatus:
    """
    Status shown when the tailscale container cannot be reached

    Returns:
        RemoteAccessStatus: unavailable state
    """
    return RemoteAccessStatus(
        available=False,
        enabled=False,
        state="",
        hostname=DEFAULT_HOSTNAME,
        url="",
        login_url="",
        tailnet="",
        https=False,
        reason=UNAVAILABLE_REASON,
    )


def read_status(client: TailscaleClient) -> RemoteAccessStatus:
    """
    Read the remote access state, installing the proxy once the node runs

    Args:
        client (TailscaleClient): LocalAPI client
    Returns:
        RemoteAccessStatus: state shown in Settings
    """
    try:
        status = client.status()
        prefs = client.prefs()
    except RemoteAccessUnavailable as error:
        LOGGER.info("Tailscale unavailable: %s", error)
        return unavailable_status()
    view = build_status(status, prefs)
    if view.enabled and view.state == STATE_NEEDS_LOGIN and not text_of(status, "AuthURL"):
        # A login asked while tailscaled restarts its control client (right after start) is
        # dropped: ask again until the sign-in URL shows up.
        client.login_interactive()
    if view.enabled and view.state == STATE_RUNNING and view.url:
        dns_name = text_of(object_of(status, "Self"), "DNSName").rstrip(".")
        ensure_serve(client, dns_name, view.https)
    return view


def enable(client: TailscaleClient, hostname: str, auth_key: str = "") -> RemoteAccessStatus:
    """
    Join the tailnet: resume a signed-in node, else start a login

    Args:
        client (TailscaleClient): LocalAPI client
        hostname (str): device name in the tailnet
        auth_key (str): pre-authorized key, empty for a browser login
    Returns:
        RemoteAccessStatus: state after the change
    Raises:
        InvalidHostname: device name not a DNS label
    """
    name = validate_hostname(hostname)
    key = auth_key.strip()
    if client.status().get("HaveNodeKey") is True and not key:
        client.edit_prefs(
            {"WantRunning": True, "WantRunningSet": True, "Hostname": name, "HostnameSet": True}
        )
        return read_status(client)
    prefs = client.prefs()
    # Node identity ("Config" = persist.Persist) belongs to tailscaled, never sent back.
    prefs.pop(PERSIST_FIELD, None)
    prefs.update({"WantRunning": True, "Hostname": name})
    prefs["ControlURL"] = text_of(prefs, "ControlURL") or DEFAULT_CONTROL_URL
    client.start(prefs, key)
    if not key:
        client.login_interactive()
    return read_status(client)


def disable(client: TailscaleClient) -> RemoteAccessStatus:
    """
    Leave the tailnet but keep the login, so enabling again needs no sign-in

    Args:
        client (TailscaleClient): LocalAPI client
    Returns:
        RemoteAccessStatus: state after the change
    """
    client.edit_prefs({"WantRunning": False, "WantRunningSet": True})
    return read_status(client)


def sign_out(client: TailscaleClient) -> RemoteAccessStatus:
    """
    Remove this device from the tailnet and stop it

    Args:
        client (TailscaleClient): LocalAPI client
    Returns:
        RemoteAccessStatus: state after the change
    """
    client.edit_prefs({"WantRunning": False, "WantRunningSet": True})
    client.logout()
    return read_status(client)
