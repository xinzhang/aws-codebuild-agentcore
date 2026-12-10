#!/usr/bin/env python3
"""Run the coding-agent fixtures against the deployed agent."""

from __future__ import annotations

import sys

from coding_eval.cli import main

if __name__ == "__main__":
    sys.exit(main())
