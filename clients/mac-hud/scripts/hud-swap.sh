#!/usr/bin/env bash
# Swaps the installed Jorah HUD for a new build, or back (ADR 0019, layer 3, D5).
# The installed HUD runs this after Adam's tap, from a copy outside the app, with its own pid,
# and then quits. It checks nothing about the new bundle: the HUD did that before offering it.
#
#   hud-swap.sh [--dry-run] [--pid N] [--apps-dir DIR] <new.app>
#   hud-swap.sh [--dry-run] [--pid N] [--apps-dir DIR] --rollback
#
# Install: waits for pid N to exit, moves "Jorah HUD.app" to "Jorah HUD (previous).app"
# (replacing an older previous), copies <new.app> in with ditto and opens it.
# Rollback: swaps "Jorah HUD.app" and "Jorah HUD (previous).app" and opens the result.
# --apps-dir defaults to ~/Applications. --dry-run prints each step and changes nothing.
set -euo pipefail

dry_run=0
rollback=0
pid=""
apps_dir="${HOME}/Applications"
new_app=""

die() { printf 'hud-swap: FAILED: %s\n' "$1" >&2; exit 1; }
say() { printf 'hud-swap: %s\n' "$1"; }
run() {
    if [ "$dry_run" -eq 1 ]; then
        printf 'hud-swap: would run:'
        printf ' %q' "$@"
        printf '\n'
    else
        "$@"
    fi
}

while [ "$#" -gt 0 ]; do
    case "$1" in
        --dry-run) dry_run=1; shift ;;
        --rollback) rollback=1; shift ;;
        --pid)
            [ "$#" -ge 2 ] || die "--pid needs a number"
            pid="$2"; shift 2 ;;
        --apps-dir)
            [ "$#" -ge 2 ] || die "--apps-dir needs a folder"
            apps_dir="$2"; shift 2 ;;
        --) shift; break ;;
        -*) die "unknown option $1" ;;
        *)
            [ -z "$new_app" ] || die "only one app may be given"
            new_app="$1"; shift ;;
    esac
done
[ "$#" -eq 0 ] || die "unexpected arguments: $*"

if [ -n "$pid" ]; then
    case "$pid" in
        ''|*[!0-9]*) die "--pid must be a number" ;;
    esac
fi

[ -d "$apps_dir" ] || die "no folder $apps_dir"
current="${apps_dir%/}/Jorah HUD.app"
previous="${apps_dir%/}/Jorah HUD (previous).app"
spare="${apps_dir%/}/Jorah HUD (swap).app"

if [ "$rollback" -eq 1 ]; then
    [ -z "$new_app" ] || die "--rollback takes no app"
    [ -d "$previous" ] || die "no kept previous HUD at $previous"
    [ -d "$current" ] || die "no installed HUD at $current"
else
    [ -n "$new_app" ] || die "give the new app, or --rollback"
    case "$new_app" in
        *.app|*.app/) ;;
        *) die "$new_app is not an .app" ;;
    esac
    [ -d "$new_app" ] || die "no app at $new_app"
    [ -f "${new_app%/}/Contents/MacOS/JorahHUD" ] || die "$new_app has no Contents/MacOS/JorahHUD"
fi

# Wait up to 60 s for the HUD that started this to quit.
if [ -n "$pid" ]; then
    say "waiting for the HUD (pid $pid) to quit"
    if [ "$dry_run" -eq 0 ]; then
        waited=0
        while kill -0 "$pid" 2>/dev/null; do
            [ "$waited" -lt 600 ] || die "the HUD (pid $pid) did not quit within 60 s; nothing was moved"
            sleep 0.1
            waited=$((waited + 1))
        done
    fi
fi

if [ "$rollback" -eq 1 ]; then
    say "rolling back: swapping $current and $previous"
    [ ! -e "$spare" ] || run rm -rf "$spare"
    run mv "$current" "$spare"
    if ! run mv "$previous" "$current"; then
        run mv "$spare" "$current" || true
        die "could not move the previous HUD back; the installed one is unchanged"
    fi
    run mv "$spare" "$previous"
else
    say "installing $new_app"
    moved=0
    if [ -d "$current" ]; then
        [ ! -e "$previous" ] || run rm -rf "$previous"
        run mv "$current" "$previous"
        moved=1
    fi
    if ! run ditto "$new_app" "$current"; then
        run rm -rf "$current" || true
        if [ "$moved" -eq 1 ]; then run mv "$previous" "$current" || true; fi
        die "ditto failed; the old HUD is back in place"
    fi
fi

run open "$current"
say "done"
