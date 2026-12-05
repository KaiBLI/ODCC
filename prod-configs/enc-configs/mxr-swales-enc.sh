#!/bin/bash
# Script to fire up AAC to MPEG-2 encoding for the MXR South East Wales DAB Multiplex. This must be started before initializing the multiplexor.
echo "Firing up MXR South East Wales audio encoders."

echo "Getting Bauer Stream Key"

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

#Nation 70s
odr-audioenc --dab -v "http://listen-nation.sharp-stream.com/nationradio70s.mp3"  -b 128 -e tcp://localhost:12001 &

#Nation 80s
odr-audioenc --dab -v "http://listen-nation.sharp-stream.com/nationradio80s.mp3"  -b 128 -e tcp://localhost:12002 &

#Nation 90s
odr-audioenc --dab -v "http://listen-nation.sharp-stream.com/nationradio90s.mp3"  -b 128 -e tcp://localhost:12003 &

#Nation Rocks
odr-audioenc --dab -v "http://listen-nation.sharp-stream.com/nationrocks.mp3"  -b 128 -e tcp://localhost:12004 &

#Capital South Wales
odr-audioenc --dab -v "http://icecast.thisisdax.com/CapitalSouthWalesMP3"  -b 128 -e tcp://localhost:12005 &

#Heart Wales
odr-audioenc --dab -v "http://icecast.thisisdax.com/HeartSouthWalesMP3" -b 128 -e tcp://localhost:12006 &

#BBC Radio Wales
odr-audioenc --dab -v "https://a.files.bbci.co.uk/ms6/live/3441A116-B12E-4D2F-ACA8-C1984642FA4B/audio/simulcast/dash/nonuk/pc_hd_abr_v2/aks/bbc_radio_wales_fm.mpd"  -b 128 -e tcp://localhost:12007 &

#BBC Radio Cymru
odr-audioenc --dab -v "https://a.files.bbci.co.uk/ms6/live/3441A116-B12E-4D2F-ACA8-C1984642FA4B/audio/simulcast/dash/nonuk/pc_hd_abr_v2/aks/bbc_radio_cymru.mpd" -b 128 -e tcp://localhost:12008 &

#Smooth South Wales
odr-audioenc --dab -v "http://icecast.thisisdax.com/SmoothSouthWalesMP3" -b 128 -e tcp://localhost:12009 &

#Dragon Radio (Stream Unavaliable)
#odr-audioenc -v http://listen-nation.sharp-stream.com/tcnationdigital.mp3"  -b 128 -e tcp://localhost:12010 &

#Bridge FM Radio
odr-audioenc --dab -v "http://listen-nation.sharp-stream.com/tcbridge.mp3"  -b 128 -e tcp://localhost:12010 &

#Greatest Hits Radio South Wales
odr-audioenc --dab -v "http://edge-bauermz-03-gos2.sharp-stream.com/net2southwales.mp3?aw_0_1st.skey="$ASKEY"  -b 128 -e tcp://localhost:12011 &

#Nation Radio Wales
odr-audioenc --dab -v "http://listen-nation.sharp-stream.com/tcnation.mp3"  -b 128 -e tcp://localhost:12012 &

#BBC Radio Cymru 2
odr-audioenc --dab -v "https://a.files.bbci.co.uk/ms6/live/3441A116-B12E-4D2F-ACA8-C1984642FA4B/audio/simulcast/dash/nonuk/pc_hd_abr_v2/aks/bbc_radio_cymru_2.mpd"  -b 128 -e tcp://localhost:12013 &

#Nation 60s
odr-audioenc --dab -v "http://listen-nation.sharp-stream.com/nation60s.mp3" -b 128 -e tcp://localhost:12014 &
