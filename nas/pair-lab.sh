#!/bin/bash
set -euo pipefail
umask 077
cd "$HOME/radio-p4/p4e-review"
d=$(mktemp -d "$PWD/lab.XXXXXXXX")
net="p4e-${d##*.}"
cp -a ../current/. "$d/release/"
cp radio.mjs "$d/release/"
cp ui.js "$d/release/sender-ui.js"
cp index.html "$d/release/sender-index.html"
cp accept.mjs "$d/release/"
cp test_rebind.py "$d/"
cd "$d"
mkdir private data state notes notes/阅读 data/storage test
tar xzf ../FeedBridge-1.2.0-window-x86.fpk -C test
tar xzf test/app.tgz -C test
openssl rand -hex 32 >private/password
openssl rand -hex 40 >private/session
openssl rand -hex 24 >password
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=radio -addext 'subjectAltName=DNS:radio,IP:127.0.0.1' -keyout private/key.pem -out private/cert.pem 2>/dev/null
echo '散步中的新想法' >notes/短文.md
printf '阅读清单\nreader@example.org\n密码: 不公开\n' >notes/阅读/推荐.md
printf '%s\n' '---' 'private: true' '---' '不可发送' >notes/阅读/私人.md
ln -s ../password notes/越界.md
docker network create --internal "$net" >/dev/null
trap 'docker rm -f "$net-radio" "$net-sender" >/dev/null; docker network rm "$net" >/dev/null' EXIT
opts=(--pull never --read-only --network "$net" --user 1000:1001 --cap-drop ALL)
docker run -d "${opts[@]}" --name "$net-radio" --network-alias radio -e RADIO_BIND=10.47.0.20 -e RADIO_PORT=18080 -e NODE_EXTRA_CA_CERTS=/private/cert.pem -v "$PWD/private:/private:ro" -v "$PWD/data:/data" -v "$PWD/release:/app/release:ro" -v "$PWD/password:/sender-password:ro" radio-p4-runtime:v1 release/serve.mjs >/dev/null
docker run -d "${opts[@]}" --name "$net-sender" --network-alias sender -e FB_P4=yes -e RADIO_BIND=10.47.0.20 -e RADIO_PORT=18080 -v "$PWD/notes:/notes:ro" -v "$PWD/password:/run/password:ro" -v "$PWD/state:/state" local/feedbridge-manual:1.2.0 >/dev/null
sleep 2
docker exec "$net-radio" node release/accept.mjs first
echo '新的一版' >>notes/短文.md
docker restart -t 2 "$net-sender" >/dev/null
sleep 1
docker exec "$net-radio" node release/accept.mjs second
docker run --rm "${opts[@]}" -e FB_P4=yes -e RADIO_BIND=10.47.0.20 -e RADIO_PORT=18080 -e LAB_REBIND=synthetic --tmpfs /tmp -v "$PWD/test:/test:ro" -v "$PWD/test_rebind.py:/test_rebind.py:ro" -v "$PWD/private:/private:ro" local/feedbridge-manual:1.2.0 python -B /test_rebind.py
