"""Where games are kept: Postgres, one row per player per quest.

The server holds the game. Every question and hint is counted here as it
happens, and a result is read back from those counts, so there is nothing a
browser could send to claim a score it did not earn.

There are no accounts. A player is a random id their browser made up and
keeps. That makes a quest one go per browser, not per person: someone who
clears their storage can play it again as a stranger.
"""

from datetime import date, datetime, timedelta
from math import isqrt
from typing import Annotated, Literal, Protocol
from uuid import UUID

import psycopg
from fastapi import Depends
from pydantic import BaseModel, Field

from resume_api.game.db import Database, get_database
from resume_api.game.host import Verdict
from resume_api.game.puzzles import CLOCK

Tier = Literal["common", "rare", "epic", "legendary"]

# A hint costs as much as this many questions.
HINT_COST = 3
# With fewer other players than this, a result is graded on its own.
ENOUGH_PLAYERS = 4


class StoredTurn(BaseModel):
    question: str
    verdict: Verdict
    warmth: float | None
    found: list[int] = []
    solved: bool
    # A question that was itself the answer: asked, so it did not solve.
    answer: bool = False


class Game(BaseModel):
    """A player's go at a quest so far. Empty if they have not started."""

    turns: list[StoredTurn] = []
    hinted: list[int] = []

    @property
    def solved(self) -> bool:
        return any(turn.solved for turn in self.turns)

    @property
    def found(self) -> set[int]:
        return {index for turn in self.turns for index in turn.found}


def score_of(questions: int, hints: int) -> int:
    """Lower is better."""
    return questions + HINT_COST * hints


def xp_for(score: int) -> int:
    return max(20, 100 - 5 * (score - 1))


