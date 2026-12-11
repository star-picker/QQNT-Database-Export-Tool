#!/usr/bin/env bash
# Copyright (C) 2025-2026 star-picker
# SPDX-License-Identifier: AGPL-3.0-or-later
#
# Publish docs/wiki/*.md to the GitHub wiki.
#
# GitHub requires the wiki's first page to be created in the web UI before the
# wiki Git repository exists. Open:
#   https://github.com/star-picker/QQNT-Database-Export-Tool/wiki
# click "Create the first page", save anything, then run this script.

set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
WIKI_URL="${WIKI_URL:-git@github.com:star-picker/QQNT-Database-Export-Tool.wiki.git}"
SRC="$ROOT/docs/wiki"

if ! git ls-remote "$WIKI_URL" >/dev/null 2>&1; then
  cat >&2 <<'MSG'
Wiki repository does not exist yet.

Open the wiki page in a browser, click "Create the first page", save it, then
run this script again:

  https://github.com/star-picker/QQNT-Database-Export-Tool/wiki
MSG
  exit 1
fi

TMP="$(mktemp -d)"
trap 'rm -rf "$TMP"' EXIT

git clone --depth 1 "$WIKI_URL" "$TMP/wiki"
cp "$SRC"/*.md "$TMP/wiki/"
cd "$TMP/wiki"
git add -A
if git diff --cached --quiet; then
  echo "Wiki is already up to date."
  exit 0
fi
git -c user.name="star-picker" -c user.email="star-picker@users.noreply.github.com" \
  commit -m "docs(wiki): sync from docs/wiki"
git push origin HEAD
echo "Wiki published."
