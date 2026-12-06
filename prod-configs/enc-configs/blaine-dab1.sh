#!/bin/bash
# Script to fire up AAC to MPEG-2 encoding for the KRHK Blaine DAB1 Multiplex. This must be started before initializing the multiplexor.
echo "Firing up KRHK Blaine DAB1 audio encoders."

#KISM Classic Rock
odr-audioenc --dab -v https://live.amperwave.net/manifest/saga-kismfmaac-ibc1 --pad=128 --pad-socket=kism -b 128 -o tcp://localhost:13001 &

#KAFE Today's Variety
odr-audioenc --dab -v https://live.amperwave.net/manifest/saga-kafefmaac-ibc1  -b 128 -o tcp://localhost:13002 &

#KBAI Classic Hits
odr-audioenc --dab -v https://live.amperwave.net/manifest/saga-kismhd3aac-imc  -b 64 -o tcp://localhost:13003 &

#KGMI BHam Talk
odr-audioenc --dab -v https://live.amperwave.net/manifest/saga-kgmiamaac-ibc1  -b 64 -o tcp://localhost:13004 &

#KOYS LP
odr-audioenc --dab -v https://ice26.securenetsystems.net/KOYSLP -b 48 -o tcp://localhost:13005 &

#KZAZ NWPB
odr-audioenc --dab -v https://ssl-proxy.icastcenter.com/get.php?type=Shoutcast&server=199.180.75.2&port=9395 -b 48 -e tcp://localhost:13006 &

#KNKX Public Radio
odr-audioenc --dab -v https://knkx-live-a.edge.audiocdn.com/6284_128k?aw_0_1st.playerid=knkx.org -b 80 -o tcp://localhost:13007 &

#Classical KING
odr-audioenc --dab -v http://classicalking.streamguys1.com/king-fm-aac-128k -b 80 -o tcp://localhost:13008

#KUOW NPR
odr-audioenc --dab -v https://16693.live.streamtheworld.com/KUOWFM_AAC.aac -b 80 -o tcp://localhost:13009 &

#KEXP Indie Rock
odr-audioenc --dab -v https://kexp-mp3-128.streamguys1.com/kexp128.mp3 -b 80 -o tcp://localhost:13010 &

