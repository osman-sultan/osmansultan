import { useState } from "react"
import { ChatCircleDotsIcon } from "@phosphor-icons/react"
import { useForm } from "@tanstack/react-form"
import * as z from "zod"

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
import {
  Field,
  FieldDescription,
  FieldError,
  FieldGroup,
  FieldLabel,
  FieldLegend,
  FieldSet,
} from "@/components/ui/field"
import { Input } from "@/components/ui/input"
import { Textarea } from "@/components/ui/textarea"
import { cn } from "@/lib/utils"

const KINDS = [
  ["bug", "A bug"],
  ["feedback", "Feedback"],
  ["idea", "An idea"],
] as const

const MESSAGE_MAX = 2000

// The API checks all of this again (backend: game/feedback.py).
const schema = z.object({
  kind: z.enum(["bug", "feedback", "idea"]),
  message: z
    .string()
    .trim()
    .min(10, "Tell us a little more: at least 10 characters.")
    .max(MESSAGE_MAX, `Keep it under ${MESSAGE_MAX} characters.`),
  email: z.union([
    z.literal(""),
    z.email("That does not look like an email address."),
  ]),
  // Hidden from people. Whatever fills it in is not one.
  website: z.string(),
})

export type FeedbackBody = {
  kind: "bug" | "feedback" | "idea"
  message: string
  email: string | null
  quest: number
  website: string
}

// Ink on the paper the form is laid on, whatever the page's theme.
const INPUT =
  "border-[#22262e]/30 bg-white/60 text-sm text-[#22262e] placeholder:text-[#22262e]/40 focus-visible:border-[#22262e]/70 focus-visible:ring-[#22262e]/15 md:text-sm dark:bg-white/60"

/** A bug report or a thought about the game, sent to whoever runs it. The
    button that opens it, and the sheet of paper it is written on. */
