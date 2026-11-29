"""The puzzles the game began with.

They are the 226 English entries of the LatEval dataset
(github.com/THUKElab/LatEval, data/english.json; arXiv 2308.10855), kept
unmodified as data/english.json. The paper's authors collected the stories
from lateral thinking puzzle websites and wrote the clues.

Nothing that serves players reads this: it fills an empty `puzzles` table
(library.seed) and gives the tests something to play.
"""

import json
import re
from functools import cache
from pathlib import Path

from resume_api.game.puzzles import Puzzle

_DATA = Path(__file__).parent / "data" / "english.json"
# Clues come as one string, a numbered line each: "1.Man was camping".
_NUMBERING = re.compile(r"^\s*\d+\s*[.)]\s*")


@cache
def starting_puzzles() -> list[Puzzle]:
    entries = json.loads(_DATA.read_text(encoding="utf-8"))
    return [
        Puzzle(
            id=entry["id"],
            story=" ".join(entry["question"].split()),
            explanation=" ".join(entry["answer"].split()),
            key_points=[
                _NUMBERING.sub("", line).strip()
                for line in entry["clue"].splitlines()
                if line.strip()
            ],
        )
        for entry in entries
    ]
