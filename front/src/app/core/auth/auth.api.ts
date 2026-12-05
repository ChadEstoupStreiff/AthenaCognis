import { inject, Injectable } from '@angular/core';
import type {
  AuthPasskey,
  AuthSession,
  AuthStatus,
  CreationOptionsJson,
  PasskeyChallenge,
  RequestOptionsJson,
  SignedOutCount,
} from '@domain/contracts';
import { ApiClient, backendUrl } from '../api/api-client';
import type { CredentialJson } from './webauthn';

/** App password backend: sign in and out, password, signed-in devices. */
@Injectable({ providedIn: 'root' })
export class AuthApi {
  private readonly api = inject(ApiClient);

  /**
   * Whether a password is set and the caller signed in.
   *
   * @returns Status.
   */
  status(): Promise<AuthStatus> {
    return this.api.get<AuthStatus>(backendUrl('/auth/status'), { silent: true });
  }

  /**
   * Sign in (the backend sets the session cookie).
   *
   * @param password - App password.
   * @returns Nothing.
   */
  async login(password: string): Promise<void> {
    await this.api.post<unknown>(backendUrl('/auth/login'), { password }, { silent: true });
  }

  /**
   * Sign this device out.
   *
   * @returns Nothing.
   */
  async logout(): Promise<void> {
    await this.api.post<unknown>(backendUrl('/auth/logout'));
  }

  /**
   * Set the app password; this device stays signed in.
   *
   * @param password - New password.
   * @param confirmation - Same password typed again.
   * @returns Nothing.
   */
  async enable(password: string, confirmation: string): Promise<void> {
    await this.api.post<unknown>(
      backendUrl('/auth/enable'),
      { password, confirmation },
      { silent: true },
    );
  }

  /**
   * Remove the app password and sign every device out.
   *
   * @param password - Current password.
   * @returns Nothing.
   */
  async disable(password: string): Promise<void> {
    await this.api.post<unknown>(backendUrl('/auth/disable'), { password }, { silent: true });
  }

  /**
   * Replace the app password; other devices are signed out.
   *
   * @param oldPassword - Current password.
   * @param newPassword - New password.
   * @param confirmation - New password typed again.
   * @returns Devices signed out.
   */
  changePassword(
    oldPassword: string,
    newPassword: string,
    confirmation: string,
  ): Promise<SignedOutCount> {
    return this.api.post<SignedOutCount>(
      backendUrl('/auth/password'),
      { old_password: oldPassword, new_password: newPassword, confirmation },
      { silent: true },
    );
  }

  /**
   * Signed-in devices, most recently active first.
   *
   * @returns Sessions.
   */
  sessions(): Promise<AuthSession[]> {
    return this.api.get<AuthSession[]>(backendUrl('/auth/sessions'));
  }

  /**
   * Sign one device out.
   *
   * @param id - Session id.
   * @returns Nothing.
   */
  async revoke(id: string): Promise<void> {
    await this.api.delete<unknown>(backendUrl(`/auth/sessions/${encodeURIComponent(id)}`));
  }

  /**
   * Sign every other device out.
   *
   * @returns Devices signed out.
   */
  revokeOthers(): Promise<SignedOutCount> {
    return this.api.delete<SignedOutCount>(backendUrl('/auth/sessions'));
  }

  /**
   * Start registering a passkey.
   *
   * @returns Challenge id and creation options.
   */
  passkeyRegisterOptions(): Promise<PasskeyChallenge<CreationOptionsJson>> {
    return this.api.post<PasskeyChallenge<CreationOptionsJson>>(
      backendUrl('/auth/passkeys/register/options'),
      undefined,
      { silent: true },
    );
  }

  /**
   * Store a passkey created by the browser.
   *
   * @param challengeId - Id from the options.
   * @param name - Label shown in settings.
   * @param credential - Browser answer.
   * @returns Stored passkey.
   */
  passkeyRegister(
    challengeId: string,
    name: string,
    credential: CredentialJson,
  ): Promise<AuthPasskey> {
    return this.api.post<AuthPasskey>(
      backendUrl('/auth/passkeys/register/verify'),
      { challenge_id: challengeId, name, credential },
      { silent: true },
    );
  }

  /**
   * Start signing in with a passkey.
   *
   * @returns Challenge id and request options.
   */
  passkeyLoginOptions(): Promise<PasskeyChallenge<RequestOptionsJson>> {
    return this.api.post<PasskeyChallenge<RequestOptionsJson>>(
      backendUrl('/auth/passkeys/login/options'),
      undefined,
      { silent: true },
    );
  }

  /**
   * Sign in with the browser's passkey answer (the backend sets the session cookie).
   *
   * @param challengeId - Id from the options.
   * @param credential - Browser answer.
   * @returns Nothing.
   */
  async passkeyLogin(challengeId: string, credential: CredentialJson): Promise<void> {
    await this.api.post<unknown>(
      backendUrl('/auth/passkeys/login/verify'),
      { challenge_id: challengeId, credential },
      { silent: true },
    );
  }

  /**
   * Registered passkeys, newest first.
   *
   * @returns Passkeys.
   */
  passkeys(): Promise<AuthPasskey[]> {
    return this.api.get<AuthPasskey[]>(backendUrl('/auth/passkeys'));
  }

  /**
   * Forget a passkey.
   *
   * @param id - Credential id.
   * @returns Nothing.
   */
  async deletePasskey(id: string): Promise<void> {
    await this.api.delete<unknown>(backendUrl(`/auth/passkeys/${encodeURIComponent(id)}`));
  }
}
