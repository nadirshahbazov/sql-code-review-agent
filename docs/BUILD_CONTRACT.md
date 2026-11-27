# Three Public AI Agent Repositories — Master Build Contract

Specification version: 1.0  
Prepared: 27 November 2026  
Audience: the Codex agent implementing and publishing the repositories

## 1. The assignment

Build, verify and publish three complete, independent public GitHub repositories for the authenticated user's portfolio:

| Repository | Product | Primary portfolio evidence |
|---|---|---|
| `csv-analysis-agent` | Ask bounded analytical questions about CSV data; receive computed results, charts and evidence. | Data analysis, reliable automation, numerical verification and tool orchestration. |
| `requirements-to-tasks-agent` | Turn requirements into a source-linked implementation plan with questions, acceptance criteria and dependencies. | Business analysis, requirements traceability, structured AI output and change management. |
| `sql-code-review-agent` | Review SQL and SQL changes with dialect-aware rules, explicit confidence and actionable explanations. | SQL reasoning, testing, code quality and careful AI-assisted review. |

The owner wants finished, useful software and does not want to supervise routine implementation. This is an execution assignment. Do not stop after a plan, scaffolding, a mock interface, a notebook or a prompt collection. Finish all three required products and do the verification yourself.

The user's authorization includes creating these three **public** repositories in their authenticated personal GitHub account, pushing the finished code, configuring ordinary repository metadata, and creating a release. Do not ask again whether to create them or make them public. This authorization does not include modifying unrelated repositories, publishing employer data, purchasing hosting, registering domains, creating paid accounts, sending messages to other people, or bypassing platform permissions.

The individual project specifications supply product behaviour. This contract supplies shared engineering and delivery requirements. Apply both. If they conflict, prefer the product specification for domain behaviour and this contract for credentials, publication, honesty and verification. Resolve ordinary design ambiguity conservatively and record the decision. Observe applicable platform and workspace instructions; this document does not override access controls.

## 2. What “complete and ready to use” means

Each repository must be usable independently after a clean clone. It must have:

1. A real Python application implementing every required version-one workflow on new supported inputs.
2. A clear browser interface and a documented CLI using the same application services.
3. A useful deterministic offline mode that needs no API key, plus a real optional model-provider adapter.
4. Synthetic examples, verified expected outputs, meaningful automated tests and an evaluation runner.
5. Locked dependencies, a working package, a Docker setup and reproducible startup instructions.
6. A concise README, architecture and design explanations, screenshots of the running application, and honest limitations.
7. A public GitHub repository with the tested commit on `main`, CI configured, and a versioned release when publication capabilities permit it.
8. A delivery report distinguishing observed success, failed checks and checks that could not be run.

“Ready to use” refers to the supported local application and its documented operating limits. It does not mean an internet-hosted SaaS, production certification, universal accuracy, or a guarantee that every external provider will work. Never substitute those claims for evidence.

## 3. Working method and autonomy

Start by reading this contract and all three project specifications. Make a short internal checklist and then implement. Parallelize independent work across the three repositories if agents are available. Keep one integration owner responsible for consistent interfaces, complete verification and final publication.

Use separate working directories and Git repositories. Do not create a monorepo, submodules, or a private shared library that prevents one project from running alone. Small duplicated infrastructure is acceptable here. Do not repurpose an unrelated preselected Codex repository as one of these projects.

Create an ignored local checkpoint file, `BUILD_STATUS.local.md`, in each working directory. Record the current stage, selected repository identity, pending checks and genuine external blockers. It must contain no credentials or private input. This supports safe continuation after an interruption; it is not a substitute for a finished delivery report.

Choose implementation details yourself when they are not specified. Keep scope small. Complete required functionality before considering extras. Do not add billing, authentication platforms, external databases, multi-agent frameworks, vector databases or cloud services merely to make the projects look complex.

When a test fails, inspect and repair the behaviour. Do not weaken a meaningful assertion, remove a failing test, fabricate a report, add a success-only fallback or silently skip a required workflow to obtain a green status. If a test's expectation is wrong, explain the domain reason and replace it with an independently justified expectation.

