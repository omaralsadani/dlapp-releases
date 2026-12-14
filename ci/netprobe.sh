#!/usr/bin/env bash
# Probe the emulator's own network ceiling before the app runs, so an app
# measurement can be told apart from the device's cap.
set -u

URL='https://test-videos.co.uk/vids/bigbuckbunny/mp4/h264/1080/Big_Buck_Bunny_1080_10s_30MB.mp4'

echo '--- tools on the device'
adb shell 'command -v curl; command -v wget' || true

echo '--- single stream'
adb shell "curl -s -o /dev/null -w 'connect=%{time_connect} ttfb=%{time_starttransfer} total=%{time_total} bytes=%{size_download} speed=%{speed_download}\n' '$URL'" || true

echo '--- four parallel ranges'
adb shell "for r in 0-7674999 7675000-15349999 15350000-23024999 23025000-30704509; do curl -s -o /dev/null -H \"Range: bytes=\$r\" -w \"\$r %{time_total} %{size_download}\n\" '$URL' & done; wait" || true

echo '--- probe done'
