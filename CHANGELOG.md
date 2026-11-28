# Changelog

## 0.1.1

- Report incomplete coverage for Trino name-aligned set operations instead of a false projection-count error.
- Honor the supplied diff hunks and report the right source line when one of several identical findings is removed.
- Keep base and head evidence separate in hunk-only reviews. Reject malformed or overlapping hunks.
- Match nested and Git-quoted Unicode paths in browser uploads. Support explicitly selected local CLI files outside the current directory.
- Validate provider URLs before sending a request.

## 0.1.0

- Initial offline browser, API and CLI workflows.
- Versioned data contracts, synthetic fixtures and evaluation runner.
- Optional bounded OpenAI-compatible provider and local Docker setup.
