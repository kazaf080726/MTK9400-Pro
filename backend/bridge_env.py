# -*- coding: utf-8 -*-
"""Path / import glue for the Next backend.

Everything is derived from this file's location — no absolute paths:
    <this>/                  -> Next/backend
    <this>/../               -> Next
    <this>/../../MTK DeepLoader -> old repo (engine, app.backend, tools)

The old repo's `app.backend` package is used as a library:
  * engine_runner — builds the mtk.py command line + parses printgpt
  * session       — EngineSession (persistent mtkclient `server` protocol)
  * gptimg        — GPT/PGPT/SGPT parsing, building and CRC validation
"""
from __future__ import annotations

import importlib
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
PROJECT = os.path.dirname(HERE)
OLD = os.environ.get("MTKDL_OLD") or os.path.join(os.path.dirname(PROJECT), "MTK DeepLoader")
VENDOR = os.path.join(HERE, "vendor")
DATA = os.environ.get("MTKDL_DATA") or os.path.join(PROJECT, "_data")

for _p in (VENDOR, OLD):
    if _p and _p not in sys.path:
        sys.path.insert(0, _p)


def old_backend():
    """Import the old repo's pure-python backend helpers (as a package)."""
    er = importlib.import_module("app.backend.engine_runner")
    sm = importlib.import_module("app.backend.session")
    gi = importlib.import_module("app.backend.gptimg")
    return er, sm, gi


def offline():
    """Vendored offline adapters (payload / lk / super). May raise ImportError."""
    return importlib.import_module("offline")
