#!/usr/bin/env bash
# Download all files from one 4TU.ResearchData dataset, in chunks <= 256 MB.
# Requirements: bash, curl, jq, md5sum (Linux or WSL).
set -euo pipefail

# 1. Choose a DOI and an output folder.
DOI="${1:-10.4121/df559dc9-6c7f-4766-9c10-dfdb065ab06d}"
OUTPUT="${2:-4tu_downloads}"
API="${API:-https://data.4tu.nl/v2/articles}"
CHUNK_SIZE=256000000  # 256 MB = 256,000,000 bytes

# This example handles UUID-style 4TU DOIs, with optional .vN suffix.
DOI="${DOI#https://doi.org/}"
if [[ "$DOI" =~ ^10\.4121/([a-fA-F0-9-]{36})(\.v([0-9]+))?$ ]]; then
    DATASET_ID="${BASH_REMATCH[1]}"
    VERSION="${BASH_REMATCH[3]:-}"
else
    echo "Expected a UUID-style 4TU DOI, optionally ending in .vN" >&2
    exit 1
fi

# 2. Select a version. An unversioned DOI means the latest published version.
if [[ -z "$VERSION" ]]; then
    VERSION=$(curl -fsSL "$API/$DATASET_ID/versions" |
        jq -er '[.[].version] | max')
fi

echo "Dataset: $DATASET_ID | Version: $VERSION"
DIRECTORY="$OUTPUT/$DATASET_ID/v$VERSION"
mkdir -p "$DIRECTORY/files"

# 3. Save the full JSON for this particular version.
METADATA="$DIRECTORY/metadata.json"
curl -fsSL "$API/$DATASET_ID/versions/$VERSION" -o "$METADATA"

# Stop if the API returned the wrong dataset, version, or no file list.
jq -e --arg id "$DATASET_ID" --arg v "$VERSION" \
  '(.uuid | ascii_downcase) == ($id | ascii_downcase) and
   (.doi | ascii_downcase) == (("10.4121/" + $id + ".v" + $v) | ascii_downcase) and
   (.files | type) == "array"' "$METADATA" >/dev/null

echo "Title: $(jq -r '.title' "$METADATA")"
echo "Files found: $(jq '.files | length' "$METADATA")"

# 4. Download each file listed in the version-specific metadata.
while IFS= read -r FILE; do
    NAME=$(jq -r '.name' <<< "$FILE")
    ID=$(jq -r '.uuid' <<< "$FILE")
    SIZE=$(jq -r '.size' <<< "$FILE")
    MD5=$(jq -r '.computed_md5' <<< "$FILE")
    MD5="${MD5,,}"  # md5sum prints lowercase hexadecimal
    URL=$(jq -r '.download_url' <<< "$FILE")

    # The example supports only complete, downloadable files with an MD5.
    if [[ -z "$NAME" || "$NAME" == "null" || "$NAME" == */* ||
          "$NAME" == "." || "$NAME" == ".." ||
          ! "$ID" =~ ^[a-fA-F0-9-]{36}$ ||
          ! "$SIZE" =~ ^[0-9]+$ || ! "$MD5" =~ ^[a-fA-F0-9]{32}$ ||
          "$URL" != https://* ||
          "$(jq -r '.is_link_only // false' <<< "$FILE")" == true ||
          "$(jq -r '.is_incomplete // false' <<< "$FILE")" == true ]]; then
        echo "Cannot download this file safely: $NAME" >&2
        exit 1
    fi

    # Use the file UUID as a folder to avoid duplicate filenames.
    mkdir -p "$DIRECTORY/files/$ID"
    DEST="$DIRECTORY/files/$ID/$NAME"
    PART="$DEST.part"                 # Incomplete file, not yet verified
    BLOCK="$DEST.chunk"               # One temporary HTTP range
    HEADERS="$DEST.headers"

    # Skip a file only if its existing copy already matches its MD5 and size.
    if [[ -f "$DEST" && $(wc -c < "$DEST") -eq $SIZE &&
          $(md5sum "$DEST" | cut -d ' ' -f1) == "$MD5" ]]; then
        echo "Already verified: $NAME"
        continue
    fi

    echo "Downloading: $NAME ($SIZE bytes; expected MD5: $MD5)"
    : > "$PART"                      # Start afresh; no automatic resume
    START=0

    # 5. Request up to 256 MB at a time and append the verified range.
    while (( START < SIZE )); do
        END=$((START + CHUNK_SIZE - 1))
        if (( END >= SIZE )); then END=$((SIZE - 1)); fi

        STATUS=$(curl -fsSL --retry 3 --range "$START-$END" \
            -D "$HEADERS" -o "$BLOCK" -w '%{http_code}' "$URL")

        # Reject servers that ignore Range (200) or return the wrong bytes.
        if [[ "$STATUS" != 206 ]] ||
           ! grep -qiF "Content-Range: bytes $START-$END/$SIZE" "$HEADERS" ||
           [[ $(wc -c < "$BLOCK") -ne $((END - START + 1)) ]]; then
            echo "Invalid HTTP range response for $NAME" >&2
            exit 1
        fi

        cat "$BLOCK" >> "$PART"
        START=$((END + 1))
        echo "  Downloaded $START of $SIZE bytes"
    done

    # 6. Check the reconstructed file before giving it its final name.
    ACTUAL_MD5=$(md5sum "$PART" | cut -d ' ' -f1)
    if [[ $(wc -c < "$PART") -ne $SIZE || "$ACTUAL_MD5" != "$MD5" ]]; then
        echo "File size or MD5 mismatch for $NAME" >&2
        exit 1
    fi
    mv "$PART" "$DEST"
    rm -f "$BLOCK" "$HEADERS"
    echo "  Verified MD5: $ACTUAL_MD5"
done < <(jq -c '.files[]' "$METADATA")

echo "All files verified. Dataset and metadata saved to: $DIRECTORY"