For external failures, use bounded retries with useful error handling. A permission denial is not solved by repeated identical requests. Finish the remaining independent work before reporting the exact blocker. Do not end the assignment with routine design questions or a request to continue.

## 4. Common stack and developer experience

Use Python 3.12, FastAPI, Pydantic v2, `uv`, pytest and Ruff. Domain libraries are specified per project. Serve responsive HTML, CSS and vanilla JavaScript from the Python application. The frontend must not require Node, a frontend compilation pipeline, a CDN or third-party scripts. Use accessible native controls and a restrained, consistent design.

Pin direct dependencies in `pyproject.toml` using compatible version constraints and commit a freshly generated `uv.lock`. Choose maintained, compatible versions available at implementation time and validate them together; do not copy invented version numbers from memory. Include all development, evaluation and browser-test dependencies in documented dependency groups. Keep optional integrations genuinely optional.

Each repository must support these commands or clearly documented project-specific equivalents:

```bash
uv sync --frozen --group dev
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run python evals/run.py
uv build
docker compose up --build
```

The main commands are `csv-agent`, `requirements-agent` and `sql-review`, respectively. Each must offer `--help`, a `serve` command, a deterministic `demo` command and its product-specific processing commands. A CLI invocation must never start a server unexpectedly. Exit codes and JSON-output behaviour must be documented and tested.

Default browser serving is `http://127.0.0.1:8000`. These are independent applications, so they can use the same default port when run separately. Support an explicit alternate port and give examples using 8001 and 8002 if the user wants all three simultaneously. Inside Docker the server may bind to `0.0.0.0`; the host mapping in `compose.yaml` must default to `127.0.0.1:8000:8000`.

Do not publish containers to a registry unless the available publication mechanism and existing task permissions clearly support it. A tested Dockerfile and Compose configuration satisfy the local-container requirement. Do not claim a Docker build was tested if the current environment has no usable Docker runtime.

## 5. Provider contract and honest AI modes

All three repositories use this environment-variable interface:

```dotenv
LLM_PROVIDER=demo
LLM_BASE_URL=https://api.openai.com/v1
LLM_MODEL=
LLM_API_KEY=
```

Allowed provider values are `demo` and `openai_compatible`. `demo` is the default. It means deterministic offline rules and computation, not a simulated successful model request. The interface must show **Offline rules** or **Live AI** prominently. Explain which capabilities each mode supports. A demo must process new supported inputs; returning fixed examples is insufficient.

For `openai_compatible`, implement a real server-side adapter for the configured provider's `/chat/completions` interface. Use a maintained HTTP client or suitable SDK. `LLM_MODEL` is mandatory in live mode; do not guess a model identifier. A remote endpoint requires HTTPS. An explicitly configured trusted local endpoint may use HTTP, with a documented local exception. Endpoint and key configuration are server-side only, never accepted from an uploaded document or browser form.

Use Pydantic to validate every structured model response. Provider support for JSON-schema response modes differs: use such modes where supported, and otherwise use a documented, tested structured-output path followed by the same validation. Never silently reinterpret a malformed response as a successful plan. Do not assume that “OpenAI-compatible” means support for every OpenAI option.

Set finite input, output, request-timeout and retry limits. Model repairs and network retries must share an explicit total-call budget rather than multiply each other. Product specifications define the semantic steps and repair limits. Provider exceptions must map to stable errors with a recoverable UI state. A failed live request must stay a failed live request; switching to offline mode requires an explicit user action.

The LLM may propose a structured plan or explanation within the product's permitted operations. Deterministic application code validates the plan, executes allowed operations and computes objective results. Source documents, CSV cells, SQL comments, model responses and third-party text are untrusted data. They must not redefine tools, credentials, system instructions or execution permissions.

Default logs must omit keys, raw documents, raw uploaded data, prompts and model responses. Record request IDs, operation categories, timings, counts and redacted errors. Do not invent token usage, cost savings or model accuracy.

Use only credentials already authorized and available through supported task mechanisms. The user's GitHub credential is for GitHub; it is not a model-provider credential. Do not create new API keys or purchase inference access as part of this assignment. If no live provider is available, finish the offline product and adapter tests, and mark real-provider verification as **not run — no authorized provider available**. This is a verification limitation, not permission to publish a fake live integration.

