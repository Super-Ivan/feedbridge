#!/bin/bash
# Run from a new directory with the two signed-off test artifacts and fpk-check.py.
set -euo pipefail
umask 077
work=$(mktemp -d "$PWD/case.XXXXXXXX")
net="radio-p4-fpk-${work##*.}"
image=local/feedbridge-manual:1
mkdir "$work/notes" "$work/notes/禁止" "$work/notes/中文 笔记"
mkdir "$work/notes/中文 笔记/不可读"
chmod 000 "$work/notes/禁止" "$work/notes/中文 笔记/不可读"
ln -s '中文 笔记' "$work/notes/软链"
echo '虚构随笔' >"$work/notes/中文 笔记/公开.md"
echo '#private 虚构秘密' >"$work/notes/中文 笔记/私密.md"
ln -s '/work/state/password' "$work/notes/中文 笔记/跳转.md"
printf '%s\n' '#!/bin/sh' 'exec /usr/local/bin/python3 "$@"' >"$work/python3"
chmod 700 "$work/python3"
vault="$work/notes/vol2/1000/样例目录/example_vault"
mkdir -p "$vault/随笔" "$vault/不可读" "$work/notes/拒绝/上级/目标"
echo '虚构的观察' >"$vault/随笔/观察.md"
chmod 000 "$vault/不可读" "$work/notes/拒绝"
chmod 100 "$work/notes/vol2" "$work/notes/vol2/1000" "$work/notes/vol2/1000/样例目录"
docker network create --internal --subnet 192.168.252.0/23 -o com.docker.network.bridge.gateway_mode_ipv4=isolated "$net"
cleanup(){
 if [[ -n "${cid:-}" ]]; then docker rm -f "$cid" >/dev/null; fi
 docker network rm "$net" >/dev/null
 chmod 700 "$work/notes/vol2" "$work/notes/vol2/1000" "$work/notes/vol2/1000/样例目录" "$vault/不可读" "$work/notes/拒绝"
 chmod 700 "$work/notes/禁止" "$work/notes/中文 笔记/不可读"
}
trap cleanup EXIT
check=fpk-check.py
versions="1.0.0 1.0.1"
if [[ "${1:-}" == 1.1.* || "${1:-}" == 1.2.* ]]; then check=fpk110-check.py; versions="$1"; fi
common=(--init --pull never --read-only --user 1000:1001 --cap-drop ALL --security-opt no-new-privileges --network "$net" --tmpfs /work:rw,nosuid,nodev,size=8m,uid=1000,gid=1001 -v "$PWD/$check:/check.py:ro")
if [[ "$versions" == 1.1.3 ]]; then versions="1.1.2 1.1.3"; fi
for version in $versions; do
 cid=$(docker run -d "${common[@]}" --ip 192.168.252.10 -v "$work/notes:/notes:ro" -v "$work/python3:/usr/bin/python3:ro" -v "$PWD/FeedBridge-$version-x86.fpk:/test.fpk:ro" "$image" python -u /check.py "$version")
 for i in {1..36}; do
   if docker exec "$cid" test -f /work/ready 2>/dev/null; then break; fi
   if [[ $(docker inspect -f '{{.State.Running}}' "$cid") != true ]]; then docker logs "$cid"; exit 1; fi
   sleep .5
 done
 test -z "$(docker port "$cid")"
 docker exec "$cid" cat /work/state/admin.crt | docker run -i --rm "${common[@]}" --ip 192.168.252.11 "$image" python -u /check.py inside
 docker run --rm "${common[@]}" --ip 192.168.253.11 "$image" python -u /check.py outside
 docker exec "$cid" touch /work/done
 result=$(docker wait "$cid")
 docker logs "$cid"
 test "$result" = 0
 docker rm "$cid" >/dev/null
 cid=""
done
