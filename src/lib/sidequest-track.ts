// What players do in SideQuest, sent to PostHog (the site's analytics,
// loaded by components/posthog.astro). Counts and outcomes only: never what
// a player typed.

type Properties = Record<string, string | number | boolean | null>

declare global {
  interface Window {
    posthog?: { capture: (event: string, properties?: Properties) => void }
  }
}

export function track(event: string, properties?: Properties) {
  try {
    window.posthog?.capture(`sidequest_${event}`, properties)
  } catch {
    // Analytics must never get in the way of the game.
  }
}
