"""python -m patcher: open the window, or run headless with --help options."""

import sys

from .cli import main

sys.exit(main())
