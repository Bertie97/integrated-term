"""Official Qt entry point for Integrated Term.

The legacy Tk implementation remains in ``legacy.tk_app``. Its process,
platform, parsing, and compatibility APIs are re-exported here so existing
integrations and tests keep using the same module surface.
"""

from legacy.tk_app import *  # noqa: F401,F403
from qt_app import *  # noqa: F401,F403
from qt_app import main


if __name__ == "__main__":
    raise SystemExit(main())
