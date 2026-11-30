import {
  AnimatePresence,
  MotionConfig,
  motion,
  useReducedMotion,
} from "motion/react"
import { useEffect, useMemo, useRef, useState } from "react"

import { Button } from "@/components/ui/button"
import { FireIcon } from "@phosphor-icons/react"

import { Feedback } from "@/components/sidequest-feedback"
import { HowToPlay } from "@/components/sidequest-help"
import { SideQuestSkeleton } from "@/components/sidequest-skeleton"
import { helpSeen } from "@/lib/sidequest-help"
import { track } from "@/lib/sidequest-track"
import boardImage from "@/assets/sidequest/board.jpg"
import { cn } from "@/lib/utils"

// Shapes of the game API (backend/src/resume_api/game/routes.py).
type Quest = {
  id: number
  number: number
  story: string
  objectives: number
  next_at: string
}
type Verdict = "yes" | "no" | "irrelevant"
type Band = "cold" | "cool" | "warm" | "hot"
type Tier = "common" | "rare" | "epic" | "legendary"
type Ruling = {
  question: string
  verdict: Verdict
  warmth: number | null
  band: Band | null
  found: number
  solved: boolean
  // A question that was itself the answer.
  answer?: boolean
}
type Turn = Ruling & { order: number }
type Objective = { text: string | null; by: "question" | "hint" | null }
// How everyone did on a quest (backend/src/resume_api/game/store.py).
type Stats = {
  players: number
  mean_score: number | null
  distribution: { score: number; players: number }[]
  you: {
    questions: number
    hints: number
    score: number
    xp: number
    tier: Tier
  } | null
  beat: number | null
}
type Profile = { cleared: number; xp: number; level: number; streak: number }
// The player's game as the server holds it.
type Game = {
  turns: Ruling[]
  objectives: Objective[]
  hints_left: number
  solved: boolean
  explanation: string | null
  stats: Stats | null
  player: Profile
  // The go just made came close to solving it.
  close?: boolean
  // A question already asked is the answer; it only has to be said as one.
  ready?: boolean
}

const QUESTION_MAX = 300

const VERDICT_LABEL: Record<Verdict, string> = {
  yes: "Yes",
  no: "No",
  irrelevant: "Doesn't matter",
}
// Written in a different pen for each answer.
// The mark left in the notepad's margin.
const VERDICT_MARK: Record<Verdict, string> = {
  yes: "✓",
  no: "✗",
  irrelevant: "–",
}
const VERDICT_INK: Record<Verdict, string> = {
  yes: "text-[#1f7a3d]",
  no: "text-[#b3261e]",
  irrelevant: "text-[#5b616b]",
}
// How close a question came, coldest to hottest, in the colours of a
// thermometer. A "no" can be hot: it only has to be near the truth.
const BAND_INK: Record<Band, string> = {
  cold: "text-sky-700",
  cool: "text-teal-700",
  warm: "text-amber-600",
  hot: "text-red-600",
}
// Small print: labels, counts, meta.
const LABEL = "text-xs font-medium text-muted-foreground"

const PLAYER_KEY = "sidequest-player"
let fallbackPlayer: string | null = null

// Who this browser is to the server, which keeps the game under this id:
// a random one, no account.
function playerId() {
  try {
    // A single tab can be someone else, to try the game without touching
    // the game this browser really has going.
    const stored =
      sessionStorage.getItem(PLAYER_KEY) ?? localStorage.getItem(PLAYER_KEY)
    if (stored) return stored
    const made = crypto.randomUUID()
    localStorage.setItem(PLAYER_KEY, made)
    return made
  } catch {
    // Storage is blocked (private window): an id for this visit only.
    return (fallbackPlayer ??= crypto.randomUUID())
  }
}

