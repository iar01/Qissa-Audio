#!/usr/bin/env sh
# Regenerates the small MP3 fixtures in tests/fixtures. Needs ffmpeg with libmp3lame.
# The generated files are committed, so running this is only needed to change them.
set -eu
cd "$(dirname "$0")/../tests/fixtures"

tone() { # name frequency seconds sample_rate extra-encoder-args...
  name=$1 freq=$2 secs=$3 rate=$4; shift 4
  ffmpeg -loglevel error -y -f lavfi -i "sine=frequency=${freq}:duration=${secs}" \
    -ac 1 -ar "$rate" -c:a libmp3lame "$@" "$name"
}

tone good_192k_cbr.mp3   440 6  44100 -b:a 192k        # meets the retail spec
tone low_64k_22khz.mp3   440 6  22050 -b:a 64k         # low bitrate and sample rate
tone vbr_44khz.mp3       440 6  44100 -q:a 2           # variable bitrate
tone cbr_48khz.mp3       440 6  48000 -b:a 192k        # 48 kHz instead of 44.1 kHz
# Book chapters are short melodies over quiet noise, so their acoustic fingerprints differ the
# way real recordings do. (A steady sine tone looks the same to Chromaprint at any pitch.)
melody() { # name seed seconds bitrate [trim-start-seconds]
  name=$1 seed=$2 secs=$3 br=$4 start=${5:-0}
  ffmpeg -loglevel error -y \
    -f lavfi -i "aevalsrc=exprs='st(0,floor(t*5));0.4*sin(2*PI*t*220*pow(2,mod(ld(0)*ld(0)*${seed}+ld(0)*${seed}*3+${seed},29)/12))':d=${secs}:s=44100" \
    -f lavfi -i "anoisesrc=seed=${seed}:color=pink:duration=${secs}:amplitude=0.05" \
    -filter_complex "amix=inputs=2:normalize=0,atrim=start=${start}" \
    -ac 1 -ar 44100 -c:a libmp3lame -b:a "$br" "$name"
}

melody book_ch1.mp3        17 20 64k                 # three similar-length chapters
melody book_ch2.mp3        19 21 64k
melody book_ch3.mp3        23 19 64k
melody book_ch1_retake.mp3 17 20 128k 0.5            # chapter 1 re-exported: 128 kbps, 0.5 s trimmed
tone book_short.mp3      500 4  44100 -b:a 64k         # much shorter than the others

# A revised chapter. These notes take their pitch from a hash, so the melody never repeats and
# each stretch can only line up with itself.
voice() { # seed seconds
  echo "aevalsrc=exprs='0.4*sin(2*PI*t*220*pow(2,mod(floor(abs(sin(floor(t*5)*$1*12.9898+78.233))*43758.5453),29)/12))':d=$2:s=44100"
}
noise() { echo "anoisesrc=seed=$1:color=pink:duration=$2:amplitude=0.05"; }
ffmpeg -loglevel error -y -f lavfi -i "$(voice 31 30)" -f lavfi -i "$(noise 31 30)" \
  -filter_complex "amix=inputs=2:normalize=0" -ac 1 -ar 44100 -c:a libmp3lame -b:a 64k book_ch4.mp3
# Chapter 4 revised: 0:12 to 0:16 re-recorded, 6 seconds added at the end (36 seconds).
ffmpeg -loglevel error -y -f lavfi -i "$(voice 31 30)" -f lavfi -i "$(noise 31 30)" \
  -f lavfi -i "$(voice 37 10)" -f lavfi -i "$(noise 37 10)" \
  -filter_complex "[0][1]amix=inputs=2:normalize=0,asplit[a1][a2];[2][3]amix=inputs=2:normalize=0,asplit[b1][b2];\
[a1]atrim=0:12,asetpts=N/SR/TB[p1];[b1]atrim=0:4,asetpts=N/SR/TB[p2];\
[a2]atrim=16:30,asetpts=N/SR/TB[p3];[b2]atrim=4:10,asetpts=N/SR/TB[p4];\
[p1][p2][p3][p4]concat=n=4:v=0:a=1" -ac 1 -ar 44100 -c:a libmp3lame -b:a 64k book_ch4_revised.mp3

printf 'This is plain text, not audio.\n' > not_audio.mp3
