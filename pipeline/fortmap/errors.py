"""Errors a caller is expected to catch and show to the person who scanned."""
from __future__ import annotations


class ScanError(Exception):
    """The upload cannot be used: files missing, unreadable, unsafe, in a
    format we do not know, or too few frames."""