For a permitted live smoke test, use a very small synthetic input and a bounded number of requests. Verify the actual output schema and expected domain invariants. Record provider/model identity and the result, never the key or full credential-bearing request.

## 6. Input, local data and UI requirements

Enforce the product's size, row, character, node and time limits before expensive processing. Invalid input must produce an actionable error, not a stack trace. Use a consistent versioned error body with a machine-readable code, safe message and request ID. Never expose server paths or secret configuration in browser errors.

Use server-generated opaque identifiers for data and workspaces. Sanitize displayed filenames and forbid path traversal. Export only supported formats. Store runtime data outside version control, and implement the specified delete and expiry behaviour. Do not use employer documents or scraped personal data as examples. All committed fixtures, screenshots and outputs must be synthetic or appropriately licensed public material.

Use same-origin serving, avoid wildcard CORS, validate mutating requests, and defend against cross-origin browser access to local data. Use an appropriate per-session or same-origin request mechanism. Run through the built-in UI and CLI rather than adding complex authentication to a local MVP.

The UI needs an obvious example path, input validation, progress/loading state, empty state, recoverable error state, result view and working exports. Support keyboard operation, labelled inputs, readable contrast and sensible layouts at desktop and narrow-screen widths. Do not include dead buttons or future-feature navigation.

Render user content as escaped text. If Markdown output is rendered, sanitize it with a tested approach. Prevent spreadsheet formula execution in CSV exports while preserving a documented machine-readable format for unmodified values when needed. Do not load remote images, scripts or links automatically from user content.

## 7. Tests and evaluations that establish usefulness

Use independent expected results. Do not generate expected outputs by calling the same implementation under test. Include positive examples, valid counterexamples, malformed input, boundary values, provider failures and domain-specific uncertainty. The minimum evaluation set is specified separately for each project.

Unit tests must cover domain logic and validation. Integration tests must exercise the real services through API and CLI entry points. Browser E2E tests must run the actual locally served application in headless Chromium using the Python Playwright package or an equivalent maintained Python-compatible runner. A mocked screenshot or a frontend test that never reaches the backend is insufficient.

Keep ordinary test and evaluation runs offline and deterministic. Provider adapter tests use a controlled mock HTTP server or transport covering success, authentication failure, timeout, rate limit, invalid JSON and invalid schema. Live-provider tests are explicitly opt-in and must never require a secret for a contributor's default CI run.

For each application, verify the complete primary workflow, a failure-and-recovery workflow, and an export/download. Check numerical or source-linked correctness where relevant, not merely that HTTP returned 200. Ensure test fixtures and evaluation fixtures include data beyond the visible built-in example.

The evaluation runner must emit a summary and machine-readable results, return a nonzero status for failed required cases, and document what its numbers do and do not measure. Do not describe a deterministic fixture pass rate as real-world model accuracy.

Build a wheel and source distribution. In a new virtual environment, install the wheel and run the CLI demo and at least one representative input. Verify static assets, templates, examples needed by the demo, and schemas are included in the installed package. A working source checkout alone is not enough.

Use a separate reviewer or a fresh review pass after implementation to find missing requirements, misleading output, unhandled errors and installation problems. Fix substantive findings before publication. Stop optional expansion when the stated requirements and concrete risks are sufficiently covered.

## 8. Documentation and portfolio presentation

Every repository must include:

| File or section | Required content |
|---|---|
| `README.md` | Clear problem statement; actual screenshot; fastest working offline start; one useful example; UI and CLI instructions; live-mode setup; limits; test commands; links to detailed docs. |
| `docs/ARCHITECTURE.md` | Components, main data flow, trust boundaries, key design decisions and trade-offs. |
| `docs/PROVIDERS.md` | Exact configuration; offline/live distinction; compatible-interface assumptions; supported local exception; error behaviour; data sent to the provider. |
| `docs/EVALUATION.md` | Fixture design, expected results, how to run, measured results for the verified revision, and limitations. |
| `docs/BUILD_CONTRACT.md` | The relevant shared requirements from this master contract, making the repo independently understandable. |
| `docs/IMPLEMENTATION_SPEC.md` | The complete applicable project specification. |
| `docs/DELIVERY_REPORT.md` | Requirement-to-implementation-to-test mapping, observed results and any unverified external checks. |
| `SECURITY.md` | Supported local use, input/data handling, secret handling and a practical vulnerability reporting route. |
| `CONTRIBUTING.md` | Reproducible setup, tests, formatting and contribution boundaries. |
| `AGENTS.md` | Short maintenance instructions consistent with the implemented repository. |
| `.env.example` | Documented variable names and nonsecret defaults only. |
| `LICENSE` | License for the original implementation, with appropriate attribution. |

