"""The puzzles and the calendar, kept in Postgres.

`puzzles` holds every puzzle. `days` says which one runs on which day: a row
for a day to come is a puzzle scheduled for it, and a day with no row gets
one the first time anyone asks for it, picked from the puzzles that have
waited longest. Once a day has its row it keeps it, so the day's quest can
never change under the people playing it.
"""

import time
from datetime import date, timedelta
from typing import Annotated, Protocol

import psycopg
from fastapi import Depends
from psycopg.errors import ForeignKeyViolation
from pydantic import BaseModel, Field

from resume_api.game.db import Database, get_database
from resume_api.game.puzzles import Puzzle

MAX_CLUES = 6
# How long a puzzle read from the database is trusted before it is read
# again, so an edit shows up within the minute without a query per question.
FRESH_SECONDS = 60

Text = Annotated[str, Field(min_length=1, max_length=2000)]
Clue = Annotated[str, Field(min_length=1, max_length=300)]


class PuzzleDraft(BaseModel):
    """A puzzle as it is written or edited."""

    story: Text = Field(description="What the player reads. End it with the question to answer.")
    explanation: Text = Field(description="What really happened. Shown once solved.")
    clues: list[Clue] = Field(
        min_length=1,
        max_length=MAX_CLUES,
        description="The facts that make up the explanation, one each. The player uncovers them.",
    )
    retired: bool = Field(default=False, description="Kept, but never picked for a day again.")


class PuzzleRecord(PuzzleDraft):
    """A puzzle with its history: when it ran, and how people did."""

    id: int
    source: str = Field(description="Where it came from: 'lateval' or 'own'.")
    days: list[date] = Field(description="The days it ran, or is scheduled to run.")
    plays: int = Field(description="Players who started it.")
    solved: int = Field(description="Players who solved it.")
    mean_score: float | None = Field(
        description="Their average score: questions plus 3 per hint. Lower is easier."
    )


class Upcoming(BaseModel):
    """One day ahead on the calendar."""

    day: date
    puzzle_id: int | None = Field(description="Null if there is no puzzle left to run.")
    story: str | None
    scheduled: bool = Field(
        description="True if the day's puzzle is fixed; false if it is only what it would pick."
    )


class Puzzles(Protocol):
    def on(self, day: date) -> Puzzle:
        """The day's puzzle. Picks and pins one if the day has none."""
        ...

    def number(self, day: date) -> int:
        """Which quest the day's is, counting the days that have had one."""
        ...

    def get(self, puzzle_id: int) -> Puzzle | None: ...

    def upcoming(self, start: date, days: int) -> list[Upcoming]:
        """The days from `start` on: what is scheduled, and what the rest
        would pick if nothing changes."""
        ...

    def records(self) -> list[PuzzleRecord]: ...

    def create(self, draft: PuzzleDraft) -> int: ...

    def update(self, puzzle_id: int, draft: PuzzleDraft) -> bool:
        """False if there is no such puzzle."""
        ...

    def schedule(self, day: date, puzzle_id: int) -> bool:
        """Puts the puzzle on the day, in place of any other. False if there
        is no such puzzle."""
        ...

    def unschedule(self, day: date) -> bool:
        """False if nothing was scheduled that day."""
        ...


def _puzzle(row: tuple) -> Puzzle:
    puzzle_id, story, explanation, clues = row
    return Puzzle(id=puzzle_id, story=story, explanation=explanation, key_points=clues)


