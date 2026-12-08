# Backlog

## Future: project version for consulting engineers (Jon, 2026-12-08)

**Idea.** Adapt the app from a utility's hydrant test log to a consultant's project file. Consultants often
test the same hydrants several times over a project that runs months or years, as the development is built,
off-site improvements go in, or operations change. Jon thinks this may be more useful to his company than the
utility version. Not started; recorded for later.

**What it would need.**
- A project as the unit of work: a project ID on every record, a hydrant can belong to several projects, and a
  per-project log of the relevant tests in date order with the change since the previous test.
- A one-page project summary for memo appendices and clients: the hydrants, each test's static, residual,
  flow and available flow at 20 psi, and the pressure-flow curves over time. Still marked DRAFT until a
  named engineer approves it.
- Third-party forms: keep the original file (already hashed), and let the engineer mark a source as usable or
  not usable, with a reason (for example, a cryptic form with no pitot reading or outlet size).
- Hydrant identity without the client's GIS: match by the client's ID, an address or coordinates, and keep the
  test hydrant key so the map view still works.
- Same boundaries: the agent stages, the engineer approves into the project log. Real client data stays local
  (local model), and the class version stays synthetic.

## Tonight (2026-12-07): make the standards support trustworthy

**Problem (Jon's review, 2026-12-07 morning).** The "Supporting passage" shown under a finding is often not
relevant. Examples:
- `INFO_NO_WORK_ORDER` cites `M17-TEST-RECORD` and shows the M17 flow-test field procedure (p. 66), which says
  nothing about CMMS or work orders. A work-order lookup is utility practice, not a standard.
- `INFO_RATING` shows NFPA 291 section 3.2.2 ("Listed"), a definition unrelated to the 20 psi rating pressure.

**Root causes.**
1. Some findings cite a standard they are not grounded in (work orders, history comparison, duplicate and
   context rules). These should cite utility practice only, or nothing.
2. The supporting page is found by keyword search (BM25) over the paraphrase, so it is a guess. A guess shown
   next to a finding looks like a citation and undermines trust.

**Plan.**
1. Audit every finding code against the registry. Keep a standards citation only where the standard actually
   states the rule or method. Re-point the rest to `UTIL-*` entries.
2. Replace page search with **pinned citations**: each registry entry gets the exact section, page and a short
   quoted sentence from the user's licensed copy (kept locally, not committed if it is long). The app shows that
   pinned passage, never a search result. An entry with no pin shows "clause not yet verified" and no passage.
3. Fill the pins from Jon's copies. Already found on 2026-12-07:
   - AWWA M17 (5th ed., 2016), Ch. 6 "Flow Tests", p. 52-53 (PDF p. 65-66):
     - Q = 29.83 c d^2 sqrt(P) -> `NFPA291-PITOT-FLOW` (also cite M17).
     - Figure 6-3 outlet-nozzle coefficients 0.9 / 0.8 / 0.7 -> `M17-OUTLET-COEFFICIENT`.
     - "pressure drop ... should be at least 10 psi" -> `NFPA291-MIN-DROP` (also cite M17).
     - "If the distribution system is strong (as it should be near a supply main) and the pressure drop is less
       than 10 psi, an additional flow hydrant should be added" -> `UTIL-LARGE-MAIN` (now grounded in M17).
     - "It is best for observers to calculate the flow in the field so that if the results appear in error,
       the test can be repeated immediately" -> supports the tester-calculation cross-checks.
   - NFPA 291 (2019): find the sections for the rating pressure, the projection formula, and the 10 psi drop.
4. Add a test: every finding code maps to a registry entry, and every standards entry used by a finding has a
   pin before `verified: true`.

**Note.** Jon's licensed PDFs carry an "Accessed by account ... User ..." stamp on every page. Avoid showing
whole pages in recorded demos; pinned quotes avoid this.

## Done (2026-12-07 evening)
- Findings remapped: each cites only the rules that actually support it; a finding can cite a utility rule and
  a standard together. Work orders, GIS IDs, test history and grounding now cite utility practice.
- Keyword "supporting passages" removed. Standards are shown only when pinned (section, page, short quote).
- AWWA M17 pinned (6 entries, Ch. 6, p. 52-53). Search tool: scripts/find_clause.py.
- tests/test_citations.py: every cited ID exists; verified standards are fully pinned; unpinned ones show no quote.
- NFPA 291 (2019) pinned: 4.1.1-4.1.3 rating and minimum residual, 4.2.1 ordinary demand, 4.6.6-4.6.7 pitot
  range (new INFO_PITOT_RANGE), 4.10.2.3 rounding (available flow now reported to nearest 100/50 gpm), 4.10.2.4
  projection. NFPA 291 does not state a 10 psi minimum drop; that rule is cited to M17 only.
- AWWA M31 (4th ed., 2008) Ch. 1 p. 2 and AWWA M32 (2017) 3.2.2 p. 67 and 3.4.1 p. 80 pinned. All 15 standards
  entries are pinned. M32 3.2.2 supports keying tests to hydrant asset IDs and accepting flow read from
  manufacturer-calibrated gauges (the reported-flow rule).
- M31 and M32 PDFs are AES-protected; reading them needs the `cryptography` package (now in requirements).
- The NFPA 291 Chapter 4 excerpt (newer edition) is image-only; citations stay on the full 2019 edition.

## Done (2026-12-07 morning)
- Audit log: runs are selected by original file name, then by test (hydrant and test date), not by run ID.
