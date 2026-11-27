#!/bin/sh
# Wait for the album API before starting nginx. This mirrors the previously
# working deployment: on this NAS the Docker DNS is only reachable once both
# containers are on the network, so starting nginx immediately made every
# /api/ request fail with "api could not be resolved" (502).
set -eu
while ! wget -T 3 -q -O /dev/null http://api:8000/api/v1/health; do
    echo "[web] Waiting for album API: http://api:8000/api/v1/health"
    sleep 2
done
echo "[web] Album API ready; starting web server."
exec nginx -g 'daemon off;'
