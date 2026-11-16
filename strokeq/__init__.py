"""StrokeQ: a planner-free stroke-level agent for the Mini Motorways simulator."""
import os

# One OpenBLAS thread per process unless the caller says otherwise. Set here, before any strokeq module imports numpy
# (or scipy, which carries a second OpenBLAS): an OpenBLAS sized for every core commits about 0.5 GB of buffers per
# copy at import, which no StrokeQ process uses. Only OPENBLAS_NUM_THREADS is set: pip numpy and scipy both link
# OpenBLAS (scipy-openblas), while torch's CPU kernels take their intra-op thread count from MKL_NUM_THREADS /
# OMP_NUM_THREADS, so setting either of those would cap torch at one thread in the trainer and in foresee
# (final re-review M1, ruling R25). Processes that want one torch thread (DataLoader and play workers) call
# torch.set_num_threads(1) themselves.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
