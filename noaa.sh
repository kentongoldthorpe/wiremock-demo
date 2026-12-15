#!/bin/bash
set -u

usage() {
  echo "Usage: $0 -y <lat> -x <lon> [-d <headers-file>]" >&2
  exit 1
}

header=""
lat=""
lon=""

while getopts "d:x:y:" flag; do
  case "${flag}" in
    d) header=${OPTARG} ;;
    x) lon=${OPTARG} ;;
    y) lat=${OPTARG} ;;
    *) usage ;;
  esac
done

if [ -z "$lat" ] || [ -z "$lon" ]; then
  usage
fi

base_url="${NOAA_BASE_URL:-https://api.weather.gov}"
user_agent="${NOAA_USER_AGENT:-user-agent}"

curl -sS ${header:+-D "$header"} \
  "$base_url/points/$lat,$lon" \
  -H 'accept: application/geo+json' \
  -H "User-Agent: $user_agent" 
