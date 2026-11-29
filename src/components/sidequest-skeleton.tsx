import boardImage from "@/assets/sidequest/board.jpg"

/** The game before today's quest has arrived: the board and the notepad,
    with nothing written on them yet. Shown while the page's script loads
    and while the host is reached, so the page has its shape from the start. */
export function SideQuestSkeleton() {
  return (
    <div
      role="status"
      aria-label="Loading today's quest"
      className="flex flex-col gap-5 md:gap-6"
    >
      <header className="flex flex-col gap-1.5">
        <h1 className="font-quest text-2xl leading-none font-medium tracking-[-0.02em] md:text-[1.875rem]">
          SideQuest
        </h1>
        <p className="text-xs font-medium text-muted-foreground">
          A new lateral thinking mystery every day
        </p>
      </header>

      <div className="grid gap-5 md:grid-cols-[minmax(0,1.65fr)_minmax(0,1fr)] md:gap-6">
        <div
          className="relative flex flex-col items-center gap-6 px-2 py-6 shadow-[0_18px_40px_-18px_rgb(0_0_0/0.7)] [--frame:13px] sm:px-6 sm:[--frame:22px] md:py-8"
          style={{
            border: "var(--frame) solid transparent",
            borderImage: `url(${boardImage.src}) 62 60 56 62 fill / var(--frame) stretch`,
          }}
        >
          {/* The brief, not yet printed. */}
          <div className="flex w-full max-w-xl animate-pulse flex-col gap-3 bg-[#f6f1e4] px-6 py-7 shadow-[0_6px_14px_-6px_rgb(0_0_0/0.6)]">
            <span className="h-3 w-28 rounded-sm bg-[#22262e]/15" />
            <span className="h-4 w-full rounded-sm bg-[#22262e]/15" />
            <span className="h-4 w-11/12 rounded-sm bg-[#22262e]/15" />
            <span className="h-4 w-2/3 rounded-sm bg-[#22262e]/15" />
          </div>
          {/* The clues, face down. */}
          <div className="flex w-full flex-wrap justify-center gap-3 pb-10">
            {[-2.5, 2, -1.5].map((tilt) => (
              <span
                key={tilt}
                className="aspect-[5/3] w-[calc(50%-0.375rem)] max-w-40 animate-pulse bg-[#ece08e] shadow-[0_6px_10px_-6px_rgb(0_0_0/0.6)] sm:w-40"
                style={{ rotate: `${tilt}deg` }}
              />
            ))}
          </div>
        </div>

        {/* The notepad, still blank. On a phone the board is enough. */}
        <div className="sq-paper relative flex min-h-80 flex-col shadow-[0_18px_36px_-18px_rgb(0_0_0/0.75),0_1px_2px_rgb(0_0_0/0.35)] max-md:hidden md:rotate-[0.6deg]">
          <span className="h-6 shrink-0 bg-[#2a2d33] bg-[radial-gradient(circle,#0c0d10_0_3px,transparent_3.5px)] bg-[size:22px_24px] bg-[position:11px_0]" />
          <div className="sq-ruled flex-1" />
        </div>
      </div>
    </div>
  )
}
