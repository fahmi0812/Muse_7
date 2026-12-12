---
name: Simple Codebase Design (YAGNI & Minimalism)
domain: software_engineering
description: Apply YAGNI, zoom-out architectural simplicity, deduplication, and delete-before-abstract discipline to eliminate bloat and over-engineering.
---

# Simple Codebase Design (YAGNI & Minimalism)

## Core Purpose
Apply rigorous minimalism, YAGNI (You Aren't Gonna Need It), Single Source of Truth (SSOT), and delete-before-abstract discipline to eliminate code bloat, speculative abstractions, and over-engineering.

## Guidelines & Action Plan
1. **Delete Before Abstract**:
   - Remove dead code, redundant wrappers, duplicate configuration files, and unused CLI subcommands before introducing new abstractions.
2. **YAGNI Enforcement**:
   - Reject speculative features or generalized frameworks built for single-use cases.
3. **Simplicity Metrics**:
   - Measure code footprint reduction (fewer LOC, fewer modules/dependencies) while maintaining 100% test suite green status.
