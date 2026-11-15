"""StrokeQ: a planner-free stroke-level agent for the Mini Motorways simulator."""
import os

# One BLAS thread per process unless the caller says otherwise. Set here, before any strokeq module imports numpy
# (or scipy, which carries a second OpenBLAS): an OpenBLAS sized for every core commits about 0.5 GB of buffers per
# copy at import, which no StrokeQ process uses. OMP_NUM_THREADS is left alone: it would also cap torch's intra-op
# threads in the trainer.
os.environ.setdefault("OPENBLAS_NUM_THREADS", "1")
os.environ.setdefault("MKL_NUM_THREADS", "1")
