"""How well the host tells a solving answer from one that is not.

Sends answers a person would call right, partly right and wrong to Jev, in
the same request the game sends, and prints what it would rule. Run it after
any change to the questions or thresholds in resume_api/game/host.py:

    uv run python scripts/judge_eval.py

It needs JEV_API_KEY, makes one call per answer, and changes nothing.
"""

import sys

from resume_api.config import get_settings
from resume_api.game.host import JevHost, get_host, ruling_of
from resume_api.game.seed import starting_puzzles

# By puzzle id: answers that solve it, and answers that must not. The first
# four under puzzle 3 are what real players wrote on 2026-11-29.
CASES: dict[int, tuple[list[str], list[str]]] = {
    3: (
        [
            "The box has a cat in it and the first man sneezed",
            "He knows the box contains a cat because he starts sneezing",
            "The second man brought the box with a cat in it and the first man "
            "experienced allergy symptoms",
            "the guy is allergic to whatever animal is in there, a cat, and he felt it",
        ],
        [
            "Is there a cat in the box?",
            "Are they at a pet shop?",
            "The box is clearly labeled",
            "Did he pack the box himself?",
            "Is there a dog in the box that he heard earlier?",
        ],
    ),
    0: (
        [
            "He sneezed from the pepper on his eggs and set off an avalanche that buried him",
            "he was camping on a mountain, pepper made him sneeze and the noise "
            "caused an avalanche",
            "pepper, sneeze, avalanche, dead",
        ],
        [
            "Did he sneeze?",
            "Was he camping in the mountains?",
            "The food was poisoned",
            "He choked on his breakfast",
        ],
    ),
    1: (
        [
            "They were in a sunken submarine with one bullet and played cards to decide "
            "who got shot instead of drowning. I am a diver swimming past",
            "its a sunk ship, they gambled for the only bullet so one didnt have to drown, "
            "and the other one drowned",
            "They were trapped in a sinking ship and played cards for who gets the bullet",
        ],
        [
            "Is the room underwater?",
            "Am I a diver?",
            "They shot each other over cheating at cards",
            "Was it a murder suicide over a gambling debt?",
        ],
    ),
    2: (
        [
            "The car is a convertible with the top down, so someone shot him from outside "
            "and tossed the gun in the back",
            "it had a sunroof open, the killer shot him and threw the gun in",
            "The roof was open. He was shot by someone else who dropped the gun inside",
        ],
        [
            "Was he murdered?",
            "He shot himself and the gun recoiled into the back seat",
            "The bullet was made of ice",
        ],
    ),
    4: (
        [
            "I squashed a mosquito on the ceiling after it had bitten me",
            "a mosquito full of my blood got swatted up there",
            "killed a bug that had sucked my blood, on the ceiling",
        ],
        [
            "Is the blood mine?",
            "Was an insect involved?",
            "Someone was murdered upstairs and it leaked through",
            "I had a nosebleed while jumping on the bed",
        ],
    ),
    5: (
        [
            "The handle was facing the back so she ran it 2 more seconds to spin the "
            "turntable round so she could grab the handle",
            "she wanted the plate to rotate half a turn so the cup handle faced her",
            "to turn the cup around using the turntable because the handle was at the back "
            "and the cup was hot",
        ],
        [
            "Does the microwave have a turntable?",
            "The coffee wasn't warm enough",
            "She forgot to put sugar in",
        ],
    ),
    6: (
        [
            "He was the night watchman so dreaming means he slept on the job",
            "he works nights as a guard, he shouldnt have been asleep",
            "Because he was sleeping when he was supposed to be working the night shift",
        ],
        [
            "Was the boss angry about the dream?",
            "The boss thought he was crazy",
            "He sabotaged the plane",
        ],
    ),
    7: (
        [
            "A poisonous spider was in his shoe and bit him when he put it on",
            "he got bitten by something venomous hiding in his shoes, the last thing he put on",
            "venomous spider in shoe bit his foot, he felt sick, lay down and died",
        ],
        [
            "Was he poisoned?",
            "Was there something in his clothes?",
            "He had a heart attack from a tight tie",
        ],
    ),
    12: (
        [
            "He lives on a houseboat and ran out of drinking water far out at sea",
            "his home is a boat, he was on a long trip and died of thirst",
        ],
        [
            "Is his home a boat?",
            "Did he die of thirst?",
            "He fell down the stairs",
            "Carbon monoxide from his furnace",
        ],
    ),
}


def main() -> int:
    host = get_host(get_settings())
    if not isinstance(host, JevHost):
        print("JEV_API_KEY is not set.")
        return 2
    puzzles = {puzzle.id: puzzle for puzzle in starting_puzzles()}
    wrong = 0
    total = 0
    for puzzle_id, (solving, not_solving) in CASES.items():
        puzzle = puzzles[puzzle_id]
        print(f"\n{puzzle_id}: {puzzle.story[:70]}")
        for answer, should in [(a, True) for a in solving] + [(a, False) for a in not_solving]:
            answers = host.answers(puzzle, answer)
            ruling = ruling_of(puzzle, answers)
            ok = ruling.solved == should
            total += 1
            wrong += not ok
            print(
                f"  {'ok  ' if ok else 'MISS'} {'solves' if should else 'no    '} "
                f"sure={float(answers['solved']['noul']):.2f} close={ruling.closeness:.1f} "
                f"found={ruling.found} | {answer[:70]}"
            )
    print(f"\n{total - wrong} of {total} ruled as a person would.")
    return 1 if wrong else 0


if __name__ == "__main__":
    sys.exit(main())
