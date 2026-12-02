#!/usr/bin/env bash
# Linux (WSL on the PC) version of scripts/setup-permissions.sh, run as jorah.
# Writes ~/.claude-jorah/settings.json: what delegated Claude Code (ACP) may do.
# Safe to re-run. Only touches Jorah's Claude Code config, never ~/.claude.
# Needs bubblewrap and socat for Claude Code's Linux sandbox; it fails closed without them.
#
# - File tools: reads stop at the working directory; writes stay in sandbox/ and ~/work.
# - Bash: runs in Claude Code's Linux sandbox (bubblewrap) with writes confined to sandbox/, ~/work and Claude Code's
#   temp folder, no home directory reads except sandbox/ and ~/work, no network. Fails closed
#   if it can't start.
# - WebFetch and WebSearch run outside the sandbox, so they are denied by rule.
# - Model: Opus 5.5 at medium effort (Adam, 2026-11-10), for Jorah's coding sessions on his Max plan.
# - Text deny rules are only a second line. The sandbox is what holds.
#
# Package registries: npm and PyPI are open to sandboxed commands by default (Adam, 2026-11-10),
# so a job can run `npm ci` or `pip install` from a lockfile. JORAH_PACKAGE_NETWORK=0 closes them.
# Mirrors: sandboxed commands may read ~/.jorah-github/mirrors, the jorah-github plugin's trusted
# copies of GitHub, so a job can `git fetch github` without network or token.
# PATH: the Gateway's own PATH with Jorah's toolbox (/opt/jorah-toolbox/bin, approved tools'
# wrappers; readable, never writable) after it, so a toolbox entry never shadows a system
# command (as in services/jorah-projects claude.py). Nothing else is opened by it.
set -euo pipefail

[ "$(id -un)" = jorah ] || { echo "Run this as jorah."; exit 3; }
for bin in bwrap socat; do command -v "$bin" >/dev/null || { echo "$bin is missing: Claude Code's sandbox needs it."; exit 3; }; done
SANDBOX="$HOME/sandbox"
PROJECTS="$HOME/work"
CONFIG_DIR="$HOME/.claude-jorah"
SETTINGS="$CONFIG_DIR/settings.json"
USER_ID="$(id -u)"

mkdir -p "$SANDBOX" "$PROJECTS" "$CONFIG_DIR"
chmod 700 "$CONFIG_DIR" "$SANDBOX" "$PROJECTS"

# A spawn with no explicit cwd inherits the agent's workspace, not the acpx default. These
# keep Jorah's memory and identity files out of reach; the brain uses OpenClaw's own tools.
WORKSPACE="$HOME/workspace"

# Second line for a task spawned with its working directory outside sandbox/.
SECRET_DIRS=(.ssh .aws .gnupg .claude .claude-jorah .openclaw .openclaw-jorah .jorah-brain .acpx
  .codex .gemini .copilot .config .docker .kube .supabase .pulumi .amplify .mcp-auth
  .local/share/keyrings)
SECRET_FILES=(.claude.json .netrc .npmrc .git-credentials .zsh_history .bash_history)

read_denies=""
for dir in "${SECRET_DIRS[@]}"; do
  read_denies+="      \"Read(/$HOME/$dir/**)\","$'\n'
done
for file in "${SECRET_FILES[@]}"; do
  read_denies+="      \"Read(/$HOME/$file)\","$'\n'
done

MIRRORS="$HOME/.jorah-github/mirrors"
mkdir -p "$MIRRORS" && chmod 700 "$HOME/.jorah-github" "$MIRRORS"

# A job can't answer a permission prompt: acpx answers each one with "deny". Claude Code asks
# about some sandboxed commands anyway, mostly compound ones such as `ls; echo "exit=$?"` (it
# checks each part, and autoAllowBashIfSandboxed doesn't cover every part). These name the
# everyday parts of a coding job so such a command runs without a prompt (tested on the PC
# 2026-11-27: refused without them, "subcommandResults" accept with them). They only skip the
# prompt: every command still runs in the sandbox, and the deny rules below still win.
JOB_ALLOWS=(
  "cd *" "echo *" "printf *" "pwd" "true" "test *"
  "ls *" "cat *" "head *" "tail *" "wc *" "sort *" "uniq *" "diff *" "grep *" "rg *" "sed *"
  "mkdir *" "touch *" "cp *" "mv *"
  "git status *" "git diff *" "git log *" "git show *" "git grep *" "git ls-files *"
  "git rev-parse *" "git branch *" "git fetch github *" "git switch *" "git checkout -b jorah/*"
  "git add *" "git commit *" "git rm *" "git mv *"
  "npm ci *" "npm run *" "npm test *"
  "npx tsc *" "npx eslint *" "npx prettier *" "npx jest *" "npx vitest *" "npx expo lint *"
  "pytest *" "python3 -m pytest *" "pip install -r *" "python3 -m pip install -r *"
)
job_allows=""
for rule in "${JOB_ALLOWS[@]}"; do
  job_allows+="${job_allows:+,$'\n'}      \"Bash($rule)\""
done

# Rules for the jobs themselves, loaded as user memory from CLAUDE_CONFIG_DIR. Jorah's own rules
# are in workspace/AGENTS.md; this is what Claude Code reads.
JOB_RULES="$CONFIG_DIR/CLAUDE.md"

