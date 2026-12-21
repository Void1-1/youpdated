#!/bin/zsh
# Renders apps/shared/seasonal-icons/*.svg into the asset catalog's SeasonalIcons folder
# at 512 px, the Dock's largest size. Needs Google Chrome, for the SVG masks and filters.
# Run it after changing or adding an SVG, and commit the PNGs.
set -euo pipefail
macos=${0:A:h:h}
icons=${macos:h}/shared/seasonal-icons
catalog=$macos/Resources/Assets.xcassets/SeasonalIcons
chrome=${CHROME:-"/Applications/Google Chrome.app/Contents/MacOS/Google Chrome"}
[[ -x $chrome ]] || { print -u2 "Google Chrome not found at $chrome (set CHROME)"; exit 1; }
profile=$(mktemp -d)
trap 'rm -rf $profile' EXIT

rm -rf $catalog
mkdir -p $catalog
print '{\n  "info" : { "author" : "xcode", "version" : 1 }\n}' > $catalog/Contents.json
for svg in $icons/*.svg; do
  name=${svg:t:r}
  set=$catalog/SeasonalIcon-$name.imageset
  mkdir -p $set
  # half of the SVG's 1024 px canvas, on a transparent background
  $chrome --headless --disable-gpu --hide-scrollbars --force-device-scale-factor=0.5 \
    --default-background-color=00000000 --window-size=1024,1024 --user-data-dir=$profile \
    --screenshot=$set/$name.png "file://$svg" >/dev/null 2>&1
  cat > $set/Contents.json <<JSON
{
  "images" : [ { "filename" : "$name.png", "idiom" : "universal" } ],
  "info" : { "author" : "xcode", "version" : 1 }
}
JSON
done
print "Rendered $(ls $icons/*.svg | wc -l | tr -d ' ') icons into $catalog"
