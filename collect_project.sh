#!/usr/bin/env bash
# Project Data Collector — macOS / Linux / zsh / bash
# Usage: ./collect_project.sh   →   writes project_dump.txt

set -u
OUT="project_dump.txt"
ROOT="$(pwd)"

INCLUDE_EXT="py txt md toml cfg ini yml yaml json sh ps1 html css js ts sql"
MAX_KB=200

: > "$OUT"
section() { printf '\n==================== %s ====================\n' "$1" >> "$OUT"; }

section "SYSTEM INFO"
{
  echo "OS: $(sw_vers -productName 2>/dev/null || uname -s) $(sw_vers -productVersion 2>/dev/null)"
  echo "Shell: $SHELL"
  echo "Date: $(date)"
  echo "Python: $(python --version 2>&1)"
  echo "Pip:    $(pip --version 2>&1)"
  echo "Git:    $(git --version 2>&1)"
  echo "Git branch: $(git rev-parse --abbrev-ref HEAD 2>&1)"
  echo "Git remote: $(git remote -v 2>&1)"
} >> "$OUT"

section "PIP LIST"
pip list 2>&1 >> "$OUT"

section "FOLDER STRUCTURE"
find . -type f \
  -not -path './.git/*' \
  -not -path './venv/*' -not -path './.venv/*' -not -path './env/*' \
  -not -path '*/__pycache__/*' -not -path '*/node_modules/*' \
  -not -path '*/dist/*' -not -path '*/build/*' \
  -not -path '*/.pytest_cache/*' -not -path '*/.mypy_cache/*' \
  -not -path '*/.ruff_cache/*' -not -path '*/.idea/*' -not -path '*/.vscode/*' \
  -not -path '*/migrations/*' -not -path '*/staticfiles/*' \
  -not -name 'project_dump.txt' -not -name 'collect_project.sh' \
  | sort >> "$OUT"

section "RECENT GIT COMMITS (last 20)"
git log --oneline -20 2>&1 >> "$OUT"

section "FILE CONTENTS"

FILES="$(find . -type f \
  -not -path './.git/*' \
  -not -path './venv/*' -not -path './.venv/*' -not -path './env/*' \
  -not -path '*/__pycache__/*' -not -path '*/node_modules/*' \
  -not -path '*/dist/*' -not -path '*/build/*' \
  -not -path '*/.pytest_cache/*' -not -path '*/.mypy_cache/*' \
  -not -path '*/.ruff_cache/*' -not -path '*/.idea/*' -not -path '*/.vscode/*' \
  -not -path '*/migrations/*' -not -path '*/staticfiles/*' \
  -not -name 'project_dump.txt' -not -name 'collect_project.sh' \
  | sort)"

write_file() {
  local f="$1"
  local kb; kb=$(du -k "$f" | cut -f1)
  if [ "$kb" -gt "$MAX_KB" ]; then
    printf '\n--- SKIPPED (too large: %s KB): %s ---\n' "$kb" "$f" >> "$OUT"
    return
  fi
  printf '\n---------------- FILE: %s ----------------\n' "$f" >> "$OUT"
  cat "$f" >> "$OUT"
  printf '\n' >> "$OUT"
}

PRIORITY='README.md|README.txt|README.rst|requirements.txt|requirements-dev.txt|pyproject.toml|setup.py|setup.cfg|Pipfile|poetry.lock|main.py|app.py|manage.py|run.py|wsgi.py|asgi.py|config.py|settings.py|.env.example|.env.sample|Dockerfile|docker-compose.yml|docker-compose.yaml|pytest.ini|tox.ini|.flake8|ruff.toml|.pre-commit-config.yaml|Makefile'

echo "$FILES" | grep -E "(^|/)($PRIORITY)$" | while IFS= read -r f; do
  [ -f "$f" ] && write_file "$f"
done

echo "$FILES" | grep -E "\.($(echo "$INCLUDE_EXT" | tr ' ' '|'))$" | while IFS= read -r f; do
  base="$(basename "$f")"
  echo "$base" | grep -qE "^($PRIORITY)$" && continue
  [ -f "$f" ] && write_file "$f"
done

section "TEST FILES DETECTED"
TEST_FILES="$(echo "$FILES" | grep -E '(^|/)(test_.*\.py|.*_test\.py)$')"
if [ -n "$TEST_FILES" ]; then echo "$TEST_FILES" >> "$OUT"; else echo "(no test files found)" >> "$OUT"; fi

SIZE_KB=$(du -k "$OUT" | cut -f1)
echo ""
echo "✅ Done! Output written to: $ROOT/$OUT"
echo "   Size: ${SIZE_KB} KB"
