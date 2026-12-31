"""The plugin catalog with every vendor module loaded. Reach the catalog through here.

A vendor module registers its plugins, and the converters between them, when it is imported. Every module in
``state`` and ``converters`` is imported here, so a new vendor module joins the catalog without editing this file.
"""

import importlib
import pkgutil

from abletoolz.plugins import converters, state
from abletoolz.plugins.state.catalog import CATALOG

for _package in (state, converters):
    for _module in pkgutil.iter_modules(_package.__path__):
        importlib.import_module(f"{_package.__name__}.{_module.name}")

__all__ = ["CATALOG"]
