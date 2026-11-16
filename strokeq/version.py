# Written into every game file and run config. Loaders refuse other versions, except the older game-file versions
# in GAMEFILE_VERSIONS and (with --allow-legacy) the model versions in LEGACY_MODEL_VERSIONS below.
# Bump on any change to frames, actions, masks, interrupts, teacher behaviour, the game-file layout, the encoder
# (encode.py) or the labels (labels.py). Ruling R17: the eps-only perturbation scheme is versioned by
# teacher.PERTURB_SCHEME (meta perturb_scheme in eps game files), not by a bump.
# sq1-v2: game files store intended_<s> and perturbed_<s> per decision (perturbed steps are 1-step decisions).
# sq1-v3: frames carry the trips_60s glob column (frames.TripWindow), which the encoder reads.
# sq1-v4: labels only (labels._Walker: Connect's crossing-diagonal rule, its water rule and DrawRoad's bridge gate
#         after a stroke's first change, and NativeJoinAt recomputed after a stroke's driveway turns; R35, R36 and
#         R37); game-file layout and content unchanged
STROKEQ_VERSION = "sq1-v4"

# The game-file versions this code reads (new game files are still stamped STROKEQ_VERSION). sq1-v3 files stay
# valid under sq1-v4 (ruling R35): sq1-v4 changed only labels.py, and labels are computed from a game file when it is
# loaded, never stored in it; frames, actions, masks, interrupts, teacher behaviour and the file layout are the same,
# so a sq1-v3 file holds exactly what sq1-v4 code would record. Add a version here only when a bump changes no
# recorded data.
GAMEFILE_VERSIONS = frozenset({"sq1-v3", "sq1-v4"})

# Models (model.pt) and run configs (config.json) of these older versions load only with allow_legacy /
# --allow-legacy, with a warning that names the version (model.check_model_version). sq1-v3 models were trained on
# the sq1-v3 labels (slightly wide BC target sets, R35) with the same encoder. Resuming an older run is a code change.
LEGACY_MODEL_VERSIONS = frozenset({"sq1-v3"})
