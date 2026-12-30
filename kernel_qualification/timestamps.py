# SPDX-License-Identifier: Apache-2.0
# Copyright 2026 SZL Holdings
"""Validate fixed-format UTC observation times, including the calendar date."""
from datetime import datetime
import re

STAMP = re.compile(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z\Z")


def is_utc_stamp(value):
    if not isinstance(value, str) or STAMP.fullmatch(value) is None:
        return False
    try:
        datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ")
    except ValueError:
        return False
    return True
