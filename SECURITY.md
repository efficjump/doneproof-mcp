# Security policy

DoneProof can read project files and execute explicitly approved verifier commands. It uses path
boundaries, direct argv execution, minimal environment inheritance, output limits, redaction, and
one-time approvals, but it is not an operating-system sandbox.

The evidence hash chain detects stored-record modification; it does not provide external timestamping
or identity attestation. Manual evidence is always labelled as attested rather than observed.

Use GitHub private vulnerability reporting after publication. Before publication, report issues
privately with reproduction steps and impact.
