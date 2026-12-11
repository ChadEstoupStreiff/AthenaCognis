/** One browser with its own look and layout preferences (`GET /devices`). */
export interface DeviceInfo {
  readonly id: string;
  /** Name given in the settings, empty when none. */
  readonly label: string;
  readonly user_agent: string;
  readonly created: string;
  readonly last_seen: string;
  /** The device making the request. */
  readonly current: boolean;
}

/** Known devices and whether new devices start from saved defaults. */
export interface DeviceList {
  readonly devices: readonly DeviceInfo[];
  readonly has_default: boolean;
}
