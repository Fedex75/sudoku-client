#!/bin/bash
set -euo pipefail

# Usage: ./upload.sh [--prod] [--dry-run]

USER=deployer
HOST=zaifo.com.ar
TEST_FOLDER="/www/test.sudoku.zaifo.com.ar"
PROD_FOLDER="/www/sudoku.zaifo.com.ar"

cd "$(dirname "$0")"
BUILD_DIR="build"

FOLDER="$TEST_FOLDER"
PROD=0
DRY_RUN=0
for arg in "$@"; do
  case "$arg" in
    --prod) PROD=1; FOLDER="$PROD_FOLDER" ;;
    --dry-run) DRY_RUN=1 ;;
    *) echo "Unknown argument: $arg" >&2; exit 2 ;;
  esac
done

# Sanity-check the build before touching the server
if [[ ! -f "$BUILD_DIR/index.html" ]]; then
  echo "Error: $BUILD_DIR/index.html not found. Run the build first." >&2
  exit 1
fi

# Never allow an empty or root-like target path
case "$FOLDER" in
  /www/?*) ;;
  *) echo "Error: refusing suspicious remote folder '$FOLDER'" >&2; exit 1 ;;
esac

# Confirmation (prod requires typing the word, not just 'y')
if [[ $PROD -eq 1 ]]; then
  read -r -p "DEPLOYING TO PRODUCTION ($FOLDER). Type 'prod' to continue: " CONFIRM
  [[ "$CONFIRM" == "prod" ]] || { echo "Deployment canceled."; exit 1; }
else
  read -r -p "Deploy to $FOLDER? (y/n): " CONFIRM
  [[ "$CONFIRM" == "y" || "$CONFIRM" == "Y" ]] || { echo "Deployment canceled."; exit 1; }
fi

RSYNC_OPTS=(-rltz --delete --human-readable --itemize-changes)
[[ $DRY_RUN -eq 1 ]] && RSYNC_OPTS+=(--dry-run) && echo "(dry run: no changes will be made)"

# rsync replaces the old "rm -rf" + scp: the remote folder is only changed
# once the connection works, and files are updated in place (no empty-site window).
echo "Syncing $BUILD_DIR/ to $USER@$HOST:$FOLDER ..."
ssh "$USER@$HOST" mkdir -p -- "$FOLDER"
rsync "${RSYNC_OPTS[@]}" "$BUILD_DIR"/ "$USER@$HOST:$FOLDER/"

echo "Done."
