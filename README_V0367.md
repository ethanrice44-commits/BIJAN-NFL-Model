# BIJAN V0.3.6.7 — parallel forecasts and prospective research audit

**Add-only shadow experiment. NOT production, NOT betting-ready.**

## Installation

Extract the ZIP. Add its contents at the root of a development branch of `ethanrice44-commits/BIJAN-NFL-Model` based on the current `main`. Keep the folder structure. Do not upload the ZIP as a file. No existing files should be overwritten. Do not change the existing collector, baseline, pipeline, workflow, or historical records. PR #2 is separate; do not merge it to install this package. The existing workflow runs unittest discovery, so the new tests should run automatically on a new PR. In a local clone:

```
python -m pip install -r requirements.txt
python -m unittest discover -s tests -v
```

This package depends on existing main's `carry_engine.py`, `pipeline.py`, `roster_quality.py`, `roster_runner.py`, `data/HISTORY_2022_2025.csv`, and `tests/test_pipeline.py` fixture. It was tested offline with the archived V0363 integration plus provider hotfix; current GitHub main's additional conflict regression was not rerun here. Baseline Git blob `c8e8360a6f586df67af5ce31c4039bda21c6813b`. Test log: 40 passed, including 18 experimental/parallel tests (8 previously developed injury tests, 10 new parallel tests), 17 archived integration tests and 5 provider tests. GitHub CI on the actual branch is required before use. No live forecast or current-week injury context was supplied in these tests.

## Forecast protocol

- A_ORIGINAL: exact original TWO_STAGE_ROLE_V0351 allocator; same fitted baseline carry model, no changes to coefficients or source file. Team-volume randomness and seed organization differ from the existing `simulate()` wrapper because common draws are shared across all models.
- B_PARTICIPATION: uses historical injury-status/practice probability of recorded participation, before final roster review. Model was fitted on 1,226 timestamp-screened 2021–23 observations, not a live availability classifier. Out report -> 0; no reviewed report -> provisional inclusion, not a confirmed active player. Uses the V0366 experimental vectorized allocation sampler where there is a genuine adjustment; otherwise copies A's draws exactly.
- C_COMBINED_75: B plus 75% prior-appearance / 25% recent-four weighted carries for qualifying injury-supported return candidates. RB share mass is redistributed among remaining RBs. This is a shadow experiment; not a recommended permanent statistical change. No empirical snap-limit model. For reviewed active rosters B exactly equals A: the early participation model is unconditional on official active status and should not be applied again. C isolates the incremental return adjustment for reviewed active players.

All three use a shared pool and identical 20,000 integer team volume draws per side and model, with common game pace latent. Each run's stage is separate. Original production verification is untouched. The early research-only route is explicitly unverified; it uses the existing QA provisional 53-man candidate pool, conservatively excluding provider-designated inactives (identity review still required). It is not the verified engine input and may omit elevations/new players. Early output can never be betting-ready or override the main gate. The reviewed route calls the existing complete human-review gate and will not simulate blocked matchups. It does not integrate PR #2's optional evidence packet; reconcile that separately before adopting it. Never relabel an early forecast as reviewed.

## Game-day runs (manual, before kickoff)

Extract the Actions artifact so `capture/` contains `capture_manifest.json`, `file_sha256.json`, `candidate_pool.csv`, and `game_schedule.csv` at its top level. Use the freshest capture; early runs within 3 hours of kickoff and capture no older than 90 minutes, reviewed runs in existing final review window. Run on the local computer from repository root. Each output directory must be new, separate from capture and other inputs. These scripts make no Sportradar calls themselves. They retrieve NFLverse weekly stats unless `--stats-csv path` is supplied; that optional input is not independently authenticated and same-week stats are filtered out. One season/week per run.

1. Optional early-stage context template:

```
python parallel_runner.py --capture capture --stage early --template-only --output early_template
```

Copy `early_template/INJURY_CONTEXT_TEMPLATE.csv` to `context/INJURY_CONTEXT.csv`; see evidence rules below. If no independently reviewed context exists, do not fabricate it. Run without `--context`; all three models then produce identical draws. That is an infrastructure test, not evidence that injury adjustments improve accuracy.

2. Early freeze (before final inactive announcements; with valid context if available):

```
python parallel_runner.py --capture capture --stage early --context context --output week13_early
```

