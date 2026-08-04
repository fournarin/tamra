## What changed

<!-- One paragraph. What behaviour is different after this merges. -->

## Why

<!-- The problem. Link the design record if this implements one. -->

Design record:

## How it was verified

<!-- Not "tests pass" — CI already says that. What did you actually check? -->

- [ ] `pytest` covers the new behaviour, including the failure path
- [ ] Retrieval or generation changed → evaluation suite re-run, numbers below
- [ ] Public API changed → contract test updated

<!-- Paste eval deltas here when retrieval/generation changed. -->

## Clean-room check

- [ ] Written from the design record, not transcribed from another codebase
- [ ] No document, configuration, or identifier from any employer
- [ ] New corpus files listed in `data/corpus/SOURCES.md`
