"""SideQuest: a daily lateral thinking puzzle, framed as a quest.

A quest is a strange story with a hidden explanation. The player asks the
host yes-or-no questions, which uncover clues, and solves the quest by
putting them together and saying what happened. One quest a day, the same for everyone, one go each.

The server holds each game (store.py): what was asked, which objectives are
uncovered, how many hints were taken. The browser only says who it is and
what it wants to ask, and nothing hidden leaves the server before it is
earned.
"""

from datetime import date, datetime, time, timedelta
from time import monotonic
from typing import Annotated, Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Query, Response, status
from pydantic import BaseModel, Field

from resume_api.config import Settings, get_settings
from resume_api.game.feedback import (
    EVERYONE_DAILY,
    PLAYER_DAILY,
    Mailer,
    Report,
    Reports,
    get_mailer,
    get_reports,
)
from resume_api.game.host import Host, HostUnavailableError, Ruling, Turn, Verdict, get_host
from resume_api.game.library import Puzzles, get_puzzles
from resume_api.game.puzzles import CLOCK, Puzzle
from resume_api.game.store import (
    Game,
    GameOverError,
    Games,
    NoHintsLeftError,
    Profile,
    Stats,
    StoredTurn,
    get_games,
)
from resume_api.models import Error

MAX_TURNS = 100

router = APIRouter(prefix="/game", tags=["game"])

Band = Literal["cold", "cool", "warm", "hot"]

Player = Annotated[
    UUID,
    Header(
        alias="X-Player-Id",
        description="A random id the player's browser made up and keeps. There are no accounts.",
    ),
]
GamesDep = Annotated[Games, Depends(get_games)]
PuzzlesDep = Annotated[Puzzles, Depends(get_puzzles)]

Responses = dict[int | str, dict[str, Any]]

_NOT_FOUND: Responses = {404: {"model": Error, "description": "No such quest."}}
_NO_STORE: Responses = {503: {"model": Error, "description": "Games are not available."}}


class QuestView(BaseModel):
    """What the player sees before asking anything."""

    id: int
    number: int = Field(description="Which daily quest this is, counting from 1.")
    story: str = Field(description="The story, ending with the question to answer.")
    objectives: int = Field(description="How many objectives there are to uncover.")
    next_at: datetime = Field(description="When the next quest begins.")


class ObjectiveView(BaseModel):
    text: str | None = Field(description="Null until uncovered.")
    by: Literal["question", "hint"] | None = Field(
        description="How it was uncovered. Null until it is."
    )


class TurnView(BaseModel):
    question: str
    verdict: Verdict
    warmth: float | None = Field(
        description="How close the question is, 0 to 1. Null when the verdict is irrelevant."
    )
    band: Band | None
    found: int = Field(description="How many clues this uncovered.")
    solved: bool
    answer: bool = Field(
        default=False,
        description="A question that is itself the answer. Asked, so it did not solve.",
    )


class GameView(BaseModel):
    """A player's game as it stands. Every call that changes it returns this."""

    turns: list[TurnView] = Field(description="The questions so far, in the order asked.")
    objectives: list[ObjectiveView]
    hints_left: int
    solved: bool
    explanation: str | None = Field(description="The full explanation. Only when complete.")
    stats: Stats | None = Field(description="How everyone did. Only when complete.")
    player: Profile
    close: bool = Field(
        default=False,
        description=(
            "The go just made did not solve the quest, but came close. Said once, "
            "in answer to that go; it is not kept."
        ),
    )
    ready: bool = Field(
        default=False,
        description=(
            "A question the player asked is itself the answer, and the quest is "
            "not solved yet: saying it as the solution will solve it."
        ),
    )


class AskRequest(BaseModel):
    puzzle_id: int
    question: str = Field(min_length=1, max_length=300)
    intent: Literal["ask", "solve"] = Field(
        default="solve",
        description=(
            "'ask' puts a yes-or-no question, which never ends the quest. 'solve' "
            "says what happened, which is the only way to end it. A page from "
            "before there was a choice sends neither, and may solve with any go."
        ),
    )


class HintRequest(BaseModel):
    puzzle_id: int


def today() -> date:
    return datetime.now(CLOCK).date()


def _band(warmth: float) -> Band:
    if warmth >= 0.9:
        return "hot"
    if warmth >= 0.5:
        return "warm"
    if warmth >= 0.2:
        return "cool"
    return "cold"


def _hints_left(puzzle: Puzzle, game: Game) -> int:
    """A hint for every clue still hidden. Hints cannot finish the quest:
    that takes a theory."""
    if game.solved:
        return 0
    return len(puzzle.key_points) - len(game.found | set(game.hinted))


# When the day's count of questions was last read, and what it was: read
# again at most once a minute, not on every question.
_asked: dict[date, tuple[float, int]] = {}