async function api<T>(base: string, path: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${base}${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: {
        "X-Player-Id": playerId(),
        ...(body === undefined ? {} : { "Content-Type": "application/json" }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new Error("Could not reach the host.")
  }
  if (!response.ok) {
    const data = await response.json().catch(() => null)
    const detail = typeof data?.detail === "string" ? data.detail : null
    throw new Error(detail ?? `The host answered ${response.status}.`)
  }
  // A 204 has nothing to read.
  if (response.status === 204) return undefined as T
  return (await response.json()) as T
}

// What a player can do: have a go at the host, or take a hint.
type Move = "ask" | "hint"

// Today's quest and where this player stands on it. The server keeps the game.
type Loaded = { quest: Quest; game: Game }

// One request: the quest and the player's game on it come together.
const load = (base: string) => api<Loaded>(base, "/game/today")

const plural = (n: number, word: string) => `${n} ${word}${n === 1 ? "" : "s"}`

export function SideQuestGame({ api: base }: { api: string }) {
  const [loaded, setLoaded] = useState<Loaded | null>(null)
  const [question, setQuestion] = useState("")
  const [busy, setBusy] = useState<Move | null>(null)
  const [error, setError] = useState<string | null>(null)
  // How to play: open the first time this browser sees the game, and
  // whenever the help button asks.
  const [help, setHelp] = useState(() => !helpSeen())
  // A finger, not a mouse: the keyboard should wait until it is asked for.
  const [touch] = useState(() => window.matchMedia("(pointer: coarse)").matches)

  // Keep the docked composer above the on-screen keyboard. A phone browser
  // lays the page out as if the keyboard were not there, so the space it
  // takes is measured and the composer is lifted by that much.
  useEffect(() => {
    const view = window.visualViewport
    if (!view) return
    const lift = () => {
      const hidden = window.innerHeight - view.height - view.offsetTop
      document.documentElement.style.setProperty(
        "--sq-keyboard",
        `${Math.max(0, Math.round(hidden))}px`
      )
    }
    lift()
    view.addEventListener("resize", lift)
    view.addEventListener("scroll", lift)
    return () => {
      view.removeEventListener("resize", lift)
      view.removeEventListener("scroll", lift)
      document.documentElement.style.removeProperty("--sq-keyboard")
    }
  }, [])
  // What the host said to an attempt to solve it that fell short.
  const [verdict, setVerdict] = useState<string | null>(null)

  useEffect(() => {
    load(base).then(setLoaded, (e: Error) => setError(e.message))
  }, [base])

  // The line being written on grows down the page, a rule at a time, to
  // hold whatever is written.
  const writing = useRef<HTMLTextAreaElement>(null)
  useEffect(() => {
    const line = writing.current
    if (!line) return
    line.style.height = "auto"
    // scrollHeight leaves out the border the field has on a phone.
    const border = line.offsetHeight - line.clientHeight
    line.style.height = `${line.scrollHeight + border}px`
  }, [question, loaded, verdict])

  const turns = useMemo<Turn[]>(
    () =>
      (loaded?.game.turns ?? []).map((turn, index) => ({
        ...turn,
        order: index + 1,
      })),
    [loaded]
  )

  // Newest first.
  const shown = useMemo(() => [...turns].reverse(), [turns])
  const latest = shown.at(0) ?? null

  if (!loaded) {
    return error ? (
      <p role="alert" className="text-destructive">
        {error}
      </p>
    ) : (
      <SideQuestSkeleton />
    )
  }

  const { quest, game } = loaded
  const { objectives, solved, stats, player } = game
  const hints = objectives.filter((objective) => objective.by === "hint").length

  // Every move goes to the server, which answers with the game as it now
  // stands: what it counted is what shows.
  const move = async (
    kind: Move,
    body: Record<string, unknown>
  ): Promise<Game | null> => {
    setBusy(kind)
    setError(null)
    try {
      const next = await api<Game>(base, `/game/${kind}`, {
        puzzle_id: quest.id,
        ...body,
      })
      setLoaded({ quest, game: next })
      return next
    } catch (e) {
      setError((e as Error).message)
      return null
    } finally {
      setBusy(null)
    }
  }

  // The question they asked that turned out to be the answer, if any.
  const answered = game.ready
    ? (game.turns.findLast((turn) => turn.answer)?.question ?? null)
    : null

  // A go at the host. Asking puts a yes or no question and never ends the
  // quest; solving says what happened, and is the only thing that does.
  const go = async (intent: "ask" | "solve") => {
    // With nothing written, Solve it hands in the question that was the
    // answer, if there is one.
    const text = question.trim() || (intent === "solve" ? (answered ?? "") : "")
    if (!text) {
      // Nothing written yet: show where to write.
      writing.current?.focus()
      if (intent === "solve")
        setVerdict("Write what happened first, then press Solve it.")
      return
    }
    if (busy || solved) return
    setVerdict(null)
    const next = await move("ask", { question: text, intent })
    if (!next) return
    const turn = next.turns.at(-1)
    // A question that turned out to be the answer stays written, so it can
    // be handed in as one.
    setQuestion(turn?.answer ? text : "")
    track(intent === "solve" ? "solve_attempted" : "question_asked", {
      quest: quest.number,
      go: next.turns.length,
      verdict: turn?.verdict ?? null,
      warmth: turn?.warmth ?? null,
      clues_found: turn?.found ?? 0,
      solved: next.solved,
    })
    if (next.solved) {
      track("quest_solved", {
        quest: quest.number,
        questions: next.turns.length,
        hints: next.objectives.filter((clue) => clue.by === "hint").length,
      })
    }
    if (next.solved && window.matchMedia("(max-width: 767px)").matches) {
      // The result is written at the top of the notepad, below the board.
      requestAnimationFrame(() =>
        document
          .getElementById("notepad")
          ?.scrollIntoView({ behavior: "smooth", block: "start" })
      )
    }
    if (next.solved) return
    if (next.close)
      setVerdict("So close! Say a little more about what happened and why.")
    else if (intent === "solve") setVerdict("That is not it. Keep asking.")
  }

  // What the pad says under the writing line: the host's word on the last
  // go, or, while it stands, that a question already asked is the answer.
  const word: React.ReactNode =
    verdict ??
    (answered ? (
      <>
        You've got it! Press{" "}
        {/* The button itself, small, so there is no doubt which one. */}
        <span className="inline-block rounded-sm border-[1.5px] border-[#b3261e] px-1.5 leading-[1.35] whitespace-nowrap text-[#b3261e]">
          Solve it
        </span>{" "}
        to finish.
      </>
    ) : null)
  const cheer = !verdict && !!answered

  const ask = (event: React.SyntheticEvent) => {
    event.preventDefault()
    void go("ask")
  }

  const spendHint = () => {
    if (busy || solved) return
    track("clue_revealed", { quest: quest.number, questions: turns.length })
    void move("hint", {})
  }

  return (
    <MotionConfig reducedMotion="user">
      <div className="flex flex-col gap-5 md:gap-6">
        <HowToPlay open={help} onClose={() => setHelp(false)} />
        <header className="flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
          <div className="flex flex-col gap-1.5">
            <div className="flex items-center gap-2.5">
              <h1 className="font-quest text-2xl leading-none font-medium tracking-[-0.02em] md:text-[1.875rem]">
                SideQuest
              </h1>
              {player.streak > 0 && <Streak days={player.streak} />}
            </div>
            <p className={LABEL}>A new lateral thinking mystery every day</p>
          </div>
          <div className="flex flex-col items-end gap-1 pb-0.5">
            <div className="flex items-center gap-3">
              <NextQuest at={quest.next_at} />
              {/* Beside the help button, where it is seen without scrolling. */}
              <Feedback
                quest={quest.number}
                onSend={(body) => {
                  track("feedback_sent", {
                    quest: quest.number,
                    kind: body.kind,
                  })
                  return api<void>(base, "/game/feedback", body)
                }}
              />
              <Button
                type="button"
                variant="outline"
                size="icon-sm"
                onClick={() => {
                  track("help_opened")
                  setHelp(true)
                }}
                aria-label="How to play"
                title="How to play"
                className="rounded-full border-foreground/30 bg-transparent max-md:size-9"
              >
                ?
              </Button>
            </div>
          </div>
        </header>

        <div className="grid gap-5 md:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)] md:gap-6">
          <Board
            quest={quest}
            objectives={objectives}
            solved={solved}
            ready={!!answered}
            explanation={game.explanation}
          />

          {/* The notepad: where questions are written, and where the host's
              answers pile up. As tall as the board; it scrolls inside. */}
          <section
            id="notepad"
            aria-label="Your questions"
            // Flat on a phone: a tilted parent would trap the docked composer
            // inside it instead of letting it reach the foot of the screen.
            className="sq-paper relative flex min-h-36 scroll-mt-3 flex-col shadow-[0_18px_36px_-18px_rgb(0_0_0/0.75),0_1px_2px_rgb(0_0_0/0.35)] md:h-0 md:min-h-80 md:min-h-full md:rotate-[0.6deg]"
          >
            {/* The glued top edge, with its punched holes. */}
            <span
              aria-hidden="true"
              className="h-6 shrink-0 bg-[#2a2d33] bg-[radial-gradient(circle,#0c0d10_0_3px,transparent_3.5px)] bg-[size:22px_24px] bg-[position:11px_0]"
            />
            <div className="sq-ruled flex min-h-0 flex-1 flex-col pr-3 pb-2 pl-11 font-hand text-[1.15rem] leading-7 md:pr-4">
              {/* One thing to do: write a question on the top line. */}
              {solved ? (
                <div className="flex flex-col">
                  <p className="text-[1.5rem]">Case closed.</p>
                  <p className="text-foreground/60">
                    Solved in {plural(turns.length, "question")}
                    {hints > 0 && ` and ${plural(hints, "hint")}`}
                  </p>
                  <ShareScore
                    hand
                    text={shareText(quest.number, turns, hints)}
                  />
                  {stats?.you && <Everyone stats={stats} />}
                </div>
              ) : (
                // On a phone the form leaves the notepad and docks to the
                // foot of the screen, above the keyboard, so there is always
                // somewhere to write whatever part of the board is in view.
                <form
                  onSubmit={ask}
                  className="flex flex-col max-md:fixed max-md:inset-x-0 max-md:bottom-[var(--sq-keyboard,0px)] max-md:z-40 max-md:gap-2 max-md:border-t max-md:border-foreground/15 max-md:bg-[#f6f1e4] max-md:px-3.5 max-md:pt-2 max-md:pb-[max(0.625rem,env(safe-area-inset-bottom))] max-md:shadow-[0_-12px_28px_-12px_rgb(0_0_0/0.65)]"
                >
                  {/* On a phone: what the host just said, right above where
                      the next question is written. */}
                  <p
                    aria-live="polite"
                    // Nothing to say until there is an answer: the board
                    // already says how to play.
                    className={cn(
                      "flex min-h-6 items-baseline gap-2 text-lg leading-6 md:hidden",
                      !(error || word || latest) && "hidden"
                    )}
                  >
                    {error || word ? (
                      <span
                        className={
                          cheer && !error ? "text-[#1f7a3d]" : "text-[#b3261e]"
                        }
                      >
                        {error ?? word}
                      </span>
                    ) : latest ? (
                      <>
                        <span
                          className={cn(
                            "shrink-0 font-bold",
                            VERDICT_INK[latest.verdict]
                          )}
                        >
                          {VERDICT_MARK[latest.verdict]}{" "}
                          {VERDICT_LABEL[latest.verdict]}
                          {latest.found > 0 && " · clue found!"}
                        </span>
                        {latest.band && latest.warmth !== null && (
                          <span
                            className={cn("shrink-0", BAND_INK[latest.band])}
                          >
                            {latest.band} {Math.round(latest.warmth * 100)}%
                          </span>
                        )}
                        <span className="min-w-0 truncate text-foreground/55">
                          {latest.question}
                        </span>
                      </>
                    ) : null}
                  </p>
                  <label htmlFor="question" className="sr-only">
                    Your question
                  </label>
                  <textarea
                    ref={writing}
                    id="question"
                    rows={1}
                    value={question}
                    onChange={(event) => setQuestion(event.target.value)}
                    // Enter asks, as it would in a one-line field.
                    onKeyDown={(event) => {
                      if (event.key === "Enter") {
                        event.preventDefault()
                        event.currentTarget.form?.requestSubmit()
                      }
                    }}
                    enterKeyHint="send"
                    maxLength={QUESTION_MAX}
                    // Read-only while the host answers, never disabled: a
                    // disabled field drops the cursor, and the next question
                    // would be typed into thin air.
                    readOnly={busy === "ask"}
                    // Not on a touch screen: it would throw the keyboard up
                    // over the board before the mystery has been read.
                    autoFocus={!touch}
                    placeholder={
                      answered
                        ? 'Press "Solve it", or keep asking…'
                        : "Type your question…"
                    }
                    className="min-w-0 resize-none overflow-hidden bg-transparent caret-[#1d3f8f] outline-none placeholder:text-foreground/40 read-only:opacity-60 max-md:max-h-24 max-md:min-h-11 max-md:rounded-md max-md:border max-md:border-foreground/25 max-md:bg-white/60 max-md:px-3 max-md:py-2 max-md:focus:border-foreground/60"
                  />
                  {/* What can be done, said plainly: ask what is written, stake
                      it as the answer, or have a clue turned over. Two ruled
                      lines tall on the pad; one row of thumb-sized buttons on
                      a phone. */}
                  <div className="flex flex-col max-md:flex-row max-md:items-center max-md:gap-2">
                    <p className="flex h-14 items-center gap-2 max-md:h-auto">
                      <button
                        type="submit"
                        disabled={!!busy}
                        className="flex h-9 items-center gap-1.5 rounded-md bg-foreground px-4 text-xl whitespace-nowrap text-background shadow-[0_2px_0_rgb(0_0_0/0.35)] transition-transform active:translate-y-px disabled:opacity-60 max-md:h-11"
                      >
                        {busy === "ask" ? "Asking…" : "Ask"}
                        <span
                          aria-hidden="true"
                          className="font-heading text-xs opacity-60 max-md:hidden"
                        >
                          ↵
                        </span>
                      </button>
                      <button
                        type="button"
                        disabled={!!busy}
                        onClick={() => void go("solve")}
                        className={cn(
                          "flex h-9 items-center rounded-md border-2 border-[#b3261e] px-4 text-xl whitespace-nowrap transition-colors active:translate-y-px disabled:opacity-60 max-md:h-11 max-md:px-3.5",
                          // The one thing left to do, once they have it.
                          answered
                            ? "bg-[#b3261e] text-background shadow-[0_3px_0_rgb(0_0_0/0.25)] hover:bg-[#971f18]"
                            : "text-[#b3261e] hover:bg-[#b3261e] hover:text-background"
                        )}
                      >
                        Solve it
                      </button>
                    </p>
                    {/* Stuck: have one of the sticky notes turned over. */}
                    {game.hints_left > 0 && (
                      <p className="flex h-7 items-center max-md:ml-auto max-md:h-auto">
                        <button
                          type="button"
                          disabled={!!busy}
                          onClick={spendHint}
                          title="Turns over one of the sticky notes for you. Counts as three questions."
                          className="flex h-6 items-center rounded-sm bg-[#a5d1f1] px-2.5 whitespace-nowrap shadow-[0_2px_0_rgb(0_0_0/0.2)] transition-transform active:translate-y-px disabled:opacity-60 max-md:h-11 max-md:rounded-md max-md:px-3 max-md:text-lg"
                        >
                          <span className="max-md:hidden">Stuck?&nbsp;</span>
                          Reveal a clue
                          <span className="ml-1.5 text-base opacity-60">
                            ({game.hints_left}
                            <span className="max-md:hidden"> left</span>)
                          </span>
                        </button>
                      </p>
                    )}
                  </div>
                </form>
              )}

              {/* On the pad these sit under the writing line; on a phone they
                  are said in the composer instead. */}
              {error && (
                <p role="alert" className="text-[#b3261e] max-md:hidden">
                  {error}
                </p>
              )}
              {word && !solved && (
                <p
                  role="status"
                  className={cn(
                    "max-md:hidden",
                    cheer ? "text-[#1f7a3d]" : "text-[#b3261e]"
                  )}
                >
                  {word}
                </p>
              )}
              {turns.length === 0 && !solved && (
                <p className="text-foreground/40 md:hidden">
                  Your questions and the answers will be kept here.
                </p>
              )}

              {/* The answers, newest first: a mark in the margin says it all.
                  A question that turned up a fact is highlighted. */}
              <ol className="sq-scroll -mr-4 -ml-11 min-h-0 flex-1 overflow-y-auto pr-4 pl-11">
                <AnimatePresence initial={false}>
                  {shown.map((turn) => (
                    <motion.li
                      key={turn.order}
                      layout
                      initial={{ opacity: 0, y: -8 }}
                      animate={{ opacity: 1, y: 0 }}
                      transition={{ duration: 0.3, ease: "easeOut" }}
                      className="relative flex items-baseline justify-between gap-3"
                    >
                      <span
                        className={cn(
                          "absolute -left-9 w-7 text-center text-xl leading-7 font-bold",
                          turn.solved
                            ? "text-[#1f7a3d]"
                            : VERDICT_INK[turn.verdict]
                        )}
                      >
                        <span aria-hidden="true">
                          {turn.solved ? "★" : VERDICT_MARK[turn.verdict]}
                        </span>
                        <span className="sr-only">
                          {turn.solved ? "Solved" : VERDICT_LABEL[turn.verdict]}
                          :
                        </span>
                      </span>
                      <span className="min-w-0 break-words">
                        <span
                          className={cn(
                            turn.found > 0 &&
                              "bg-[#ffe95c] box-decoration-clone px-1",
                            turn.verdict === "irrelevant" &&
                              "text-foreground/50 line-through decoration-[1.5px]"
                          )}
                        >
                          {turn.question}
                        </span>
                      </span>
                      <span className="shrink-0 text-right">
                        <span
                          className={cn(
                            "font-bold",
                            turn.solved
                              ? "text-[#1f7a3d]"
                              : VERDICT_INK[turn.verdict]
                          )}
                        >
                          {turn.solved ? "Solved" : VERDICT_LABEL[turn.verdict]}
                        </span>
                        {turn.band && turn.warmth !== null && !turn.solved && (
                          <span
                            className={cn("text-base", BAND_INK[turn.band])}
                          >
                            {" "}
                            · {turn.band} {Math.round(turn.warmth * 100)}%
                          </span>
                        )}
                      </span>
                    </motion.li>
                  ))}
                </AnimatePresence>
              </ol>
            </div>
          </section>
        </div>
      </div>
    </MotionConfig>
  )
}

type Point = { x: number; y: number }

/** Days solved in a row: a small flame beside the name. It lands with a
    bounce whenever the count changes, which is the moment a quest is solved. */
function Streak({ days }: { days: number }) {
  const label = `${plural(days, "day")} in a row`
  return (
    <motion.span
      // A new count is a new badge, so it makes its entrance again.
      key={days}
      role="img"
      aria-label={label}
      title={label}
      className="flex h-6 items-center gap-1 rounded-full border border-amber-500/40 bg-amber-500/15 pr-2 pl-1.5 text-xs leading-none font-semibold text-amber-700 tabular-nums dark:text-amber-300"
      initial={{ scale: 0.5, opacity: 0 }}
      animate={{ scale: 1, opacity: 1 }}
      transition={{ type: "spring", stiffness: 420, damping: 14 }}
    >
      <FireIcon
        weight="fill"
        aria-hidden="true"
        className="size-3.5 text-amber-500"
      />
      {days}
    </motion.span>
  )
}

/** The goal, as written on the board: how the quest is solved, and how far
    along it is. */
function goal(
  uncovered: number,
  clues: number,
  solved: boolean,
  ready: boolean
) {
  if (solved) return "Solved"
  if (ready) return 'You\'ve got it! Press "Solve it".'
  if (uncovered === clues) return "Every clue found. Now solve it."
  if (uncovered > 0) return `${uncovered} of ${clues} clues found`
  return "Ask yes or no questions, then solve it"
}

// How far each note hangs off true, in degrees. Nothing on a real board is square.
const TILT = [-3.2, 2.4, -1.6, 3.4, -2.6, 1.8]
// Ink on paper stays ink on paper, whatever the page's theme.
const INK = "text-[#22262e]"

/** The mission board: a photograph of cork in a wooden frame. The brief is a printed sheet
    pinned in the middle; each fact is a sticky note beside it, a question
    mark until it is found. Finding one turns the note over and runs red
    yarn from its pin to the brief. */
function Board({
  quest,
  objectives,
  solved,
  ready,
  explanation,
}: {
  quest: Quest
  objectives: Objective[]
  solved: boolean
  // A question already asked is the answer; it only has to be handed in.
  ready: boolean
  explanation: string | null
}) {
  const board = useRef<HTMLElement>(null)
  // Where the yarn runs: from each note's pin to the brief's pin.
  const [yarn, setYarn] = useState<{ from: Point; to: Point }[]>([])

  useEffect(() => {
    const root = board.current
    if (!root) return
    const measure = () => {
      const frame = root.getBoundingClientRect()
      const centre = (element: Element): Point => {
        const box = element.getBoundingClientRect()
        return {
          x: box.left + box.width / 2 - frame.left - root.clientLeft,
          y: box.top + box.height / 2 - frame.top - root.clientTop,
        }
      }
      const hub = root.querySelector("[data-hub]")
      if (!hub) return
      const to = centre(hub)
      // In the order the facts come in, whichever column each note sits in.
      const pins = [...root.querySelectorAll<HTMLElement>("[data-pin]")].sort(
        (a, b) => Number(a.dataset.pin) - Number(b.dataset.pin)
      )
      setYarn(pins.map((pin) => ({ from: centre(pin), to })))
    }
    // Fires once on observing, then whenever the board changes size.
    const watcher = new ResizeObserver(measure)
    watcher.observe(root)
    return () => watcher.disconnect()
  }, [objectives])

  const uncovered = objectives.filter((objective) => objective.text).length

  return (
    <section
      ref={board}
      aria-label="Today's quest"
      className="relative px-2 py-6 shadow-[0_18px_40px_-18px_rgb(0_0_0/0.7)] [--frame:13px] sm:px-6 sm:[--frame:22px] md:py-8"
      // The board is one photograph, cut in nine: the frame keeps its width
      // on every side and the cork stretches to whatever the board holds.
      style={{
        border: "var(--frame) solid transparent",
        borderImage: `url(${boardImage.src}) 62 60 56 62 fill / var(--frame) stretch`,
      }}
    >
      {/* The yarn. It runs behind the paper, so it never crosses out what
          is written on a note; each end shows where it meets a pin. */}
      <svg
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 size-full [filter:drop-shadow(0_2px_1.5px_rgb(0_0_0/0.45))]"
      >
        <AnimatePresence initial={false}>
          {yarn.map(({ from, to }, index) => {
            const by = objectives[index]?.by
            if (!by) return null
            // Yarn hangs a little under its own weight.
            const sag = Math.abs(to.x - from.x) * 0.1 + 8
            return (
              <motion.path
                key={index}
                d={`M ${from.x} ${from.y} Q ${(from.x + to.x) / 2} ${(from.y + to.y) / 2 + sag} ${to.x} ${to.y}`}
                fill="none"
                stroke={by === "question" ? "#c8201a" : "#3f6fa8"}
                strokeWidth="2.25"
                strokeLinecap="round"
                initial={{ pathLength: 0 }}
                animate={{ pathLength: 1 }}
                transition={{ duration: 0.75, delay: 0.4, ease: "easeOut" }}
              />
            )
          })}
        </AnimatePresence>
      </svg>

      <div className="relative flex flex-col items-center gap-7 sm:gap-9">
        {/* The brief: a printed sheet, pinned top and bottom. */}
        <div className="relative w-full max-w-md -rotate-[0.8deg]">
          <Pushpin />
          <Pushpin hub at="bottom" />
          <div
            className={cn(
              "relative flex flex-col gap-2.5 bg-[#f6f1e4] px-5 pt-6 pb-6 shadow-[0_12px_22px_-10px_rgb(0_0_0/0.65),0_1px_2px_rgb(0_0_0/0.3)]",
              INK
            )}
          >
            <p className="font-hand text-xl leading-none text-[#22262e]/70">
              Daily quest no. {quest.number}
            </p>
            <p className="font-quest text-base leading-[1.5] text-pretty">
              {quest.story}
            </p>
            {/* Once solved, what really happened is written in under it. */}
            {explanation && (
              <motion.p
                className="border-t border-[#22262e]/15 pt-2.5 font-quest text-base leading-[1.5] text-pretty"
                initial={{ opacity: 0, y: 6 }}
                animate={{ opacity: 1, y: 0 }}
                transition={{ duration: 0.5, delay: 0.3, ease: "easeOut" }}
              >
                <span className="font-hand text-xl leading-none text-[#b3261e]">
                  What happened:{" "}
                </span>
                {explanation}
              </motion.p>
            )}
            {solved && (
              <motion.span
                className="absolute top-2.5 right-3 -rotate-[8deg] rounded-sm border-[3px] border-[#b3261e] px-2 py-0.5 font-heading text-sm font-bold tracking-wider text-[#b3261e] uppercase opacity-85 mix-blend-multiply"
                initial={{ scale: 2.4, opacity: 0 }}
                animate={{ scale: 1, opacity: 0.85 }}
                transition={{ type: "spring", stiffness: 340, damping: 15 }}
              >
                Solved
              </motion.span>
            )}
          </div>
        </div>
        <ul
          className="flex w-full flex-wrap items-start justify-center gap-x-3 gap-y-6 sm:gap-x-6 sm:gap-y-7"
          aria-label="Clues"
        >
          {objectives.map((objective, index) => (
            <StickyNote key={index} objective={objective} seed={index} />
          ))}
        </ul>
        {/* A strip of masking tape, written on: what the notes are. Under them, clear of the yarn. */}
        <p className="-mt-3 -rotate-1 bg-[#efe6c6]/90 px-4 py-1 font-hand text-xl leading-none text-[#22262e] shadow-[0_2px_3px_rgb(0_0_0/0.3)]">
          {goal(uncovered, objectives.length, solved, ready)}
        </p>
      </div>
    </section>
  )
}

/** A pushpin, seen from above: a domed head catching the light. */
function Pushpin({
  hub = false,
  pin,
  colour = "red",
  at = "top",
}: {
  hub?: boolean
  pin?: number
  colour?: "red" | "blue" | "grey"
  at?: "top" | "bottom"
}) {
  return (
    <span
      data-hub={hub ? "" : undefined}
      data-pin={pin}
      aria-hidden="true"
      className={cn(
        "absolute left-1/2 z-10 size-4 -translate-x-1/2 rounded-full shadow-[0_3px_3px_rgb(0_0_0/0.5),inset_-2px_-2.5px_3px_rgb(0_0_0/0.4),inset_2px_2px_2px_rgb(255_255_255/0.45)]",
        at === "top" ? "-top-2" : "-bottom-2",
        colour === "red" && "bg-[#d42a22]",
        colour === "blue" && "bg-[#3f78c0]",
        colour === "grey" && "bg-[#9a9a94]"
      )}
    />
  )
}

/** One fact's sticky note: a question mark until found, then it turns over
    with the fact written on it. A hinted one is a blue note. A note already
    turned when the page loads is simply there. */
function StickyNote({
  objective,
  seed,
}: {
  objective: Objective
  seed: number
}) {
  const hinted = objective.by === "hint"
  const paper = cn(
    "relative flex min-h-24 flex-col justify-center px-2.5 pt-5 pb-3 font-hand shadow-[0_10px_14px_-8px_rgb(0_0_0/0.6),0_1px_1px_rgb(0_0_0/0.25)] sm:min-h-28 sm:px-3.5 sm:pb-3.5",
    INK
  )
  return (
    <li
      className="relative w-[calc(50%-0.375rem)] max-w-40 sm:w-40"
      style={{ rotate: `${TILT[seed % TILT.length]}deg` }}
    >
      <Pushpin
        pin={seed}
        colour={objective.by === "question" ? "red" : hinted ? "blue" : "grey"}
      />
      <AnimatePresence initial={false} mode="wait">
        {objective.text ? (
          <motion.div
            key="up"
            className={cn(
              paper,
              hinted
                ? "bg-[linear-gradient(170deg,#bfe0f7,#a5d1f1)]"
                : "bg-[linear-gradient(170deg,#fff3a3,#ffe870)]"
            )}
            initial={{ rotateY: -90, scale: 1.12, opacity: 0 }}
            animate={{ rotateY: 0, scale: 1, opacity: 1 }}
            transition={{ type: "spring", stiffness: 260, damping: 18 }}
          >
            <p className="text-[1.05rem] leading-[1.15] sm:text-[1.2rem]">
              <Focus text={objective.text} />
            </p>
            {hinted && (
              <p className="mt-1.5 text-base leading-none text-[#22262e]/60">
                (hint)
              </p>
            )}
          </motion.div>
        ) : (
          <motion.div
            key="down"
            className={cn(
              paper,
              "items-center bg-[linear-gradient(170deg,#f3e9a8,#e9dc86)]"
            )}
            exit={{ rotateY: 90, opacity: 0 }}
            transition={{ duration: 0.2, ease: "easeIn" }}
          >
            <span
              aria-hidden="true"
              className="text-6xl leading-none text-[#22262e]/45"
            >
              ?
            </span>
            <span className="sr-only">Clue {seed + 1}: not found yet</span>
          </motion.div>
        )}
      </AnimatePresence>
    </li>
  )
}

/** Text that comes into focus letter by letter, left to right. */
function Focus({ text }: { text: string }) {
  const still = useReducedMotion()
  if (still) return <span>{text}</span>
  return (
    <span aria-label={text}>
      <motion.span
        aria-hidden="true"
        initial="blurred"
        animate="sharp"
        transition={{ staggerChildren: Math.min(0.02, 0.9 / text.length) }}
      >
        {/* Word by word, so a line never breaks inside one. */}
        {text.split(" ").map((word, at) => (
          <span key={at}>
            <span className="inline-block">
              {[...word].map((character, index) => (
                <motion.span
                  key={index}
                  className="inline-block"
                  variants={{
                    blurred: { opacity: 0, filter: "blur(6px)" },
                    sharp: { opacity: 1, filter: "blur(0px)" },
                  }}
                  transition={{ duration: 0.45, ease: "easeOut" }}
                >
                  {character}
                </motion.span>
              ))}
            </span>{" "}
          </span>
        ))}
      </motion.span>
    </span>
  )
}

// Players by score, always on the same five-step scale.
const STEP = 5
const STEPS = ["1-5", "6-10", "11-15", "16-20", "21+"]
const step = (score: number) =>
  Math.min(STEPS.length - 1, Math.floor((score - 1) / STEP))

/** How the player did next to everyone else who finished the quest,
    written on the notepad. Every part of it is a whole number of ruled
    lines tall, so the writing under it stays on its rules. */
function Everyone({ stats }: { stats: Stats }) {
  const others = stats.players - 1
  if (others === 0) {
    return <p className="text-foreground/60">First to finish this one.</p>
  }

  const counts = STEPS.map(() => 0)
  for (const bar of stats.distribution) counts[step(bar.score)] += bar.players
  const most = Math.max(...counts)
  const mine = stats.you ? step(stats.you.score) : -1

  return (
    <div className="flex flex-col">
      <p className="text-foreground/60">
        {stats.beat
          ? `Better than ${Math.round(stats.beat * 100)}% of ${plural(others, "other player")}`
          : plural(others, "other player")}
      </p>
      <ol
        className="flex items-end gap-2"
        aria-label="Players by questions asked, a hint counting as three"
      >
        {STEPS.map((label, index) => (
          <li
            key={label}
            className="flex flex-1 flex-col items-center"
            aria-label={`${label}: ${plural(counts[index], "player")}${index === mine ? ", including you" : ""}`}
          >
            {/* Two lines tall, then the label on a line of its own. */}
            <span className="flex h-14 w-full items-end" aria-hidden="true">
              <motion.span
                className={cn(
                  "w-full origin-bottom rounded-t-sm",
                  index === mine ? "bg-[#b3261e]" : "bg-foreground/20"
                )}
                // An empty step keeps a hairline, so the scale still reads.
                style={{
                  height: `${Math.max(3, (counts[index] / most) * 86)}%`,
                }}
                initial={{ scaleY: 0 }}
                animate={{ scaleY: 1 }}
                transition={{
                  duration: 0.5,
                  delay: 0.3 + index * 0.06,
                  ease: "easeOut",
                }}
              />
            </span>
            <span
              aria-hidden="true"
              className={cn(
                index === mine ? "text-foreground" : "text-foreground/55"
              )}
            >
              {label}
            </span>
          </li>
        ))}
      </ol>
      <p className="text-base text-foreground/55">
        questions asked (a hint counts as 3)
      </p>
    </div>
  )
}

const secondsUntil = (at: string) =>
  Math.max(0, Math.round((Date.parse(at) - Date.now()) / 1000))

/** Counts down to the next quest, then offers it. */
function NextQuest({ at }: { at: string }) {
  const [left, setLeft] = useState(() => secondsUntil(at))

  useEffect(() => {
    const timer = window.setInterval(() => setLeft(secondsUntil(at)), 1000)
    return () => window.clearInterval(timer)
  }, [at])

  if (left === 0) {
    return (
      <Button
        type="button"
        onClick={() => window.location.reload()}
        className="h-10 bg-foreground px-4 text-sm font-medium text-background hover:bg-foreground/85"
      >
        Begin the next quest
      </Button>
    )
  }
  const pad = (n: number) => String(n).padStart(2, "0")
  return (
    <p className={LABEL} role="timer" aria-label="Time until the next quest">
      Next quest in{" "}
      <span className="text-foreground tabular-nums">
        {pad(Math.floor(left / 3600))}:{pad(Math.floor((left % 3600) / 60))}:
        {pad(left % 60)}
      </span>
    </p>
  )
}

// One square per question, in the order asked: a spoiler-free picture of
// how the quest went.
const SHARE_SQUARE: Record<Band, string> = {
  cold: "🟦",
  cool: "🟩",
  warm: "🟧",
  hot: "🟥",
}

// The game has its own subdomain in production (sidequest.<site>), where it
// is the root page; everywhere else it is the /sidequest page of the site.
function gameUrl() {
  const { hostname, origin } = window.location
  return hostname.startsWith("sidequest.") ? origin : `${origin}/sidequest`
}

function shareText(number: number, turns: Turn[], hints: number) {
  const trail = [...turns]
    .sort((a, b) => a.order - b.order)
    .map((turn) => (turn.band ? SHARE_SQUARE[turn.band] : "⬜"))
    .join("")
  return [
    `SideQuest no. ${number}`,
    `Solved in ${plural(turns.length, "question")}${hints > 0 ? ` and ${plural(hints, "hint")}` : ""}`,
    trail,
    gameUrl(),
  ].join("\n")
}

function ShareScore({ text, hand = false }: { text: string; hand?: boolean }) {
  const [state, setState] = useState<"idle" | "copied" | "failed">("idle")

  const copy = async () => {
    try {
      await navigator.clipboard.writeText(text)
      setState("copied")
      track("result_shared")
    } catch {
      setState("failed")
    }
    window.setTimeout(() => setState("idle"), 2000)
  }

  const label =
    state === "copied"
      ? "Copied"
      : state === "failed"
        ? "Could not copy"
        : "Share result"
  // On the notepad it is drawn by hand, like the ask button.
  if (hand) {
    return (
      <button
        type="button"
        onClick={copy}
        className="h-7 -rotate-1 self-start rounded-[45%_55%_50%_50%/55%_50%_50%_45%] border-2 border-[#b3261e] px-3 leading-6 text-[#b3261e] lowercase transition-colors hover:bg-[#b3261e] hover:text-background"
      >
        {label}
      </button>
    )
  }
  return (
    <Button
      type="button"
      variant="outline"
      onClick={copy}
      className="h-10 border-foreground/20 bg-transparent px-3.5 text-sm font-medium"
    >
      {label}
    </Button>
  )
}
