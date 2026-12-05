#!/bin/bash
# get-stream-key.sh
# Single source of truth for building a Bauer stream URL with an skey.
# The skey is simply the current UNIX timestamp.
#
# Usage:
#   get-stream-key.sh -u <base_stream_url> [-o <env_file>]
#
# Examples of -u:
#   "http://edge-bauerabsolute-05-gos2.sharp-stream.com/absoluteradio.mp3?aw_0_1st.skey="
#   "http://live-kiss.sharp-stream.com/kissnational.mp3"   (skey param added for you)
#
# Output:
#   stdout : the full stream URL (and nothing else)
#   -o file: also writes KSTREAM_URL / KSKEY assignments, ready to `source`

BASE_URL=""
OUT_FILE=""

usage() {
    echo "Usage: $0 -u <base_stream_url> [-o <env_file>]" >&2
    exit 2
}

while getopts "u:o:h" opt; do
    case "$opt" in
        u) BASE_URL="$OPTARG" ;;
        o) OUT_FILE="$OPTARG" ;;
        *) usage ;;
    esac
done

[ -z "$BASE_URL" ] && { echo "Error: -u <base_stream_url> is required." >&2; usage; }

KSKEY=$(date +%s)

# Build the URL: replace an existing skey value, or add the parameter if missing
if [[ "$BASE_URL" == *"skey="* ]]; then
    KSTREAM_URL="$(echo "$BASE_URL" | sed 's/\(skey=\)[^&]*/\1/')${KSKEY}"
    # (the sed empties any existing value; the key is then appended directly after "skey=")
    KSTREAM_URL=$(echo "$BASE_URL" | sed "s/\(skey=\)[^&]*/\1${KSKEY}/")
elif [[ "$BASE_URL" == *"?"* ]]; then
    KSTREAM_URL="${BASE_URL}&aw_0_1st.skey=${KSKEY}"
else
    KSTREAM_URL="${BASE_URL}?aw_0_1st.skey=${KSKEY}"
fi

echo "Generated skey: $KSKEY" >&2

if [ -n "$OUT_FILE" ]; then
    TMP=$(mktemp "${OUT_FILE}.XXXXXX") || { echo "Error: cannot write to $OUT_FILE" >&2; exit 1; }
    {
        printf "KSTREAM_URL='%s'\n" "$KSTREAM_URL"
        printf "KSKEY='%s'\n" "$KSKEY"
    } > "$TMP"
    mv "$TMP" "$OUT_FILE"
    echo "Wrote $OUT_FILE" >&2
fi

echo "$KSTREAM_URL"