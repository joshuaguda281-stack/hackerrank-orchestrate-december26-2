# Are the Campaigns Working?

This is a local evidence and decision agent for the December release, tested with Python 3.11.2 on Linux. Run from the official checkout. To use the archive, extract its **contents** into `code/` beside the original, unmodified `dataset/`. No database server, web service or key is needed. Install the FFmpeg executable on PATH; it decodes video frames.

```bash
python3 -m venv .venv
.venv/bin/python -m pip install --upgrade pip
.venv/bin/python -m pip install -r code/requirements.txt
ffmpeg -version
.venv/bin/python code/main.py
```

The last command alone reproduces the root `output.csv` and `code/evaluation/traces.jsonl`. A fresh run ignores old checkpoints; `--resume` reuses completed case results keyed on source, configuration, media metadata and the exact request evidence, including cutoff. Avoid concurrent writers on the same split. A serial worker bounds memory; FFmpeg uses one decoder thread. Atomic renames keep incomplete runs separate. Run the evaluator only after successful generation. Bad schemas, corrupt databases or unknown required fields should be investigated, not replaced by hand-edited output.

```bash
.venv/bin/python -m unittest discover -s code -v
.venv/bin/python code/main.py --sample
.venv/bin/python code/evaluation/main.py --sample
.venv/bin/python code/regression.py
.venv/bin/python code/evaluation/main.py
.venv/bin/python code/package.py
```

Sample output and traces go to `sample_run.csv` and `sample_trace.jsonl`. Unit tests compare all 37 worked allocations as multisets, not text or hidden labels. `regression.py` also lists scored holds for manual inspection. No worked output is used by the scored agent. `package.py` requires a fresh code.zip destination; move an earlier archive aside. It stages an allowlist, scans for common credential patterns, tests ZIP integrity, extracts to a fresh folder and compares a regenerated local CSV byte-for-byte. It requires symlink support. Do not use Python's `-O` flag for packaging. The dataset, local caches and transcript are not in code.zip.

## Data dictionary and interfaces

`store.requests()` returns strings so IDs and ISO calendar dates are preserved. `Store.evidence(request)` returns one dated evidence package. SQLite sources are opened read-only, copied once to memory with new join indexes and queried with bound parameters. The brief is resolved by its embedded campaign ID. The brief gives the business context, test ceiling and generic KPI; the independent request specifies its actual objective, qualification, remaining dollars and deadline. Do not sum requests as if they were one client's simultaneous spend.

| Source | Grain and use |
|---|---|
| marketing_requests.csv | Unique case_id, campaign_id, as_of, decision_deadline, USD budget, objective, success_event, value/incentive per outcome, secondary name/operator/percentage points, free-text rules |
| case_scopes | scope_id within case, audience/region/language/age/device/OS/channel, eligible 1 only, nullable additional USD ceiling. Null-case peer scopes are reference-only. |
| ads | ad_id, campaign_id, campaign/peer, brand, nullable caption and CTA, newline-separated relative media paths. Peer catalog inspiration is not a buy. |
| delivery_report | delivery_id links scope_id and ad_id, calendar date, impressions/clicks/interactions/video starts and historical USD. Explicit reference deliveries may be outside buyable scopes. |
| outcome_reports | report_id, delivery_id, event, stage, count, reported_on, settles_on and definition. Funnel is not qualification. Exclude operational, planning, provisional and placeholder rows. Last applicable publication replaces earlier snapshots. |
| secondary_reports | report_id, delivery_id, metric, numerator, denominator, window_days and publication/settlement dates. Use the named metric, not a convenient parallel audit. |
| ad_limits | limit_id, exact scope/ad, max additional spend, remaining_capacity, reason including signed terms. Filter both effective_on and reported_on; latest effective then latest published governs. |
| ab_tests | comparison_id, arm_id, delivery_id, assignment, change and fixed-factor descriptions, reported_on. Multiple rows may represent one arm. |
| video_segment_metrics | segment_report_id, delivery_id, original start/end milliseconds, starts, finishes, CTA clicks and reported_on. Segment response informs edits, not causal attribution. |

