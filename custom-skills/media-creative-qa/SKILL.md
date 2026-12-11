---
name: media-creative-qa
domain: media_motion
description: Inspect video and audio streams via ffprobe/ffmpeg with robust zero-dependency fallbacks for quality and contact sheet generation.
---

# Media Creative QA Skill

Probe media properties, detect black frames, and render visual contact sheets safely with graceful degradation when media tools are absent.

## Guidelines
- Verify ffmpeg and ffprobe binary availability before execution.
- Limit worker thread counts to maintain host stability.
