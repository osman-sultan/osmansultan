"""Running the game: the puzzles, the calendar, and how each puzzle plays.

Everything here needs the admin session, the same one the resume's admin
page signs in for.
"""

from datetime import date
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
PuzzleId = Annotated[int, Path(description="Id of a puzzle, as listed by `/game/admin/puzzles`.")]
Day = Annotated[date, Path(description="A day to come, by the game's clock.")]

Responses = dict[int | str, dict[str, Any]]

_NO_PUZZLE: Responses = {404: {"model": Error, "description": "No such puzzle."}}
_TOO_LATE: Responses = {
    409: {"model": Error, "description": "The day has begun or passed; its puzzle is fixed."}
}


class Created(BaseModel):
    id: int


class Scheduled(BaseModel):
    puzzle_id: int = Field(description="The puzzle to run that day.")


def _to_come(day: date) -> date:
    if day <= routes.today():
        raise HTTPException(
            status.HTTP_409_CONFLICT, "That day has begun or passed; its puzzle is fixed."
        )
    return day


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


@router.put(
    "/schedule/{day}",
    summary="Schedule a puzzle for a day",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_NO_PUZZLE | _TOO_LATE,
)
def schedule(day: Day, body: Scheduled, puzzles: PuzzlesDep) -> Response:
    """Puts the puzzle on a day to come, in place of whatever was there."""
    if not puzzles.schedule(_to_come(day), body.puzzle_id):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "No such puzzle.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.delete(
    "/schedule/{day}",
    summary="Clear a day's schedule",
    status_code=status.HTTP_204_NO_CONTENT,
    responses=_TOO_LATE | {404: {"model": Error, "description": "Nothing is scheduled that day."}},
)
def unschedule(day: Day, puzzles: PuzzlesDep) -> Response:
    """The day goes back to taking whichever puzzle has waited longest."""
    if not puzzles.unschedule(_to_come(day)):
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Nothing is scheduled that day.")
    return Response(status_code=status.HTTP_204_NO_CONTENT)