## Decision process

`agent.decide(package)` returns the eight-field record and structured decision audit, consumed by `main.run`. `contract.py` validates JSON types, required keys and statuses. Eligibility is explicit. Missing, pending, zero and partial are distinct; the special unresolved audit uses the stated fixed cohort and adverse bound. When costs are undefined at zero, preserve the zero qualifying count separately. `policy.analyze` pools matching ad/scope reports, checks review consistency and applies request minimums. The secondary gate compares full precision against the inclusive threshold. A Wilson interval communicates sampling risk; it does not redefine the client's gate or guarantee future compliance.

`policy.optimize` uses integer cents. Divisible marginal return is historical qualifying count per dollar or contribution net of incentives and spend per dollar. Greedy ordering is for a single budget with nested scope and line ceilings; treat returns as local proxies inside the allowed headroom, not indefinite linear predictions. Fulfillment capacity is converted at observed cost. Indivisible reservations compare floored projected counts or projected net dollars, and the overlapping signed bundle enumerates compatible buys with account and local constraints. Test costs are assessed against the balance, not deducted from rollout. Unusable funds remain unallocated.

`inspect_media.py` builds optional review sheets with FFmpeg/Pillow. `vision.py` links reviewed cues to exact asset SHA-256 prefixes and original timestamps, checks served windows, decodes pixels and records contrast. The index was annotated from campaign images and decoded frames during development, not generated by a live vision API. Matching combines visual observations, caption language, CTA, placement vocabulary and signed notes. Missing files block funding. Coverage is sampled: no speech recognition, continuous motion analysis or guarantee of OCR precision. Edited assets need new review. `experiments.py` checks both arms, assignment problems, copy vs audience language, playback window, CTA and package differences. Outcome-rate ratios use an approximate independent Poisson interval, not a user-level significance test. Unlinked refills must not be credited as isolated effects. Quoted experiments include both arms and fees; dated slots add delivery and review days from day zero. Unpriced ideas are conditional, not commitments.

`prompts.txt` supplies local test hypotheses and edits. Scikit-learn TF-IDF retrieves wording for the question and brief; financial decisions, citations and narrative assembly are deterministic. Optional `CAMPAIGN_REVIEW=gemini` sends a brief, request, copy, approved note, metrics and one frame when available to Google for a binary rerank on rollout-ready test requests. Enable only with permission to send inputs. Configure `GEMINI_API_KEY` and `GEMINI_MODEL` in the process environment (see `.env.example`; no dotenv loading). `reviewer.py` embeds the constrained prompt, validates the choice, uses timeouts and bounded retries and falls back to the local edit on failure. No tool execution or financial changes are available to the model. This path was not live-tested. It may vary and incur provider charges. Leave it off for reproducible packaging. Missing FFmpeg or a joblib serial warning: check `ffmpeg -version`; serial operation itself is expected.

## Evaluation and limits

`evaluation/main.py` audits parsed CSVs, dated evidence, trace decisions and independently recomputed funded metrics/limits; then replays the local steps with recorded reviewer choices, without repeat provider calls. `evaluation/evaluation.md` has a verdict per case. `evaluation/usage_report.md` measures this run only, not development. Checkpoint hits do not incur fresh calls. Local features have no API tokens. Replay shares logic, so agreement cannot prove correct interpretation of every question. Numeric checks cannot certify free-text entailment or detect every confounder. Rules and vocabulary are specific to this release; arbitrary new contracts require review. No hidden evaluation result is known.

The separate coding transcript must be collected after the development session closes. With a genuine reviewed export under `agent-trace/<tool>/` and append-only `log.txt` in the root, run `.venv/bin/python code/package.py --transcript` to rebuild and inspect the nested archives. The packaging command does not export history or certify completeness. Never upload a missing-export notice as though it were a session trace.
