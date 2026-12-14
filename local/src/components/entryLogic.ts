// Whether a link into the app (/#/chat and the rest) belongs on the landing page instead. api.ts falls back to the shared guest when nothing says who someone is, so without this a browser whose
// data was cleared walked straight in as a guest. Someone gets past it by being signed in, by having chosen the guest sandbox (or an account) in this browser, or by being the embedded widget.
export function needsFrontDoor(signedIn: boolean, storedPrincipal: string | null, embedded: boolean): boolean {
  return !signedIn && !embedded && !storedPrincipal;
}
