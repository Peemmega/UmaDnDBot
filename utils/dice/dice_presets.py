MAX_SPEED_PHASE = {
    "Front": {
        "start": 16,
        "mid": 22,
        "late": 22,
    },
    "Pace": {
        "start": 16,
        "mid": 20,
        "late": 24,
    },
    "Late": {
        "start": 14,
        "mid": 18,
        "late": 24,
    },
    "End": {
        "start": 14,
        "mid": 18,
        "late": 26,
    },
}

# Each Speed point raises the starting current speed by this much.
SPEED_START_BONUS_PER_POINT = 0.5


def get_start_speed(style: str, speed_stat: int | float = 0) -> float:
    """Starting current speed: the style's base plus the Speed stat bonus."""
    return (
        MAX_SPEED_PHASE[style]["start"]
        + int(speed_stat or 0) * SPEED_START_BONUS_PER_POINT
    )


DICE_PRESET = {
    "Front": {
        "White": {
            1: {"d": 2},
            2: {"d": 4, "kh": 2},
            3: {"d": 4, "kh": 2},
            4: {"d": 6, "kh": 2},
        },
        "Gold": {
            1: {"d": 4, "kh": 2},
            2: {"d": 2},
            3: {"d": 2},
            4: {"d": 2},
        },
    },
    "Pace": {
        "White": {
            1: {"d": 1},
            2: {"d": 2},
            3: {"d": 2},
            4: {"d": 3},
        },
        "Gold": {
            1: {"d": 4, "kh": 1},
            2: {"d": 4, "kh": 2},
            3: {"d": 4, "kh": 2},
            4: {"d": 4, "kh": 3},
        },
    },
    "Late": {
        "White": {
            1: {"d": 1},
            2: {"d": 1},
            3: {"d": 4, "kh": 2},
            4: {"d": 4, "kh": 3},
        },
        "Gold": {
            1: {"d": 1},
            2: {"d": 2},
            3: {"d": 6, "kh": 3},
            4: {"d": 6, "kh": 3},
        },
    },
    "End": {
        "White": {
            1: {"d": 1},
            2: {"d": 1},
            3: {"d": 4, "kh": 3},
            4: {"d": 6, "kh": 3},
        },
        "Gold": {
            1: {"d": 1},
            2: {"d": 1},
            3: {"d": 4, "kh": 2},
            4: {"d": 6, "kh": 4},
        },
    },
}
