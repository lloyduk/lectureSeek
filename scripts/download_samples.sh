#!/usr/bin/env bash
# Downloads two real lectures on different subjects into samples/ (git-ignored).
set -euo pipefail
cd "$(dirname "$0")/.."
mkdir -p samples

# fetch FILE SHA1 URL (the SHA1 values are published by archive.org)
fetch() {
  if ! echo "$2 *samples/$1" | sha1sum --check --status 2>/dev/null; then
    curl -fL --retry 3 -o "samples/$1" "$3"
  fi
  echo "$2 *samples/$1" | sha1sum --check
}

# "CEE 360 4/4/11 Lecture", University of Washington, 48 minutes, civil engineering.
# Licence: CC BY 3.0, http://creativecommons.org/licenses/by/3.0/
# Source:  https://archive.org/details/Cee3604411Lecture
fetch engineering.mp3 44ff36a437fd87d7d1f9c6024601b7d3231df687 \
  https://archive.org/download/Cee3604411Lecture/11040408.MP3

# "ILO centenary lecture", Marcel van der Linden, University of Nottingham 2019, 46 minutes,
# history of the International Labour Organization.
# Licence: CC0, http://creativecommons.org/publicdomain/zero/1.0/
# Source:  https://archive.org/details/ilo_centenary_lecture
fetch history.mp3 975b8bdbd14f25c6cb1e57c06e652f5a69460f43 \
  https://archive.org/download/ilo_centenary_lecture/ilo_centenary_lecture.mp3
