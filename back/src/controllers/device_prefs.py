"""Per-device look and layout preferences, defaults of new devices and shared ones."""

import json
import logging
import re
from datetime import datetime
from typing import Dict, List, Mapping, Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from db.models import Device, UiPrefSet

# Front storage keys a device may store (theme, appearance, widths, view modes...).
KEY_PATTERN = re.compile(r"^(athena|ac|meetings)\.[A-Za-z0-9._-]{1,96}$")
# Keys every device shares (search history) instead of keeping its own.
SHARED_PREFIX = "ac.search-history."
MAX_VALUE_CHARS = 8192
MAX_KEYS = 256
MAX_LABEL_CHARS = 128
MAX_USER_AGENT_CHARS = 512
DEFAULT_SCOPE = "default"
SHARED_SCOPE = "shared"

Prefs = Dict[str, str]
# Key → new value, None removes the key.
PrefChanges = Mapping[str, Optional[str]]

logger = logging.getLogger(__name__)


class PrefsError(ValueError):
    """A preference key or value cannot be stored."""


def validate_changes(changes: PrefChanges) -> None:
    """
    Check that every changed key is allowed and every value small enough

    Args:
        changes (PrefChanges): key → new value (None removes)
    Raises:
        PrefsError: on an unknown key or an oversized value
    """
    for key, value in changes.items():
        if not KEY_PATTERN.match(key):
            raise PrefsError(f"Preference key {key!r} is not allowed.")
        if value is not None and len(value) > MAX_VALUE_CHARS:
            raise PrefsError(f"Preference {key} is longer than {MAX_VALUE_CHARS} chars.")


def decode_prefs(text: Optional[str]) -> Prefs:
    """
    Read a stored JSON object of preferences (corrupt text gives no preference)

    Args:
        text (Optional[str]): stored JSON
    Returns:
        Prefs: key → value, string values only
    """
    try:
        data = json.loads(text or "{}")
    except json.JSONDecodeError:
        logger.warning("Corrupt stored preferences ignored.")
        return {}
    if not isinstance(data, dict):
        return {}
    return {key: value for key, value in data.items() if isinstance(value, str)}


def merged(prefs: Prefs, changes: PrefChanges) -> Prefs:
    """
    Apply changes to preferences

    Args:
        prefs (Prefs): current preferences
        changes (PrefChanges): key → new value (None removes)
    Returns:
        Prefs: new preferences
    Raises:
        PrefsError: when the result holds more than MAX_KEYS keys
    """
    result = dict(prefs)
    for key, value in changes.items():
        if value is None:
            result.pop(key, None)
        else:
            result[key] = value
    if len(result) > MAX_KEYS:
        raise PrefsError(f"More than {MAX_KEYS} preferences.")
    return result


def _pref_set(db: Session, scope: str) -> UiPrefSet:
    """
    Load a preference set, created empty when missing

    Args:
        db (Session): database session
        scope (str): DEFAULT_SCOPE or SHARED_SCOPE
    Returns:
        UiPrefSet: row (added to the session when new)
    """
    row = db.get(UiPrefSet, scope)
    if row is None:
        row = UiPrefSet(scope=scope, prefs="{}")
        db.add(row)
    return row


def find_device(db: Session, device_id: Optional[str]) -> Optional[Device]:
    """
    Load a device by id

    Args:
        db (Session): database session
        device_id (Optional[str]): id from the cookie or header
    Returns:
        Optional[Device]: device, None when unknown or no id
    """
    return db.get(Device, device_id) if device_id else None


def register_device(db: Session, user_agent: str, now: datetime) -> Device:
    """
    Store a new device, starting with the defaults of new devices

    Args:
        db (Session): database session
        user_agent (str): browser User-Agent
        now (datetime): naive UTC now
    Returns:
        Device: new device (committed)
    """
    defaults = db.get(UiPrefSet, DEFAULT_SCOPE)
    device = Device(
        user_agent=user_agent[:MAX_USER_AGENT_CHARS],
        created=now,
        last_seen=now,
        prefs=defaults.prefs if defaults is not None else "{}",
    )
    db.add(device)
    db.commit()
    return device


