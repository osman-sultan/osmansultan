import { MotionConfig, motion } from "motion/react"

// Three banks of mist, each drifting at its own pace and never in step.
const BANKS = [
  { left: "-14vw", bottom: "-18vh", duration: 34, delay: 0 },
  { left: "24vw", bottom: "-24vh", duration: 46, delay: -20 },
  { left: "58vw", bottom: "-18vh", duration: 40, delay: -12 },
]

/** Mist drifting along the foot of the page. Still, if motion is reduced. */
export function Mist() {
  return (
    <MotionConfig reducedMotion="user">
      <div
        aria-hidden="true"
        className="pointer-events-none fixed inset-x-0 bottom-0 -z-[5] h-[46vh] overflow-hidden [mask-image:linear-gradient(to_top,black_30%,transparent)]"
      >
        {BANKS.map((bank) => (
          <motion.span
            key={bank.left}
            className="absolute h-[44vh] w-[62vw] rounded-full bg-[radial-gradient(closest-side,var(--sq-mist),transparent)] blur-[36px]"
            style={{ left: bank.left, bottom: bank.bottom }}
            animate={{
              x: ["-9vw", "9vw"],
              y: ["0vh", "-3vh"],
              scale: [1, 1.15],
            }}
            transition={{
              duration: bank.duration,
              delay: bank.delay,
              ease: "easeInOut",
              repeat: Infinity,
              repeatType: "mirror",
            }}
          />
        ))}
      </div>
    </MotionConfig>
  )
}
