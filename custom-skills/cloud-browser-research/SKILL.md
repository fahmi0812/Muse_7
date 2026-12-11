---
name: Cloud Browser & Deep Research Synthesizer
domain: deep_research
description: Orchestrate web research ingestion, CAPTCHA gating detection with zero bypass, taint guard secret scrubbing, prompt sanitization, and structured citation storage.
---

## When to Use
Use when ingesting external web research, articles, and documentation into Muse 7 memory ledger with rigorous security and citation tracking.

## Execution Steps
1. Scan raw content for CAPTCHA / anti-bot markers; halt immediately if detected.
2. Sanitize research text using TaintGuard secret scrubbing and prompt injection filters.
3. Extract concise facts and generate cryptographic SHA-256 content fingerprints and citations.
4. Ingest into SQLite MemoryStore with `namespace: research`.

## Verification & Safety
Strict compliance with anti-bot gating policies, zero bypass enforcement, and robust secret sanitization.
