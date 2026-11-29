// Whether this browser has been shown how to play SideQuest. Once it has,
// the sheet only comes back when the help button asks for it.
const SEEN_KEY = "sidequest-how-to-play-seen"

export function helpSeen() {
  try {
    return localStorage.getItem(SEEN_KEY) !== null
  } catch {
    // Storage is blocked: show it, rather than never explain the game.
    return false
  }
}

export function markHelpSeen() {
  try {
    localStorage.setItem(SEEN_KEY, "1")
  } catch {
    // Nothing to remember it in; it will show again next visit.
  }
}
