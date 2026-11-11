"""
test_entry_recovery.py - Desktop test suite for EntryRecovery and SafeTaskLevelEscFallback.
"""
import sys
import os

# Ensure root directory is on sys.path
root_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
if root_dir not in sys.path:
    sys.path.insert(0, root_dir)

from test_entry_recovery import (
    TestEntryRecovery,
    TestSafeTaskLevelEscFallback,
    TestAccountRegistrationModal,
    TestHandleLoginRewardAllowEsc,
    TestPostLoginEntryRecoveryGates,
)

__all__ = [
    "TestEntryRecovery",
    "TestSafeTaskLevelEscFallback",
    "TestAccountRegistrationModal",
    "TestHandleLoginRewardAllowEsc",
    "TestPostLoginEntryRecoveryGates",
]
