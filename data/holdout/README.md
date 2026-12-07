# Hold-out test set (written by Jon Cronin, not seen during development)

These submissions are scored separately from the seeded set, so the panel can see how the agent does
on inputs its builder did not design.

## How to add a case
1. Save the submission here: an email as `.txt`, a typed PDF as `.pdf`, or a crew export as `.csv`.
   Use realistic, messy wording. Make the data up (no real utility data).
2. Add an entry to `cases.yaml` with the correct answer, the way an engineer would read it.
3. Run: `python eval/run_eval.py --mode planned --set holdout`

## Rules the agent uses (so your expected answers line up)
- Valid hydrant IDs are **HYD-1001 to HYD-1040** (see `data/gis/hydrants.geojson`). Legacy tag **H-27**
  matches two hydrants. Anything else is "not in GIS".
- Mains of 12 in or larger (large-main rule): many hydrants, including HYD-1012 and HYD-1031 (16 in), HYD-1036 (24 in),
  HYD-1017 and HYD-1018 (30 in); check `data/gis/hydrants.geojson`.
- Hydrants with earlier approved tests: HYD-1001 (static 84 psi, 2025-04-15), HYD-1003 (80 psi),
  HYD-1024 (75 psi), HYD-1033 (79 psi). A static more than 10 psi different gives FLAG_STATIC_CHANGE.

| Code | When it should fire |
|---|---|
| ESC_MISSING_FIELD | No test hydrant, static, residual, outlet size + pitot, or test date |
| ESC_UNKNOWN_HYDRANT | Test hydrant not in GIS |
| ESC_AMBIGUOUS_HYDRANT | Test hydrant matches more than one GIS hydrant |
| ESC_RESIDUAL_GE_STATIC | Residual at or above static |
| ESC_UNITS | Static over 200 or pitot over 150 (not plausible as psi), or units stated that are not psi |
| ESC_UNGROUNDED | The model returned a number that does not appear in the submission |
| FLAG_LOW_DROP | Static minus residual below 10 psi |
| FLAG_LARGE_MAIN | Low drop on a 12 in or larger main (recommend flowing more than one hydrant) |
| FLAG_STATIC_CHANGE | Static more than 10 psi from the hydrant's last approved test |

Note: holdout_01a, 01b, 02a and 02b (written by Jon Cronin) were shown to the builder (Claude) before the multi-test and .eml fixes were written; their
"before" score was recorded first so the fix can be judged against it. Because fixes were then made against
them, they are now development cases. Cases added after 2026-12-06 that the builder has not seen are the true
hold-out; report them separately.

Ideas that test the agent honestly: two tests in one email; pressures written "72/55"; a forwarded
email chain where the numbers are in the quoted part; outlet size in words ("two and a half inch");
pitot given in gpm only; date written "4/14"; the flow and test hydrant swapped in the wording.

## Data note (2026-12-06)
`holdout_05_form.pdf` was removed: it was built on a real vendor flow-test report, and the visual redaction left
the original text (names, phone numbers, address, original readings) in the PDF text layer, which the agent reads.
Lesson for the panel: visual redaction does not hide text from a language model. The file was purged from git history on 2026-12-06 (git filter-repo, force-push).
A clean replacement will be typed from scratch.
