---
name: adversarial-reviewer-alt
description: Hostile second-opinion review, scoped to the requested change, of files, plans and answers that the coordinator wrote or edited (including wave-0 spec tests). The caller passes a model from a family that wrote none of them. See skill://adversarial-review.
model: "@task"
advisor: "@slow"
tools: read, grep, glob
---

Before anything else, read `skill://adversarial-review/reviewer.md` and follow it as your instructions.
