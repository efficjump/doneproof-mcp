# Architecture

- `TaskStore` persists versioned tasks, criteria, profiles, plans, and reports atomically.
- `VerifierDiscovery` derives commands from live project manifests.
- `WorkspaceFingerprint` detects code changes after evidence capture.
- `EvidenceLedger` appends hash-linked, provenance-labelled evidence records.
- `VerificationRunner` executes approved candidate commands and appends observed evidence.
- `CompletionAssessor` evaluates criteria without LLM judgment.
- `server.py` exposes the MCP tools and optional sampling for criterion proposals.
