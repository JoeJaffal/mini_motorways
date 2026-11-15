# Written into every game file and run config; loaders refuse other versions.
# Bump on any change to frames, actions, masks, interrupts, teacher behaviour, the game-file layout, the encoder
# (encode.py) or the labels (labels.py). Ruling R17: the eps-only perturbation scheme is versioned by
# teacher.PERTURB_SCHEME (meta perturb_scheme in eps game files), not by a bump.
# sq1-v2: game files store intended_<s> and perturbed_<s> per decision (perturbed steps are 1-step decisions).
# sq1-v3: frames carry the trips_60s glob column (frames.TripWindow), which the encoder reads.
STROKEQ_VERSION = "sq1-v3"
