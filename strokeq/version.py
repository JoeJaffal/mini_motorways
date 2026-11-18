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
# sq1-v5: game-file layout only (Plan 2 Task 6, decision D9): the setting-B-only kinds "dagger" (student rollouts with
#         labeller labels, wait_censored_B) and "online" (exploration games, explore_B and behav_logp_B), written by
#         gamefile.write_dagger_game; no change to frames, actions, masks, interrupts, teacher behaviour, the encoder
#         or the labels, and teacher files are written exactly as under sq1-v4
STROKEQ_VERSION = "sq1-v5"

# The game-file versions this code reads (new game files are still stamped STROKEQ_VERSION). sq1-v3 files stay
# valid under sq1-v4 (ruling R35): sq1-v4 changed only labels.py, and labels are computed from a game file when it is
# loaded, never stored in it; frames, actions, masks, interrupts, teacher behaviour and the file layout are the same,
# so a sq1-v3 file holds exactly what sq1-v4 code would record. sq1-v3 and sq1-v4 files stay valid under sq1-v5 for
# the same reason: sq1-v5 only added the dagger and online kinds, and a clean, eps or weak file written under sq1-v5
# records exactly what sq1-v4 recorded. Add a version here only when a bump changes no recorded data.
# Ruling R39(a): the mask cache key hashes mask.py only, while legal_mask also reads frames.py and actions.py, so any
# addition to this list (sq1-v5 is one) or any frames/actions change must rebuild every mask cache and check it. For
# sq1-v5 that is Plan 2 Task 8 Step 5: every base cache is rebuilt under sq1-v5 into a scratch root and compared,
# content-identical, with the caches in use (training is not held for it; a difference stops training).
GAMEFILE_VERSIONS = frozenset({"sq1-v3", "sq1-v4", "sq1-v5"})

# Models (model.pt) and run configs (config.json) of these older versions load only with allow_legacy /
# --allow-legacy, with a warning that names the version (model.check_model_version). sq1-v3 models were trained on
# the sq1-v3 labels (slightly wide BC target sets, R35) with the same encoder. sq1-v4 models (t13-main and its arms)
# were trained on teacher files only, with the same encoder and labels as sq1-v5. Resuming an older run is a code
# change.
LEGACY_MODEL_VERSIONS = frozenset({"sq1-v3", "sq1-v4"})
