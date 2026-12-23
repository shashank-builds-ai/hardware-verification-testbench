"""hw_verify: a UVM-inspired constrained-random verification framework.

Simulated FIFO / ALU / cache-controller DUTs, independent reference
models, a field-by-field scoreboard, functional coverage with crosses
and closure tracking, and a seeded bug-injection catalog that measures
whether the testbench can actually catch faults.
"""

from .bugs import BUGS, Bug, bugs_for
from .campaign import (
    BugResult,
    CampaignReport,
    ClosureResult,
    run_bug,
    run_bug_campaign,
    run_closure,
    run_full_campaign,
)
from .coverage import CoverageGroup, Coverpoint, Cross, IllegalBinHit
from .dut import ALU, AluOp, AluResult, CacheController, CacheResult, FifoOutputs, SyncFIFO
from .environments import AluEnv, CacheEnv, Environment, FifoEnv, make_env
from .reference import AluReference, CacheReference, FifoReference
from .regression import (
    DutRegression,
    RegressionReport,
    SignoffResult,
    evaluate_signoff,
    run_regression,
)
from .scoreboard import Mismatch, Scoreboard
from .stimulus import (
    ConstraintError,
    ConstraintSet,
    ModeSequencer,
    RandBool,
    RandChoice,
    RandInt,
    SequenceMode,
    weighted_choice,
)

__version__ = "0.1.0"

__all__ = [
    "ALU",
    "BUGS",
    "AluEnv",
    "AluOp",
    "AluReference",
    "AluResult",
    "Bug",
    "BugResult",
    "CacheController",
    "CacheEnv",
    "CacheReference",
    "CacheResult",
    "CampaignReport",
    "ClosureResult",
    "ConstraintError",
    "ConstraintSet",
    "CoverageGroup",
    "DutRegression",
    "Coverpoint",
    "Cross",
    "Environment",
    "FifoEnv",
    "FifoOutputs",
    "FifoReference",
    "IllegalBinHit",
    "Mismatch",
    "ModeSequencer",
    "RandBool",
    "RandChoice",
    "RandInt",
    "Scoreboard",
    "SequenceMode",
    "SyncFIFO",
    "bugs_for",
    "make_env",
    "run_bug",
    "run_bug_campaign",
    "run_closure",
    "run_full_campaign",
    "weighted_choice",
    "RegressionReport",
    "SignoffResult",
    "evaluate_signoff",
    "run_regression",
]
