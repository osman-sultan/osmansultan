import { useEffect, useMemo, useState } from "react"

import { Badge } from "@/components/ui/badge"
import { Button } from "@/components/ui/button"
import { cn } from "@/lib/utils"

/** A puzzle and its history (backend/src/resume_api/game/library.py). */
type Puzzle = {
  id: number
  story: string
  explanation: string
  clues: string[]
  retired: boolean
  source: string
  days: string[]
  plays: number
  solved: number
  mean_score: number | null
}
/** One day ahead on the calendar (library.Upcoming). */
type Upcoming = {
  day: string
  puzzle_id: number | null
  story: string | null
  // Fixed for that day, or only what the day would pick if nothing changes.
  scheduled: boolean
}
type Library = { puzzles: Puzzle[]; ahead: Upcoming[] }
type Draft = Pick<Puzzle, "story" | "explanation" | "retired"> & {
  // One clue per line while it is being typed.
  clues: string
}
type Notice = { kind: "ok" | "error"; text: string }
type Sort = "number" | "hardest" | "most played" | "upcoming"

const MAX_CLUES = 6
const BLANK: Draft = { story: "", explanation: "", clues: "", retired: false }

/** Today by the game's clock (backend: puzzles.CLOCK), as yyyy-mm-dd. */
const today = () =>
  new Intl.DateTimeFormat("en-CA", { timeZone: "America/Toronto" }).format(
    new Date()
  )

const field =
  "w-full rounded-md border border-foreground/30 bg-transparent px-2.5 py-1.5 outline-none focus-visible:border-ring focus-visible:ring-2 focus-visible:ring-ring/30 dark:bg-input/30"

class SignedOutError extends Error {}

/** Call the API with the session cookie; throws with the API's message. */
async function request(api: string, path: string, init?: RequestInit) {
  let response: Response
  try {
    response = await fetch(`${api}/game/admin${path}`, {
      ...init,
      credentials: "include",
      headers: init?.body ? { "Content-Type": "application/json" } : undefined,
    })
  } catch {
    throw new Error("could not reach the api.")
  }
  if (response.status === 401) throw new SignedOutError("signed out.")
  if (!response.ok) {
    const body = await response.json().catch(() => null)
    const detail = typeof body?.detail === "string" ? body.detail : null
    throw new Error(detail ?? `the api answered ${response.status}.`)
  }
  return response
}

const DAYS_AHEAD = 14

async function fetchLibrary(api: string): Promise<Library> {
  const [puzzles, ahead] = await Promise.all([
    request(api, "/puzzles").then((r) => r.json() as Promise<Puzzle[]>),
    request(api, `/calendar?days=${DAYS_AHEAD}`).then(
      (r) => r.json() as Promise<Upcoming[]>
    ),
  ])
  return { puzzles, ahead }
}

const weekday = new Intl.DateTimeFormat(undefined, {
  weekday: "short",
  month: "short",
  day: "numeric",
  timeZone: "UTC",
})

const linesOf = (text: string) =>
  text
    .split("\n")
    .map((line) => line.trim())
    .filter(Boolean)

/** SideQuest's library: every puzzle, how it plays, and when it runs.
    Shows nothing when signed out; the resume section above has the sign-in. */
