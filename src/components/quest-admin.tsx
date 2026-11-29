import { useEffect, useMemo, useState } from "react"
import { Reorder, useDragControls } from "motion/react"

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
/** Where a puzzle stands: today's, in the queue for a day, pinned to a day,
    or retired. */
type Slot = {
  puzzle: Puzzle
  kind: "today" | "queue" | "pinned" | "retired"
  day: string | null
}
type Draft = Pick<Puzzle, "story" | "explanation" | "retired"> & {
  // One clue per line while it is being typed.
  clues: string
}
type Notice = { kind: "ok" | "error"; text: string }
type Sort = "run order" | "hardest" | "most played"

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

const fetchPuzzles = (api: string) =>
  request(api, "/puzzles").then((r) => r.json() as Promise<Puzzle[]>)

/** The day `count` days after a yyyy-mm-dd day. */
const after = (day: string, count: number) =>
  new Date(Date.parse(`${day}T00:00:00Z`) + count * 86_400_000)
    .toISOString()
    .slice(0, 10)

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

/** SideQuest's library as one list, in the order it will run: today's
    puzzle, then the queue, each with the day it falls on. Dragging a puzzle
    changes the order. Shows nothing when signed out; the resume section
    above has the sign-in. */
export function QuestAdmin({ api }: { api: string }) {
  const [puzzles, setPuzzles] = useState<Puzzle[] | null>(null)
  const [notice, setNotice] = useState<Notice | null>(null)
  const [sort, setSort] = useState<Sort>("run order")
  const [search, setSearch] = useState("")
  // The puzzle being edited: its id, "new", or none.
  const [open, setOpen] = useState<number | "new" | null>(null)
  const [draft, setDraft] = useState<Draft>(BLANK)
  const [day, setDay] = useState("")
  const [busy, setBusy] = useState(false)
  // The queue as it is being dragged, until the API has it.
  const [order, setOrder] = useState<number[] | null>(null)

  useEffect(() => {
    fetchPuzzles(api).then(setPuzzles, (e: Error) => {
      if (!(e instanceof SignedOutError))
        setNotice({ kind: "error", text: e.message })
    })
  }, [api])

  const now = today()

  // Every puzzle in the order it will run. The API lists them in queue
  // order; a day with a puzzle pinned to it is skipped by the queue.
  const slots = useMemo(() => {
    const all = puzzles ?? []
    const todays = all.find((puzzle) => puzzle.days.includes(now))
    const pinned = new Map<string, Puzzle>()
    for (const puzzle of all)
      for (const day of puzzle.days) if (day > now) pinned.set(day, puzzle)
    const placed = new Set([...pinned.values()].map((puzzle) => puzzle.id))
    if (todays) placed.add(todays.id)

    const queue = all.filter(
      (puzzle) => !puzzle.retired && !placed.has(puzzle.id)
    )
    if (order) {
      const place = new Map(order.map((id, index) => [id, index]))
      queue.sort((a, b) => (place.get(a.id) ?? 0) - (place.get(b.id) ?? 0))
    }

    const list: Slot[] = todays
      ? [{ puzzle: todays, kind: "today", day: now }]
      : []
    let day = todays ? after(now, 1) : now
    const pin = () => {
      for (let held = pinned.get(day); held; held = pinned.get(day)) {
        list.push({ puzzle: held, kind: "pinned", day })
        pinned.delete(day)
        day = after(day, 1)
      }
    }
    for (const puzzle of queue) {
      pin()
      list.push({ puzzle, kind: "queue", day })
      day = after(day, 1)
    }
    pin()
    for (const [held, puzzle] of [...pinned].sort(([a], [b]) =>
      a.localeCompare(b)
    ))
      list.push({ puzzle, kind: "pinned", day: held })
    for (const puzzle of all)
      if (puzzle.retired && !placed.has(puzzle.id))
        list.push({ puzzle, kind: "retired", day: null })
    return list
  }, [puzzles, order, now])

  const words = search.trim().toLowerCase()
  // Dragging only means something when the whole queue is in view, in order.
  const sortable = sort === "run order" && !words
  const shown = useMemo(() => {
    const list = slots.filter(
      ({ puzzle }) =>
        !words ||
        `${puzzle.id} ${puzzle.story} ${puzzle.explanation}`
          .toLowerCase()
          .includes(words)
    )
    if (sort === "hardest")
      list.sort(
        (a, b) => (b.puzzle.mean_score ?? -1) - (a.puzzle.mean_score ?? -1)
      )
    else if (sort === "most played")
      list.sort((a, b) => b.puzzle.plays - a.puzzle.plays)
    return list
  }, [slots, words, sort])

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
      setPuzzles(await fetchPuzzles(api))
      setNotice({ kind: "ok", text })
    } catch (e) {
      if (e instanceof SignedOutError) setPuzzles(null)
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

  const queue = slots
    .filter((slot) => slot.kind === "queue")
    .map((slot) => slot.puzzle.id)

  const reorder = (ids: number[], said: string) =>
    run(async () => {
      await request(api, "/queue", {
        method: "PUT",
        body: JSON.stringify({ puzzle_ids: ids }),
      })
      return said
    }).finally(() => setOrder(null))

  // A drag has ended: keep the order it left, if it changed anything.
  const drop = () => {
    if (order) void reorder(order, "order saved.")
  }

  const schedule = (id: number, on: string) =>
    run(async () => {
      await request(api, `/schedule/${on}`, {
        method: "PUT",
        body: JSON.stringify({ puzzle_id: id }),
      })
      return on === now
        ? `puzzle ${id} is today's quest.`
        : `puzzle ${id} is pinned to ${on}.`
    })

  const unschedule = (date: string) =>
    run(async () => {
      await request(api, `/schedule/${date}`, { method: "DELETE" })
      return `unpinned ${date}; that day takes the next in the queue.`
    })

  const todays = slots.find((slot) => slot.kind === "today")?.puzzle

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

      {puzzle && puzzle.id !== todays?.id && (
        <div className="flex flex-col gap-2 border-t border-foreground/15 pt-3">
          <p className="font-mono text-xs text-muted-foreground">
            when it runs
          </p>
          <div className="flex flex-wrap items-center gap-2">
            {queue.includes(puzzle.id) && queue[0] !== puzzle.id && (
              <Button
                type="button"
                size="lg"
                variant="outline"
                className="border-foreground/30"
                disabled={busy}
                onClick={() =>
                  reorder(
                    [puzzle.id, ...queue.filter((id) => id !== puzzle.id)],
                    `puzzle ${puzzle.id} runs next.`
                  )
                }
              >
                run next
              </Button>
            )}
            {/* The API refuses once someone has played today's. */}
            <Button
              type="button"
              size="lg"
              variant="outline"
              className="border-foreground/30"
              disabled={busy}
              onClick={() => schedule(puzzle.id, now)}
            >
              run today instead
            </Button>
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <input
              type="date"
              aria-label="Day to pin this puzzle to"
              min={after(now, 1)}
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
              onClick={() => schedule(puzzle.id, day)}
            >
              pin to this day
            </Button>
            {puzzle.days
              .filter((date) => date > now)
              .map((date) => (
                <Button
                  key={date}
                  type="button"
                  size="lg"
                  variant="outline"
                  className="border-foreground/30"
                  disabled={busy}
                  onClick={() => unschedule(date)}
                >
                  unpin {date}
                </Button>
              ))}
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
          {puzzles.length} puzzles, in the order they will run.{" "}
          {todays
            ? `Today is puzzle ${todays.id}.`
            : "Today is not picked yet."}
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
        {(["run order", "hardest", "most played"] as const).map((option) => (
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
        ))}
      </p>

      {open === "new" && editor(null)}

      <p className="font-mono text-xs text-muted-foreground">
        {sortable
          ? "drag a puzzle by its handle to change the day it runs"
          : "back to run order, with the search empty, to drag"}
      </p>

      <Reorder.Group
        as="ol"
        axis="y"
        values={queue}
        onReorder={setOrder}
        layoutScroll
        className="flex max-h-[75svh] flex-col divide-y divide-foreground/15 overflow-y-auto overscroll-contain border-y border-foreground/15"
      >
        {shown.map((slot) => (
          <Row
            key={slot.puzzle.id}
            slot={slot}
            now={now}
            draggable={sortable && slot.kind === "queue" && !busy}
            sortable={sortable}
            expanded={open === slot.puzzle.id}
            onToggle={() => edit(slot.puzzle)}
            onDrop={drop}
          >
            {open === slot.puzzle.id && editor(slot.puzzle)}
          </Row>
        ))}
      </Reorder.Group>
    </section>
  )
}

/** One puzzle: the day it runs, how it has played, and its story. In the
    queue it can be dragged by its handle. */
function Row({
  slot,
  now,
  draggable,
  sortable,
  expanded,
  onToggle,
  onDrop,
  children,
}: {
  slot: Slot
  now: string
  draggable: boolean
  // The list is in run order, so rows line up behind a handle column.
  sortable: boolean
  expanded: boolean
  onToggle: () => void
  onDrop: () => void
  children: React.ReactNode
}) {
  const controls = useDragControls()
  const { puzzle, kind, day } = slot
  const ran = puzzle.days.filter((date) => date < now).at(-1)

  const body = (
    <>
      <div className="flex items-start gap-2">
        {sortable && (
          <button
            type="button"
            disabled={!draggable}
            onPointerDown={(event) => controls.start(event)}
            aria-label={`Drag puzzle ${puzzle.id} to reorder`}
            title={
              kind === "queue"
                ? "Drag to reorder"
                : kind === "today"
                  ? "Today's puzzle"
                  : kind === "pinned"
                    ? "Pinned to its day"
                    : "Retired"
            }
            className="flex h-10 w-6 shrink-0 cursor-grab touch-none items-center justify-center rounded-sm text-muted-foreground select-none hover:bg-foreground/10 hover:text-foreground active:cursor-grabbing disabled:cursor-default disabled:opacity-0"
          >
            <svg viewBox="0 0 10 16" className="h-4 w-2.5" aria-hidden="true">
              {[3, 8, 13].flatMap((y) =>
                [2, 8].map((x) => (
                  <circle
                    key={`${x}-${y}`}
                    cx={x}
                    cy={y}
                    r="1.4"
                    fill="currentColor"
                  />
                ))
              )}
            </svg>
          </button>
        )}
        <button
          type="button"
          onClick={onToggle}
          aria-expanded={expanded}
          className="flex min-w-0 flex-1 flex-col gap-1.5 text-left"
        >
          <span className="flex flex-wrap items-center gap-x-3 gap-y-1 font-mono text-xs text-muted-foreground">
            <span
              className={cn(
                "w-24 shrink-0",
                kind === "today" && "font-semibold text-link"
              )}
            >
              {kind === "today"
                ? "today"
                : day
                  ? weekday.format(new Date(`${day}T00:00:00Z`))
                  : "not running"}
            </span>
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
            {ran && kind !== "today" && <span>last ran {ran}</span>}
            {kind === "pinned" && <Badge variant="default">pinned</Badge>}
            {puzzle.source === "own" && (
              <Badge variant="secondary">yours</Badge>
            )}
            {puzzle.retired && <Badge variant="outline">retired</Badge>}
          </span>
          <span className={cn(!expanded && "line-clamp-2")}>
            {puzzle.story}
          </span>
        </button>
      </div>
      {children}
    </>
  )

  const shape = "flex flex-col gap-3 bg-background py-3 pr-2"
  return draggable ? (
    <Reorder.Item
      as="li"
      value={puzzle.id}
      dragListener={false}
      dragControls={controls}
      onDragEnd={onDrop}
      whileDrag={{
        scale: 1.01,
        boxShadow: "0 12px 28px -12px rgb(0 0 0 / 0.6)",
        zIndex: 1,
      }}
      className={cn(shape, "relative")}
    >
      {body}
    </Reorder.Item>
  ) : (
    <li className={shape}>{body}</li>
  )
}
