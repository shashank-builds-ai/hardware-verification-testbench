# Hardware Verification Testbench

A **UVM-inspired constrained-random verification framework in pure
Python** (standard library only), built from scratch: three simulated
hardware DUTs — a synchronous FIFO, an ALU, and a set-associative cache
controller — each checked against an independently implemented golden
reference model by a field-by-field scoreboard, driven by
constrained-random stimulus, and measured with functional coverage
(coverpoints, bins, crosses) and coverage-closure tracking. A seeded
bug-injection catalog proves the testbench can actually fail: 12
deliberate RTL-style defects are injected one at a time and the
scoreboard must catch every one.

The DUTs are **simulated transaction/cycle-level Python models**, not
real hardware or RTL — the point is the verification methodology
(constrained-random stimulus, reference-model checking, functional
coverage, fault injection) that design-verification teams use to sign
off silicon, implemented end to end and measured.

## Measured results

All numbers below are from actual runs of this code (seed 42 unless
noted; every run replays exactly from its seed).

**Coverage closure on clean DUTs** — constrained-random transactions
until 100% functional coverage, zero scoreboard mismatches throughout:

| DUT | Coverage bins | Txns to closure (seed 42) | Median over 5 seeds | Range over 5 seeds |
|---|---|---|---|---|
| FIFO (depth 8) | 29/29 = 100% | 250 | 200 | 100–250 |
| ALU (8-bit, 9 ops) | 76/76 = 100% | 3,550 | 2,350 | 250–4,800 |
| Cache (8 sets × 2 ways) | 54/54 = 100% | 150 | 150 | 100–200 |

The ALU is the long pole, and the reason is instructive: with seed 42
the last uncovered bin is `opcode_x_zero[OR,set]` — an OR producing a
zero result, which needs *both* operands zero. It is the only bin left
from transaction 1,200 to closure at 3,550. Corner-biased operands and
operand correlation (forcing `a == b` / `b == 0` occasionally) exist
precisely to hunt bins like this; without them the same seed took
8,600 transactions.

**Bug injection** — 12 seeded defects, each run over 5 seeds with a
5,000-transaction budget per seed: **12/12 bugs caught, on all 5 seeds
each.** Median transactions to detection:

| Bug | Median txns to detect | | Bug | Median txns to detect |
|---|---|---|---|---|
| `fifo_drop_simultaneous_write` | 2 | | `alu_slt_unsigned` | 8 |
| `fifo_data_lsb_flip` | 5 | | `alu_shift_off_by_one` | 15 |
| `fifo_stale_read` | 5 | | `cache_lru_frozen` | 39 |
| `fifo_full_off_by_one` | 119 | | `cache_no_dirty_writeback` | 55 |
| `alu_carry_inverted` | 2 | | `cache_stale_after_write` | 56 |
| `alu_no_overflow` | 7 | | `cache_tag_alias` | 6 |

**No false positives:** 100,000 clean transactions per DUT (300,000
total, seed 7, including a post-flush backing-memory check for the
cache) produced **0 scoreboard mismatches**.

**Tests:** 65 pytest tests, all passing, covering the coverage engine,
stimulus constraints, directed DUT corners, every injected bug, and
full-campaign closure.

## Features

- **Three DUT models with written specs** — synchronous FIFO (circular
  buffer, simultaneous read/write semantics, overflow/underflow,
  almost-full/empty flags), 8-bit ALU (ADD/SUB/AND/OR/XOR/SHL/SHR/
  signed SLT/MUL with carry/overflow/zero/negative flags), and a
  write-back, write-allocate, LRU cache controller (8 sets × 2 ways,
  16-byte lines, 4 KiB backing store, flush).
- **Independent reference models** — same spec, deliberately different
  machinery (deque vs pointer FIFO; unbounded-integer ALU vs bit-level
  flags; ideal-memory dict + `OrderedDict` LRU vs line arrays with age
  counters), so a coding slip is unlikely to be mirrored on both sides.
