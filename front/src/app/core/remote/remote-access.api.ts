import { inject, Injectable } from '@angular/core';
import type { RemoteAccessEnable, RemoteAccessStatus } from '@domain/contracts';
import { ApiClient, backendUrl } from '../api/api-client';

/** Tailscale remote access backend (Settings). */
@Injectable({ providedIn: 'root' })
export class RemoteAccessApi {
  private readonly api = inject(ApiClient);

  /**
   * Current state (the backend installs the proxy once the device runs).
   *
   * @returns State.
   */
  status(): Promise<RemoteAccessStatus> {
    return this.api.get<RemoteAccessStatus>(backendUrl('/remote-access/status'), {
      silent: true,
    });
  }

  /**
   * Join the tailnet.
   *
   * @param body - Device name and optional auth key.
   * @returns State after the change.
   */
  enable(body: RemoteAccessEnable): Promise<RemoteAccessStatus> {
    return this.api.post<RemoteAccessStatus>(backendUrl('/remote-access/enable'), body, {
      silent: true,
    });
  }

  /**
   * Leave the tailnet, keeping the sign-in.
   *
   * @returns State after the change.
   */
  disable(): Promise<RemoteAccessStatus> {
    return this.api.post<RemoteAccessStatus>(backendUrl('/remote-access/disable'), undefined, {
      silent: true,
    });
  }

  /**
   * Remove this device from the tailnet.
   *
   * @returns State after the change.
   */
  logout(): Promise<RemoteAccessStatus> {
    return this.api.post<RemoteAccessStatus>(backendUrl('/remote-access/logout'), undefined, {
      silent: true,
    });
  }
}