class PostgresPuzzles:
    def __init__(self, db: Database) -> None:
        self._db = db
        # What was last read, and when: by day, and by puzzle id.
        self._seen: dict[date | int, tuple[float, Puzzle]] = {}
        self._numbers: dict[date, tuple[float, int]] = {}

    def _fresh(self, key: date | int) -> Puzzle | None:
        seen = self._seen.get(key)
        if seen and time.monotonic() - seen[0] < FRESH_SECONDS:
            return seen[1]
        return None

    def _keep(self, key: date | int, puzzle: Puzzle) -> Puzzle:
        self._seen[key] = (time.monotonic(), puzzle)
        return puzzle

    def on(self, day: date) -> Puzzle:
        if puzzle := self._fresh(day):
            return puzzle

        def work(connection: psycopg.Connection) -> tuple | None:
            # One statement: if the day has no puzzle, pin the one that has
            # waited longest (never used first, lowest id first); then read
            # the day's puzzle, whichever way it came to have one.
            return connection.execute(
                "with pick as ("
                "  select p.id from puzzles p where not p.retired "
                "  order by (select max(d.day) from days d where d.puzzle_id = p.id) nulls first, "
                "           p.id "
                "  limit 1"
                "), pinned as ("
                "  insert into days (day, puzzle_id) select %(day)s, id from pick "
                "  on conflict (day) do nothing returning puzzle_id"
                ") "
                "select id, story, explanation, clues from puzzles where id = coalesce("
                "  (select puzzle_id from days where day = %(day)s),"
                "  (select puzzle_id from pinned))",
                {"day": day},
            ).fetchone()

        # Twice at most: if someone else pinned the day in the same instant,
        # the second look finds their row.
        row = self._db.run(work) or self._db.run(work)
        if row is None:
            raise LookupError("There are no puzzles to play.")
        return self._keep(day, _puzzle(row))

    def number(self, day: date) -> int:
        seen = self._numbers.get(day)
        if seen and time.monotonic() - seen[0] < FRESH_SECONDS:
            return seen[1]
        row = self._db.run(
            lambda connection: connection.execute(
                "select count(*) from days where day <= %s", (day,)
            ).fetchone()
        )
        # The day itself counts even before anyone has asked for its puzzle.
        number = max(1, row[0] if row else 1)
        self._numbers[day] = (time.monotonic(), number)
        return number

    def upcoming(self, start: date, days: int) -> list[Upcoming]:
        def work(connection: psycopg.Connection) -> tuple[list, list]:
            fixed = connection.execute(
                "select d.day, p.id, p.story from days d join puzzles p on p.id = d.puzzle_id "
                "where d.day >= %s and d.day < %s::date + %s",
                (start, start, days),
            ).fetchall()
            # In the order unfixed days will take them (see `on`).
            waiting = connection.execute(
                "select p.id, p.story from puzzles p where not p.retired "
                "order by (select max(d.day) from days d where d.puzzle_id = p.id) nulls first, "
                "         p.id limit %s",
                (days,),
            ).fetchall()
            return fixed, waiting

        fixed, waiting = self._db.run(work)
        by_day = {day: (puzzle_id, story) for day, puzzle_id, story in fixed}
        taken = {puzzle_id for puzzle_id, _ in by_day.values()}
        queue = iter([row for row in waiting if row[0] not in taken])
        ahead = []
        for offset in range(days):
            day = start + timedelta(days=offset)
            if day in by_day:
                puzzle_id, story = by_day[day]
                ahead.append(Upcoming(day=day, puzzle_id=puzzle_id, story=story, scheduled=True))
            else:
                puzzle_id, story = next(queue, (None, None))
                ahead.append(Upcoming(day=day, puzzle_id=puzzle_id, story=story, scheduled=False))
        return ahead

    def get(self, puzzle_id: int) -> Puzzle | None:
        if puzzle := self._fresh(puzzle_id):
            return puzzle
        row = self._db.run(
            lambda connection: connection.execute(
                "select id, story, explanation, clues from puzzles where id = %s", (puzzle_id,)
            ).fetchone()
        )
        return self._keep(puzzle_id, _puzzle(row)) if row else None

    def records(self) -> list[PuzzleRecord]:
        rows = self._db.run(
            lambda connection: connection.execute(
                "select p.id, p.story, p.explanation, p.clues, p.retired, p.source, "
                "       coalesce(d.days, '{}'), coalesce(s.plays, 0), coalesce(s.solved, 0), "
                "       s.mean "
                "from puzzles p "
                "left join (select puzzle_id, array_agg(day order by day) as days "
                "           from days group by puzzle_id) d on d.puzzle_id = p.id "
                "left join (select puzzle_id, count(*) as plays, count(score) as solved, "
                "                  round(avg(score), 1)::float8 as mean "
                "           from games group by puzzle_id) s on s.puzzle_id = p.id "
                "order by p.id"
            ).fetchall()
        )
        return [
            PuzzleRecord(
                id=puzzle_id,
                story=story,
                explanation=explanation,
                clues=clues,
                retired=retired,
                source=source,
                days=days,
                plays=plays,
                solved=solved,
                mean_score=mean,
            )
            for (
                puzzle_id,
                story,
                explanation,
                clues,
                retired,
                source,
                days,
                plays,
                solved,
                mean,
            ) in rows
        ]

    def create(self, draft: PuzzleDraft) -> int:
        row = self._db.run(
            lambda connection: connection.execute(
                "insert into puzzles (story, explanation, clues, retired, source) "
                "values (%s, %s, %s, %s, 'own') returning id",
                (draft.story, draft.explanation, draft.clues, draft.retired),
            ).fetchone()
        )
        assert row is not None  # noqa: S101 - an insert returns its row
        return row[0]

    def update(self, puzzle_id: int, draft: PuzzleDraft) -> bool:
        row = self._db.run(
            lambda connection: connection.execute(
                "update puzzles set story = %s, explanation = %s, clues = %s, retired = %s, "
                "updated_at = now() where id = %s returning id",
                (draft.story, draft.explanation, draft.clues, draft.retired, puzzle_id),
            ).fetchone()
        )
        # Whatever was remembered may be the old wording.
        self._seen.clear()
        return row is not None

    def schedule(self, day: date, puzzle_id: int) -> bool:
        def work(connection: psycopg.Connection) -> bool:
            try:
                connection.execute(
                    "insert into days (day, puzzle_id) values (%s, %s) "
                    "on conflict (day) do update set puzzle_id = excluded.puzzle_id",
                    (day, puzzle_id),
                )
            except ForeignKeyViolation:
                return False
            return True

        self._seen.pop(day, None)
        return self._db.run(work)

    def unschedule(self, day: date) -> bool:
        self._seen.pop(day, None)
        return self._db.run(
            lambda connection: (
                connection.execute("delete from days where day = %s", (day,)).rowcount > 0
            )
        )


def get_puzzles(db: Annotated[Database, Depends(get_database)]) -> Puzzles:
    return _postgres(db)


_made: dict[int, PostgresPuzzles] = {}


def _postgres(db: Database) -> PostgresPuzzles:
    """One per database, so what it remembers lasts between requests."""
    return _made.setdefault(id(db), PostgresPuzzles(db))


def seed(connection: psycopg.Connection) -> int:
    """Put the first puzzles in, keeping their numbers, if the table is empty."""
    count = connection.execute("select count(*) from puzzles").fetchone()
    if count and count[0]:
        return 0
    # Read only here: nothing that serves players needs the file.
    from resume_api.game.seed import starting_puzzles

    puzzles = starting_puzzles()
    with connection.cursor() as cursor:
        cursor.executemany(
            "insert into puzzles (id, story, explanation, clues, source) "
            "values (%s, %s, %s, %s, 'lateval')",
            [(p.id, p.story, p.explanation, p.key_points) for p in puzzles],
        )
    # New puzzles take their numbers after these.
    connection.execute(
        "select setval(pg_get_serial_sequence('puzzles', 'id'), (select max(id) from puzzles))"
    )
    return len(puzzles)
