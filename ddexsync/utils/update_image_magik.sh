#!/usr/bin/env bash
#
# update_imagemagick_policy.sh
#
# Locates and modifies the ImageMagick policy file to allow PDF operations.
# Backs up the original file. Comments out the line that denies PDF read/write.
#
# Usage: sudo ./update_imagemagick_policy.sh

set -e

# Potential policy file locations
CANDIDATES=(
  "/etc/ImageMagick-6/policy.xml"
  "/etc/ImageMagick/policy.xml"
)

POLICY_PATH=""

# Find which path exists
for candidate in "${CANDIDATES[@]}"; do
  if [ -f "$candidate" ]; then
    POLICY_PATH="$candidate"
    break
  fi
done

if [ -z "$POLICY_PATH" ]; then
  echo "ERROR: Could not find policy.xml in /etc/ImageMagick-6/ or /etc/ImageMagick/"
  exit 1
fi

echo "Found policy file: $POLICY_PATH"

# Create a backup of the file
cp "$POLICY_PATH" "$POLICY_PATH.bak"
echo "Backup created at: $POLICY_PATH.bak"

# Use sed to comment out the PDF policy line if it matches.
# We'll allow optional whitespace at the end of the line.
# Example line: <policy domain="coder" rights="none" pattern="PDF" />
sed -i 's@^\(\s*<policy domain="coder" rights="none" pattern="PDF" />\s*\)$@<!-- \1 -->@' "$POLICY_PATH"

echo "Successfully updated $POLICY_PATH."
echo "PDF operations should now be allowed by ImageMagick (after modifying policy)."
