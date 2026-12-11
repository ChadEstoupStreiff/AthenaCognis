import { inject, Injectable } from '@angular/core';
import type { DeviceList } from '@domain/contracts';
import { ApiClient, backendUrl } from '../api/api-client';

/** Devices backend: list, rename, forget, defaults of new devices. */
@Injectable({ providedIn: 'root' })
export class DevicesApi {
  private readonly api = inject(ApiClient);

  /**
   * Known devices, most recently seen first.
   *
   * @returns Devices and whether defaults are saved.
   */
  list(): Promise<DeviceList> {
    return this.api.get<DeviceList>(backendUrl('/devices'));
  }

  /**
   * Name a device.
   *
   * @param id - Device id.
   * @param label - New name (blank = none).
   * @returns Nothing.
   */
  async rename(id: string, label: string): Promise<void> {
    await this.api.patch<unknown>(backendUrl(`/devices/${encodeURIComponent(id)}`), { label });
  }

  /**
   * Forget a device and its preferences.
   *
   * @param id - Device id.
   * @returns Nothing.
   */
  async remove(id: string): Promise<void> {
    await this.api.delete<unknown>(backendUrl(`/devices/${encodeURIComponent(id)}`));
  }

  /**
   * Make a device's preferences the defaults of new devices.
   *
   * @param id - Device copied.
   * @returns Nothing.
   */
  async setDefault(id: string): Promise<void> {
    await this.api.put<unknown>(backendUrl('/devices/default'), { device_id: id });
  }

  /**
   * Let new devices start from the built-in defaults.
   *
   * @returns Nothing.
   */
  async clearDefault(): Promise<void> {
    await this.api.delete<unknown>(backendUrl('/devices/default'));
  }
}
