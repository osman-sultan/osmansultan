import { Button } from "@/components/ui/button"
import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogFooter,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog"
import { markHelpSeen } from "@/lib/sidequest-help"

/** How to play, as a sheet of paper laid over the page. Shown once, the
    first time, and again whenever the help button asks for it. Each step
    has a small copy of the real thing beside it, so it is recognised on
    the page afterwards. */
export function HowToPlay({
  open,
  onClose,
}: {
  open: boolean
  onClose: () => void
}) {
  return (
    <Dialog
      open={open}
      // However it is closed (the button, Escape, a click outside), it
      // counts as seen.
      onOpenChange={(next) => {
        if (next) return
        markHelpSeen()
        onClose()
      }}
    >
      <DialogContent
        // A sheet of paper, like the rest of the game, over a dimmed page.
        overlayClassName="bg-black/60"
        className="sq-paper max-h-[calc(100dvh-1.5rem)] -rotate-[0.4deg] gap-4 overflow-y-auto rounded-none p-5 font-heading text-sm shadow-[0_24px_48px_-16px_rgb(0_0_0/0.8)] ring-0 sm:max-w-md sm:p-7"
      >
        <DialogHeader>
          <DialogTitle className="font-quest text-2xl font-medium">
            How to play
          </DialogTitle>
          <DialogDescription className="text-sm">
            A lateral thinking puzzle. One new mystery every day.
          </DialogDescription>
        </DialogHeader>

        {/* What lateral thinking is, in Wikipedia's words. */}
        <blockquote
          cite="https://en.wikipedia.org/wiki/Lateral_thinking"
          className="border-l-2 border-foreground/25 pl-3 font-quest text-sm leading-snug"
        >
          Lateral thinking is a manner of solving problems using an indirect and
          creative approach via reasoning that is not immediately obvious.{" "}
          <a
            href="https://en.wikipedia.org/wiki/Lateral_thinking"
            target="_blank"
            rel="noreferrer"
            className="font-heading text-xs text-muted-foreground underline underline-offset-3 hover:text-foreground"
          >
            Wikipedia
          </a>
        </blockquote>

        <ol className="flex flex-col gap-3">
          <Step
            number={1}
            title="Read the mystery"
            text="Something odd happened. Work out why."
          >
            <span className="block w-full bg-white/70 px-2 py-1 font-quest text-[0.6875rem] leading-snug text-[#22262e] shadow-[0_2px_4px_rgb(0_0_0/0.25)]">
              A man orders soup, tastes it, and leaves. Why?
            </span>
          </Step>
          <Step
            number={2}
            title="Ask yes or no questions"
            text="Each answer also says how close you are, from cold to hot."
            below
          >
            {/* Three columns, so the answers line up under each other. */}
            <span className="grid w-full grid-cols-[minmax(0,1fr)_3.25rem_4.75rem] gap-x-2 font-hand text-[0.9375rem] leading-6 text-[#22262e]">
              {(
                [
                  [
                    "Was the soup too cold?",
                    "✗ No",
                    "text-[#b3261e]",
                    "cold 12%",
                    "text-sky-700",
                  ],
                  [
                    "Was something wrong with him?",
                    "✓ Yes",
                    "text-[#1f7a3d]",
                    "warm 64%",
                    "text-amber-600",
                  ],
                ] as const
              ).map(([question, answer, ink, band, heat]) => (
                <span
                  key={question}
                  className="col-span-3 grid grid-cols-subgrid items-baseline border-b border-[#c5d3e6]"
                >
                  <span>{question}</span>
                  <b className={ink}>{answer}</b>
                  <span className={`text-right ${heat}`}>{band}</span>
                </span>
              ))}
            </span>
          </Step>
          <Step
            number={3}
            title="Clues appear as you go"
            text="A question that hits on something true flips a sticky note."
          >
            <span className="flex w-full justify-center gap-2 font-hand text-[#22262e]">
              <span className="flex size-10 -rotate-3 items-center justify-center bg-[#ece08e] text-2xl text-[#22262e]/45 shadow-[0_3px_5px_-2px_rgb(0_0_0/0.5)]">
                ?
              </span>
              <span className="flex size-10 rotate-2 items-center justify-center bg-[#ffe870] px-1 text-center text-[0.625rem] leading-none shadow-[0_3px_5px_-2px_rgb(0_0_0/0.5)]">
                He was ill
              </span>
            </span>
          </Step>
          <Step
            number={4}
            title="Solve it"
            text="When you know, write what happened and press Solve it."
            below
          >
            <span className="flex w-full flex-wrap items-center justify-between gap-x-3 gap-y-1 font-hand text-[#22262e]">
              <span className="min-w-0 flex-1 basis-48 border-b border-[#c5d3e6] text-[0.9375rem] leading-6">
                He could not taste it, so he knew he was ill.
              </span>
              <span className="rounded-md border-2 border-[#b3261e] px-2.5 text-lg leading-6 text-[#b3261e]">
                Solve it
              </span>
            </span>
          </Step>
        </ol>

        {/* What the game is inspired by, and where its puzzles come from. */}
        <p className="pt-2 text-xs text-muted-foreground">
          Inspired by{" "}
          <a
            href="https://arxiv.org/abs/2308.10855"
            target="_blank"
            rel="noreferrer"
            className="text-foreground underline underline-offset-3 hover:text-link"
          >
            LatEval
          </a>
          , a study of lateral thinking puzzles led by researchers at Tsinghua
          University, which is also where these puzzles come from.
        </p>

        <DialogFooter>
          <DialogClose
            render={
              <Button className="h-10 shrink-0 bg-foreground px-5 text-sm font-medium text-background hover:bg-foreground/85" />
            }
          >
            Start playing
          </DialogClose>
        </DialogFooter>
      </DialogContent>
    </Dialog>
  )
}

/** One step: a small picture of the real thing, then what to do. A picture
    too wide to sit beside the words goes below them. */
function Step({
  number,
  title,
  text,
  below = false,
  children,
}: {
  number: number
  title: string
  text: string
  below?: boolean
  children: React.ReactNode
}) {
  const words = (
    <span className="flex min-w-0 flex-col gap-0.5">
      <span className="font-medium">
        {number}. {title}
      </span>
      <span className="text-muted-foreground">{text}</span>
    </span>
  )
  if (below)
    return (
      <li className="flex flex-col gap-2">
        {words}
        <span aria-hidden="true" className="flex w-full">
          {children}
        </span>
      </li>
    )
  return (
    <li className="flex items-center gap-4">
      <span
        aria-hidden="true"
        className="flex w-24 shrink-0 items-center justify-center sm:w-28"
      >
        {children}
      </span>
      {words}
    </li>
  )
}
