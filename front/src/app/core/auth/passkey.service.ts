import { DOCUMENT } from '@angular/common';
import { inject, Injectable } from '@angular/core';
import type { AuthPasskey } from '@domain/contracts';
import { AuthApi } from './auth.api';
import {
  authenticationJson,
  awaitCredential,
  passkeysSupported,
  registrationJson,
  toCreationOptions,
  toRequestOptions,
} from './webauthn';

/** Passkey ceremonies: backend options, browser prompt, backend check. */
@Injectable({ providedIn: 'root' })
export class PasskeyService {
  private readonly api = inject(AuthApi);
  private readonly window = inject(DOCUMENT).defaultView;

  /** This page can use passkeys (HTTPS or localhost, WebAuthn-capable browser). */
  readonly supported = passkeysSupported(this.window);

  /**
   * Create a passkey on this device and store it.
   *
   * @param name - Label shown in settings.
   * @returns Stored passkey.
   */
  async register(name: string): Promise<AuthPasskey> {
    const { challenge_id, options } = await this.api.passkeyRegisterOptions();
    const credential = await awaitCredential(
      navigator.credentials.create({ publicKey: toCreationOptions(options) }),
    );
    return this.api.passkeyRegister(challenge_id, name, registrationJson(credential));
  }

  /**
   * Sign in with a passkey of this device (the backend sets the session cookie).
   *
   * @returns Nothing.
   */
  async login(): Promise<void> {
    const { challenge_id, options } = await this.api.passkeyLoginOptions();
    const credential = await awaitCredential(
      navigator.credentials.get({ publicKey: toRequestOptions(options) }),
    );
    await this.api.passkeyLogin(challenge_id, authenticationJson(credential));
  }
}
