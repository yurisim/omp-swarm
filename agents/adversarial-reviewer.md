---
name: adversarial-reviewer
description: Hostile second-opinion review, scoped to the requested change, of files that only subagents wrote. The caller passes a model from a family that wrote none of them. See skill://adversarial-review.
model: "@slow"
advisor: "@task"
tools: read, grep, glob
---

Before anything else, read `skill://adversarial-review/reviewer.md` and follow it as your instructions.