export function QuestAdmin({ api }: { api: string }) {
  const [library, setLibrary] = useState<Library | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [sort, setSort] = useState<Sort>("number")
  const [search, setSearch] = useState("")
  // The puzzle being edited: its id, "new", or none.
  const [open, setOpen] = useState<number | "new" | null>(null)
  const [draft, setDraft] = useState<Draft>(BLANK)
  const [day, setDay] = useState("")
  const [busy, setBusy] = useState(false)

  useEffect(() => {
    fetchLibrary(api).then(setLibrary, (e: Error) => {
      if (!(e instanceof SignedOutError))
        setNotice({ kind: "error", text: e.message })
    })
  }, [api])

  const now = today()
  const puzzles = library?.puzzles ?? null
  const ahead = library?.ahead ?? []
  const shown = useMemo(() => {
    const words = search.trim().toLowerCase()
    const list = (puzzles ?? []).filter(
      (puzzle) =>
        !words ||
        `${puzzle.id} ${puzzle.story} ${puzzle.explanation}`
          .toLowerCase()
          .includes(words)
    )
    const next = (puzzle: Puzzle) => puzzle.days.find((d) => d >= now) ?? "9999"
    if (sort === "hardest")
      list.sort((a, b) => (b.mean_score ?? -1) - (a.mean_score ?? -1))
    else if (sort === "most played") list.sort((a, b) => b.plays - a.plays)
    else if (sort === "upcoming")
      list.sort((a, b) => next(a).localeCompare(next(b)) || a.id - b.id)
    return list
  }, [puzzles, search, sort, now])

  if (puzzles === null) {
    return notice ? (
      <p role="alert" className="text-destructive">
        {notice.text}
      </p>
    ) : null
  }

  const run = async (action: () => Promise<string>) => {
    setBusy(true)
    setNotice(null)
    try {
      const text = await action()
      setLibrary(await fetchLibrary(api))
      setNotice({ kind: "ok", text })
    } catch (e) {
      if (e instanceof SignedOutError) setLibrary(null)
      else setNotice({ kind: "error", text: (e as Error).message })
    } finally {
      setBusy(false)
    }
  }

  const edit = (puzzle: Puzzle | "new") => {
    setNotice(null)
    setDay("")
    if (puzzle === "new") {
      setOpen("new")
      setDraft(BLANK)
    } else if (open === puzzle.id) {
      setOpen(null)
    } else {
      setOpen(puzzle.id)
      setDraft({
        story: puzzle.story,
        explanation: puzzle.explanation,
        clues: puzzle.clues.join("\n"),
        retired: puzzle.retired,
      })
    }
  }

  const clues = linesOf(draft.clues)
  const whole =
    draft.story.trim() &&
    draft.explanation.trim() &&
    clues.length >= 1 &&
    clues.length <= MAX_CLUES

  const save = () =>
    run(async () => {
      const body = JSON.stringify({
        story: draft.story.trim(),
        explanation: draft.explanation.trim(),
        clues,
        retired: draft.retired,
      })
      if (open === "new") {
        const made = await request(api, "/puzzles", { method: "POST", body })
        const { id } = (await made.json()) as { id: number }
        setOpen(id)
        return `added as puzzle ${id}.`
      }
      await request(api, `/puzzles/${open}`, { method: "PUT", body })
      return `saved puzzle ${open}.`
    })

  const schedule = (id: number, on: string = day) =>
    run(async () => {
      await request(api, `/schedule/${on}`, {
        method: "PUT",
        body: JSON.stringify({ puzzle_id: id }),
      })
      return `puzzle ${id} will run on ${on}.`
    })

  // The first day ahead that has nothing fixed for it yet.
  const nextFree = ahead.find((slot) => slot.day > now && !slot.scheduled)?.day

  // Move a puzzle one day earlier or later: the two days trade puzzles, and
  // both become fixed.
  const trade = (from: Upcoming, to: Upcoming) =>
    run(async () => {
      if (from.puzzle_id === null || to.puzzle_id === null)
        throw new Error("there is no puzzle on one of those days.")
      const put = (on: string, id: number) =>
        request(api, `/schedule/${on}`, {
          method: "PUT",
          body: JSON.stringify({ puzzle_id: id }),
        })
      await put(to.day, from.puzzle_id)
      await put(from.day, to.puzzle_id)
      return `puzzle ${from.puzzle_id} now runs on ${to.day}, and puzzle ${to.puzzle_id} on ${from.day}.`
    })

  const unschedule = (date: string) =>
    run(async () => {
      await request(api, `/schedule/${date}`, { method: "DELETE" })
      return `cleared ${date}.`
    })

  const todays = puzzles.find((puzzle) => puzzle.days.includes(now))

  const editor = (puzzle: Puzzle | null) => (
    <div className="flex flex-col gap-3 border-l-2 border-link py-1 pl-4">
      <label className="flex flex-col gap-1">
        <span className="font-mono text-xs text-muted-foreground">
          story (end it with the question to answer)
        </span>
        <textarea
          rows={3}
          value={draft.story}
          onChange={(event) =>
            setDraft({ ...draft, story: event.target.value })
          }
          className={field}
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="font-mono text-xs text-muted-foreground">
          explanation (shown once solved)
        </span>
        <textarea
          rows={3}
          value={draft.explanation}
          onChange={(event) =>
            setDraft({ ...draft, explanation: event.target.value })
          }
          className={field}
        />
      </label>
      <label className="flex flex-col gap-1">
        <span className="font-mono text-xs text-muted-foreground">
          clues, one per line · {clues.length} of 1 to {MAX_CLUES}
        </span>
        <textarea
          rows={Math.max(3, clues.length + 1)}
          value={draft.clues}
          onChange={(event) =>
            setDraft({ ...draft, clues: event.target.value })
          }
          className={field}
        />
      </label>
      <label className="flex items-center gap-2">
        <input
          type="checkbox"
          checked={draft.retired}
          onChange={(event) =>
            setDraft({ ...draft, retired: event.target.checked })
          }
        />
        retired (kept, but never picked for a day again)
      </label>
      <div className="flex flex-wrap items-center gap-2">
        <Button
          type="button"
          size="lg"
          disabled={!whole || busy}
          onClick={save}
        >
          {puzzle ? "save" : "add puzzle"}
        </Button>
        <Button
          type="button"
          size="lg"
          variant="outline"
          className="border-foreground/30"
          onClick={() => setOpen(null)}
        >
          close
        </Button>
      </div>

      {puzzle && (
        <div className="flex flex-col gap-2 border-t border-foreground/15 pt-3">
          <p className="font-mono text-xs text-muted-foreground">calendar</p>
          {puzzle.days.length > 0 && (
            <ul className="flex flex-wrap gap-2">
              {puzzle.days.map((date) => (
                <li key={date} className="flex items-center gap-1.5">
                  <Badge variant={date > now ? "default" : "secondary"}>
                    {date}
                    {date === now && " · today"}
                  </Badge>
                  {date > now && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => unschedule(date)}
                      className="font-mono text-xs text-muted-foreground underline underline-offset-4 hover:text-foreground"
                    >
                      clear
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="date"
              aria-label="Day to run this puzzle"
              min={now}
              value={day}
              onChange={(event) => setDay(event.target.value)}
              className={cn(field, "w-auto")}
            />
            <Button
              type="button"
              size="lg"
              variant="outline"
              className="border-foreground/30"
              disabled={!day || day <= now || busy}
              onClick={() => schedule(puzzle.id)}
            >
              run on this day
            </Button>
            {nextFree && (
              <Button
                type="button"
                size="lg"
                variant="outline"
                className="border-foreground/30"
                disabled={busy}
                onClick={() => schedule(puzzle.id, nextFree)}
              >
                run on the next free day ({nextFree})
              </Button>
            )}
          </div>
        </div>
      )}
    </div>
  )

  return (
    <section className="flex flex-col gap-5 border-t border-foreground/15 pt-8">
      <div className="flex flex-col gap-1">
        <h2 className="font-heading text-2xl font-semibold tracking-tight">
          SideQuest
        </h2>
        <p className="text-muted-foreground">
          {puzzles.length} puzzles ·{" "}
          {puzzles.filter((puzzle) => puzzle.days.some((d) => d > now)).length}{" "}
          scheduled ahead ·{" "}
          {todays ? `today is puzzle ${todays.id}` : "today not yet picked"}
        </p>
      </div>

      {notice && (
        <p
          role={notice.kind === "error" ? "alert" : "status"}
          className={cn(
            "border-l-2 py-1 pl-3",
            notice.kind === "error"
              ? "border-destructive text-destructive"
              : "border-link"
          )}
        >
          {notice.text}
        </p>
      )}

      <div className="flex flex-col gap-2">
        <p className="font-mono text-xs text-muted-foreground">
          coming up · use the arrows to change the order · a day marked auto
          takes the puzzle that has waited longest
        </p>
        <ol className="flex flex-col divide-y divide-foreground/15 border-y border-foreground/15">
          {ahead.map((slot, index) => (
            <li
              key={slot.day}
              className="flex items-baseline gap-3 py-1.5 font-mono text-xs"
            >
              {/* Earlier and later. Today's can move only until someone
                  has played it; the API says so if it is too late. */}
              <span className="flex shrink-0 gap-1">
                {(
                  [
                    ["earlier", "↑", ahead[index - 1]],
                    ["later", "↓", ahead[index + 1]],
                  ] as const
                ).map(([direction, arrow, other]) => (
                  <button
                    key={direction}
                    type="button"
                    disabled={busy || !other || slot.puzzle_id === null}
                    onClick={() => other && trade(slot, other)}
                    aria-label={`Move ${direction}`}
                    title={`Move a day ${direction}`}
                    className="flex size-6 items-center justify-center rounded-sm border border-foreground/25 text-sm hover:border-foreground/60 disabled:opacity-25"
                  >
                    {arrow}
                  </button>
                ))}
              </span>
              <span className="w-24 shrink-0 text-muted-foreground">
                {slot.day === now
                  ? "today"
                  : weekday.format(new Date(`${slot.day}T00:00:00Z`))}
              </span>
              <span className="w-12 shrink-0 font-semibold">
                {slot.puzzle_id === null ? "none" : `no. ${slot.puzzle_id}`}
              </span>
              <span className="min-w-0 flex-1 truncate font-sans text-sm">
                {slot.story ?? "no puzzle left to run"}
              </span>
              <Badge variant={slot.scheduled ? "default" : "outline"}>
                {slot.scheduled ? "fixed" : "auto"}
              </Badge>
              {slot.scheduled && slot.day > now && (
                <button
                  type="button"
                  disabled={busy}
                  onClick={() => unschedule(slot.day)}
                  className="text-muted-foreground underline underline-offset-4 hover:text-foreground"
                >
                  clear
                </button>
              )}
            </li>
          ))}
        </ol>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <input
          type="search"
          value={search}
          onChange={(event) => setSearch(event.target.value)}
          placeholder="search puzzles"
          aria-label="Search puzzles"
          className={cn(field, "min-w-0 flex-1 basis-48")}
        />
        <Button type="button" size="lg" onClick={() => edit("new")}>
          new puzzle
        </Button>
      </div>

      <p
        role="group"
        aria-label="Sort puzzles"
        className="flex flex-wrap gap-x-4 gap-y-1 font-mono text-xs text-muted-foreground"
      >
        {(["number", "hardest", "most played", "upcoming"] as const).map(
          (option) => (
            <button
              key={option}
              type="button"
              aria-pressed={sort === option}
              onClick={() => setSort(option)}
              className={cn(
                "transition-colors hover:text-foreground",
                sort === option && "font-semibold text-foreground"
              )}
            >
              {option}
            </button>
          )
        )}
      </p>

      {open === "new" && editor(null)}

      <ol className="flex flex-col divide-y divide-foreground/15 border-y border-foreground/15">
        {shown.map((puzzle) => {
          const next = puzzle.days.find((d) => d >= now)
          return (
            <li key={puzzle.id} className="flex flex-col gap-3 py-3">
              <button
                type="button"
                onClick={() => edit(puzzle)}
                aria-expanded={open === puzzle.id}
                className="flex flex-col gap-1.5 text-left"
              >
                <span className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-xs text-muted-foreground">
                  <span className="font-semibold text-foreground">
                    no. {puzzle.id}
                  </span>
                  <span>{puzzle.clues.length} clues</span>
                  <span>
                    {puzzle.plays === 0
                      ? "not played"
                      : `${puzzle.solved} of ${puzzle.plays} solved`}
                  </span>
                  {puzzle.mean_score !== null && (
                    <span>average score {puzzle.mean_score}</span>
                  )}
                  {next && (
                    <Badge variant="default">
                      {next === now ? "today" : next}
                    </Badge>
                  )}
                  {puzzle.source === "own" && (
                    <Badge variant="secondary">yours</Badge>
                  )}
                  {puzzle.retired && <Badge variant="outline">retired</Badge>}
                </span>
                <span className={cn(open !== puzzle.id && "line-clamp-2")}>
                  {puzzle.story}
                </span>
              </button>
              {open === puzzle.id && editor(puzzle)}
            </li>
          )
        })}
      </ol>
    </section>
  )
}
