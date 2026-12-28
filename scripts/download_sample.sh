#!/usr/bin/env bash
# Downloads the real lecture used by check_m3.sh and benchmark.sh into samples/ (git-ignored).
#
# "CEE 360 4/4/11 Lecture", University of Washington, 48 minutes.
# Licence: Creative Commons Attribution 3.0, http://creativecommons.org/licenses/by/3.0/
# Source:  https://archive.org/details/Cee3604411Lecture
set -euo pipefail
cd "$(dirname "$0")/.."

FILE=samples/lecture.mp3
SHA1=44ff36a437fd87d7d1f9c6024601b7d3231df687  # published by archive.org

mkdir -p samples
if ! echo "$SHA1 *$FILE" | sha1sum --check --status 2>/dev/null; then
  curl -fL --retry 3 -o "$FILE" https://archive.org/download/Cee3604411Lecture/11040408.MP3
fi
echo "$SHA1 *$FILE" | sha1sum --check
