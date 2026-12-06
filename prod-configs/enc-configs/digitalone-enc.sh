#!/bin/bash
# Script to fire up MP4/MP3/AAC to MPEG-2 encoding for the Digital One Multiplex.

echo "Firing up Digital One audio encoders."

# Getting Bauer Radio's Stream Key.
echo "Getting Absolute Stream Key."

# Define the source URL
PLAYLIST_URL="http://www.radiofeeds.net/playlists/bauerflash.pls?station=absolute70s-mp3"

# Fetch the content and extract the skey using grep and sed
# 1. curl: gets the file content
# 2. grep: finds the line with "skey="
# 3. sed: uses a regex to grab only the digits/characters after "skey=" until the end of the line or next &
ASKEY=$(curl -s "$PLAYLIST_URL" | grep -o 'skey=[^&]*' | cut -d'=' -f2)

# Verify the variable
if [ -z "$ASKEY" ]; then
    echo "Error: Could not retrieve skey."
else
    echo "Successfully retrieved skey: $ASKEY"

    # Example: Defining your final streaming URL
    ASTREAM_URL="http://edge-bauerabsolute-05-gos2.sharp-stream.com/absolute90s.mp3?aw_0_1st.skey="$ASKEY""
    echo "New Stream URL: $ASTREAM_URL"
    echo "New Stream Key: $ASKEY"
fi

echo "Getting Kiss Stream Key."

# Define the source URL

PLAYLIST_URL="http://www.radiofeeds.net/playlists/bauer.pls?station=kissnational-mp3"

# Fetch the content and extract the skey using grep and sed
# 1. curl: gets the file content
# 2. grep: finds the line with "skey="
# 3. sed: uses a regex to grab only the digits/characters after "skey=" until the end of the line or next &
KSKEY=$(curl -s "$PLAYLIST_URL" | grep -o 'skey=[^&]*' | cut -d'=' -f2)

# Verify the variable
if [ -z "$KSKEY" ]; then
    echo "Error: Could not retrieve skey."
else
    echo "Successfully retrieved skey: $KSKEY"

    # Example: Defining your final streaming URL
    KSTREAM_URL="http://live-kiss.sharp-stream.com/kissnational.mp3?aw_0_1st.skey="$KSKEY""
    echo "New Stream URL: $KSTREAM_URL"
    echo "New Stream Key: $KSKEY"
fi

#Absolute Radio
odr-audioenc --dab -v http://edge-bauerabsolute-05-gos2.sharp-stream.com/absoluteradio.mp3?aw_0_1st.skey="$ASKEY" -D -b 112 -e tcp://localhost:10001 &

#Capital UK
odr-audioenc --dab -v http://icecast.thisisdax.com/CapitalUKMP3 -D -b 112 -e tcp://localhost:10002 &

#Capital Dance
odr-audioenc --dab -v http://media-ice.musicradio.com/CapitalDanceMP3 -D -b 128 -e tcp://localhost:10003 &

#Capital XTRA
odr-audioenc --dab --dabmode=m -v http://icecast.thisisdax.com/CapitalXTRANationalMP3 -D -b 80 -e tcp://localhost:10004 &

#Classic FM
odr-audioenc --dab -v http://icecast.thisisdax.com/ClassicFMMP3 -D -b 128 -e tcp://localhost:10005 &

#Gold UK
odr-audioenc -v http://icecast.thisisdax.com/GoldMP3 -D -b 48 -o tcp://localhost:10006 &

#GreatHits 70s
odr-audioenc --dab --dabmode=m -v http://edge-baueral-03-gos2.sharp-stream.com/ghr70s.mp3?aw_0_1st.skey="$ASKEY" -D -b 80 -e tcp://localhost:10007 &

#GreatHits 80s
odr-audioenc --dab -v http://edge-baueral-03-gos2.sharp-stream.com/ghr80s.mp3?aw_0_1st.skey="$ASKEY" -D -b 112 -e tcp://localhost:10008 &

#KISS UK
odr-audioenc --dab -v http://live-kiss.sharp-stream.com/kissnational.mp3?aw_0_1st.skey="$ASKEY" -D -b 112 -e tcp://localhost:10009 &

#LBC News
odr-audioenc --dab --dabmode=m -v http://icecast.thisisdax.com/LBCNewsUKMP3 -D -b 80 -e tcp://localhost:10010 &
