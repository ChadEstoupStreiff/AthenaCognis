/** App password state of the caller (`GET /auth/status`). */
export interface AuthStatus {
  /** A password protects the app. */
  readonly enabled: boolean;
  /** The caller may use the API (always true while no password is set). */
  readonly authenticated: boolean;
  readonly min_password_length: number;
  /** Registered passkeys: the sign-in screen offers them when above zero. */
  readonly passkeys: number;
}

/** One signed-in device (`GET /auth/sessions`); moments are ISO 8601 UTC. */
export interface AuthSession {
  readonly id: string;
  readonly created: string;
  readonly last_seen: string;
  readonly expires: string;
  readonly user_agent: string;
  readonly ip_address: string;
  /** The device making the request. */
  readonly current: boolean;
}

/** Devices signed out by a password change or "sign out other devices". */
export interface SignedOutCount {
  readonly signed_out: number;
}

/** Registered passkey (`GET /auth/passkeys`); moments are ISO 8601 UTC. */
export interface AuthPasskey {
  readonly id: string;
  readonly name: string;
  readonly created: string;
  readonly last_used: string | null;
}

/** Credential descriptor in WebAuthn JSON (base64url id). */
export interface CredentialDescriptorJson {
  readonly id: string;
  readonly type: 'public-key';
  readonly transports?: readonly string[];
}

/** `PublicKeyCredentialCreationOptionsJSON` sent by the backend. */
export interface CreationOptionsJson {
  readonly rp: { readonly id?: string; readonly name: string };
  readonly user: { readonly id: string; readonly name: string; readonly displayName: string };
  readonly challenge: string;
  readonly pubKeyCredParams: readonly { readonly type: 'public-key'; readonly alg: number }[];
  readonly timeout?: number;
  readonly excludeCredentials?: readonly CredentialDescriptorJson[];
  readonly authenticatorSelection?: AuthenticatorSelectionCriteria;
  readonly attestation?: AttestationConveyancePreference;
}

/** `PublicKeyCredentialRequestOptionsJSON` sent by the backend. */
export interface RequestOptionsJson {
  readonly challenge: string;
  readonly timeout?: number;
  readonly rpId?: string;
  readonly allowCredentials?: readonly CredentialDescriptorJson[];
  readonly userVerification?: UserVerificationRequirement;
}

/** Options of a passkey ceremony with the id of its server-side challenge. */
export interface PasskeyChallenge<Options> {
  readonly challenge_id: string;
  readonly options: Options;
}
