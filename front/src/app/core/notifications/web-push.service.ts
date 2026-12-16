import { inject, Injectable, signal } from '@angular/core';
import { NotificationsApi } from './notifications.api';

/** Push state of this device. */
export type WebPushState = 'unsupported' | 'needs-install' | 'denied' | 'off' | 'on';

/** Service worker that shows pushed messages (served from public/). */
const WORKER_URL = '/push-sw.js';
/** Base64 text comes in groups of this many characters. */
const BASE64_GROUP = 4;

/**
 * Tell whether the page runs as an installed app (Home Screen / standalone window).
 *
 * @returns True when standalone.
 */
export function isStandalone(): boolean {
  const iosStandalone = (navigator as Navigator & { standalone?: boolean }).standalone === true;
  return iosStandalone || window.matchMedia('(display-mode: standalone)').matches;
}

/**
 * Tell whether the device is an iPhone or iPad (iPadOS reports itself as a Mac with touch).
 *
 * @returns True on iOS / iPadOS.
 */
export function isIos(): boolean {
  const ua = navigator.userAgent;
  return /iPhone|iPad|iPod/.test(ua) || (ua.includes('Macintosh') && navigator.maxTouchPoints > 1);
}

/**
 * Decode a base64url VAPID key into the bytes PushManager expects.
 *
 * @param key - Base64url text, padding optional.
 * @returns Key bytes.
 */
export function decodeKey(key: string): Uint8Array<ArrayBuffer> {
  const base64 = key
    .replace(/-/g, '+')
    .replace(/_/g, '/')
    .padEnd(Math.ceil(key.length / BASE64_GROUP) * BASE64_GROUP, '=');
  const text = atob(base64);
  const bytes = new Uint8Array(text.length);
  for (let index = 0; index < text.length; index++) bytes[index] = text.charCodeAt(index);
  return bytes;
}

/** Web Push on this device: subscribe, unsubscribe, current state. */
@Injectable({ providedIn: 'root' })
export class WebPushService {
  private readonly api = inject(NotificationsApi);
  readonly state = signal<WebPushState>('unsupported');

  /**
   * Read the push state of this device.
   *
   * @returns Nothing.
   */
  async refresh(): Promise<void> {
    const supported =
      'serviceWorker' in navigator && 'PushManager' in window && 'Notification' in window;
    if (!supported) {
      this.state.set(isIos() && !isStandalone() ? 'needs-install' : 'unsupported');
      return;
    }
    if (Notification.permission === 'denied') {
      this.state.set('denied');
      return;
    }
    const subscription = await this.current();
    // Re-sent each time: the backend forgets devices the push service dropped.
    if (subscription) await this.api.pushSubscribe(subscription.toJSON());
    this.state.set(subscription ? 'on' : 'off');
  }

  /**
   * Ask permission, subscribe this device and send the subscription to the backend.
   * Must run from a tap: iOS refuses permission prompts without a user gesture.
   *
   * @returns Nothing.
   */
  async enable(): Promise<void> {
    const permission = await Notification.requestPermission();
    if (permission !== 'granted') {
      this.state.set(permission === 'denied' ? 'denied' : 'off');
      return;
    }
    const registration = await navigator.serviceWorker.register(WORKER_URL);
    await navigator.serviceWorker.ready;
    const key = await this.api.pushKey();
    const subscription = await registration.pushManager.subscribe({
      userVisibleOnly: true,
      applicationServerKey: decodeKey(key),
    });
    await this.api.pushSubscribe(subscription.toJSON());
    this.state.set('on');
  }

  /**
   * Unsubscribe this device and forget it in the backend.
   *
   * @returns Nothing.
   */
  async disable(): Promise<void> {
    const subscription = await this.current();
    if (subscription) {
      await this.api.pushUnsubscribe(subscription.endpoint);
      await subscription.unsubscribe();
    }
    this.state.set('off');
  }

  /**
   * Push subscription of this device, if any.
   *
   * @returns Subscription or null.
   */
  private async current(): Promise<PushSubscription | null> {
    const registration = await navigator.serviceWorker.getRegistration(WORKER_URL);
    return registration ? registration.pushManager.getSubscription() : null;
  }
}
