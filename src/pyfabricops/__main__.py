"""Run the ``pyfabricops`` command as ``python -m pyfabricops``."""

import sys

from .cicd.cli import main

sys.exit(main())
