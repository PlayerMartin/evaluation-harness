#!/bin/bash
# SBL-7: usage `apply.sh <agent patch> <test patch>`, run in the repo as the image ships it.
# The agent's edits to files the test patch touches never reach the graded tests; its other edits all count.
# Known limitation (SBL-7): the agent's own test files outside the test patch stay and run, so a test of its own
# with a graded test's name can, where ids name no file, replace that test's result in the parser's output.
PATCH=$1
TEST_PATCH=$2
SHIPPED=$(mktemp -d)

# The paths a patch touches, unquoted (-z); a rename lists only its new name, so the reversed patch adds the old one.
list() { git apply --numstat -z "$@" | while IFS= read -r -d '' entry; do echo "${entry#*$'\t'*$'\t'}"; done; }
mapfile -t TEST_FILES < <({ list "$TEST_PATCH"; list -R "$TEST_PATCH"; } | sort -u)

# The shipped state of every path the test patch touches; a path the image lacks stays absent.
for path in "${TEST_FILES[@]}"; do
  if [ -e "$path" ] || [ -L "$path" ]; then
    mkdir -p "$SHIPPED/$(dirname "$path")" && cp -a "$path" "$SHIPPED/$path"
  fi
done

# Rejected hunks are dropped and exit codes ignored, as upstream's apply_patch:
# https://github.com/microsoft/RepoLaunch/blob/c4b623d930f3728e5338664bb634021b98492cbf/launch/core/platforms/linux.py#L203-L222
git apply --reject --whitespace=nowarn "$PATCH"

for path in "${TEST_FILES[@]}"; do
  rm -rf "$path"
  if [ -e "$SHIPPED/$path" ] || [ -L "$SHIPPED/$path" ]; then
    mkdir -p "$(dirname "$path")" && cp -a "$SHIPPED/$path" "$path"
  fi
done

git apply --reject --whitespace=nowarn "$TEST_PATCH"
rm -rf "$SHIPPED"