3. For final reviewed stage, obtain a fresh game-day capture, use existing `PLAYER_REVIEW_TEMPLATE.csv` and `TEAM_REVIEW_TEMPLATE.csv` in the capture's `integration/` folder (or gate output), and follow `README_FIRST.md` for independent human review and official source evidence. Copy them into `review/` as `PLAYER_REVIEW.csv` and `TEAM_REVIEW.csv`. Do not mark complete if evidence is incomplete. Generate a new context template if needed, omitting players excluded from the reviewed pool:

```
python parallel_runner.py --capture final_capture --stage reviewed --review review --template-only --output final_template
python parallel_runner.py --capture final_capture --stage reviewed --review review --context final_context --output week13_reviewed
```

If no verified injury context, omit `--context`. Final runs refuse conflicting Out reports for human-reviewed active players. Only a completed freeze with `IMMUTABLE_MANIFEST.json` is valid; blocked or interrupted runs do not create one. Preserve the ZIP and manifest hash outside the repository (append-only archive); hashes alone are not physical immutability. No forecast files should be overwritten. Code snapshots, training inputs, filtered statistics, roster/source files, normalized context, seeds by code, draw index and raw arrays are preserved. Never reconstruct an earlier freeze after kickoff.

### Injury context evidence

Each populated row of `INJURY_CONTEXT.csv` must refer to an exact RB ID in the shared pool. Use status `Questionable`, `Doubtful`, `Out`, `No designation` (only with documented report), or blank. Practice values should follow the NFLverse report vocabulary (`Full Participation in Practice`, `Limited Participation in Practice`, `Did Not Participate In Practice`, `Unknown`). `return_eligible=YES` requires all the V0366 candidate conditions: at least 3 prior same-team appearances, 1–10 consecutive team games missed (exclude bye weeks), at least one injury-related Out report during absence, prior-appearance average >=10 carries over the last up-to-four appearances, pre-absence lead RB by the prior-four-team-game workload, no intervening other-team appearance. Attest `prior_appearance_count`, `prior_injury_out=YES`, `pre_absence_lead=YES`, `same_team_history=YES`, `missed_team_games`, `prior_appearance_carries` only from documented pregame history. Use a combined archived evidence packet if needed. The manifest timestamp for the reviewed packet must be within 10 days of kickoff, and all underlying facts must be genuinely available before kickoff. The source file must be inside the context folder, with its SHA-256, HTTPS URL, real timezone-aware published and captured times, and reviewer name. Blank rows are permitted. The runner validates structure, identity, hashes, timestamps and qualifying inputs, but does not authenticate source claims or independently derive return flags. This manual input bridge is the major remaining live integration blocker; do not fake inputs. Prior-appearance mean is not synonymous with healthy-game mean.

Reproduce participation fit without additional API requests:

```
python build_participation_fit.py BIJAN_V0366_Historical_Evidence_CSV.zip reproduced_fit.json
```

## Postgame audit (after official final results)

Copy `templates/ACTUALS.csv` and fill actual carries by exact game/team/GSIS ID for every forecast RB, including explicit verified zero outcomes and any missed positive-carry players. `result_status=FINAL` is a human attestation; include source URL and actual capture time. Missing rows stay unknown rather than silently becoming zero. Copy `templates/ODDS.csv` if using archived market lines. `market=RUSH_ATTEMPTS`; `side=OVER` or `UNDER`; line integer/half-integer; American odds signed, absolute value >=100; quoted time no later than freeze; source URL, book and quote_type=`ARCHIVED` for real quotes. Archive original source externally; timestamp does not guarantee price remained available at freeze. `HYPOTHETICAL` quotes are reported separately; never label invented prices archived. No actual line data is included in this package.

```
python postgame_audit.py --freeze week13_early --actual actuals.csv --odds odds.csv --output week13_early_audit
python postgame_audit.py --freeze week13_reviewed --actual actuals.csv --odds odds_final.csv --output week13_reviewed_audit
```

Omit `--odds` if none were archived. Audit validates hash manifest and exact draw mapping; scores carry MAE, bias, RMSE, interval coverage, threshold Brier scores, missing actuals and omitted positive rushers, and exact archived quote OVER/UNDER/PUSH probabilities, nonpush break-even and calibration, EV, hypothetical equal-stake positive-EV outcome statistics, and Excel/CSV output. Pushes are excluded from nonpush win calibration but incorporated in EV. Duplicate/related market quotes are not independent and hypothetical outcomes are not actual wagers. Do not pool early and reviewed forecasts or compare changes across stages as if player pools were identical. Compare models within each stage first. No rushing-yard predictions or full-game forecasts yet. The package does not download historical or live odds, automatically retrieve complete official rosters, derive injury return features automatically, or change the GitHub workflow. CI and live validation remain necessary.
