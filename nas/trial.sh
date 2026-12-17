#!/bin/bash
set -eu
umask 077
cd "$(dirname "$0")"
test -f release/serve.mjs
mkdir private data state notes notes/阅读
mkdir data/storage
openssl rand -hex 32 >private/password
openssl rand -hex 40 >private/session
openssl rand -hex 24 >password
openssl req -x509 -newkey rsa:2048 -nodes -days 1 -subj /CN=radio -addext 'subjectAltName=DNS:radio,IP:127.0.0.1' -keyout private/key.pem -out private/cert.pem 2>/dev/null
echo '散步中的新想法' >notes/短文.md
printf '阅读清单\nreader@example.org\n密码: 不公开\n' >notes/阅读/推荐.md
printf '%s\n' '---' 'private: true' '---' '不可发送' >notes/阅读/私人.md
ln -s ../password notes/越界.md
mkdir native extracted
tar xzf ../fpk1/local.feedbridge/local.feedbridge.fpk -C extracted
tar xzf extracted/app.tgz -C extracted
export TRIM_PKGVAR=$PWD/native TRIM_APPDEST=$PWD/extracted fb_root=$PWD/notes fb_password=$(cat password)
bash extracted/cmd/install_callback
bash extracted/cmd/main start
trap 'bash extracted/cmd/main stop' EXIT
bash extracted/cmd/main status
curl -fsS http://127.0.0.1:18481/ | grep -q 'FeedBridge'
echo native-ok
bash extracted/cmd/main stop
trap - EXIT
docker network create --internal p4c-check
docker run -d --name p4c-radio --network p4c-check --network-alias radio -e RADIO_BIND=10.47.0.20 -e RADIO_PORT=18080 --read-only --user 1000:1001 --cap-drop ALL -v "$PWD/private:/private:ro" -v "$PWD/data:/data" -v "$PWD/release:/app/release:ro" --pull never radio-p4-runtime:v1 release/serve.mjs
docker run -d --name p4c-sender --network p4c-check --network-alias sender --read-only --user 1000:1001 --cap-drop ALL -e FB_P4=yes -e RADIO_BIND=10.47.0.20 -e RADIO_PORT=18080 -v "$PWD/notes:/notes:ro" -v "$PWD/password:/run/password:ro" -v "$PWD/state:/state" --pull never local/feedbridge-manual:1