def level_of(xp: int) -> int:
    """Level 2 at 100 experience, 3 at 400, 4 at 900."""
    return isqrt(xp // 100) + 1


class Result(BaseModel):
    questions: int = Field(description="Questions asked, the completing one included.")
    hints: int
    score: int = Field(description="Questions plus 3 per hint. Lower is better.")
    xp: int = Field(description="Experience earned for this quest.")
    tier: Tier = Field(
        description=(
            "How the result ranks: against everyone else's once enough have played, "
            "on its own until then."
        )
    )


class Bar(BaseModel):
    score: int
    players: int


class Stats(BaseModel):
    """How a quest went for everyone who has completed it."""

    players: int
    mean_score: float | None = Field(description="Null until someone has completed it.")
    distribution: list[Bar] = Field(description="Players by score, best first.")
    you: Result | None = Field(description="The asking player's own result, if they have one.")
    beat: float | None = Field(
        description=(
            "Share of the other players you scored better than, 0 to 1. "
            "Null without a result of your own or anyone to compare with."
        )
    )


class Profile(BaseModel):
    """A player's record across quests."""

    cleared: int = 0
    xp: int = 0
    level: int = 1
    streak: int = Field(default=0, description="Days in a row with a quest completed.")


class GameOverError(Exception):
    """The player already completed this quest."""


class NoHintsLeftError(Exception):
    """The player has had every hint this quest allows."""


class Games(Protocol):
    def load(self, puzzle_id: int, player_id: UUID) -> Game: ...

    def add_turn(self, puzzle_id: int, player_id: UUID, turn: StoredTurn) -> None:
        """Keeps the question. If it completes the quest, the score and
        experience are worked out and kept with it. Raises GameOverError if
        the quest is already complete."""
        ...

    def take_hint(self, puzzle_id: int, player_id: UUID, objective: int, limit: int) -> None:
        """Marks one objective as revealed by a hint. Raises NoHintsLeftError
        at the limit, GameOverError once complete."""
        ...

    def stats(self, puzzle_id: int, player_id: UUID | None) -> Stats: ...

    def profile(self, player_id: UUID, today: date) -> Profile: ...

    def asked_since(self, moment: datetime) -> int:
        """How many questions everyone has put to the host since then."""
        ...


def _tier(score: int, beat: float | None, others: int) -> Tier:
    if beat is not None and others >= ENOUGH_PLAYERS:
        if beat >= 0.9:
            return "legendary"
        if beat >= 0.6:
            return "epic"
        return "rare" if beat >= 0.3 else "common"
    if score <= 4:
        return "legendary"
    if score <= 8:
        return "epic"
    return "rare" if score <= 14 else "common"


def summarise(distribution: list[Bar], mine: tuple[int, int] | None) -> Stats:
    """`mine` is the asking player's (questions, hints), if they have a result."""
    players = sum(bar.players for bar in distribution)
    total = sum(bar.score * bar.players for bar in distribution)
    you, beat = None, None
    if mine is not None:
        questions, hints = mine
        score = score_of(questions, hints)
        if players > 1:
            worse = sum(bar.players for bar in distribution if bar.score > score)
            beat = round(worse / (players - 1), 2)
        you = Result(
            questions=questions,
            hints=hints,
            score=score,
            xp=xp_for(score),
            tier=_tier(score, beat, players - 1),
        )
    return Stats(
        players=players,
        mean_score=round(total / players, 1) if players else None,
        distribution=distribution,
        you=you,
        beat=beat,
    )


def streak_of(days: set[date], today: date) -> int:
    """Days in a row ending today, or yesterday if today's is still open."""
    day = today if today in days else today - timedelta(days=1)
    streak = 0
    while day in days:
        streak += 1
        day -= timedelta(days=1)
    return streak


class PostgresGames:
    def __init__(self, db: Database) -> None:
        self._run = db.run

    def load(self, puzzle_id: int, player_id: UUID) -> Game:
        def work(connection: psycopg.Connection) -> Game:
            # One round trip: the hints, then each turn. A game with hints
            # but no questions yet still comes back, as a row with no turn.
            rows = connection.execute(
                "select g.hinted, t.question, t.verdict, t.warmth, t.found, t.solved, t.answer "
                "from games g left join turns t using (puzzle_id, player_id) "
                "where g.puzzle_id = %s and g.player_id = %s order by t.n",
                (puzzle_id, player_id),
            ).fetchall()
            return Game(
                turns=[
                    StoredTurn(
                        question=question,
                        verdict=verdict,
                        warmth=warmth,
                        found=found,
                        solved=solved,
                        answer=answer,
                    )
                    for _, question, verdict, warmth, found, solved, answer in rows
                    if question is not None
                ],
                hinted=rows[0][0] if rows else [],
            )

        return self._run(work)

    def add_turn(self, puzzle_id: int, player_id: UUID, turn: StoredTurn) -> None:
        values = {
            "puzzle": puzzle_id,
            "player": player_id,
            "question": turn.question,
            "verdict": turn.verdict,
            "warmth": turn.warmth,
            "found": turn.found,
            "solved": turn.solved,
            "answer": turn.answer,
        }

        def work(connection: psycopg.Connection) -> tuple[int, int] | None:
            # One statement, so it is all or nothing: count the question on
            # the game (starting the game if need be, and refusing if it is
            # already complete), then keep the turn under that number. Two
            # questions sent at once queue on the game's row.
            counted = connection.execute(
                "with game as ("
                "  insert into games as g (puzzle_id, player_id, questions, solved_at) "
                "  values (%(puzzle)s, %(player)s, 1, case when %(solved)s then now() end) "
                "  on conflict (puzzle_id, player_id) do update "
                "  set questions = g.questions + 1, "
                "      solved_at = case when %(solved)s then now() end "
                "  where g.solved_at is null "
                "  returning questions, cardinality(hinted) as hints"
                ") "
                "insert into turns "
                "(puzzle_id, player_id, n, question, verdict, warmth, found, solved, answer) "
                "select %(puzzle)s, %(player)s, game.questions, %(question)s, %(verdict)s, "
                "       %(warmth)s, %(found)s::integer[], %(solved)s, %(answer)s "
                "from game returning n, (select hints from game)",
                values,
            ).fetchone()
            if counted is not None and turn.solved:
                # The score follows from what was just counted.
                score = score_of(*counted)
                connection.execute(
                    "update games set score = %s, xp = %s where puzzle_id = %s and player_id = %s",
                    (score, xp_for(score), puzzle_id, player_id),
                )
            return counted

        if self._run(work) is None:
            raise GameOverError

    def take_hint(self, puzzle_id: int, player_id: UUID, objective: int, limit: int) -> None:
        values = {"puzzle": puzzle_id, "player": player_id, "objective": objective, "limit": limit}

        def work(connection: psycopg.Connection) -> bool | None:
            """True if the hint was taken; else whether the game is complete."""
            # The row only changes if the game is open and under the limit.
            taken = connection.execute(
                "insert into games (puzzle_id, player_id, hinted) "
                "select %(puzzle)s, %(player)s, array[%(objective)s::integer] "
                "where %(limit)s > 0 "
                "on conflict (puzzle_id, player_id) do update "
                "set hinted = games.hinted || %(objective)s::integer "
                "where cardinality(games.hinted) < %(limit)s "
                "and not %(objective)s::integer = any(games.hinted) "
                "and games.solved_at is null "
                "returning 1",
                values,
            ).fetchone()
            if taken is not None:
                return None
            solved = connection.execute(
                "select solved_at is not null from games where puzzle_id = %s and player_id = %s",
                (puzzle_id, player_id),
            ).fetchone()
            return bool(solved and solved[0])

        complete = self._run(work)
        if complete is None:
            return
        raise GameOverError if complete else NoHintsLeftError

    def stats(self, puzzle_id: int, player_id: UUID | None) -> Stats:
        def work(connection: psycopg.Connection) -> Stats:
            # One round trip: everyone's scores, and whether each bar holds
            # the asking player, whose own counts ride along on that row.
            rows = connection.execute(
                "select score, count(*), "
                "       max(questions) filter (where player_id = %(player)s), "
                "       max(cardinality(hinted)) filter (where player_id = %(player)s) "
                "from games where puzzle_id = %(puzzle)s and score is not null "
                "group by score order by score",
                {"puzzle": puzzle_id, "player": player_id},
            ).fetchall()
            mine = next(
                ((questions, hints) for _, _, questions, hints in rows if questions is not None),
                None,
            )
            return summarise(
                [Bar(score=score, players=players) for score, players, _, _ in rows], mine
            )

        return self._run(work)

    def profile(self, player_id: UUID, today: date) -> Profile:
        def work(connection: psycopg.Connection) -> Profile:
            rows = connection.execute(
                # The day a quest was completed, by the game's clock.
                "select (solved_at at time zone %s)::date, xp from games "
                "where player_id = %s and score is not null",
                (CLOCK.key, player_id),
            ).fetchall()
            return build_profile([(day, xp) for day, xp in rows], today)

        return self._run(work)

    def asked_since(self, moment: datetime) -> int:
        row = self._run(
            lambda connection: connection.execute(
                "select count(*) from turns where asked_at >= %s", (moment,)
            ).fetchone()
        )
        return row[0] if row else 0


def build_profile(cleared: list[tuple[date, int]], today: date) -> Profile:
    """From each completed quest's day and experience."""
    xp = sum(earned for _, earned in cleared)
    return Profile(
        cleared=len(cleared),
        xp=xp,
        level=level_of(xp),
        streak=streak_of({day for day, _ in cleared}, today),
    )


def get_games(db: Annotated[Database, Depends(get_database)]) -> Games:
    return PostgresGames(db)
