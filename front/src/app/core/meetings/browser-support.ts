/** Browser checks of the meeting audio sources. */

const MOBILE_AGENT = /Android|iPhone|iPad|iPod|Mobile/i;
const CHROMIUM_AGENT = /Chrome\/|Chromium\/|Edg\//;

/**
 * Name of the browser, for messages.
 *
 * @param agent - User agent.
 * @returns "Firefox", "Safari" or "this browser".
 */
export function browserName(agent: string = navigator.userAgent): string {
  if (agent.includes('Firefox/')) {
    return 'Firefox';
  }
  if (agent.includes('Safari/') && !CHROMIUM_AGENT.test(agent)) {
    return 'Safari';
  }
  return 'this browser';
}

/**
 * Why tab audio cannot be shared here. Only Chromium browsers share it; they are the ones knowing
 * the `suppressLocalAudioPlayback` constraint (Firefox and Safari ignore `audio: true` silently).
 *
 * @param agent - User agent.
 * @returns Reason, null when supported.
 */
export function tabAudioUnsupported(agent: string = navigator.userAgent): string | null {
  const devices = navigator.mediaDevices as MediaDevices | undefined;
  const constraints: Partial<Record<string, boolean>> = { ...devices?.getSupportedConstraints() };
  if (
    typeof devices?.getDisplayMedia === 'function' &&
    constraints['suppressLocalAudioPlayback'] === true &&
    !MOBILE_AGENT.test(agent)
  ) {
    return null;
  }
  return `Doesn't work on ${MOBILE_AGENT.test(agent) ? 'phones and tablets' : browserName(agent)}`;
}

/**
 * Why a second audio input (a loopback device carrying the computer audio) cannot be recorded.
 *
 * @param agent - User agent.
 * @returns Reason, null when supported.
 */
export function deviceAudioUnsupported(agent: string = navigator.userAgent): string | null {
  if (MOBILE_AGENT.test(agent)) {
    return "Doesn't work on phones and tablets";
  }
  const devices = navigator.mediaDevices as MediaDevices | undefined;
  if (typeof devices?.enumerateDevices !== 'function') {
    return `Doesn't work on ${browserName(agent)}`;
  }
  return null;
}
