---
name: balloon-resource-guard
domain: resource_governance
description: Monitor and govern host RAM pressure, swap ratios, and container memory ballooning safely with zero runtime dependencies.
---

# Balloon Resource Guard Skill

This skill governs system resource utilization, memory pressure thresholds (`MemAvailable`, PSI metrics, swap usage), and dynamic memory management.

## Guidelines
- Avoid high-allocations under low-memory conditions.
- Adhere strictly to pre-exec resource guard signals (`mem_pressure_guard.sh`).