export function Feedback({
  quest,
  onSend,
}: {
  quest: number
  /** Sends the report; throws with a message to show if it could not. */
  onSend: (body: FeedbackBody) => Promise<void>
}) {
  const [open, setOpen] = useState(false)
  const [sent, setSent] = useState(false)
  const [failure, setFailure] = useState<string | null>(null)

  const form = useForm({
    defaultValues: {
      kind: "bug" as FeedbackBody["kind"],
      message: "",
      email: "",
      website: "",
    },
    validators: { onSubmit: schema },
    onSubmit: async ({ value }) => {
      setFailure(null)
      try {
        await onSend({
          kind: value.kind,
          message: value.message.trim(),
          email: value.email || null,
          quest,
          website: value.website,
        })
        setSent(true)
      } catch (e) {
        setFailure((e as Error).message)
      }
    },
  })

  return (
    <>
      <Button
        type="button"
        variant="outline"
        size="sm"
        onClick={() => {
          setSent(false)
          setFailure(null)
          form.reset()
          setOpen(true)
        }}
        title="Report a bug or send feedback"
        className="gap-1.5 rounded-full border-foreground/30 bg-transparent px-3 max-md:h-9"
      >
        <ChatCircleDotsIcon aria-hidden="true" className="size-4" />
        Feedback
      </Button>

      <Dialog open={open} onOpenChange={setOpen}>
        <DialogContent
          overlayClassName="bg-black/60"
          className="sq-paper max-h-[calc(100dvh-1.5rem)] gap-4 overflow-y-auto rounded-none p-5 font-heading text-sm shadow-[0_24px_48px_-16px_rgb(0_0_0/0.8)] ring-0 sm:max-w-md sm:p-7"
        >
          <DialogHeader>
            <DialogTitle className="font-quest text-2xl font-medium">
              {sent ? "Thank you" : "Report a bug or send feedback"}
            </DialogTitle>
            <DialogDescription className="text-sm">
              {sent
                ? "Your note has been sent."
                : "Something broken, unfair or confusing? An idea? It all gets read."}
            </DialogDescription>
          </DialogHeader>

          {sent ? (
            <DialogFooter>
              <DialogClose
                render={
                  <Button className="h-10 shrink-0 bg-foreground px-5 text-sm font-medium text-background hover:bg-foreground/85" />
                }
              >
                Back to the game
              </DialogClose>
            </DialogFooter>
          ) : (
            <form
              noValidate
              onSubmit={(event) => {
                event.preventDefault()
                void form.handleSubmit()
              }}
            >
              <FieldGroup className="gap-4">
                <form.Field
                  name="kind"
                  children={(field) => (
                    <FieldSet className="gap-2">
                      <FieldLegend variant="label" className="text-sm">
                        What is it?
                      </FieldLegend>
                      <div
                        role="radiogroup"
                        aria-label="What is it?"
                        className="flex flex-wrap gap-2"
                      >
                        {KINDS.map(([value, label]) => (
                          <button
                            key={value}
                            type="button"
                            role="radio"
                            aria-checked={field.state.value === value}
                            onClick={() => field.handleChange(value)}
                            className={cn(
                              "h-9 rounded-md border px-3 text-sm transition-colors focus-visible:ring-2 focus-visible:ring-[#22262e]/25 focus-visible:outline-none",
                              field.state.value === value
                                ? "border-[#22262e] bg-[#22262e] text-[#f6f1e4]"
                                : "border-[#22262e]/30 bg-white/40 hover:border-[#22262e]/60"
                            )}
                          >
                            {label}
                          </button>
                        ))}
                      </div>
                    </FieldSet>
                  )}
                />

                <form.Field
                  name="message"
                  children={(field) => {
                    const invalid =
                      field.state.meta.isTouched && !field.state.meta.isValid
                    return (
                      <Field data-invalid={invalid}>
                        <FieldLabel
                          htmlFor="feedback-message"
                          className="text-sm"
                        >
                          What happened, or what do you think?
                        </FieldLabel>
                        <Textarea
                          id="feedback-message"
                          name={field.name}
                          value={field.state.value}
                          onBlur={field.handleBlur}
                          onChange={(event) =>
                            field.handleChange(event.target.value)
                          }
                          aria-invalid={invalid}
                          required
                          minLength={10}
                          maxLength={MESSAGE_MAX}
                          placeholder="I asked … and expected …, but …"
                          className={cn(
                            INPUT,
                            "max-h-60 min-h-28 overflow-y-auto"
                          )}
                        />
                        {invalid && (
                          <FieldError errors={field.state.meta.errors} />
                        )}
                      </Field>
                    )
                  }}
                />

                <form.Field
                  name="email"
                  children={(field) => {
                    const invalid =
                      field.state.meta.isTouched && !field.state.meta.isValid
                    return (
                      <Field data-invalid={invalid}>
                        <FieldLabel
                          htmlFor="feedback-email"
                          className="text-sm"
                        >
                          Your email{" "}
                          <span className="font-normal text-muted-foreground">
                            (optional)
                          </span>
                        </FieldLabel>
                        <Input
                          id="feedback-email"
                          name={field.name}
                          type="email"
                          value={field.state.value}
                          onBlur={field.handleBlur}
                          onChange={(event) =>
                            field.handleChange(event.target.value)
                          }
                          aria-invalid={invalid}
                          autoComplete="email"
                          maxLength={254}
                          placeholder="you@example.com"
                          className={cn(INPUT, "h-9")}
                        />
                        <FieldDescription className="text-xs">
                          Only if you would like a reply.
                        </FieldDescription>
                        {invalid && (
                          <FieldError errors={field.state.meta.errors} />
                        )}
                      </Field>
                    )
                  }}
                />

                {/* Not for people: off screen, out of the tab order, and
                    hidden from screen readers. */}
                <form.Field
                  name="website"
                  children={(field) => (
                    <div aria-hidden="true" className="absolute -left-[200vw]">
                      <label htmlFor="feedback-website">Website</label>
                      <input
                        id="feedback-website"
                        name="website"
                        tabIndex={-1}
                        autoComplete="off"
                        value={field.state.value}
                        onChange={(event) =>
                          field.handleChange(event.target.value)
                        }
                      />
                    </div>
                  )}
                />

                <p className="text-xs text-muted-foreground">
                  Sent with the quest number, your browser type and your
                  anonymous game id, so a bug can be looked into.
                </p>

                {failure && (
                  <p role="alert" className="text-sm text-[#b3261e]">
                    {failure}
                  </p>
                )}

                <form.Subscribe
                  selector={(state) => state.isSubmitting}
                  children={(sending) => (
                    <DialogFooter>
                      <Button
                        type="submit"
                        disabled={sending}
                        className="h-10 shrink-0 bg-foreground px-5 text-sm font-medium text-background hover:bg-foreground/85"
                      >
                        {sending ? "Sending…" : "Send"}
                      </Button>
                    </DialogFooter>
                  )}
                />
              </FieldGroup>
            </form>
          )}
        </DialogContent>
      </Dialog>
    </>
  )
}