- **Constrained-random stimulus** — `dist`-style weighted choices,
  corner-biased integers (endpoints, sign boundaries 0x7F/0x80),
  predicate constraints solved by rejection sampling (e.g. shift
  amounts constrained to ≤ 15), operand correlation, sequence modes
  (FIFO fill/drain/simultaneous phases), and a constrained cache
  working set (3 hot lines per set against 2 ways, so clean and dirty
  evictions are constant). Everything is seeded and replayable.
- **Functional coverage** — coverpoints with named bins and illegal-bin
  detection, crosses with `ignore_bins` for combinations unreachable by
  construction (e.g. AND × carry-set), uncovered-bin reporting, and
  closure tracking with a coverage-vs-transactions history.
- **Scoreboard** — field-by-field DUT-vs-reference comparison; every
  mismatch records the transaction index, the stimulus, and the exact
  fields that diverged. The cache environment adds a post-flush
  backing-memory check that catches lost dirty data even if the
  evicted line is never re-read.
- **Bug catalog** — 12 realistic defects (off-by-one full flag,
  inverted carry, missing overflow, unsigned SLT, stale write-hit
  data, missing dirty writeback, tag-MSB aliasing, frozen LRU, …)
  injected via a `bug=` parameter, with detection latency measured
  per seed.
- **Campaign runner + CLI** — coverage-closure campaigns and
  bug-injection sweeps with a text report; exit code reflects
  pass/fail for CI.
- **Multi-seed regression + sign-off gates** — closure across seed
  sets aggregated per DUT (closure rate, median/worst transactions,
  persistent coverage holes uncovered on every seed), explicit
  sign-off gates with failure reasons, JSON/Markdown reports.

## Architecture

```
src/hw_verify/
  stimulus.py      weighted choice, corner-biased RandInt/RandChoice/
                   RandBool, ConstraintSet (rejection sampling),
                   sequence-mode sequencer
  dut.py           SyncFIFO, ALU, CacheController (simulated DUTs,
                   optional seeded bug per instance)
  reference.py     golden reference models, independently implemented
  coverage.py      Coverpoint / Cross / CoverageGroup, closure tracking
  scoreboard.py    field-by-field comparison, mismatch records
  bugs.py          catalog of 12 injectable defects
  environments.py  per-DUT env: stimulus -> DUT + reference ->
                   scoreboard + coverage sampling
  campaign.py      closure campaigns, bug sweeps, report dataclasses
  cli.py           hw-verify command
examples/          run_campaign.py, bug_hunt.py
  regression.py  multi-seed regression, hole analysis, sign-off gates
tests/             65 pytest tests
```

Each environment step generates one constrained-random transaction,
drives it into both the DUT and the reference, samples coverage from
the *reference* (spec-intended) outcome, and hands both outputs to the
scoreboard. Coverage sampled on intended behaviour stays meaningful
even when a bug is injected.

## Quickstart

```bash
pip install -e ".[dev]"     # stdlib-only runtime; pytest for tests
python -m pytest            # 65 tests
hw-verify --seed 42         # full campaign: closure + bug injection
hw-verify --dut cache --bugs-only
python examples/bug_hunt.py cache_no_dirty_writeback 42
```

Or as a library:

```python
from hw_verify import make_env, run_closure, run_bug, BUGS

result = run_closure("alu", seed=42)
print(result.coverage_percent, result.txns_to_closure)   # 100.0 3550

env = make_env("fifo", seed=1, bug="fifo_stale_read")
env.run(100)
print(env.scoreboard.summary())   # FAIL with first mismatch pinpointed
```

## Example output

`hw-verify --seed 42`:

