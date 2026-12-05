import type {
  CreationOptionsJson,
  CredentialDescriptorJson,
  RequestOptionsJson,
} from '@domain/contracts';

/** base64 works on 4-character groups (padded with `=`). */
const BASE64_GROUP = 4;

/** Browser answer in WebAuthn JSON, as the backend expects it. */
export type CredentialJson = Readonly<Record<string, unknown>>;

/**
 * Encode bytes as base64url without padding.
 *
 * @param buffer - Bytes.
 * @returns base64url text.
 */
export function toBase64Url(buffer: ArrayBuffer): string {
  let binary = '';
  for (const byte of new Uint8Array(buffer)) {
    binary += String.fromCharCode(byte);
  }
  return btoa(binary).replace(/\+/g, '-').replace(/\//g, '_').replace(/=+$/, '');
}

/**
 * Decode base64url (padding optional).
 *
 * @param text - base64url text.
 * @returns Bytes.
 */
export function fromBase64Url(text: string): ArrayBuffer {
  const base64 = text.replace(/-/g, '+').replace(/_/g, '/');
  const binary = atob(base64.padEnd(Math.ceil(base64.length / BASE64_GROUP) * BASE64_GROUP, '='));
  const bytes = new Uint8Array(binary.length);
  for (let index = 0; index < binary.length; index++) {
    bytes[index] = binary.charCodeAt(index);
  }
  return bytes.buffer;
}

/**
 * Decode credential descriptors.
 *
 * @param descriptors - JSON descriptors.
 * @returns Browser descriptors.
 */
function toDescriptors(
  descriptors: readonly CredentialDescriptorJson[] | undefined,
): PublicKeyCredentialDescriptor[] {
  return (descriptors ?? []).map((descriptor) => ({
    id: fromBase64Url(descriptor.id),
    type: descriptor.type,
    transports: descriptor.transports as AuthenticatorTransport[] | undefined,
  }));
}

/**
 * Turn backend creation options into `navigator.credentials.create` options.
 *
 * @param json - Creation options JSON.
 * @returns Browser options.
 */
export function toCreationOptions(json: CreationOptionsJson): PublicKeyCredentialCreationOptions {
  return {
    rp: json.rp,
    user: { ...json.user, id: fromBase64Url(json.user.id) },
    challenge: fromBase64Url(json.challenge),
    pubKeyCredParams: [...json.pubKeyCredParams],
    timeout: json.timeout,
    excludeCredentials: toDescriptors(json.excludeCredentials),
    authenticatorSelection: json.authenticatorSelection,
    attestation: json.attestation,
  };
}

/**
 * Turn backend request options into `navigator.credentials.get` options.
 *
 * @param json - Request options JSON.
 * @returns Browser options.
 */
export function toRequestOptions(json: RequestOptionsJson): PublicKeyCredentialRequestOptions {
  return {
    challenge: fromBase64Url(json.challenge),
    timeout: json.timeout,
    rpId: json.rpId,
    allowCredentials: toDescriptors(json.allowCredentials),
    userVerification: json.userVerification,
  };
}

/**
 * Whether this page can use passkeys (secure context with WebAuthn).
 *
 * @param scope - Window to check.
 * @returns True when HTTPS (or localhost) and the browser supports WebAuthn.
 */
export function passkeysSupported(scope: Window | null): boolean {
  return scope !== null && scope.isSecureContext && 'PublicKeyCredential' in scope;
}

/**
 * Encode a new credential for the backend.
 *
 * @param credential - Credential returned by `create`.
 * @returns Credential JSON.
 */
export function registrationJson(credential: PublicKeyCredential): CredentialJson {
  const response = credential.response as AuthenticatorAttestationResponse;
  return {
    id: credential.id,
    rawId: toBase64Url(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: toBase64Url(response.clientDataJSON),
      attestationObject: toBase64Url(response.attestationObject),
      transports: response.getTransports(),
    },
    clientExtensionResults: {},
  };
}

/**
 * Encode a sign-in assertion for the backend.
 *
 * @param credential - Credential returned by `get`.
 * @returns Credential JSON.
 */
export function authenticationJson(credential: PublicKeyCredential): CredentialJson {
  const response = credential.response as AuthenticatorAssertionResponse;
  return {
    id: credential.id,
    rawId: toBase64Url(credential.rawId),
    type: credential.type,
    response: {
      clientDataJSON: toBase64Url(response.clientDataJSON),
      authenticatorData: toBase64Url(response.authenticatorData),
      signature: toBase64Url(response.signature),
      userHandle: response.userHandle === null ? null : toBase64Url(response.userHandle),
    },
    clientExtensionResults: {},
  };
}

/**
 * Ask the browser for a credential, failing clearly when the user cancels.
 *
 * @param request - Pending `create` or `get` call.
 * @returns Credential.
 * @throws Error - When cancelled or nothing came back.
 */
export async function awaitCredential(
  request: Promise<Credential | null>,
): Promise<PublicKeyCredential> {
  let credential: Credential | null;
  try {
    credential = await request;
  } catch (error: unknown) {
    const cancelled = error instanceof DOMException && error.name === 'NotAllowedError';
    throw new Error(cancelled ? 'Passkey request cancelled.' : 'The browser refused the passkey.', {
      cause: error,
    });
  }
  if (!(credential instanceof PublicKeyCredential)) {
    throw new Error('The browser returned no passkey.');
  }
  return credential;
}
