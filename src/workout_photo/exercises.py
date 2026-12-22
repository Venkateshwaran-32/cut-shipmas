"""Exercise names shared by category inference and local plan matching."""

EXERCISE_ALIASES = {
    "leg press": {"leg press", "sled leg press"}, "squat": {"squat", "barbell squat"},
    "leg extension": {"leg extension"}, "leg curl": {"leg curl", "hamstring curl"},
    "calf raise": {"calf raise", "calf raises"}, "bench press": {"bench press", "chest press"},
    "incline press": {"incline press", "incline bench press"}, "chest fly": {"chest fly", "pec fly"},
    "shoulder press": {"shoulder press", "overhead press"}, "lateral raise": {"lateral raise"},
    "triceps pushdown": {"triceps pushdown", "tricep pushdown"}, "dips": {"dip", "dips"},
    "lat pulldown": {"lat pulldown", "pull down"}, "pull-up": {"pull up", "pull-up", "chin up"},
    "seated row": {"seated row", "cable row"}, "barbell row": {"barbell row", "bent over row"},
    "deadlift": {"deadlift", "dead lift"}, "biceps curl": {"biceps curl", "bicep curl"},
    "face pull": {"face pull"}, "hip thrust": {"hip thrust"}, "lunge": {"lunge", "lunges"},
    "plank": {"plank"}, "treadmill": {"treadmill", "running"}, "bike": {"bike", "cycling"},
    "rowing machine": {"rowing machine", "rower"},
    "push-up": {"push up", "pushup"}, "crunch": {"crunch", "crunches"},
    "sit-up": {"sit up", "situp"}, "leg raise": {"leg raise"},
    "elliptical": {"elliptical", "elliptical trainer"}, "stair climber": {"stair climber", "stairclimber"},
    "dumbbell press": {"dumbbell press", "dumbbell bench press"},
}


def _exercise_key(name):
    """Lower-case, drop the word machine and simple plurals, so 'Squats' and 'Leg Press Machine' still match."""
    words = name.replace("-", " ").casefold().split()
    kept = []
    for word in words:
        if word in ("machine", "machines"):
            continue
        if word.endswith("sses"):
            word = word[:-2]
        elif len(word) > 2 and word.endswith("s") and not word.endswith("ss"):
            word = word[:-1]
        kept.append(word)
    return " ".join(kept)


_CANONICAL = {
    _exercise_key(alias): canonical
    for canonical, aliases in EXERCISE_ALIASES.items()
    for alias in aliases | {canonical}
}


def canonical_exercise(name):
    key = _exercise_key(name)
    return _CANONICAL.get(key, key)
