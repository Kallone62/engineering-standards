"""Public lifecycle facade; the legacy CLI and imported names remain stable.

Forward attribute replacement to the defining module so legacy patch.object(lifecycle,
...) and direct module tests observe the same binding without duplicated implementations.
"""
import argparse
import hashlib
import json
import ntpath
import os
from pathlib import Path
from pathlib import PureWindowsPath
import secrets
import re
import stat
import subprocess
import sys
import tempfile
import time
import assurance
import observations
from hook_runtime import render_context
from types import ModuleType as _ModuleType
from . import models
from . import storage
from . import evaluation
from . import campaigns
from . import release
from . import state_machine
from . import gates
import owner_words
from . import runner
from . import cli

_OWNERS = {
    **dict.fromkeys(("ROOT", "MAX_BYTES", "MAX_FILES", "SUBMISSIONS", "MAX_SUBMISSION_BYTES", "RECALL_CHARS", "approved_check_only", "task_scope_context", "validate_existing_note", "proposal_fields", "LIFECYCLE_GUIDANCE", "submission_instructions", "output", "acceptance_context", "GoalResumeError",), models),
    **dict.fromkeys(("sha", "command", "git", "project", "state_dir", "load", "save", "policy_path", "enable", "policy", "fingerprint", "vault_path", "memory_engine", "memory", "note_path", "notes", "knowledge_receipt_path", "knowledge_verification", "record_knowledge_reviews", "excerpt_span", "recall", "session_path", "prepare_submissions", "submission_path", "existing_note_evidence", "receipt_snapshot",), storage),
    **dict.fromkeys(("evaluation_folder", "evaluation_start", "EVALUATION_FAILURES", "evaluation_failure_categories", "retain_process_review", "diagnostic_record", "diagnostic_report", "evaluation_finish", "evaluation_interrupt", "evaluation_report", "evaluation_all", "process_deficiencies", "project_samples", "cross_project_signals", "cross_project_evidence",), evaluation),
    **dict.fromkeys(("improvement_signals", "improvement_context", "campaign_area", "campaign_engine", "campaign_approval", "approve_campaign", "campaign_result_path", "run_approved_campaign", "campaign_context", "campaign_receipt", "DEPLOYMENT_WINDOW", "DEPLOYMENT_MIN_TURNS", "deployment_groups", "deployment_observations", "deployment_signals", "campaign_receipts", "acknowledge_campaigns", "standing_context",), campaigns),
    "adopt_campaign": release,
    **dict.fromkeys(("scope", "active_turn", "turn_notes", "submit", "apply_submission", "reflect", "resume_context", "restored_turn", "check_unresolved_stop_scope", "invalidate_failed_stop",), state_machine),
    **dict.fromkeys(("mechanical_review_evidence",), gates),
    "session_guidance": owner_words,
    **dict.fromkeys(("dispatch",), runner),
    **dict.fromkeys(("main",), cli),
}
__all__ = sorted([*_OWNERS, "argparse", "hashlib", "json", "ntpath", "os", "Path", "PureWindowsPath", "secrets", "re", "stat", "subprocess", "sys", "tempfile", "time", "assurance", "observations", "render_context"])


class _LifecycleFacade(_ModuleType):
    def __getattr__(self, name):
        owner = _OWNERS.get(name)
        if owner is not None:
            return getattr(owner, name)
        raise AttributeError(name)

    def __setattr__(self, name, value):
        owner = _OWNERS.get(name)
        if owner is not None:
            setattr(owner, name, value)
        else:
            super().__setattr__(name, value)

    def __delattr__(self, name):
        owner = _OWNERS.get(name)
        if owner is not None:
            delattr(owner, name)
        else:
            super().__delattr__(name)

    def __dir__(self):
        return sorted(set(super().__dir__()) | set(_OWNERS))


sys.modules[__name__].__class__ = _LifecycleFacade
