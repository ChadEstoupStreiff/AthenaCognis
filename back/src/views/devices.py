"""Devices (browsers) and their look and layout preferences, kept server side."""

import re
from typing import Dict, List, Literal, Optional

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from controllers import device_prefs
from db import get_db
from db.models import Device, utc_now
from views.auth import iso_utc
from views.settings import get_setting

router = APIRouter(tags=["Devices"])

COOKIE_NAME = "ac_device"
COOKIE_PATH = "/"
COOKIE_SAMESITE: Literal["lax"] = "lax"
# Long-lived: the id only names the browser, it grants nothing.
COOKIE_MAX_AGE_SECONDS = 10 * 365 * 24 * 3600
# Copy of the id the front keeps in localStorage, sent when the cookie got lost.
DEVICE_HEADER = "x-device-id"
DEVICE_ID_PATTERN = re.compile(r"^[0-9a-f-]{36}$")


class DevicePrefsOut(BaseModel):
    """Preferences of the calling device."""

    device_id: str
    prefs: Dict[str, str]


class PrefChangesBody(BaseModel):
    """Changed preferences: key → new value, null removes the key."""

    changes: Dict[str, Optional[str]]


class DeviceOut(BaseModel):
    """One known device."""

    id: str
    label: str
    user_agent: str
    created: str
    last_seen: str
    current: bool


class DevicesOut(BaseModel):
    """Every known device, and whether new devices start from saved defaults."""

    devices: List[DeviceOut]
    has_default: bool


class LabelBody(BaseModel):
    """New device name."""

    label: str


class DefaultBody(BaseModel):
    """Device whose preferences become the defaults of new devices."""

    device_id: str


def requested_device_id(request: Request) -> Optional[str]:
    """
    Read the caller's device id: the cookie, else the header copy

    Args:
        request (Request): incoming request
    Returns:
        Optional[str]: well-formed id, None when absent
    """
    for candidate in (request.cookies.get(COOKIE_NAME), request.headers.get(DEVICE_HEADER)):
        if candidate and DEVICE_ID_PATTERN.match(candidate):
            return candidate
    return None


def set_device_cookie(response: Response, device_id: str) -> None:
    """
    Send the device cookie (HttpOnly, SameSite=Lax, ten years)

    Args:
        response (Response): outgoing response
        device_id (str): device id
    """
    response.set_cookie(
        COOKIE_NAME,
        device_id,
        max_age=COOKIE_MAX_AGE_SECONDS,
        path=COOKIE_PATH,
        httponly=True,
        samesite=COOKIE_SAMESITE,
        secure=get_setting("auth_cookie_secure", False) is True,
    )


def prefs_out(request: Request, response: Response, changes: device_prefs.PrefChanges) -> DevicePrefsOut:
    """
    Find (or register) the caller's device, apply changes and answer its preferences

    Args:
        request (Request): incoming request
        response (Response): outgoing response (device cookie)
        changes (device_prefs.PrefChanges): key → new value (None removes)
    Returns:
        DevicePrefsOut: device id and preferences
    Raises:
        HTTPException: 422 on a refused key or value
    """
    user_agent = request.headers.get("user-agent", "")
    now = utc_now()
    with get_db() as db:
        device = device_prefs.find_device(db, requested_device_id(request))
        if device is None:
            device = device_prefs.register_device(db, user_agent, now)
        else:
            device_prefs.touch_device(db, device, user_agent, now)
        try:
            device_prefs.apply_changes(db, device, changes)
        except device_prefs.PrefsError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error
        set_device_cookie(response, device.id)
        return DevicePrefsOut(device_id=device.id, prefs=device_prefs.device_prefs(db, device))


def device_out(device: Device, current_id: Optional[str]) -> DeviceOut:
    """
    Describe a device for the front

    Args:
        device (Device): device
        current_id (Optional[str]): caller's device id
    Returns:
        DeviceOut: description
    """
    return DeviceOut(
        id=device.id,
        label=device.label,
        user_agent=device.user_agent,
        created=iso_utc(device.created),
        last_seen=iso_utc(device.last_seen),
        current=device.id == current_id,
    )


@router.get("/device/prefs")
def get_prefs(request: Request, response: Response) -> DevicePrefsOut:
    """
    Answer the caller's preferences, registering the device on its first call

    Args:
        request (Request): incoming request
        response (Response): outgoing response (device cookie)
    Returns:
        DevicePrefsOut: device id and preferences
    """
    return prefs_out(request, response, {})


@router.patch("/device/prefs")
def patch_prefs(body: PrefChangesBody, request: Request, response: Response) -> DevicePrefsOut:
    """
    Store changed preferences of the caller's device (shared keys for every device)

    Args:
        body (PrefChangesBody): changes
        request (Request): incoming request
        response (Response): outgoing response (device cookie)
    Returns:
        DevicePrefsOut: device id and preferences after the change
    Raises:
        HTTPException: 422 on a refused key or value
    """
    return prefs_out(request, response, body.changes)


@router.get("/devices")
def list_devices(request: Request) -> DevicesOut:
    """
    List known devices, most recently seen first

    Args:
        request (Request): incoming request
    Returns:
        DevicesOut: devices and whether defaults are saved
    """
    current_id = requested_device_id(request)
    with get_db() as db:
        return DevicesOut(
            devices=[device_out(device, current_id) for device in device_prefs.list_devices(db)],
            has_default=device_prefs.has_default(db),
        )


@router.put("/devices/default")
def set_default(body: DefaultBody) -> DevicesOut:
    """
    Make a device's preferences the defaults of new devices

    Args:
        body (DefaultBody): device copied
    Returns:
        DevicesOut: has_default true (devices left empty)
    Raises:
        HTTPException: 404 unknown device
    """
    with get_db() as db:
        if not device_prefs.set_default_from(db, body.device_id):
            raise HTTPException(status_code=404, detail="Device not found.")
    return DevicesOut(devices=[], has_default=True)


@router.delete("/devices/default")
def clear_default() -> DevicesOut:
    """
    Let new devices start from the built-in defaults

    Returns:
        DevicesOut: has_default false (devices left empty)
    """
    with get_db() as db:
        device_prefs.clear_default(db)
    return DevicesOut(devices=[], has_default=False)


@router.patch("/devices/{device_id}", status_code=204)
def rename_device(device_id: str, body: LabelBody) -> Response:
    """
    Name a device

    Args:
        device_id (str): device id
        body (LabelBody): new name
    Returns:
        Response: 204
    Raises:
        HTTPException: 404 unknown device
    """
    with get_db() as db:
        if not device_prefs.rename_device(db, device_id, body.label):
            raise HTTPException(status_code=404, detail="Device not found.")
    return Response(status_code=204)


@router.delete("/devices/{device_id}", status_code=204)
def delete_device(device_id: str) -> Response:
    """
    Forget a device and its preferences (it registers again on its next visit)

    Args:
        device_id (str): device id
    Returns:
        Response: 204
    Raises:
        HTTPException: 404 unknown device
    """
    with get_db() as db:
        if not device_prefs.delete_device(db, device_id):
            raise HTTPException(status_code=404, detail="Device not found.")
    return Response(status_code=204)
