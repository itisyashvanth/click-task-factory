#!/bin/sh
# After after_run7.sh: re-render the demo video with the final numbers and copy it to ~/Downloads.
cd "$(dirname "$0")/.."
until grep -q '^AFTER DONE' work/after_run7.out 2>/dev/null; do sleep 60; done
free_kb=$(df -k . | awk 'NR==2{print $4}')
echo "free disk $((free_kb / 1024)) MB"
if [ "$free_kb" -lt 1500000 ]; then echo "VIDEO SKIPPED: under 1.5 GB free"; exit 1; fi
cd demo-video
npm run render > ../work/video_render.log 2>&1; rc=$?
echo "render exit $rc $(date +%H:%M)"
rm -rf node_modules/.cache
if [ $rc -eq 0 ]; then
  cp out/snypscore-demo.mp4 ~/Downloads/snypscore-demo.mp4 && echo "copied to Downloads"
fi
echo "VIDEO DONE $(date +%H:%M)"
