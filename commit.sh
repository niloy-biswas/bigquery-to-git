#!/usr/bin/env bash
# Commit and push the synced SQL as one commit. Does nothing if nothing changed.
set -euo pipefail

directories=()
for directory in views scheduled_queries; do
  # git add fails on a path that is neither on disk nor tracked.
  if [[ -e "$directory" || -n "$(git ls-files -- "$directory" | head -n 1)" ]]; then
    directories+=("$directory")
  fi
done

if [[ ${#directories[@]} -eq 0 ]]; then
  echo "Nothing to commit."
  exit 0
fi

# --force: a dataset can share its name with an ignored folder, such as dist/.
git add --force --all -- "${directories[@]}"
if git diff --cached --quiet -- "${directories[@]}"; then
  echo "Nothing to commit."
  exit 0
fi

count() {
  git diff --cached --no-renames --name-only --diff-filter="$1" -- "${directories[@]}" \
    | wc -l | tr -d ' '
}

git -c user.name="github-actions[bot]" \
  -c user.email="41898282+github-actions[bot]@users.noreply.github.com" \
  commit --quiet \
  --message "sync: $(count A) added, $(count M) updated, $(count D) deleted" \
  -- "${directories[@]}"
git push --quiet origin HEAD
git log -1 --format="Pushed %h %s"
