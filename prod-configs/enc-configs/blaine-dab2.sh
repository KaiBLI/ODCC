#!/bin/bash
# Script to fire up AAC to MPEG-2 encoding for the KRHK Blaine DAB2 Multiplex. This must be started before initializing the multiplexor.
echo "Firing up KRHK Blaine DAB2 audio encoders."

#CBC Radio 1
odr-audioenc -v http://26373.live.streamtheworld.com:80/CBU2FM_CBC_SC -b 128 -e tcp://localhost:14001 &

#CBC Music
odr-audioenc -v http://26733.live.streamtheworld.com:80/CBUFM_CBC_SC  -b 128 -e tcp://localhost:14002 &

#CBC Radio 3 - Decommissioned
#odr-audioenc -v  -b 128 -e tcp://localhost:14003 &

#CKPK The Peak
odr-audioenc -v https://stream.jpbgdigital.com/CKPK/HEAAC/48k/playlist.m3u -b 128 -e tcp://localhost:14004 &

#CQHM Move 103.5
odr-audioenc -v https://29306.live.streamtheworld.com/CHQMFMAAC_SC -b 128 -e tcp://localhost:14005 &

#CHLG The Breeze
odr-audioenc -v https://stingray.leanstream.co/CHLGFM? -b 128 -e tcp://localhost:14006 &

#CFMI Rock 101
odr-audioenc -v https://corus.leanstream.co/CFMIFM  -b 128 -e tcp://localhost:14007 &

#CIWV Wave 98.3
odr-audioenc -v https://14993.live.streamtheworld.com:443/CIWVFM.mp3 -b 128 -e tcp://localhost:14008 &

#CFOX World Famous
odr-audioenc -v https://live.leanstream.co/CFOXFM-MP3 -b 128 -e tcp://localhost:14009 &

#CJAX Jack 96.9
odr-audioenc -v https://rogers-hls.leanstream.co/rogers/van969.stream/48k/playlist.m3u8 -b 128 -e tcp://localhost:14010 &

#CJJR JR Country
odr-audioenc -v https://icy.jpbgdigital.com/CJJR.aac -b 128 -e tcp://localhost:14011 &