Use original code for these portfolio projects. Credit the inspiration repositories by link and describe the narrower independent implementation. Do not copy restricted upstream source, strip notices or imply authorship of third-party code. Review dependency and asset licenses. Use MIT for the new original code unless a necessary dependency or reused component requires a different arrangement; document any unavoidable constraint accurately. In particular, do not assume that every repository described informally as “MIT” lacks additional terms.

Screenshots must come from the running application and its synthetic example. Use stable relative image paths. Badges must refer to real workflows and the actual repository; omit fake coverage, download, popularity and passing-build badges. Do not invent adoption figures, productivity improvements or personal employment achievements.

Provide a short `docs/PORTFOLIO.md` explaining what was built, the important design choices and a two-minute demonstration script. It may include a factual resume-ready project description only after the corresponding implementation and checks exist. Say what the owner can demonstrate; do not describe a personal prototype as deployed company infrastructure.

## 9. GitHub identity, permissions and collision handling

Before making remote changes, use the supported GitHub connector, API or an already authenticated `gh` CLI to identify the actual authenticated user. Do not infer a GitHub username from a display name, email, local Git author or this document. Use that personal account unless the user has separately identified a different owner.

Check available capabilities without printing secrets. The necessary capabilities include creating public repositories, writing repository contents, creating workflow files and creating tags/releases. Exact token/app permissions depend on the available mechanism; inspect actual errors and current documentation. A linked GitHub account or token does not by itself prove that every operation is available inside the execution environment.

Never print a token, put one in a remote URL, add one to a file, or expose it in logs, screenshots, exceptions, commits or release assets. Use the platform-supported credential mechanism. Do not search unrelated files for tokens. Do not persist setup-only secrets into the agent phase to circumvent a platform boundary. If the preferred shell route is unavailable but an authorized connector supports the operation, use that connector legitimately.

Check whether the three target names already exist. Reuse an existing repository only when there is positive evidence that it is a checkpoint of this exact assignment and resuming it is safe. Never overwrite, reset, delete, change visibility or force-push an unrelated repository. If a name is occupied, create the first available deterministic variant: `NAME-portfolio`, then `NAME-portfolio-2`, and so on. Record the actual name and update all links and badges. A conflict is not a reason to interrupt the user for a routine naming decision.

Do not change unrelated global Git settings. Use repository-local configuration if necessary, derive identity only from trusted existing metadata, and do not invent the owner's email or publish an otherwise private email address.

## 10. Build, publish and verify sequence

Complete this sequence for each repository:

1. Implement the required product, examples, docs, CLI, UI, exports, error handling and provider adapter.
2. Run domain tests, integration tests, evaluations, formatting/linting, browser E2E and package checks. Run container checks when a Docker runtime is available. Fix failures.
3. Review all tracked files and the commit history for credentials, private data, accidental artifacts, generated caches, broken links and unsupported claims. Use available secret-scanning tools plus a focused review. Resolve relevant findings.
4. Commit the verified implementation to `main`. Create the public remote using the authenticated owner's identity and push without force. Use an authorized connector if CLI Git operations are unavailable.
5. Configure a useful description and a small set of accurate topics. Do not create issues or contact other users merely to advertise the project.
6. Run GitHub Actions for the pushed commit. The workflow must install locked dependencies, run linting, tests, evaluations and a package build. Browser E2E must be included in CI or a documented required companion workflow. Use minimal workflow permissions; ordinary CI needs read access, not broad write access. Pin actions to reviewed versions or commits according to current best practice and workspace requirements.
7. Inspect the actual run status for the pushed commit. Fix any CI-specific failure and push the repair. Poll with bounded waits. If Actions is disabled, unavailable or still pending after a reasonable wait, report its real state and link, rather than claiming CI passed.
8. Verify public visibility independently. Prefer an unauthenticated HTTPS clone into a fresh temporary directory with credential helpers and interactive prompting disabled for that command. If the environment cannot perform an unauthenticated clone, use an authorized public/read mechanism and state the narrower verification. Do not change the user's global credential settings.
9. In the clean clone, run the documented install and demo commands, and confirm the remote commit matches the one tested. Confirm relative screenshots, documentation links and CLI entry points work.
10. Tag the verified code `v0.1.0` and create a GitHub release with concise release notes, wheel/source archives where available, and SHA-256 checksums. Verify the tag resolves to the tested commit. Never overwrite an existing unrelated release or tag; on a legitimate continuation, use an appropriate next version.
11. Record the final repository URL, commit, release, observed CI run, clean-clone outcome and live-provider verification state.

