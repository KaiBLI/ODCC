#!/bin/bash
# odcc_streamkey.sh - print a Bauer (sharp-stream) stream URL with a current skey.
#
# ODCC runs this every time supervisor starts or restarts an encoder whose "Bauer stream key"
# option is on, so each connection gets a current key:
#   /bin/sh -c 'exec /usr/bin/odr-audioenc -v "$(odcc_streamkey.sh -u URL -H HARVEST_URL)" ...'
#
# Usage:
#   odcc_streamkey.sh -u <base_stream_url> [-H <harvest_url>] [-o <env_file>]
#
#   -u  the stream URL, with or without an skey parameter:
#         http://edge-bauerabsolute-05-gos2.sharp-stream.com/absoluteradio.mp3
#         http://edge-bauerabsolute-05-gos2.sharp-stream.com/absoluteradio.mp3?aw_0_1st.skey=
#       An existing skey value is replaced; without one, aw_0_1st.skey=<key> is added.
#   -H  where to get the key: a playlist (Settings > Bauer stream key, by default
#       http://www.radiofeeds.net/playlists/bauer.pls?station=kissnational-mp3) whose stream
#       URLs carry a valid skey. One key works for every Bauer stream. If the playlist can't
#       be fetched or has no key, the last key fetched is used again; with none, it fails.
#       Without -H the key is the current UNIX time (the older way, which Bauer now refuses).
#   -o  also write KSTREAM_URL / KSKEY assignments to this file, ready to `source`.
#
# Output: the full stream URL on stdout, and nothing else.

BASE_URL=""
HARVEST_URL=""
OUT_FILE=""
# The last key fetched, per user (the encoders run as odr): /tmp won't let one user replace
# another's file.
CACHE="/tmp/odcc-bauer-skey-$(id -un)"
USER_AGENT="OpenDAB-Control-Center/0.5"

usage() {
    echo "Usage: $0 -u <base_stream_url> [-H <harvest_url>] [-o <env_file>]" >&2
    exit 2
}

while getopts "u:H:o:h" opt; do
    case "$opt" in
        u) BASE_URL="$OPTARG" ;;
        H) HARVEST_URL="$OPTARG" ;;
        o) OUT_FILE="$OPTARG" ;;
        *) usage ;;
    esac
done

[ -z "$BASE_URL" ] && { echo "Error: -u <base_stream_url> is required." >&2; usage; }

if [ -n "$HARVEST_URL" ]; then
    # radiofeeds.net leaves the key out for curl's own User-Agent: send ODCC's, as the
    # metadata engine does (core/audioenc_config.py).
    KSKEY=$(curl -s -L --max-time 10 -A "$USER_AGENT" "$HARVEST_URL" | tr -d '\r' | grep -o 'skey=[^&[:space:]"]*' \
            | head -n 1 | cut -d'=' -f2-)
    if [ -n "$KSKEY" ]; then
        TMP=$(mktemp "${CACHE}.XXXXXX" 2>/dev/null) && printf '%s\n' "$KSKEY" > "$TMP" && mv -f "$TMP" "$CACHE"
        echo "odcc_streamkey: skey $KSKEY from $HARVEST_URL" >&2
    else
        KSKEY=$(cat "$CACHE" 2>/dev/null)
        if [ -z "$KSKEY" ]; then
            echo "odcc_streamkey: ERROR: no skey from $HARVEST_URL and none fetched before" >&2
            exit 1
        fi
        echo "odcc_streamkey: WARNING: no skey from $HARVEST_URL; using the last one, $KSKEY" >&2
    fi
else
    KSKEY=$(date +%s)
    echo "odcc_streamkey: skey $KSKEY (UNIX time)" >&2
fi

if [[ "$BASE_URL" =~ ^(.*skey=)[^\&]*(.*)$ ]]; then
    KSTREAM_URL="${BASH_REMATCH[1]}${KSKEY}${BASH_REMATCH[2]}"
elif [[ "$BASE_URL" == *"?"* ]]; then
    KSTREAM_URL="${BASE_URL}&aw_0_1st.skey=${KSKEY}"
else
    KSTREAM_URL="${BASE_URL}?aw_0_1st.skey=${KSKEY}"
fi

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
