#!/bin/bash
# Script to fire up AAC to MPEG-2 encoding for the BBC National DAB Multiplex. This must be started before initializing the multiplexor.
echo "Firing up Sound Digital Ltd (SDL Natonal) audio encoders."

# Get Absolute Stream Key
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


#Absolute Radio 80s
odr-audioenc --dab --dabmode=m -v "http://edge-bauerabsolute-05-gos2.sharp-stream.com/absolute80s.mp3?aw_0_1st.skey="$ASKEY"" -b 80 -e tcp://localhost:11001 &

#Absolute Radio 90s
odr-audioenc --dab --dabmode=m -v "http://edge-bauerabsolute-05-gos2.sharp-stream.com/absolute90s.mp3?aw_0_1st.skey="$ASKEY"" -b 80 -e tcp://localhost:11002 &

#Absolute Radio CR
odr-audioenc --dab --dabmode=m -v "http://edge-bauerabsolute-05-gos2.sharp-stream.com/absoluteclassicrock.mp3?aw_0_1st.skey="$ASKEY"" -b 80 -e tcp://localhost:11003 &

#Absolute Radio Country
odr-audioenc --dab --dabmode=m -v "http://edge-bauerabsolute-05-gos2.sharp-stream.com/absolutecountry.mp3?aw_0_1st.skey="$ASKEY"" -b 64 -e tcp://localhost:11004 &

#Boom Radio UK
odr-audioenc --dab --dabmode=m -v "http://listen-boomradio.sharp-stream.com/65_boom_radio_live_128?ref=RF" -b 64 -e tcp://localhost:11005 &

#BFBS UK
odr-audioenc --dab --dabmode=m -v "http://edge-audio-08-thn.sharp-stream.com:80/ssvcbfbs1.mp3" -b 64 -e tcp://localhost:11006 &

#Fix Radio
odr-audioenc --dab --dabmode=m -v "http://n12.rcs.revma.com:80/pq7npt2nzbuvv" -b 48 -e tcp://localhost:11007 &

#Jazz FM
odr-audioenc --dab --dabmode=m -v "http://edge-baueral-03-gos2.sharp-stream.com/jazz.mp3?aw_0_1st.skey="$ASKEY"" -b 80 -e tcp://localhost:11008 &

#Magic Classical
odr-audioenc --dab --dabmode=m -v "http://edge-bauermz-03-gos2.sharp-stream.com/scala.mp3?aw_0_1st.skey="$ASKEY"" -b 80 -e tcp://localhost:11009 &

#Magic Soul
odr-audioenc --dab --dabmode=m -v "http://edge-bauermz-03-gos2.sharp-stream.com/magicsoul.mp3?aw_0_1st.skey="$ASKEY"" -b 64 -e tcp://localhost:11010 &

#Mellow Magic
odr-audioenc --dab --dabmode=m -v "http://edge-bauermz-03-gos2.sharp-stream.com/magicmellow.mp3?aw_0_1st.skey="$ASKEY"" -b 64 -e tcp://localhost:11011 &

#Planet Rock
odr-audioenc --dab --dabmode=m -v "http://edge-bauermz-03-gos2.sharp-stream.com/planetrock.mp3?aw_0_1st.skey="$ASKEY"" -b 64 -e tcp://localhost:11012 &

#Kerrang! Radio
odr-audioenc --dab --dabmode=m -v "http://edge-baueral-03-gos2.sharp-stream.com/kerrang.mp3?aw_0_1st.skey="$ASKEY"" -b 64 -e tcp://localhost:11013 &

#Virgin Radio
odr-audioenc --dab --dabmode=m -v "http://radio.virginradio.co.uk/stream?ref=RF" -b 64 -e tcp://localhost:11014 &

#Times Radio
odr-audioenc --dab --dabmode=m -v "http://times.live.stream.broadcasting.news/stream-mp3?ref=RF" -b 64 -e tcp://localhost:11015 &
