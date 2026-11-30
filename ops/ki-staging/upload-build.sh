#!/usr/bin/env bash
set -euo pipefail
file="$1"
case "${file##*/}" in
  APlusSolution-Staging-Appetize-iOS.zip|APlusSolution-Staging-Android.apk) ;;
  *) exit 2 ;;
esac
test -n "$TARGET" && test -n "$SSH_KEY"
umask 077
key="$(mktemp)"
trap 'rm -f "$key"' EXIT
printf '%s\n' "$SSH_KEY" > "$key"
publish_dir="/opt/aplussolution-staging/ki-releases/${GITHUB_SHA}"
options=(-i "$key" -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new -o ConnectTimeout=15)
name="${file##*/}"
ssh "${options[@]}" root@"$TARGET" "install -d -m 755 '$publish_dir'"
scp -q "${options[@]}" "$file" "root@$TARGET:$publish_dir/$name.partial"
ssh "${options[@]}" root@"$TARGET" "chmod 644 '$publish_dir/$name.partial' && mv '$publish_dir/$name.partial' '$publish_dir/$name'"
