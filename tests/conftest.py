import os
import sys

# Make the repo-root package importable without installing it.
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# Tests use the official 20261 fixture as their only "published" semester, so
# they don't depend on what's in data/ (which may hold local drafts).
os.environ["SCHEDULE_ALLOC_DATA_DIR"] = os.path.join(os.path.dirname(os.path.abspath(__file__)), "fixtures")
