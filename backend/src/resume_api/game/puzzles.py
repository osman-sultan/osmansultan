"""A puzzle, and the game's clock.

The puzzles in play live in the database (library.py); the ones the game
began with are in seed.py.

Only `story` leaves the server up front. `key_points` are the clues: each is
sent once the player uncovers it, by a question or a hint. `explanation` is
sent when the quest is solved.
"""

from zoneinfo import ZoneInfo

from pydantic import BaseModel


class Puzzle(BaseModel):
    id: int
    # The story, which ends with the question the player has to answer.
    story: str
    explanation: str
    key_points: list[str]


# The game's clock. The day turns over at midnight here for every player,
# wherever they are, so everyone is always on the same quest.
CLOCK = ZoneInfo("America/Toronto")
