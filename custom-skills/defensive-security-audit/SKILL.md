---
name: defensive-security-audit
domain: defensive_security
description: Scan source trees for high-entropy secrets, unsafe execution sinks, and sensitive credential file exposure without reading secret contents.
---

# Defensive Security Audit Skill

Identify static security anti-patterns, dangerous sinks (eval, exec, shell=True), and unintended file exposure (.env, private keys).

## Guidelines
- Always redact discovered secrets or high-entropy tokens in audit reports.
- Check file permission metadata on credential paths without loading sensitive material.
