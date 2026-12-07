# Adoption brief (draft)

**For:** distribution engineering manager, Pinecrest Water Utility (fictional).

## The number
Today an engineer spends about **30 minutes** per flow test to log it and run the calculation, and about
**60 minutes** to produce a document to share. With the agent, the engineer reviews a staged record,
opens the original, and approves: target about **5 minutes** per test.

| | Current | With agent |
|---|---|---|
| Minutes per test, logged and calculated | 30 | TBD (measure) |
| Minutes per test, with shareable document | 60 | TBD (measure) |
| Tests where history is available on request | rarely | every approved test |

*Fill in from timed reviews and `eval/results/`.*

## Hold-out progression (scenarios written by Jon Cronin; 6 tests in 4 emails)
These cases drove the fixes, so they are development cases; a separate true hold-out is reported below.

| Run (qwen2.5:7b, planned) | Fields | Escalations | Flags | False alarms |
|---|---|---|---|---|
| Before (one test per email, raw .eml text) | 60.4% | 100% | 0% | 2 |
| After multi-test extraction and .eml decoding | 95.8% | 83.3% | 75% | 2 |
| After context-ID rule and reported-flow rule in code | 100% | 100% | 100% | 1 |
| After projected-flow handling and tester-calculation checks | 100% | 100% | 100% | 0 |

Seeded set after all fixes: 100% fields, escalations and flags, 0 false alarms (no regression).

## True hold-out
Four tests written by Jon Cronin after the code was frozen (commit 87e7544 for 03, 04 and 06; the clean PDF 05 was
added without code changes). Answer key written from the files before the agent was run.

| Case | Input | Fields | Result |
|---|---|---|---|
| 03 | Email, clean; tester's flow and projection both correct | 10/10 | Passed clean (correct) |
| 04 | Email; reported 1,444 gpm vs 1,244 gpm from the pitot reading | 10/10 | FLAG_FLOW_MISMATCH (correct) |
| 05 | Typed PDF with no test date | 10/10 | Escalated, no date invented (correct) |
| 06 | Spreadsheet in a transposed layout, three flow hydrants, no date | 4/18 | Escalated (correct), but one record per row |

Totals: emails and PDF 30/30 fields; escalations 2/2; flags 1/1; false alarms 0; about 32 s per test.

## Evaluation results (15 seeded tests)
| Configuration | Field accuracy | Escalation recall | Flag recall | False alarms | Seconds per test |
|---|---|---|---|---|---|
| No model (regex baseline) | 85.7% | 80% | 100% | 4 | <1 |
| qwen2.5:7b, planned | 100% | 100% (6 of 6) | 100% (7 of 7) | 0 | 20 (about 23 for an email or PDF) |
| qwen2.5:7b, agentic | 100% | 100% (6 of 6) | 100% (7 of 7) | 0 | 132 (guard finished the plan in 6 of 15 tests) |
| llama3.2:3b, planned | 99.2% | 100% (6 of 6) | 100% (7 of 7) | 1 (safe: missed outlet size on the informal email, so it escalated) | 11 (about 13 for an email or PDF) |

## What it does not do
See README "What it does not do". It is not a hydraulic model, not a fire-flow approval, and it never
writes to GIS, CMMS or the official log without an engineer.

## Planned improvements
Spreadsheet column mapping; Excel (.xlsx) files; several flow hydrants in one spreadsheet test;
duplicate detection across submissions; one escalation per unreadable file (not per row); Outlook .msg files; map view. Details in the README.

## Where it breaks
Informal wording, pressures without units, and outlets described in prose are the hardest inputs for a
small local model. Every such case is either escalated or caught at review; none reaches the log unseen. Spreadsheets in a layout other than the crew export are escalated row by row until column mapping is added.
