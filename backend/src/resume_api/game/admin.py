"""Running the game: the puzzles, the calendar, and how each puzzle plays.

Everything here needs the admin session, the same one the resume's admin
page signs in for.
"""

from datetime import date, datetime, time
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Path, Query, Response, status
from pydantic import BaseModel, Field

from resume_api.auth import require_admin
from resume_api.game import routes
from resume_api.game.library import (
    PuzzleDraft,
    PuzzleRecord,
    Puzzles,
    Upcoming,
    get_puzzles,
)
from resume_api.game.puzzles import CLOCK
from resume_api.game.store import Games, get_games
from resume_api.models import Error

router = APIRouter(
    prefix="/game/admin",
    tags=["game admin"],
    dependencies=[Depends(require_admin)],
    responses={
        401: {"model": Error, "description": "Not signed in."},
        403: {"model": Error, "description": "A page on another site sent the request."},
        503: {"model": Error, "description": "The game's database is not available."},
    },
)

PuzzlesDep = Annotated[Puzzles, Depends(get_puzzles)]
GamesDep = Annotated[Games, Depends(get_games)]
PuzzleId = Annotated[int, Path(description="Id of a puzzle, as listed by `/game/admin/puzzles`.")]
Day = Annotated[
    date,
    Path(description="A day to come, or today if nobody has played yet. By the game's clock."),
]

Responses = dict[int | str, dict[str, Any]]

_NO_PUZZLE: Responses = {404: {"model": Error, "description": "No such puzzle."}}
_TOO_LATE: Responses = {
    409: {"model": Error, "description": "The day has passed, or people are playing its quest."}
}


class Created(BaseModel):
    id: int


class Scheduled(BaseModel):
    puzzle_id: int = Field(description="The puzzle to run that day.")


def _open_to_change(day: date, games: Games) -> date:
    """A day to come, or today while nobody has asked the host anything yet.
    Once people are playing a day's quest, its puzzle stays."""
    today = routes.today()
    if day > today:
        return day
    started = datetime.combine(today, time.min, CLOCK)
    if day == today and games.asked_since(started) == 0:
        return day
    raise HTTPException(
        status.HTTP_409_CONFLICT,
        "People are playing today's quest; its puzzle is fixed."
        if day == today
        else "That day has passed; its puzzle is fixed.",
    )


@router.get("/puzzles", summary="Every puzzle, with when it ran and how people did")
def list_puzzles(puzzles: PuzzlesDep) -> list[PuzzleRecord]:
    """The whole library. `mean_score` is the difficulty as played: the
    average of questions plus three per hint, over everyone who solved it."""
    return puzzles.records()


@router.get("/calendar", summary="The days ahead")
def calendar(
    puzzles: PuzzlesDep,
    days: Annotated[int, Query(ge=1, le=60, description="How many days, from today.")] = 14,
) -> list[Upcoming]:
    """Today and the days after it: the puzzle fixed for each, or the one it
    would take if nothing is scheduled. Today's is fixed once anyone has
    opened the game."""
    return puzzles.upcoming(routes.today(), days)


@router.post("/puzzles", summary="Add a puzzle", status_code=status.HTTP_201_CREATED)
def create_puzzle(draft: PuzzleDraft, puzzles: PuzzlesDep) -> Created:
    """It joins the puzzles waiting for a day, unless it is scheduled for one."""
    return Created(id=puzzles.create(draft))


@router.put(
    "/puzzles/{puzzle_id}",
    summary="Edit a puzzle",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_NO_PUZZLE,
)
def update_puzzle(puzzle_id: PuzzleId, draft: PuzzleDraft, puzzles: PuzzlesDep) -> Response:
    """Replaces its story, explanation and clues. Players see the change
    within a minute, even on the day it is running, so mind today's."""
    if not puzzles.update(puzzle_id, draft):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such puzzle.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


class Order(BaseModel):
    puzzle_ids: list[int] = Field(
        min_length=1,
        max_length=2000,
        description="Puzzles to put at the front of the queue, in the order they should run.",
    )


@router.put(
    "/queue",
    summary="Reorder the queue",
    status_code=status.HTTP_204_NO_CONTENT,
)
def reorder(body: Order, puzzles: PuzzlesDep) -> Response:
    """The queue is the order the days ahead run in: each day with no puzzle
    yet takes the one at the front. The puzzles listed take the front, in
    this order; any left out keep their order behind them."""
    puzzles.reorder(list(dict.fromkeys(body.puzzle_ids)))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.put(
    "/schedule/{day}",
    summary="Schedule a puzzle for a day",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_NO_PUZZLE | _TOO_LATE,
)
def schedule(day: Day, body: Scheduled, puzzles: PuzzlesDep, games: GamesDep) -> Response:
    """Puts the puzzle on the day, in place of whatever was there."""
    if not puzzles.schedule(_open_to_change(day, games), body.puzzle_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such puzzle.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/schedule/{day}",
    summary="Clear a day's schedule",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_TOO_LATE | {404: {"model": Error, "description": "Nothing is scheduled that day."}},
)
def unschedule(day: Day, puzzles: PuzzlesDep, games: GamesDep) -> Response:
    """The day goes back to taking whichever puzzle has waited longest."""
    if not puzzles.unschedule(_open_to_change(day, games)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nothing is scheduled that day.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
