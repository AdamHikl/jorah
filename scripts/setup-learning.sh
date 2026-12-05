#!/usr/bin/env bash
# Checks that Jorah can learn on the Claude CLI login. Changes nothing. Safe to re-run.
#
# Learning comes from two places:
#   1. The rules in workspace/AGENTS.md ("Learning and Automating"), which need no setup.
#   2. The nightly jorah-learning reflector (services/jorah-learning, deploy/jorah-learning.*),
#      which reads sessions in place and goes through the promotion checks.
# The old --create-review-job flag is retired (2026-12-05): an OpenClaw cron job built from
# config/learning-review.prompt.md would be a second reflector that skips those checks.
set -euo pipefail

REPO="$(cd "$(dirname "$0")/.." && pwd)"
JOB_NAME="Learning review"

case "${1:-}" in
  "") ;;
  --create-review-job)
    echo "Retired: the nightly jorah-learning reflector (services/jorah-learning, deploy/jorah-learning.timer) does the review; nothing was created." >&2
    exit 2 ;;
  *) echo "Usage: $0" >&2; exit 2 ;;
esac

oc() { openclaw --profile "${JORAH_PROFILE:-jorah}" "$@"; }

# `workshop list` reports the effective mode, including the default when it is unset.
if ! oc skills workshop list 2>/dev/null | grep -q "Mode: auto"; then
  echo "Warning: skills.workshop.autonomous.mode is off. skill_workshop still works, but unused-skill cleanup and any future background review will not run." >&2
fi

# A tools policy can hide skill_workshop. The coding profile, which is the default, allows it.
doctor_lines="$(oc doctor </dev/null 2>/dev/null | grep "skill_workshop" || true)"
if [ -n "$doctor_lines" ]; then
  echo "Warning: doctor reports a problem with skill_workshop:" >&2
  echo "$doctor_lines" >&2
fi

grep -q '^## Learning and Automating' "$REPO/workspace/AGENTS.md" \
  || { echo "workspace/AGENTS.md has no Learning and Automating section." >&2; exit 1; }

if oc cron list --all 2>/dev/null | grep -q "$JOB_NAME"; then
  echo "Warning: an old \"$JOB_NAME\" cron job exists. It would be a second, unchecked reflector; ask Adam to remove it (openclaw --profile jorah cron list)." >&2
fi
echo "Review job: retired; the nightly jorah-learning reflector does the review."
