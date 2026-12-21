"""Run the real service (app.main) for benchmarks; `--baseline` swaps the planner for the spec
section 14 starting policy so both are measured through the same HTTP stack.
    python bench/serve.py PORT DATA_DIR [--baseline]"""
import _env  # noqa: F401
import os
import sys

port, data_dir = int(sys.argv[1]), sys.argv[2]
os.environ["DATA_DIR"] = data_dir
if "--baseline" in sys.argv:
    import app.planner as pl
    import baseline
    pl.build_plan = lambda state, day, slots: baseline.baseline(pl.view_of(state, day), day, slots)
import uvicorn  # noqa: E402
from app.main import app  # noqa: E402

uvicorn.run(app, host="127.0.0.1", port=port, workers=1, log_level="warning")
