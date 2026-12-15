#!/bin/bash

curl -X 'GET' \
  'https://api.weather.gov/points/38.8,-77.0' \
  -H 'accept: application/geo+json' \
  -H 'User-Agent: user-agent' >> noaa_golden_return.json