def touch_device(db: Session, device: Device, user_agent: str, now: datetime) -> None:
    """
    Record a visit of a device (last seen, current browser version)

    Args:
        db (Session): database session
        device (Device): device
        user_agent (str): browser User-Agent
        now (datetime): naive UTC now
    """
    device.last_seen = now
    device.user_agent = user_agent[:MAX_USER_AGENT_CHARS]
    db.commit()


def own_prefs(device: Device) -> Prefs:
    """
    Preferences stored for a device alone (shared keys left out)

    Args:
        device (Device): device
    Returns:
        Prefs: key → value
    """
    return {
        key: value
        for key, value in decode_prefs(device.prefs).items()
        if not key.startswith(SHARED_PREFIX)
    }


def device_prefs(db: Session, device: Device) -> Prefs:
    """
    Preferences a device reads: its own, plus the shared ones

    Args:
        db (Session): database session
        device (Device): device
    Returns:
        Prefs: key → value
    """
    shared = db.get(UiPrefSet, SHARED_SCOPE)
    own = own_prefs(device)
    return {**own, **decode_prefs(shared.prefs if shared is not None else None)}


def apply_changes(db: Session, device: Device, changes: PrefChanges) -> None:
    """
    Store changed preferences: shared keys for every device, the others for this one

    Args:
        db (Session): database session
        device (Device): device
        changes (PrefChanges): key → new value (None removes)
    Raises:
        PrefsError: on an unknown key, an oversized value or too many keys
    """
    validate_changes(changes)
    shared_changes = {k: v for k, v in changes.items() if k.startswith(SHARED_PREFIX)}
    own_changes = {k: v for k, v in changes.items() if not k.startswith(SHARED_PREFIX)}
    if own_changes:
        device.prefs = json.dumps(merged(decode_prefs(device.prefs), own_changes))
    if shared_changes:
        shared = _pref_set(db, SHARED_SCOPE)
        shared.prefs = json.dumps(merged(decode_prefs(shared.prefs), shared_changes))
    db.commit()


def list_devices(db: Session) -> List[Device]:
    """
    List every device, most recently seen first

    Args:
        db (Session): database session
    Returns:
        List[Device]: devices
    """
    return list(db.scalars(select(Device).order_by(Device.last_seen.desc())))


def rename_device(db: Session, device_id: str, label: str) -> bool:
    """
    Name a device

    Args:
        db (Session): database session
        device_id (str): device id
        label (str): new name (blank = none, cut to MAX_LABEL_CHARS)
    Returns:
        bool: False when the device does not exist
    """
    device = db.get(Device, device_id)
    if device is None:
        return False
    device.label = label.strip()[:MAX_LABEL_CHARS]
    db.commit()
    return True


def delete_device(db: Session, device_id: str) -> bool:
    """
    Forget a device and its preferences

    Args:
        db (Session): database session
        device_id (str): device id
    Returns:
        bool: False when the device does not exist
    """
    device = db.get(Device, device_id)
    if device is None:
        return False
    db.delete(device)
    db.commit()
    return True


def has_default(db: Session) -> bool:
    """
    Tell whether new devices start from saved defaults

    Args:
        db (Session): database session
    Returns:
        bool: True when defaults hold at least one preference
    """
    defaults = db.get(UiPrefSet, DEFAULT_SCOPE)
    return defaults is not None and bool(decode_prefs(defaults.prefs))


def set_default_from(db: Session, device_id: str) -> bool:
    """
    Make a device's own preferences the defaults of new devices

    Args:
        db (Session): database session
        device_id (str): device copied
    Returns:
        bool: False when the device does not exist
    """
    device = db.get(Device, device_id)
    if device is None:
        return False
    _pref_set(db, DEFAULT_SCOPE).prefs = json.dumps(own_prefs(device))
    db.commit()
    return True


def clear_default(db: Session) -> None:
    """
    Let new devices start from the built-in defaults again

    Args:
        db (Session): database session
    """
    _pref_set(db, DEFAULT_SCOPE).prefs = "{}"
    db.commit()
