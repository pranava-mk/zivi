"""The desktop zivi runs on. Each backend has the same functions; actions.py checks every argument first."""
import sys

if sys.platform == "darwin":
    from . import mac as desk
elif sys.platform == "win32":
    from . import windows as desk
else:
    from . import linux as desk

__all__ = ["desk"]
