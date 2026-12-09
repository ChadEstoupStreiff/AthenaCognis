"""Remote access routes: Tailscale status, enable, disable and sign out (Settings)."""

from collections.abc import Callable
from dataclasses import asdict

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from controllers import remote_access
from controllers.remote_access import (
    InvalidHostname,
    RemoteAccessError,
    RemoteAccessStatus,
    RemoteAccessUnavailable,
    TailscaleClient,
    disable,
    enable,
    sign_out,
)

router = APIRouter(prefix="/remote-access", tags=["Remote access"])

STATUS_BAD_REQUEST = 400
STATUS_BAD_GATEWAY = 502
STATUS_UNAVAILABLE = 503


class EnableBody(BaseModel):
    hostname: str = remote_access.DEFAULT_HOSTNAME
    # Pre-authorized key from the Tailscale admin console; empty = browser login.
    auth_key: str = ""


def run_change(change: Callable[[TailscaleClient], RemoteAccessStatus]) -> dict[str, object]:
    """
    Apply a change through tailscaled and map its failures to HTTP errors

    Args:
        change (Callable[[TailscaleClient], RemoteAccessStatus]): action on the client
    Returns:
        dict[str, object]: state after the change
    Raises:
        HTTPException: 400 bad device name, 503 container down, 502 tailscaled refusal
    """
    try:
        return asdict(change(TailscaleClient()))
    except InvalidHostname as error:
        raise HTTPException(status_code=STATUS_BAD_REQUEST, detail=str(error)) from error
    except RemoteAccessUnavailable as error:
        raise HTTPException(
            status_code=STATUS_UNAVAILABLE, detail=remote_access.UNAVAILABLE_REASON
        ) from error
    except RemoteAccessError as error:
        raise HTTPException(status_code=STATUS_BAD_GATEWAY, detail=str(error)) from error


@router.get("/status")
def remote_access_status() -> dict[str, object]:
    """
    Read the Tailscale state (and install the proxy once the node runs)

    Returns:
        dict[str, object]: available, enabled, state, hostname, url, login_url, tailnet, https,
            reason, addresses
    """
    return run_change(remote_access.read_status)


@router.post("/enable")
def remote_access_enable(body: EnableBody) -> dict[str, object]:
    """
    Join the tailnet (browser login when the node was never signed in and no key is given)

    Args:
        body (EnableBody): device name and optional auth key
    Returns:
        dict[str, object]: state after the change
    """
    return run_change(lambda client: enable(client, body.hostname, body.auth_key))


@router.post("/disable")
def remote_access_disable() -> dict[str, object]:
    """
    Leave the tailnet, keeping the login

    Returns:
        dict[str, object]: state after the change
    """
    return run_change(disable)


@router.post("/logout")
def remote_access_logout() -> dict[str, object]:
    """
    Remove this device from the tailnet

    Returns:
        dict[str, object]: state after the change
    """
    return run_change(sign_out)