```
Verification campaign (seed 42)

Coverage closure (clean DUTs):
  fifo   100.00% coverage (29/29 bins), closed in 250 transactions, 0 mismatches
  alu    100.00% coverage (76/76 bins), closed in 3550 transactions, 0 mismatches
  cache  100.00% coverage (54/54 bins), closed in 150 transactions, 0 mismatches

Bug injection: 12/12 bugs caught
  CAUGHT  fifo_full_off_by_one             (5/5 seeds, median 119 txns to detect)
  CAUGHT  fifo_data_lsb_flip               (5/5 seeds, median 5 txns to detect)
  CAUGHT  fifo_stale_read                  (5/5 seeds, median 5 txns to detect)
  CAUGHT  fifo_drop_simultaneous_write     (5/5 seeds, median 2 txns to detect)
  CAUGHT  alu_carry_inverted               (5/5 seeds, median 2 txns to detect)
  CAUGHT  alu_no_overflow                  (5/5 seeds, median 7 txns to detect)
  CAUGHT  alu_shift_off_by_one             (5/5 seeds, median 15 txns to detect)
  CAUGHT  alu_slt_unsigned                 (5/5 seeds, median 8 txns to detect)
  CAUGHT  cache_stale_after_write          (5/5 seeds, median 56 txns to detect)
  CAUGHT  cache_no_dirty_writeback         (5/5 seeds, median 55 txns to detect)
  CAUGHT  cache_tag_alias                  (5/5 seeds, median 6 txns to detect)
  CAUGHT  cache_lru_frozen                 (5/5 seeds, median 39 txns to detect)
```

`python examples/bug_hunt.py` (one bug, watched transaction by
transaction):

```
Injecting cache_no_dirty_writeback into the cache DUT (seed 42)
  defect: Evicting a dirty line discards it instead of writing it back to memory; the data is lost.

cache-scoreboard: FAIL (55 checked, 1 field mismatches; first: txn 54 [read addr=0x0b68] field read_data: expected 3026113008, got 0)
  txn 54 [read addr=0x0b68] field read_data: expected 3026113008, got 0

Coverage at detection: 87.0% (47/54 bins) after 55 transactions
```

## Multi-seed regression and sign-off gates

One seed closing coverage proves little; `run_regression` runs closure
for every (DUT, seed) pair — optionally plus the bug-injection sweep —
and aggregates per DUT: closure rate, median/worst transactions to
closure, total mismatches, and **persistent holes** (bins uncovered on
*every* seed: suspect unreachable or missing stimulus, vs. one unlucky
seed). `evaluate_signoff` applies explicit gates (closure rate,
mismatch budget, all bugs caught) and lists every failure reason;
requiring bug evidence from a closure-only regression fails rather
than silently passing. Reports render as JSON (CI artifact) or
Markdown. Simulated DUTs throughout — methodology evidence, not
silicon sign-off.

```python
from hw_verify import evaluate_signoff, run_regression

report = run_regression(duts=("fifo", "cache"), seeds=(42, 43),
                        include_bugs=True)
print(report.to_markdown())
# | fifo | 100% (2/2) | 225 | 250 | 100.00% | 0 | none |
# | cache | 100% (2/2) | 150 | 150 | 100.00% | 0 | none |
print(evaluate_signoff(report).summary())
# SIGN-OFF PASS: all regression gates met
open("regression.json", "w").write(report.to_json())
```

## Limitations

- The DUTs are simulated Python models at transaction/cycle level —
  no RTL, no timing, no X-propagation, no protocol checkers
  (assertions/SVA), and no formal verification. This demonstrates DV
  methodology and measurement, not silicon sign-off.
- Constraint solving is rejection sampling, not a SAT/SMT solver:
  fine for the loose constraints here, exponential for tight ones.
- Coverage is functional coverage of the modelled behaviour only;
  there is no code/branch coverage of the DUTs and no coverage of
  multi-cycle temporal sequences (e.g. back-to-back evictions).
- The 12 injected bugs are hand-written mutants, not an exhaustive
  mutation set; 12/12 caught measures these defects under this
  stimulus, not a proof of correctness.
- Pure Python throughput is ~3k transactions/second with coverage
  sampling — plenty for methodology demos, far from a hardware
  emulator.
