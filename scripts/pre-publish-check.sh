#!/usr/bin/env bash
# Pre-publish audit.
#
# This repository is written clean-room (docs/design/000). Publishing is the
# one irreversible step — a secret or a borrowed file pushed to a public remote
# stays in the history and in someone's cache even after a force-push.
#
# Run before the first push, and before any push that adds documents.
#
#   bash scripts/pre-publish-check.sh

set -uo pipefail

fail=0
note() { printf '  %s\n' "$1"; }
ok()   { printf '\033[32m  PASS\033[0m  %s\n' "$1"; }
bad()  { printf '\033[31m  FAIL\033[0m  %s\n' "$1"; fail=1; }

cd "$(dirname "$0")/.." || exit 1

echo
echo "== 1. No prior-employer material =="
# Terms specific to the original deployment. A hit is not proof of a problem,
# but every hit must be looked at by a human before publishing.
forbidden='CPF|ซีพีเอฟ|kcalsion|neochat|neo[-_ ]chat|spark_docs|spark_enterprise'
if git grep -InE "$forbidden" -- . ':!scripts/pre-publish-check.sh' >/tmp/tamra-forbidden.txt 2>/dev/null; then
  bad "matches found — review each line before publishing:"
  cat /tmp/tamra-forbidden.txt
else
  ok "no references to the original system or its operator"
fi

echo
echo "== 2. No secrets in tracked files =="
if git ls-files --error-unmatch .env >/dev/null 2>&1; then
  bad ".env is tracked — it must be ignored, not committed"
else
  ok ".env is not tracked"
fi

secret_pat='(BEGIN [A-Z ]*PRIVATE KEY|gh[pousr]_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}|AKIA[0-9A-Z]{16})'
if git grep -InE "$secret_pat" -- . ':!scripts/pre-publish-check.sh' >/tmp/tamra-secrets.txt 2>/dev/null; then
  bad "possible credential material:"
  cat /tmp/tamra-secrets.txt
else
  ok "no private keys, tokens, or access-key patterns"
fi

echo
echo "== 3. Every corpus document is accounted for =="
undocumented=0
while IFS= read -r f; do
  [ -z "$f" ] && continue
  base=$(basename "$f")
  grep -qF "$base" data/corpus/SOURCES.md || { bad "not listed in SOURCES.md: $f"; undocumented=1; }
done < <(git ls-files 'data/corpus/*' | grep -v 'SOURCES.md$')
[ "$undocumented" -eq 0 ] && ok "all corpus files appear in data/corpus/SOURCES.md"

echo
echo "== 4. History is clean =="
# What this is actually looking for is history imported from somewhere else —
# a repository copied in with its commits, which would carry its contributors'
# addresses. Requiring exactly one author does not express that: merging
# through the GitHub API attributes commits to the account's noreply address,
# and Dependabot is a legitimate author. Allow the maintainer and bots by
# pattern, and fail on anything that is neither.
maintainer=$(git config user.email)
unexpected=$(git log --format='%ae' | sort -u \
  | grep -vE '(\[bot\]@|@users\.noreply\.github\.com$)' \
  | grep -vFx "$maintainer" || true)
if [ -z "$unexpected" ]; then
  ok "no unexpected authors in history"
else
  bad "authors that are neither the maintainer nor a bot:"; note "$unexpected"
fi

if git log --format='%s' | grep -qiE '^(wip|fixup|squash|temp|asdf)'; then
  bad "throwaway commit messages in history — rewrite before publishing"
else
  ok "no throwaway commit messages"
fi

echo
echo "== 5. Nothing oversized =="
big=$(git ls-files -z | xargs -0 -I{} sh -c 'test -f "{}" && find "{}" -size +5M' 2>/dev/null)
if [ -n "$big" ]; then
  bad "files over 5MB (use Git LFS or leave them out):"; note "$big"
else
  ok "no tracked file over 5MB"
fi

echo
if [ "$fail" -eq 0 ]; then
  printf '\033[32mAll checks passed — safe to publish.\033[0m\n\n'
else
  printf '\033[31mChecks failed — do not push until every FAIL above is resolved.\033[0m\n\n'
fi
exit "$fail"
