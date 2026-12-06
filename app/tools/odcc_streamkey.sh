#!/bin/bash
# odcc_streamkey.sh - print a Bauer (sharp-stream) stream URL with a fresh skey.
#
# The skey is the current UNIX timestamp. ODCC runs this every time supervisor starts or
# restarts an encoder whose "Bauer stream key" option is on, so each connection gets a
# current key:
#   /bin/sh -c 'exec /usr/bin/odr-audioenc -v "$(odcc_streamkey.sh -u URL)" ...'
#
# Usage:
#   odcc_streamkey.sh -u <base_stream_url> [-o <env_file>]
#
#   -u  the stream URL, with or without an skey parameter:
#         http://edge-bauerabsolute-05-gos2.sharp-stream.com/absoluteradio.mp3
#         http://edge-bauerabsolute-05-gos2.sharp-stream.com/absoluteradio.mp3?aw_0_1st.skey=
#       An existing skey value is replaced; without one, aw_0_1st.skey=<key> is added.
#   -o  also write KSTREAM_URL / KSKEY assignments to this file, ready to `source`.
#
# Output: the full stream URL on stdout, and nothing else.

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

if [[ "$BASE_URL" == *"skey="* ]]; then
    KSTREAM_URL=$(printf '%s' "$BASE_URL" | sed "s/\(skey=\)[^&]*/\1${KSKEY}/")
elif [[ "$BASE_URL" == *"?"* ]]; then
    KSTREAM_URL="${BASE_URL}&aw_0_1st.skey=${KSKEY}"
else
    KSTREAM_URL="${BASE_URL}?aw_0_1st.skey=${KSKEY}"
fi

echo "odcc_streamkey: skey $KSKEY" >&2

if [ -n "$OUT_FILE" ]; then
    TMP=$(mktemp "${OUT_FILE}.XXXXXX") || { echo "Error: cannot write to $OUT_FILE" >&2; exit 1; }
    {
        printf "KSTREAM_URL='%s'\n" "$KSTREAM_URL"
        printf "KSKEY='%s'\n" "$KSKEY"
    } > "$TMP"
    mv "$TMP" "$OUT_FILE"
    echo "Wrote $OUT_FILE" >&2
fi

printf '%s\n' "$KSTREAM_URL"
