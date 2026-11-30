from collections import Counter
from datetime import date, datetime, timedelta
from uuid import UUID, uuid4

import pytest
from fastapi.testclient import TestClient

from resume_api.game import routes
from resume_api.game.db import StoreUnavailableError
from resume_api.game.host import HostUnavailableError, Ruling, Turn, get_host
from resume_api.game.library import PuzzleDraft, PuzzleRecord, Upcoming, get_puzzles
from resume_api.game.puzzles import Puzzle
from resume_api.game.seed import starting_puzzles
from resume_api.game.store import (
    Bar,
    Game,
    GameOverError,
    NoHintsLeftError,
    Profile,
    Stats,
    StoredTurn,
    build_profile,
    get_games,
    level_of,
    score_of,
    streak_of,
    summarise,
    xp_for,
)
from resume_api.main import app

from .conftest import SITE

PUZZLES = starting_puzzles()
# Day one of the fake calendar: the quest is the first puzzle.
EPOCH = date(2026, 11, 26)
TODAY = EPOCH
PUZZLE = PUZZLES[0]
POINTS = PUZZLE.key_points
ME = uuid4()

NO = Ruling(verdict="no", closeness=0, solved=False)


@pytest.fixture(autouse=True)
def today(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(routes, "today", lambda: TODAY)
    routes._asked.clear()


class FakeHost:
    """Rules whatever it is told to, and remembers what it was asked."""

    def __init__(self) -> None:
        self.ruling = NO
        self.calls: list[tuple[Puzzle, list[Turn], str]] = []
        self.down = False

    def rule(self, puzzle: Puzzle, history: list[Turn], question: str) -> Ruling:
        if self.down:
            raise HostUnavailableError("model down")
        self.calls.append((puzzle, history, question))
        return self.ruling


class FakeGames:
    """Keeps games in memory, by the same rules as the tables."""

    def __init__(self) -> None:
        self.games: dict[tuple[int, UUID], Game] = {}
        # When each quest was completed, to work out streaks.
        self.days: dict[tuple[int, UUID], date] = {}
        self.down = False

    def _check(self) -> None:
        if self.down:
            raise StoreUnavailableError("database down")

    def load(self, puzzle_id: int, player_id: UUID) -> Game:
        self._check()
        return self.games.get((puzzle_id, player_id), Game()).model_copy(deep=True)

    def add_turn(self, puzzle_id: int, player_id: UUID, turn: StoredTurn) -> None:
        self._check()
        game = self.games.setdefault((puzzle_id, player_id), Game())
        if game.solved:
            raise GameOverError
        game.turns.append(turn)
        if turn.solved:
            self.days[(puzzle_id, player_id)] = TODAY

    def take_hint(self, puzzle_id: int, player_id: UUID, objective: int, limit: int) -> None:
        self._check()
        game = self.games.setdefault((puzzle_id, player_id), Game())
        if game.solved:
            raise GameOverError
        if len(game.hinted) >= limit or objective in game.hinted:
            raise NoHintsLeftError
        game.hinted.append(objective)

    def stats(self, puzzle_id: int, player_id: UUID | None) -> Stats:
        self._check()
        solved = {
            player: game
            for (puzzle, player), game in self.games.items()
            if puzzle == puzzle_id and game.solved
        }
        counts = Counter(score_of(len(game.turns), len(game.hinted)) for game in solved.values())
        mine = solved.get(player_id) if player_id else None
        return summarise(
            [Bar(score=score, players=n) for score, n in sorted(counts.items())],
            (len(mine.turns), len(mine.hinted)) if mine else None,
        )

    def asked_since(self, moment: datetime) -> int:
        self._check()
        return sum(len(game.turns) for game in self.games.values())

    def profile(self, player_id: UUID, today: date) -> Profile:
        self._check()
        return build_profile(
            [
                (self.days[key], xp_for(score_of(len(game.turns), len(game.hinted))))
                for key, game in self.games.items()
                if key[1] == player_id and game.solved
            ],
            today,
        )


class FakePuzzles:
    """Keeps the library in memory: the puzzles the game began with, and a
    calendar that hands them out in order."""

    def __init__(self) -> None:
        self.puzzles = {puzzle.id: puzzle for puzzle in PUZZLES}
        self.retired: set[int] = set()
        self.days: dict[date, int] = {}
        # Front first: a day with no puzzle takes the first, which goes last.
        self.queue = [puzzle.id for puzzle in PUZZLES]

    def _waiting(self) -> list[int]:
        return [puzzle_id for puzzle_id in self.queue if puzzle_id not in self.retired]

    def on(self, day: date) -> Puzzle:
        if day not in self.days:
            picked = self._waiting()[0]
            self.days[day] = picked
            self.queue.remove(picked)
            self.queue.append(picked)
        return self.puzzles[self.days[day]]

    def number(self, day: date) -> int:
        return max(1, sum(1 for known in self.days if known <= day))

    def get(self, puzzle_id: int) -> Puzzle | None:
        return self.puzzles.get(puzzle_id)

    def upcoming(self, start: date, days: int) -> list[Upcoming]:
        taken = set(self.days.values())
        waiting = iter([puzzle_id for puzzle_id in self._waiting() if puzzle_id not in taken])
        ahead = []
        for offset in range(days):
            day = start + timedelta(days=offset)
            fixed = day in self.days
            puzzle = self.puzzles[self.days[day] if fixed else next(waiting)]
            ahead.append(
                Upcoming(day=day, puzzle_id=puzzle.id, story=puzzle.story, scheduled=fixed)
            )
        return ahead

    def records(self) -> list[PuzzleRecord]:
        return [
            PuzzleRecord(
                id=puzzle.id,
                story=puzzle.story,
                explanation=puzzle.explanation,
                clues=puzzle.key_points,
                retired=puzzle.id in self.retired,
                source="lateval" if puzzle.id < len(PUZZLES) else "own",
                position=self.queue.index(puzzle.id),
                days=sorted(day for day, at in self.days.items() if at == puzzle.id),
                plays=0,
                solved=0,
                mean_score=None,
            )
            for puzzle in sorted(
                self.puzzles.values(), key=lambda puzzle: self.queue.index(puzzle.id)
            )
        ]

    def _write(self, puzzle_id: int, draft: PuzzleDraft) -> None:
        self.puzzles[puzzle_id] = Puzzle(
            id=puzzle_id,
            story=draft.story,
            explanation=draft.explanation,
            key_points=draft.clues,
        )
        (self.retired.add if draft.retired else self.retired.discard)(puzzle_id)

    def create(self, draft: PuzzleDraft) -> int:
        puzzle_id = max(self.puzzles) + 1
        self._write(puzzle_id, draft)
        self.queue.append(puzzle_id)
        return puzzle_id

    def reorder(self, puzzle_ids: list[int]) -> None:
        rest = [puzzle_id for puzzle_id in self.queue if puzzle_id not in puzzle_ids]
        self.queue = [*puzzle_ids, *rest]

    def update(self, puzzle_id: int, draft: PuzzleDraft) -> bool:
        if puzzle_id not in self.puzzles:
            return False
        self._write(puzzle_id, draft)
        return True

    def schedule(self, day: date, puzzle_id: int) -> bool:
        if puzzle_id not in self.puzzles:
            return False
        was = self.days.get(day)
        if was is not None and was != puzzle_id:
            self.queue.remove(was)
            self.queue.insert(0, was)
        self.queue.remove(puzzle_id)
        self.queue.append(puzzle_id)
        self.days[day] = puzzle_id
        return True

    def unschedule(self, day: date) -> bool:
        return self.days.pop(day, None) is not None


@pytest.fixture(autouse=True)
def library(client: TestClient) -> FakePuzzles:
    fake = FakePuzzles()
    app.dependency_overrides[get_puzzles] = lambda: fake
    return fake


@pytest.fixture
def host(client: TestClient) -> FakeHost:
    fake = FakeHost()
    app.dependency_overrides[get_host] = lambda: fake
    return fake


@pytest.fixture
def games(client: TestClient) -> FakeGames:
    fake = FakeGames()
    app.dependency_overrides[get_games] = lambda: fake
    return fake


def player(who: UUID = ME) -> dict[str, str]:
    return {"X-Player-Id": str(who)}


def ask(client: TestClient, question: str, who: UUID = ME, puzzle_id: int = PUZZLE.id):
    return client.post(
        "/game/ask", json={"puzzle_id": puzzle_id, "question": question}, headers=player(who)
    )


def take_hint(client: TestClient, who: UUID = ME, puzzle_id: int = PUZZLE.id):
    return client.post("/game/hint", json={"puzzle_id": puzzle_id}, headers=player(who))


def state(client: TestClient, who: UUID = ME, puzzle_id: int = PUZZLE.id):
    return client.get("/game/state", params={"puzzle_id": puzzle_id}, headers=player(who))


def solve(client: TestClient, host: FakeHost, who: UUID, questions: int, hints: int = 0):
    """Play a whole game: so many goes at the host, the last one saying
    what happened."""
    for _ in range(hints):
        take_hint(client, who)
    host.ruling = NO
    for _ in range(questions - 1):
        ask(client, "Was it loud?", who)
    host.ruling = Ruling(verdict="yes", closeness=5, solved=True)
    response = ask(client, "They were deaf.", who)
    host.ruling = NO
    return response


def texts(body: dict) -> list[str | None]:
    return [objective["text"] for objective in body["objectives"]]


# ---- the quest ----------------------------------------------------------------


def test_the_quest_shows_the_story_and_nothing_hidden(client: TestClient) -> None:
    body = client.get("/game/quest").json()

    assert body == {
        "id": PUZZLE.id,
        "number": 1,
        "story": PUZZLE.story,
        "objectives": len(POINTS),
        # Midnight in Toronto, which in November is five hours behind UTC.
        "next_at": "2026-11-27T00:00:00-05:00",
    }


def test_puzzles_are_well_formed() -> None:
    assert len(PUZZLES) == 226
    assert len({p.id for p in PUZZLES}) == len(PUZZLES)
    for puzzle in PUZZLES:
        assert puzzle.story.endswith("?"), puzzle.id
        assert puzzle.explanation, puzzle.id
        assert puzzle.key_points, puzzle.id
        # The list numbering is stripped from each clue.
        assert not any(point[:2] in ("1.", "2.", "3.") for point in puzzle.key_points), puzzle.id


def test_a_game_starts_with_every_objective_hidden(client: TestClient, games: FakeGames) -> None:
    assert state(client).json() == {
        "turns": [],
        "objectives": [{"text": None, "by": None}] * len(POINTS),
        "hints_left": len(POINTS),
        "solved": False,
        "explanation": None,
        "stats": None,
        "player": {"cleared": 0, "xp": 0, "level": 1, "streak": 0},
        "close": False,
        "ready": False,
    }


def test_the_page_opens_on_one_request(
    client: TestClient, games: FakeGames, host: FakeHost
) -> None:
    ask(client, "Was it loud?")

    today = client.get("/game/today", headers=player(ME)).json()

    assert today["quest"] == client.get("/game/quest").json()
    assert today["game"] == state(client).json()
    assert [turn["question"] for turn in today["game"]["turns"]] == ["Was it loud?"]


# ---- asking -------------------------------------------------------------------


def test_a_yes_or_no_comes_with_warmth(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="yes", closeness=3, solved=False)

    body = ask(client, "Did the audience enjoy it?").json()

    assert body["turns"] == [
        {
            "question": "Did the audience enjoy it?",
            "verdict": "yes",
            "warmth": 0.6,
            "band": "warm",
            "found": 0,
            "solved": False,
            "answer": False,
        }
    ]
    assert body["solved"] is False
    assert body["explanation"] is None


@pytest.mark.parametrize(
    ("closeness", "band"),
    [(0, "cold"), (0.6, "cold"), (1.2, "cool"), (3, "warm"), (4.4, "warm"), (5, "hot")],
)
def test_warmth_bands(
    client: TestClient, host: FakeHost, games: FakeGames, closeness: float, band: str
) -> None:
    host.ruling = Ruling(verdict="no", closeness=closeness, solved=False)

    assert ask(client, "Was it raining?").json()["turns"][0]["band"] == band


def test_an_irrelevant_question_has_no_warmth_and_uncovers_nothing(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="irrelevant", closeness=4, solved=False, found=[0])

    body = ask(client, "Why did she do it?").json()

    assert body["turns"][0]["verdict"] == "irrelevant"
    assert body["turns"][0]["warmth"] is None
    assert body["turns"][0]["band"] is None
    assert texts(body) == [None] * len(POINTS)


def test_a_yes_uncovers_the_objectives_it_confirms(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="yes", closeness=2, solved=False, found=[1])

    body = ask(client, "Could they hear?").json()

    assert body["turns"][0]["found"] == 1
    assert body["objectives"][1] == {"text": POINTS[1], "by": "question"}
    assert texts(body).count(None) == len(POINTS) - 1
    assert body["solved"] is False


def test_a_no_uncovers_nothing_and_bad_positions_are_ignored(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="no", closeness=2, solved=False, found=[0])
    assert texts(ask(client, "Was it quiet?").json()) == [None] * len(POINTS)

    host.ruling = Ruling(verdict="yes", closeness=2, solved=False, found=[99, -1])
    body = ask(client, "Was it loud?").json()
    assert texts(body) == [None] * len(POINTS)
    assert body["turns"][1]["found"] == 0


def test_an_objective_is_only_uncovered_once(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="yes", closeness=2, solved=False, found=[0])
    ask(client, "Could they hear?")

    body = ask(client, "Could they really hear?").json()

    assert [turn["found"] for turn in body["turns"]] == [1, 0]


def test_finding_clues_one_at_a_time_never_solves_the_quest(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    for index in range(len(POINTS)):
        host.ruling = Ruling(verdict="yes", closeness=2, solved=False, found=[index])
        body = ask(client, f"Is it fact {index}?").json()

    # Every clue is on the board, and still nobody has said what happened.
    assert texts(body) == POINTS
    assert body["solved"] is False
    assert body["explanation"] is None
    assert body["stats"] is None


def test_saying_what_happened_solves_it_however_the_host_labels_it(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    # A statement is not a yes-or-no question, and the host may say so.
    host.ruling = Ruling(verdict="irrelevant", closeness=5, solved=True)

    body = ask(client, "The audience was deaf, applauding by waving.").json()

    assert body["solved"] is True
    assert body["turns"][-1]["verdict"] == "yes"
    assert texts(body) == POINTS


def test_stating_the_explanation_solves_it_and_uncovers_the_rest(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    assert ask(client, "Is she a ghost?").json()["explanation"] is None

    host.ruling = Ruling(verdict="yes", closeness=5, solved=True)
    body = ask(client, "The audience was deaf, applauding by waving.").json()

    assert body["solved"] is True
    assert body["turns"][-1] == {
        "question": "The audience was deaf, applauding by waving.",
        "verdict": "yes",
        "warmth": 1.0,
        "band": "hot",
        "found": len(POINTS),
        "solved": True,
        "answer": False,
    }
    assert body["explanation"] == PUZZLE.explanation
    assert texts(body) == POINTS
    assert body["hints_left"] == 0


def test_stating_every_clue_at_once_solves_it(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="yes", closeness=4, solved=False, found=list(range(len(POINTS))))

    assert ask(client, "Everything, clue by clue.").json()["solved"] is True


def test_a_go_that_falls_short_keeps_what_it_got_right(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="yes", closeness=3, solved=False, found=[1])

    body = ask(client, "They could not hear.").json()

    assert body["solved"] is False
    assert body["turns"] == [
        {
            "question": "They could not hear.",
            "verdict": "yes",
            "warmth": 0.6,
            "band": "warm",
            "found": 1,
            "solved": False,
            "answer": False,
        }
    ]
    assert body["objectives"][1] == {"text": POINTS[1], "by": "question"}
    # A wrong one uncovers nothing.
    host.ruling = NO
    assert ask(client, "It was a ghost.").json()["turns"][-1]["found"] == 0


def test_the_server_keeps_the_game_and_shows_the_host_the_earlier_turns(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    ask(client, "Was it loud?")
    ask(client, "  Could they hear?  ")

    puzzle, turns, question = host.calls[1]
    assert puzzle.id == PUZZLE.id
    assert turns == [Turn(question="Was it loud?", verdict="no")]
    assert question == "Could they hear?"
    # A reload finds the game where it was left.
    assert [turn["question"] for turn in state(client).json()["turns"]] == [
        "Was it loud?",
        "Could they hear?",
    ]


def test_each_player_has_their_own_game(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    ask(client, "Was it loud?")

    assert state(client, uuid4()).json()["turns"] == []
    assert host.calls[0][1] == []


def test_bad_questions_are_refused_before_reaching_the_host(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    assert ask(client, "").status_code == 422
    assert ask(client, "x" * 301).status_code == 422
    assert ask(client, "Hm?", puzzle_id=999).status_code == 404
    # No player, or one that is not an id.
    payload = {"puzzle_id": PUZZLE.id, "question": "Hm?"}
    assert client.post("/game/ask", json=payload).status_code == 422
    assert client.post("/game/ask", json=payload, headers={"X-Player-Id": "me"}).status_code == 422
    assert host.calls == []
    assert games.games == {}


def test_only_todays_quest_can_be_played(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    other = PUZZLES[1].id

    ended = ask(client, "Was it loud?", puzzle_id=other)

    assert ended.status_code == 409
    assert ended.json() == {"detail": "That quest has ended."}
    assert take_hint(client, puzzle_id=other).status_code == 409
    assert host.calls == []
    # It can still be looked at.
    assert state(client, puzzle_id=other).status_code == 200


def test_a_completed_quest_takes_no_more_questions_or_hints(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    solve(client, host, ME, questions=2)
    asked = len(host.calls)

    again = ask(client, "Were they deaf?")

    assert again.status_code == 409
    assert again.json() == {"detail": "You already completed this quest."}
    assert take_hint(client).status_code == 409
    assert len(host.calls) == asked
    assert len(state(client).json()["turns"]) == 2


def test_questions_run_out(client: TestClient, host: FakeHost, games: FakeGames) -> None:
    games.games[(PUZZLE.id, ME)] = Game(
        turns=[StoredTurn(question="Hm?", verdict="no", warmth=0, solved=False)] * 100
    )

    response = ask(client, "One more?")

    assert response.status_code == 409
    assert response.json() == {"detail": "No questions left."}
    assert host.calls == []


# ---- hints --------------------------------------------------------------------


def test_a_hint_uncovers_the_first_hidden_objective(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="yes", closeness=2, solved=False, found=[0])
    ask(client, "Could they hear?")

    body = take_hint(client).json()

    assert body["objectives"][0] == {"text": POINTS[0], "by": "question"}
    assert body["objectives"][1] == {"text": POINTS[1], "by": "hint"}
    assert body["hints_left"] == len(POINTS) - 2


def test_hints_can_uncover_every_clue_but_never_solve_the_quest(
    client: TestClient, games: FakeGames
) -> None:
    for taken in range(1, len(POINTS) + 1):
        body = take_hint(client).json()
        assert texts(body) == POINTS[:taken] + [None] * (len(POINTS) - taken)
        assert body["solved"] is False

    out = take_hint(client)

    assert body["hints_left"] == 0
    assert out.status_code == 409
    assert out.json() == {"detail": "No hints left."}
    assert take_hint(client, puzzle_id=999).status_code == 404


# ---- results ------------------------------------------------------------------


def test_a_result_is_what_the_server_counted(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    for questions in (4, 9, 9, 20):
        solve(client, host, uuid4(), questions)
    # Someone still playing is not in the numbers.
    ask(client, "Was it loud?", uuid4())

    # Three questions and a hint: a hint counts as three questions.
    stats = solve(client, host, ME, questions=3, hints=1).json()["stats"]

    assert stats == {
        "players": 5,
        "mean_score": 9.6,
        "distribution": [
            {"score": 4, "players": 1},
            {"score": 6, "players": 1},
            {"score": 9, "players": 2},
            {"score": 20, "players": 1},
        ],
        "you": {"questions": 3, "hints": 1, "score": 6, "xp": 75, "tier": "epic"},
        # Three of the four others scored worse.
        "beat": 0.75,
    }
    assert state(client).json()["stats"] == stats


def test_there_is_no_way_to_send_a_score(client: TestClient, games: FakeGames) -> None:
    body = {"puzzle_id": PUZZLE.id, "questions": 1, "hints": 0}

    assert client.post("/game/result", json=body, headers=player()).status_code == 404
    # Extra fields on a real call are ignored, not trusted.
    hinted = client.post(
        "/game/hint", json={"puzzle_id": PUZZLE.id, "taken": 0, "hints": 0}, headers=player()
    )
    assert hinted.json()["hints_left"] == len(POINTS) - 1


def test_the_first_to_finish_is_graded_on_their_own(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    stats = solve(client, host, ME, questions=3).json()["stats"]

    assert stats["players"] == 1
    assert stats["you"] == {"questions": 3, "hints": 0, "score": 3, "xp": 90, "tier": "legendary"}
    assert stats["beat"] is None


@pytest.mark.parametrize(
    ("score", "tier"),
    [(1, "legendary"), (4, "legendary"), (5, "epic"), (9, "rare"), (15, "common")],
)
def test_tiers_without_enough_players(score: int, tier: str) -> None:
    stats = summarise([Bar(score=score, players=1)], (score, 0))

    assert stats.you is not None
    assert stats.you.tier == tier


@pytest.mark.parametrize(
    ("mine", "tier"), [(1, "legendary"), (5, "epic"), (11, "rare"), (30, "common")]
)
def test_tiers_against_everyone_else(mine: int, tier: str) -> None:
    # Ten others, at scores 2, 4, 6 ... 20.
    others = [Bar(score=score, players=1) for score in range(2, 22, 2)]
    bars = sorted([*others, Bar(score=mine, players=1)], key=lambda bar: bar.score)

    stats = summarise(bars, (mine, 0))

    assert stats.you is not None
    assert stats.you.tier == tier


def test_stats_can_be_read_without_playing(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    empty = client.get("/game/stats", params={"puzzle_id": PUZZLE.id}).json()
    assert empty == {
        "players": 0,
        "mean_score": None,
        "distribution": [],
        "you": None,
        "beat": None,
    }

    solve(client, host, uuid4(), questions=3)
    assert client.get("/game/stats", params={"puzzle_id": PUZZLE.id}).json()["players"] == 1
    assert client.get("/game/stats", params={"puzzle_id": -1}).status_code == 404


# ---- the player's record ----------------------------------------------------


def test_completing_a_quest_earns_experience(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    body = solve(client, host, ME, questions=3).json()

    assert body["player"] == {"cleared": 1, "xp": 90, "level": 1, "streak": 1}


def test_experience_and_levels() -> None:
    assert [xp_for(score) for score in (1, 2, 10, 17, 50)] == [100, 95, 55, 20, 20]
    assert [level_of(xp) for xp in (0, 99, 100, 399, 400, 900)] == [1, 1, 2, 2, 3, 4]


def test_streaks_count_days_in_a_row() -> None:
    def day(ago: int) -> date:
        return TODAY - timedelta(days=ago)

    assert streak_of(set(), TODAY) == 0
    assert streak_of({day(0)}, TODAY) == 1
    assert streak_of({day(0), day(1), day(2)}, TODAY) == 3
    # Today's quest is still open: yesterday's streak stands.
    assert streak_of({day(1), day(2)}, TODAY) == 2
    # A missed day ends it.
    assert streak_of({day(2), day(3)}, TODAY) == 0
    assert streak_of({day(0), day(2)}, TODAY) == 1


# ---- when things are down ---------------------------------------------------


def test_without_a_key_the_game_says_so_and_the_rest_still_works(
    client: TestClient, games: FakeGames
) -> None:
    response = ask(client, "Was it loud?")

    assert response.status_code == 503
    assert response.json() == {"detail": "The host is not available right now."}
    assert client.get("/game/quest").status_code == 200


def test_a_failing_host_is_a_503_and_costs_no_question(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.down = True

    assert ask(client, "Was it loud?").status_code == 503
    assert state(client).json()["turns"] == []


def test_the_game_answers_503_when_the_database_is_down(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    games.down = True

    response = ask(client, "Was it loud?")

    assert response.status_code == 503
    assert response.json() == {"detail": "The game is not available right now."}
    assert host.calls == []


def test_the_game_answers_503_without_a_database(client: TestClient, host: FakeHost) -> None:
    assert state(client).status_code == 503
    assert client.get("/game/quest").status_code == 200


def test_only_the_site_may_ask(client: TestClient, host: FakeHost, games: FakeGames) -> None:
    payload = {"puzzle_id": PUZZLE.id, "question": "Was it loud?"}

    allowed = client.post("/game/ask", json=payload, headers={"Origin": SITE} | player())
    assert allowed.status_code == 200
    blocked = client.post(
        "/game/ask", json=payload, headers={"Origin": "https://evil.example"} | player()
    )
    assert blocked.status_code == 403


# ---- running the game ---------------------------------------------------------

DRAFT = {
    "story": "A woman waves at a bus and it drives past. She is delighted. Why?",
    "explanation": "She is the driver's mother, watching his first day on the route.",
    "clues": ["She knows the driver.", "It is his first day."],
}
TOMORROW = TODAY + timedelta(days=1)


def test_the_library_is_for_the_admin_only(client: TestClient) -> None:
    assert client.get("/game/admin/puzzles").status_code == 401
    assert client.post("/game/admin/puzzles", json=DRAFT).status_code == 401
    assert client.put("/game/admin/puzzles/0", json=DRAFT).status_code == 401
    assert client.put(f"/game/admin/schedule/{TOMORROW}", json={"puzzle_id": 0}).status_code == 401
    assert client.delete(f"/game/admin/schedule/{TOMORROW}").status_code == 401


def test_the_admin_sees_every_puzzle_with_its_history(
    admin: TestClient, library: FakePuzzles
) -> None:
    admin.get("/game/quest")

    records = admin.get("/game/admin/puzzles").json()

    assert len(records) == len(PUZZLES)
    # It ran today, so it is at the back of the queue now.
    assert records[-1] == {
        "id": PUZZLE.id,
        "position": len(PUZZLES) - 1,
        "story": PUZZLE.story,
        "explanation": PUZZLE.explanation,
        "clues": POINTS,
        "retired": False,
        "source": "lateval",
        "days": [TODAY.isoformat()],
        "plays": 0,
        "solved": 0,
        "mean_score": None,
    }


def test_the_admin_adds_and_edits_puzzles(admin: TestClient, library: FakePuzzles) -> None:
    created = admin.post("/game/admin/puzzles", json=DRAFT)
    assert created.status_code == 201
    new = created.json()["id"]
    assert library.puzzles[new].key_points == DRAFT["clues"]

    edited = DRAFT | {"clues": ["She is his mother."], "retired": True}
    assert admin.put(f"/game/admin/puzzles/{new}", json=edited).status_code == 204
    assert library.puzzles[new].key_points == ["She is his mother."]
    assert new in library.retired
    assert admin.put("/game/admin/puzzles/99999", json=DRAFT).status_code == 404


@pytest.mark.parametrize(
    "change",
    [
        {"story": ""},
        {"explanation": ""},
        {"clues": []},
        {"clues": ["a"] * 7},
        {"clues": [""]},
    ],
)
def test_a_puzzle_has_to_be_whole(admin: TestClient, library: FakePuzzles, change: dict) -> None:
    before = len(library.puzzles)

    assert admin.post("/game/admin/puzzles", json=DRAFT | change).status_code == 422
    assert len(library.puzzles) == before


def test_a_scheduled_puzzle_is_the_quest_that_day(
    admin: TestClient, library: FakePuzzles, games: FakeGames, monkeypatch: pytest.MonkeyPatch
) -> None:
    chosen = PUZZLES[7]
    scheduled = admin.put(f"/game/admin/schedule/{TOMORROW}", json={"puzzle_id": chosen.id})
    assert scheduled.status_code == 204

    monkeypatch.setattr(routes, "today", lambda: TOMORROW)
    quest = admin.get("/game/quest").json()

    assert quest["id"] == chosen.id
    # Nobody opened the game the day before, so this is the first quest.
    assert quest["number"] == 1


def test_a_day_that_has_passed_cannot_be_rescheduled(
    admin: TestClient, library: FakePuzzles, games: FakeGames
) -> None:
    yesterday = TODAY - timedelta(days=1)

    fixed = admin.put(f"/game/admin/schedule/{yesterday}", json={"puzzle_id": 3})

    assert fixed.status_code == 409
    assert admin.delete(f"/game/admin/schedule/{yesterday}").status_code == 409
    assert library.days == {}
    unknown = admin.put(f"/game/admin/schedule/{TOMORROW}", json={"puzzle_id": 99999})
    assert unknown.status_code == 404


def test_todays_puzzle_can_change_until_someone_plays_it(
    admin: TestClient, library: FakePuzzles, games: FakeGames, host: FakeHost
) -> None:
    chosen = PUZZLES[5]
    assert (
        admin.put(f"/game/admin/schedule/{TODAY}", json={"puzzle_id": chosen.id}).status_code == 204
    )
    assert admin.get("/game/quest").json()["id"] == chosen.id

    ask(admin, "Was it loud?", puzzle_id=chosen.id)

    locked = admin.put(f"/game/admin/schedule/{TODAY}", json={"puzzle_id": PUZZLES[9].id})
    assert locked.status_code == 409
    assert locked.json() == {"detail": "People are playing today's quest; its puzzle is fixed."}
    assert library.days[TODAY] == chosen.id


def test_a_schedule_can_be_cleared(
    admin: TestClient, library: FakePuzzles, games: FakeGames
) -> None:
    admin.put(f"/game/admin/schedule/{TOMORROW}", json={"puzzle_id": 3})

    assert admin.delete(f"/game/admin/schedule/{TOMORROW}").status_code == 204
    assert TOMORROW not in library.days
    assert admin.delete(f"/game/admin/schedule/{TOMORROW}").status_code == 404


def test_an_edit_reaches_the_players(
    admin: TestClient, library: FakePuzzles, games: FakeGames
) -> None:
    admin.put(f"/game/admin/puzzles/{PUZZLE.id}", json=DRAFT)

    assert admin.get("/game/quest").json()["story"] == DRAFT["story"]
    assert len(state(admin).json()["objectives"]) == len(DRAFT["clues"])


def test_the_queue_is_the_order_the_days_run_in(
    admin: TestClient, library: FakePuzzles, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert admin.get("/game/quest").json()["id"] == PUZZLE.id
    chosen = [PUZZLES[40].id, PUZZLES[7].id]

    assert admin.put("/game/admin/queue", json={"puzzle_ids": chosen}).status_code == 204

    records = admin.get("/game/admin/puzzles").json()
    assert [record["id"] for record in records[:3]] == [*chosen, PUZZLES[1].id]
    for offset, expected in enumerate(chosen, start=1):
        monkeypatch.setattr(routes, "today", lambda offset=offset: TODAY + timedelta(days=offset))
        assert admin.get("/game/quest").json()["id"] == expected


def test_only_the_admin_reorders_the_queue(client: TestClient, library: FakePuzzles) -> None:
    before = list(library.queue)

    assert client.put("/game/admin/queue", json={"puzzle_ids": [5, 4]}).status_code == 401
    assert library.queue == before


def test_replacing_todays_puzzle_puts_the_old_one_back_in_front(
    admin: TestClient, library: FakePuzzles, games: FakeGames
) -> None:
    admin.get("/game/quest")

    admin.put(f"/game/admin/schedule/{TODAY}", json={"puzzle_id": PUZZLES[9].id})

    assert admin.get("/game/quest").json()["id"] == PUZZLES[9].id
    assert library.queue[0] == PUZZLE.id
    assert library.queue[-1] == PUZZLES[9].id


def test_the_admin_sees_the_days_ahead(
    admin: TestClient, library: FakePuzzles, games: FakeGames
) -> None:
    admin.get("/game/quest")
    admin.put(f"/game/admin/schedule/{TOMORROW}", json={"puzzle_id": PUZZLES[7].id})

    ahead = admin.get("/game/admin/calendar", params={"days": 3}).json()

    assert [(day["day"], day["puzzle_id"], day["scheduled"]) for day in ahead] == [
        (TODAY.isoformat(), PUZZLE.id, True),
        (TOMORROW.isoformat(), PUZZLES[7].id, True),
        # The front of the queue, now that the first puzzle has run.
        ((TODAY + timedelta(days=2)).isoformat(), PUZZLES[1].id, False),
    ]
    assert ahead[0]["story"] == PUZZLE.story
    assert client_error(admin.get("/game/admin/calendar", params={"days": 0}))
    assert client_error(admin.get("/game/admin/calendar", params={"days": 61}))


def client_error(response) -> bool:
    return response.status_code == 422


def test_quests_are_numbered_by_the_days_that_have_had_one(
    client: TestClient, library: FakePuzzles, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert client.get("/game/quest").json()["number"] == 1

    # A week with nobody playing does not use up numbers.
    monkeypatch.setattr(routes, "today", lambda: TODAY + timedelta(days=7))

    assert client.get("/game/quest").json()["number"] == 2


def test_the_host_stops_ruling_at_the_daily_cap(
    client: TestClient, host: FakeHost, games: FakeGames, monkeypatch: pytest.MonkeyPatch
) -> None:
    from resume_api.config import get_settings

    monkeypatch.setattr(get_settings(), "game_daily_cap", 2)
    routes._asked.clear()

    assert ask(client, "One?").status_code == 200
    assert ask(client, "Two?", uuid4()).status_code == 200
    capped = ask(client, "Three?", uuid4())

    assert capped.status_code == 503
    assert capped.json() == {"detail": "The host is not available right now."}
    assert len(host.calls) == 2
    routes._asked.clear()


def test_the_game_may_be_called_from_its_own_address(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    payload = {"puzzle_id": PUZZLE.id, "question": "Was it loud?"}
    own = {"Origin": "https://sidequest.osmansultan.xyz"} | player()

    response = client.post("/game/ask", json=payload, headers=own)

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "https://sidequest.osmansultan.xyz"


# ---- the hosts ----------------------------------------------------------------


@pytest.mark.parametrize(
    ("sure", "solved", "close"),
    [
        (0.9, True, False),
        (0.6, True, False),
        (0.59, False, True),
        (0.4, False, True),
        (0.39, False, False),
    ],
)
def test_jev_calls_it_solved_when_sure_and_close_when_nearly(
    sure: float, solved: bool, close: bool
) -> None:
    import httpx2

    from resume_api.game.host import JevHost

    def jev(request: httpx2.Request) -> httpx2.Response:
        answers = {
            "verdict": {"choice": "irrelevant"},
            "closeness": {"score": 4.0},
            "solved": {"noul": sure},
        } | {f"point_{index}": {"noul": 0.9} for index in range(len(PUZZLE.key_points))}
        return httpx2.Response(200, json={"answers": answers})

    host = JevHost(httpx2.Client(transport=httpx2.MockTransport(jev)), "jev-test")

    ruling = host.rule(PUZZLE, [], "What happened.")

    assert (ruling.solved, ruling.close) == (solved, close)


def test_a_question_never_solves_even_when_it_is_the_answer(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="yes", closeness=5, solved=True, found=[0])
    body = {"puzzle_id": PUZZLE.id, "question": "Was the audience deaf, waving to applaud?"}

    asked = client.post("/game/ask", json=body | {"intent": "ask"}, headers=player()).json()

    assert asked["solved"] is False
    assert asked["explanation"] is None
    # Told that this is it, and given the clue the question confirmed.
    assert (asked["ready"], asked["close"]) == (True, False)
    assert asked["turns"][-1]["verdict"] == "yes"
    assert asked["turns"][-1]["solved"] is False
    assert asked["objectives"][0]["text"] == POINTS[0]

    assert asked["turns"][-1]["answer"] is True
    # It lasts: a reload still says so.
    assert state(client).json()["ready"] is True

    # Said as the solution, it is taken at once, with no second ruling.
    host.ruling = NO
    asked_of_host = len(host.calls)
    said = client.post(
        "/game/ask",
        json=body | {"intent": "solve", "question": "  " + body["question"].upper()},
        headers=player(),
    ).json()

    assert said["solved"] is True
    assert said["ready"] is False
    assert len(said["turns"]) == 2
    assert len(host.calls) == asked_of_host


def test_a_question_that_states_every_clue_does_not_solve_either(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="yes", closeness=4, solved=False, found=list(range(len(POINTS))))

    asked = client.post(
        "/game/ask",
        json={"puzzle_id": PUZZLE.id, "question": "All of it?", "intent": "ask"},
        headers=player(),
    ).json()

    assert (asked["solved"], asked["ready"]) == (False, True)


def test_a_go_that_comes_close_is_told_so_once(
    client: TestClient, host: FakeHost, games: FakeGames
) -> None:
    host.ruling = Ruling(verdict="yes", closeness=3, solved=False, close=True)
    near = ask(client, "He was ill?")
    host.ruling = NO
    far = ask(client, "Was it raining?")

    assert near.json()["close"] is True
    assert near.json()["solved"] is False
    assert far.json()["close"] is False
    assert state(client).json()["close"] is False


def test_jev_answers_become_a_ruling() -> None:
    import httpx2

    from resume_api.game.host import JEV_URL, JevHost

    sent: list[dict] = []

    def jev(request: httpx2.Request) -> httpx2.Response:
        import json

        assert str(request.url) == JEV_URL
        assert request.headers["authorization"] == "Bearer test-key"
        sent.append(json.loads(request.content))
        return httpx2.Response(
            200,
            json={
                "model": "jev-test",
                "answers": {
                    "verdict": {"type": "choice", "choice": "yes", "confidence": 0.9},
                    "closeness": {"type": "score", "score": 3.2, "confidence": 0.7},
                    "solved": {"type": "noul", "noul": 0.2},
                    **{
                        f"point_{index}": {"type": "noul", "noul": 0.9 if index == 1 else 0.1}
                        for index in range(len(PUZZLE.key_points))
                    },
                },
            },
        )

    client = httpx2.Client(
        transport=httpx2.MockTransport(jev), headers={"Authorization": "Bearer test-key"}
    )
    host = JevHost(client, "jev-test")

    ruling = host.rule(PUZZLE, [Turn(question="Was it loud?", verdict="no")], "Deaf?")

    assert ruling == Ruling(verdict="yes", closeness=3.2, solved=False, found=[1])
    state = sent[0]["state"]
    assert state["new_question"] == "Deaf?"
    assert state["hidden_explanation"] == PUZZLE.explanation
    # Judged on its own: what was asked before is not held against it.
    assert "already_asked" not in state
    assert set(sent[0]["questions"]) == {"verdict", "closeness", "solved"} | {
        f"point_{index}" for index in range(len(PUZZLE.key_points))
    }
    assert PUZZLE.key_points[1] in sent[0]["questions"]["point_1"]["instructions"]


def test_a_jev_error_is_host_unavailable() -> None:
    import httpx2

    from resume_api.game.host import JevHost

    client = httpx2.Client(transport=httpx2.MockTransport(lambda _: httpx2.Response(429)))

    with pytest.raises(HostUnavailableError):
        JevHost(client, "jev-test").rule(PUZZLE, [], "Deaf?")
