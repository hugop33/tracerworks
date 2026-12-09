#!/bin/sh
# /factory-add: put a repository on the factory — `tracerworks project add` on
# the factory's machine, by ssh, its report handed back as it is.
#
#   factory-add.sh [<owner>/<name> | <GitHub URL> | <name>]
#
# No name: this folder's repository. A URL or a bare name is resolved by
# `gh repo view` (a bare name: your account's), which also says one GitHub
# does not know. The machine: $FACTORY_HOST, else the first line of
# ~/.config/factory-add/host (an ssh host). Its launcher: $FACTORY_TRACERWORKS,
# else ~/.local/bin/tracerworks.
#
# Exit: tracerworks's own (0 done, 1 refused or a step failed, 3 broken); 2 no
# machine named; 255 the machine cannot be reached; 127 no tracerworks there.
set -u

say() { printf 'factory-add: %s\n' "$*" >&2; }

host=${FACTORY_HOST:-}
if [ -z "$host" ] && [ -r "$HOME/.config/factory-add/host" ]; then
    host=$(head -n 1 "$HOME/.config/factory-add/host" | tr -d ' \t\r')
fi
if [ -z "$host" ]; then
    say "which machine? write its ssh host in ~/.config/factory-add/host (or set FACTORY_HOST)"
    exit 2
fi
# Never an ssh option, never a shell word: the host is an ssh argument.
case "$host" in
    -* | *[!A-Za-z0-9._@-]*)
        say "ssh host '$host': letters, digits and . _ @ - only, not a dash first"
        exit 2
        ;;
esac
# No apostrophe inside a ${...} in this script: macOS's /bin/sh (bash 3.2)
# opens a quote there, even within double quotes, and the script no longer
# parses. The ~ stays quoted: the machine's shell expands it, not this one.
launcher=${FACTORY_TRACERWORKS:-"~/.local/bin/tracerworks"}
case "$launcher" in
    -* | *[!A-Za-z0-9._/~-]*)
        say "launcher '$launcher': a path of letters, digits and . _ / ~ - only"
        exit 2
        ;;
esac

given=${1:-}
if [ -n "$given" ]; then what=$given; else what="this folder's repository"; fi
if command -v gh >/dev/null 2>&1; then
    # gh's warnings on stderr, apart: only its answer names the repository
    errors=$(mktemp) || exit 1
    if [ -n "$given" ]; then
        found=$(gh repo view "$given" --json nameWithOwner --jq .nameWithOwner 2>"$errors")
    else
        found=$(gh repo view --json nameWithOwner --jq .nameWithOwner 2>"$errors")
    fi
    viewed=$?
    why=$(head -n 1 "$errors")
    rm -f "$errors"
    if [ $viewed -ne 0 ]; then
        say "repository not found: $what ($why)"
        exit 1
    fi
    repo=$(printf '%s\n' "$found" | head -n 1)
else
    case "$given" in
        */*) repo=$given ;;
        *)
            say "gh is needed to find $what: name it <owner>/<name>"
            exit 1
            ;;
    esac
fi

# The remote shell reads the command line: only a repository's characters.
if ! printf '%s\n' "$repo" | grep -Eqx '[A-Za-z0-9][A-Za-z0-9-]*/[A-Za-z0-9._-]+'; then
    say "'$repo' is not a repository: <owner>/<name>"
    exit 1
fi

ssh -o BatchMode=yes -o ConnectTimeout=15 "$host" "$launcher project add $repo"
code=$?
case $code in
    0 | 1 | 3) ;;
    255) say "the machine $host cannot be reached by ssh (exit 255): is it up, and your key loaded?" ;;
    127) say "no $launcher on $host: install it there first (self-update), or name it in FACTORY_TRACERWORKS" ;;
    *) say "tracerworks on $host ended with exit $code: its own words are above" ;;
esac
exit $code