def _within_budget(games: Games, settings: Settings) -> None:
    """Refuse the question if the host has ruled on its fill for today. The
    host is a paid model, and this is what bounds a day's bill."""
    day = today()
    seen = _asked.get(day)
    if seen is None or monotonic() - seen[0] > 60:
        start = datetime.combine(day, time.min, CLOCK)
        seen = (monotonic(), games.asked_since(start))
        _asked.clear()
        _asked[day] = seen
    if seen[1] >= settings.game_daily_cap:
        raise HostUnavailableError("The daily cap on questions is reached.")
    # Count this one too, so a burst inside the minute cannot run past it.
    _asked[day] = (seen[0], seen[1] + 1)


def _puzzle(puzzle_id: int, puzzles: Puzzles) -> Puzzle:
    puzzle = puzzles.get(puzzle_id)
    if puzzle is None:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such quest.")
    return puzzle


def _open(puzzle_id: int, puzzles: Puzzles) -> Puzzle:
    """The quest, if it is today's. Only today's can be played."""
    puzzle = _puzzle(puzzle_id, puzzles)
    if puzzle.id != puzzles.on(today()).id:
        raise HTTPException(status.HTTP_409_CONFLICT, "That quest has ended.")
    return puzzle


def _view(puzzle: Puzzle, player: UUID, game: Game, games: Games) -> GameView:
    found = game.found
    objectives = [
        ObjectiveView(
            text=point if game.solved or index in found or index in game.hinted else None,
            # A question that uncovers a hinted objective does not un-hint it.
            by="hint" if index in game.hinted else "question" if index in found else None,
        )
        for index, point in enumerate(puzzle.key_points)
    ]
    return GameView(
        turns=[
            TurnView(
                question=turn.question,
                verdict=turn.verdict,
                warmth=turn.warmth,
                band=None if turn.warmth is None else _band(turn.warmth),
                found=len(turn.found),
                solved=turn.solved,
                answer=turn.answer,
            )
            for turn in game.turns
        ],
        objectives=objectives,
        hints_left=_hints_left(puzzle, game),
        solved=game.solved,
        explanation=puzzle.explanation if game.solved else None,
        stats=games.stats(puzzle.id, player) if game.solved else None,
        player=games.profile(player, today()),
        ready=not game.solved and any(turn.answer for turn in game.turns),
    )


def _quest(puzzle: Puzzle, day: date, puzzles: Puzzles) -> QuestView:
    return QuestView(
        id=puzzle.id,
        number=puzzles.number(day),
        story=puzzle.story,
        objectives=len(puzzle.key_points),
        next_at=datetime.combine(day + timedelta(days=1), time.min, CLOCK),
    )


@router.get("/quest", summary="Today's quest")
def todays_quest(puzzles: PuzzlesDep) -> QuestView:
    """The story only. One quest a day, turning over at midnight in Toronto
    for everyone."""
    day = today()
    return _quest(puzzles.on(day), day, puzzles)


class TodayView(BaseModel):
    """Everything the page needs to open: the quest, and the player's game."""

    quest: QuestView
    game: GameView


@router.get("/today", summary="Today's quest and the player's game on it", responses=_NO_STORE)
def todays_game(player: Player, games: GamesDep, puzzles: PuzzlesDep) -> TodayView:
    """What `/quest` and `/state` say, in one answer, so the page opens on
    one request."""
    day = today()
    puzzle = puzzles.on(day)
    return TodayView(
        quest=_quest(puzzle, day, puzzles),
        game=_view(puzzle, player, games.load(puzzle.id, player), games),
    )


@router.get(
    "/state",
    summary="The player's game on a quest",
    responses=_NOT_FOUND | _NO_STORE,
)
def state(
    puzzle_id: Annotated[int, Query(description="Id of a quest.")],
    player: Player,
    games: GamesDep,
    puzzles: PuzzlesDep,
) -> GameView:
    """Where the player left off, so a reload picks the game back up. Empty
    if they have not started."""
    puzzle = _puzzle(puzzle_id, puzzles)
    return _view(puzzle, player, games.load(puzzle.id, player), games)


