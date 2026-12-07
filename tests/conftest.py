import os
import sys

# script/ is not a package yet - its modules import each other by bare name
# (`import prep`), so put it on the path the same way running main.py does.
SCRIPT_DIR = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "script")
sys.path.insert(0, SCRIPT_DIR)
