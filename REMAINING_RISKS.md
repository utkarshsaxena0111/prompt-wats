# Remaining risks and release gates

**Comparison/integration candidate only; do not deploy or submit yet.** Official candidate scores are unknown.

1. Frontend lockfile install failed offline (uncached yallist 3.1.1). Full React semantic TypeScript check, Vitest, production build, browser workflow, responsive layout, keyboard/focus accessibility and large-table rendering remain unverified. 39 frontend test cases authored, not passed. Syntax transpilation and strict compilation of dependency-free API/types/utilities passed.
2. Docker build and production health/public access not tested. Verify reverse proxy behavior with `--no-proxy-headers` before any deployment. Existing Render configuration unchanged. No live changes made.
3. Ruff, Mypy, Radon, Bandit, Vulture and dependency vulnerability scanning not available; AST proxy is not a substitute. Hypothesis is not installed in this offline environment; actual collected suite nevertheless completed. Full statement coverage 90.76%, branch coverage not measured.
4. Repeated local benchmarks are limited to fixed seeded small/large workloads. Native process peak RSS includes dependencies, not per-object memory. Time-limited solver results can vary; no guarantee of official Efficiency 100. Snapshot isolation adds copying costs; actual production load and large browser tables untested.
5. Bootstrap calibration remains weak for lumpy and abruptly shifted demand; synthetic comparisons are not clinical validation. Baseline statistical assumptions and realized-demand replay acceptance policy intentionally preserved. The assistant is grounded/rule-based, not a generative clinical system.
6. Rate limit overflow can saturate, shared proxy peers can throttle legitimate users, and caches are process-local. Validate production admission policy and restart behavior. No external penetration testing.
7. Keep package version 7.6.1 and historical __version__ 7.6.0 unchanged until release approval, as requested. Candidate directory/archive label is v7.7, not an official release or evaluation.
8. Final integrated model comparisons were executed before last store/validation refinements (optimizer unchanged); full final regression suite subsequently passed. Equivalence is evidence for tested models, not universal proof. Actual solver smoke seed had no transfers; transfer rejection is tested in the full backend suite.
