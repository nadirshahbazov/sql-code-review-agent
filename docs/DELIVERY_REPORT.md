# Delivery report

Version `v0.1.0`. Verified application code commit `8d6a28d4c1aa21f82faf9d64e1a543684d0da56a`.
See [evaluation](EVALUATION.md) for the fixture methodology and specific results.

| Requirement | Workflow | Implementation under `src/sql_review_agent/` | Verification | Observed result |
| --- | --- | --- | --- | --- |
| D 01–33, 37–40 | Dialect-aware static rules and exclusions | `rules/, core/source.py, core/parse_worker.py` | Labelled SQL benchmark and exact source mapping | Passed |
| D 34–36, §4–5 | Partial/complete diff, Git context, fingerprint and trust boundary | `core/diff.py, core/git.py, core/service.py` | Labelled fixtures, Git/CLI integration and Chromium diff case | Passed |
| D §7, §9–10 | Advisory provider, coverage, suppression and export provenance | `providers/, exporters/, api/, cli/` | Provider, suppression, SARIF schema and browser download checks | Passed |
| A §§4, 7–8 | Reproducible distribution and ordinary quality checks | `pyproject.toml`, `uv.lock`, `.github/workflows/ci.yml` | Frozen dependencies, Ruff, pytest, sdist/wheel and fresh wheel install | Passed |
| A §§5, 7 | Real provider adapter and response validation | `provider.py` | Controlled compatible HTTP responses and errors | Passed with simulated transport |
| A §§4, 10 | Local container packaging | `Dockerfile`, `compose.yaml`, `scripts/container-smoke.sh` | Nonroot startup, health, domain API, demo and shutdown | Passed |
| A §§9–10 | Public repository and versioned release | GitHub | Creation, push, public clone, Actions and release publication | See the [repository](https://github.com/nadirshahbazov/sql-code-review-agent), [workflow](https://github.com/nadirshahbazov/sql-code-review-agent/actions/workflows/ci.yml) and [release](https://github.com/nadirshahbazov/sql-code-review-agent/releases/tag/v0.1.0). |

## Observed checks

- Offline core: passed with synthetic data.
- Pytest: 87 of 87 passed, including 5 Chromium workflows. Browser tests used real Chromium against a locally running server.
- Evaluation: All independently labelled cases shown in the evaluation report. Recorded results apply to the supported fixture scope.
- Ruff lint and formatting: passed.
- Distribution: built a wheel and source distribution. Installed the wheel into a clean
  virtual environment outside the checkout and exercised its demo, a fresh input,
  health endpoint, packaged browser assets and OpenAPI schema.
- Clean source checkout: Passed in a fresh clone of the local Git repository. Public-clone evidence is recorded in the release notes.
- Docker: Passed. The Docker build used a trusted CA supplied as a BuildKit
  secret because this environment's HTTPS proxy uses an additional trust root.
- Live provider: not run — no authorized provider available.
- GitHub Actions: See the [CI run history](https://github.com/nadirshahbazov/sql-code-review-agent/actions/workflows/ci.yml) for commit-level results.
- Secret review: Gitleaks and inspection of tracked paths. Synthetic examples and
  screenshots are the only application data included.

The local web server is intended for loopback use. See the
[implementation specification](IMPLEMENTATION_SPEC.md) for limits and
[provider documentation](PROVIDERS.md) for live data handling.