@router.post(
    "/ask",
    summary="Ask the host a question, or say what happened",
    responses=_NOT_FOUND
    | {
        409: {
            "model": Error,
            "description": "The quest is complete or has ended, or no questions are left.",
        },
        503: {"model": Error, "description": "The host or the games are not available."},
    },
)
def ask(
    body: AskRequest,
    player: Player,
    host: Annotated[Host, Depends(get_host)],
    games: GamesDep,
    puzzles: PuzzlesDep,
    settings: Annotated[Settings, Depends(get_settings)],
) -> GameView:
    """One go at the host: a yes-or-no question, or a statement of what
    happened.

    A question uncovers the clues it confirms and never ends the quest,
    however many it finds and even if it is the answer. The quest is solved
    by saying what happened: one statement that has the heart of the
    explanation, or every clue there is."""
    puzzle = _open(body.puzzle_id, puzzles)
    game = games.load(puzzle.id, player)
    if game.solved:
        raise HTTPException(status.HTTP_409_CONFLICT, "You already completed this quest.")
    if len(game.turns) >= MAX_TURNS:
        raise HTTPException(status.HTTP_409_CONFLICT, "No questions left.")

    _within_budget(games, settings)

    question = body.question.strip()
    everything = set(range(len(puzzle.key_points)))
    known = game.found | set(game.hinted)
    if body.intent == "solve" and any(
        turn.answer and turn.question.casefold() == question.casefold() for turn in game.turns
    ):
        # Already ruled the answer when it was asked: no second opinion.
        ruling = Ruling(verdict="yes", closeness=5, solved=True)
    else:
        history = [Turn(question=turn.question, verdict=turn.verdict) for turn in game.turns]
        ruling = host.rule(puzzle, history, question)
    stated = set(ruling.found) & everything
    # Whatever the verdict: a statement of what happened is not a yes-or-no
    # question, and the host may well call it one that cannot be answered.
    answer = ruling.solved or stated == everything
    solved = answer and body.intent == "solve"
    # Only a yes uncovers anything: a no or a shrug confirms nothing.
    uncovered = stated if ruling.verdict == "yes" else set()
    if solved:
        # A solve is a yes by definition, as close as it gets, and it
        # uncovers whatever was left.
        turn = StoredTurn(
            question=question,
            verdict="yes",
            warmth=1.0,
            found=sorted(everything - known),
            solved=True,
        )
    elif ruling.verdict == "irrelevant":
        turn = StoredTurn(
            question=question, verdict="irrelevant", warmth=None, solved=False, answer=answer
        )
    else:
        turn = StoredTurn(
            question=question,
            verdict=ruling.verdict,
            warmth=round(ruling.closeness / 5, 2),
            found=sorted(uncovered - known),
            solved=False,
            answer=answer,
        )
    try:
        games.add_turn(puzzle.id, player, turn)
    except GameOverError:
        raise HTTPException(status.HTTP_409_CONFLICT, "You already completed this quest.") from None
    # What was just written, added to what was read: no need to read it back.
    game.turns.append(turn)
    view = _view(puzzle, player, game, games)
    view.close = ruling.close and not solved and not answer
    return view


@router.post(
    "/hint",
    summary="Use a hint to uncover an objective",
    responses=_NOT_FOUND
    | _NO_STORE
    | {
        409: {
            "model": Error,
            "description": "No hints left, or the quest is complete or has ended.",
        }
    },
)
def hint(body: HintRequest, player: Player, games: GamesDep, puzzles: PuzzlesDep) -> GameView:
    """Uncovers the first clue the player has not found. A hint costs as much
    as three questions, and cannot solve the quest: the player still has to
    say what happened."""
    puzzle = _open(body.puzzle_id, puzzles)
    game = games.load(puzzle.id, player)
    known = game.found | set(game.hinted)
    hidden = [index for index in range(len(puzzle.key_points)) if index not in known]
    try:
        if game.solved:
            raise GameOverError
        if _hints_left(puzzle, game) == 0:
            raise NoHintsLeftError
        games.take_hint(puzzle.id, player, hidden[0], limit=len(puzzle.key_points))
    except NoHintsLeftError:
        raise HTTPException(status.HTTP_409_CONFLICT, "No hints left.") from None
    except GameOverError:
        raise HTTPException(status.HTTP_409_CONFLICT, "You already completed this quest.") from None
    game.hinted.append(hidden[0])
    return _view(puzzle, player, game, games)


@router.get(
    "/stats",
    summary="How everyone did on a quest",
    responses=_NOT_FOUND | _NO_STORE,
)
def stats(
    puzzle_id: Annotated[int, Query(description="Id of a quest.")],
    games: GamesDep,
    puzzles: PuzzlesDep,
) -> Stats:
    return games.stats(_puzzle(puzzle_id, puzzles).id, None)


@router.post(
    "/feedback",
    summary="Send a bug report or feedback",
    status_code=status.HTTP_204_NO_CONTENT,
    responses={
        429: {"model": Error, "description": "Too many reports today."},
        503: {"model": Error, "description": "Reports are not being taken right now."},
    },
)
def feedback(
    body: Report,
    player: Player,
    reports: Annotated[Reports, Depends(get_reports)],
    mailer: Annotated[Mailer, Depends(get_mailer)],
    agent: Annotated[str, Header(alias="User-Agent", include_in_schema=False)] = "",
) -> Response:
    """Kept, then emailed to whoever runs the game. A player can send a few a
    day."""
    if body.website:
        # Filled in by something that is not a person. Told nothing.
        return Response(status_code=status.HTTP_204_NO_CONTENT)
    started = datetime.combine(today(), time.min, CLOCK)
    mine, everyones = reports.sent_since(started, player)
    if mine >= PLAYER_DAILY or everyones >= EVERYONE_DAILY:
        raise HTTPException(
            status.HTTP_429_TOO_MANY_REQUESTS, "That is a lot of reports for one day. Thank you."
        )
    report = body.model_copy(update={"message": body.message.strip()})
    reports.keep(report, player, agent[:300])
    mailer.send(report, player, agent[:300])
    return Response(status_code=status.HTTP_204_NO_CONTENT)