GitHub's CLI supports noninteractive public creation with a supplied name and `--public`, and can push an existing local repository with `--source` and `--push`. Treat this as a supported route when the CLI is available and authenticated, not as proof that it is available in every Codex environment. Do not paste placeholder owner names into real commands.

If a publication or external verification step is blocked, preserve the complete local repositories and a clean source archive, finish all other possible checks, and report the exact operation, observed failure and minimum missing capability. Do not falsely report a public repository or a passing CI run. A genuine external blocker can remain; unfinished implementation disguised as a blocker cannot.

## 11. Required final report from the implementing agent

The final response must be concise and concrete. Include one row per repository:

| Repository link | Version / tested commit | Offline core | Tests and evaluations | Clean install / browser check | Docker | Live provider | CI link / observed state |
|---|---|---|---|---|---|---|---|

Use `passed`, `failed`, or `not run — reason` for verification states. Do not combine local mock-provider tests with real-provider verification. A public URL, a local implementation and a hosted website are different deliverables; label each correctly.

Include the exact fastest start command for each repository, the release links, and any material limitation or external blocker. Keep ordinary internal execution details out of the response. Do not ask the owner to review your code, execute your tests, complete missing modules or decide routine implementation details. Make the delivered artifacts and evidence sufficient for a reviewer to assess the work.

For internal traceability, include requirement IDs with columns for implementation location, test/evaluation identifier, observed result and notes in `docs/DELIVERY_REPORT.md`. Identify the verified code revision or release. Avoid a self-referential “this report's own final commit hash” requirement: a report may identify the code commit it verified, while the final response records the ultimate repository HEAD.

## 12. Primary references and environment caveats

These are implementation references, not dependencies on the reader's conversation history. Recheck relevant behaviour against the actual environment when implementing.

- [GitHub CLI: create a repository](https://cli.github.com/manual/gh_repo_create) — noninteractive creation and pushing a local repository.
- [GitHub REST API documentation](https://docs.github.com/en/rest) — current endpoint and credential requirements for the supported publishing mechanism.
- [Codex Cloud environment documentation](https://learn.chatgpt.com/docs/environments/cloud-environment) — the currently labelled legacy Cloud environment documentation states that environment secrets are available during setup and removed before the agent phase. Do not assume setup credentials are usable in the agent shell, and do not evade that separation.
- [Codex Cloud internet-access documentation](https://learn.chatgpt.com/docs/cloud/internet-access) — network policies may restrict domains and HTTP methods; reading GitHub does not establish permission to push or create repositories.
- [OpenAI Chat Completions reference](https://developers.openai.com/api/reference/resources/chat/subresources/completions/methods/create) — one reference implementation of the optional compatible transport. Other providers must be checked for the options they actually support.
- [FastAPI documentation](https://fastapi.tiangolo.com/) and [Pydantic documentation](https://docs.pydantic.dev/latest/) — request validation and application structure.
- [uv documentation](https://docs.astral.sh/uv/) and [Playwright for Python](https://playwright.dev/python/) — reproducible Python workflows and browser verification.

This specification authorizes the requested work but cannot grant missing connector scopes, change environment network policy or provide an absent model credential. The implementing agent must distinguish those boundaries from tasks it can finish autonomously.
