/** Tailscale remote access state (`GET /remote-access/status`). */
export interface RemoteAccessStatus {
  /** Whether the tailscale container answers. */
  readonly available: boolean;
  /** Whether the device wants to be on the tailnet (off by default). */
  readonly enabled: boolean;
  /** tailscaled backend state: NeedsLogin, NeedsMachineAuth, Stopped, Starting, Running. */
  readonly state: string;
  /** Device name in the tailnet. */
  readonly hostname: string;
  /** Address to open on other devices, empty until running. */
  readonly url: string;
  /** Tailscale sign-in page, set while a login is pending. */
  readonly login_url: string;
  /** Tailnet name, empty until running. */
  readonly tailnet: string;
  /** Whether HTTPS certificates are on (else served over plain HTTP). */
  readonly https: boolean;
  /** What the user must do, empty when nothing. */
  readonly reason: string;
  /** Tailnet IP addresses of the device. */
  readonly addresses: readonly string[];
}

/** Body of `POST /remote-access/enable`. */
export interface RemoteAccessEnable {
  readonly hostname: string;
  /** Pre-authorized key; empty = browser sign-in. */
  readonly auth_key: string;
}