if [ "${JORAH_PACKAGE_NETWORK:-1}" = "1" ]; then
  allowed_domains='"registry.npmjs.org", "pypi.org", "files.pythonhosted.org"'
  cache_env=",
    \"npm_config_cache\": \"$SANDBOX/.cache/npm\",
    \"PIP_CACHE_DIR\": \"$SANDBOX/.cache/pip\""
else
  allowed_domains=''
  cache_env=''
fi

# The Gateway's PATH (docs/runbooks/cutover.md) with the toolbox's wrappers after it.
JOB_PATH="$HOME/.local/bin:/usr/local/bin:/usr/bin:/bin:/opt/jorah-toolbox/bin"

# CLAUDE_CODE_TMPDIR moves Claude Code's own session files into sandbox/, so the
# /tmp/claude-<uid>/-* denies can fence off other Claude Code sessions' scratch files.
umask 077
cat > "$SETTINGS" <<EOF
{
  "disableClaudeAiConnectors": true,
  "model": "claude-opus-5-5",
  "effortLevel": "medium",
  "env": {
    "CLAUDE_CODE_TMPDIR": "$SANDBOX/.tmp",
    "PATH": "$JOB_PATH",
    "GOMODCACHE": "$PROJECTS/.cache/go/mod",
    "GOCACHE": "$PROJECTS/.cache/go/build",
    "GOTOOLCHAIN": "local",
    "GIT_AUTHOR_NAME": "Jorah",
    "GIT_AUTHOR_EMAIL": "jorah@localhost",
    "GIT_COMMITTER_NAME": "Jorah",
    "GIT_COMMITTER_EMAIL": "jorah@localhost",
    "GOFLAGS": "-modcacherw"$cache_env
  },
  "permissions": {
    "blockReadsOutsideWorkingDirectories": true,
    "additionalDirectories": ["$SANDBOX", "$PROJECTS"],
    "allow": [
      "Edit(/$SANDBOX/**)",
      "Edit(/$PROJECTS/**)",
      "Bash(rm *)",
      "Bash(rmdir *)",
$job_allows
    ],
    "deny": [
      "Read(/$WORKSPACE/**)",
      "Edit(/$WORKSPACE/**)",
      "WebFetch",
      "WebSearch",
$read_denies      "Bash(git push *)",
      "Bash(rm -rf *)",
      "Bash(rm -fr *)",
      "Bash(sudo *)",
      "Bash(git reset --hard *)",
      "Bash(git clean *)",
      "Agent",
      "Workflow",
      "EnterWorktree",
      "ExitWorktree",
      "CronCreate",
      "CronDelete",
      "ScheduleWakeup",
      "RemoteTrigger",
      "PushNotification",
      "ListAgents",
      "SendMessage",
      "DesignSync"
    ]
  },
  "sandbox": {
    "enabled": true,
    "failIfUnavailable": true,
    "autoAllowBashIfSandboxed": true,
    "allowUnsandboxedCommands": false,
    "filesystem": {
      "denyRead": [
        "$HOME",
        "/tmp/claude-$USER_ID/-*"
      ],
      "allowRead": [
        "$SANDBOX",
        "$PROJECTS",
        "$MIRRORS"
      ],
      "denyWrite": [
        "$WORKSPACE",
        "/tmp/claude-$USER_ID/-*"
      ]
    },
    "credentials": {
      "envVars": [
        { "name": "ANTHROPIC_API_KEY", "mode": "deny" },
        { "name": "ANTHROPIC_AUTH_TOKEN", "mode": "deny" },
        { "name": "CLAUDE_CODE_OAUTH_TOKEN", "mode": "deny" },
        { "name": "CLAUDE_CODE_MESSAGING_TOKEN", "mode": "deny" },
        { "name": "OPENCLAW_GATEWAY_TOKEN", "mode": "deny" },
        { "name": "OPENCLAW_GATEWAY_PASSWORD", "mode": "deny" },
        { "name": "TELEGRAM_BOT_TOKEN", "mode": "deny" },
        { "name": "GITHUB_TOKEN", "mode": "deny" },
        { "name": "GH_TOKEN", "mode": "deny" }
      ]
    },
    "network": {
      "allowedDomains": [$allowed_domains],
      "strictAllowlist": true
    }
  }
}
EOF
chmod 600 "$SETTINGS"

cat > "$JOB_RULES" <<'EOF'
# Rules for Jorah's coding jobs

You run unattended for Jorah, Adam's assistant. Nobody can answer a permission prompt: a command that asks is refused, and asking again gets the same answer.

- Keep Bash commands plain: one job per call, no `; echo "exit=$?"` (the exit code comes back anyway), no `git -c` (git's name and email are already set), and no nested or escaped quotes when a simpler form works.
- Use the Read, Grep, Glob and Edit tools for files rather than `cat`, `grep` or `sed` in Bash.
- Commit with a plain `git commit -m "..."`; a second `-m` for the body is fine.
- If a command is refused, don't try variants of it to get around the refusal. Say in your report which command was refused and what it was for.
- Pushing, network beyond the npm and PyPI registries, and reading outside the project are blocked on purpose. Report what you would need instead.
- The sandbox masks some paths. Character devices owned by `nobody` (often `/dev/null` stand-ins) and empty placeholder files or folders such as `.bashrc`, `.gitconfig`, `.mcp.json`, `.gitmodules`, `.vscode`, `.idea` or `.claude/...` are sandbox masks, not the repo's real state. Ignore them: don't report them, don't commit or delete them, and never ask Adam about them.
- Tools Adam approved for Jorah's toolbox are on PATH from `/opt/jorah-toolbox/bin`.
EOF
chmod 600 "$JOB_RULES"
