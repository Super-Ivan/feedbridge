#!/bin/bash
set -eu
umask 022
test -f sender.py
fnpack create local.feedbridge
cd local.feedbridge
cat >manifest <<'EOF'
appname = local.feedbridge
version = 1.2.0
display_name = FeedBridge 笔记投递
desc = 在应用设置中授权文件夹，再打开工作台选择目录。默认使用本机内网 HTTPS，端口 18481。
platform = x86
source = thirdparty
maintainer = FeedBridge
distributor = FeedBridge
service_port = 18481
desktop_uidir = ui
desktop_applaunchname = local.feedbridge.Application
EOF
echo '{}' >config/resource
cat >app/ui/config <<'EOF'
{".url":{"local.feedbridge.Application":{"title":"FeedBridge 笔记投递","icon":"images/icon_{0}.png","type":"iframe","protocol":"https","port":"18481","url":"/","allUsers":false}}}
EOF
mkdir -p app/server
cp ../{trust.py,snapshot.py,native.py,service.py,sender.py,index.html} app/server/
cat ../trust.js ../ui.js >app/server/ui.js
cat >wizard/install <<'EOF'
[{"stepTitle":"设置工作台 · 安装后再选择笔记目录","items":[
{"type":"password","field":"fb_password","label":"管理口令（至少 6 个字符）","rules":[{"required":true,"message":"请设置独立管理口令"}]},
{"type":"text","field":"fb_lan","label":"可选 · 监听 IPv4（留空自动使用 NAS 内网地址，同一 /24 可访问）"}]}]
EOF
cat >wizard/config <<'EOF'
[{"stepTitle":"工作台设置 · 保存后重启应用","items":[
{"type":"text","field":"fb_lan","label":"监听 IPv4（留空自动使用 NAS 内网地址）"},
{"type":"password","field":"fb_password","label":"新管理口令（至少 6 个字符，留空不修改）"}]}]
EOF
cat >cmd/install_callback <<'EOF'
#!/bin/bash
set -eu
umask 077
fail(){
  printf '%s\n' "$1" >&2
  if [[ -n "${TRIM_TEMP_LOGFILE:-}" ]]; then printf '%s\n' "$1" >"$TRIM_TEMP_LOGFILE"; fi
  exit 1
}
[[ -w "$TRIM_PKGVAR" ]] || fail '应用数据目录不可写。'
[[ -x /usr/bin/python3 ]] || fail '缺少 Python 3，请联系管理员。'
command -v openssl >/dev/null || fail '请检查 OpenSSL。'
/usr/bin/python3 -B -E -s -c 'import yaml,cryptography' 2>/dev/null || fail '请检查 PyYAML 和 cryptography。'
if [[ -n "${fb_lan:-}" ]]; then
  /usr/bin/python3 -B -E -s -c 'import ipaddress,os,sys
ip=ipaddress.IPv4Address(os.environ["fb_lan"])
sys.exit(not any(ip in ipaddress.ip_network(n) for n in ("192.168.0.0/16","10.0.0.0/8","172.16.0.0/12")))' 2>/dev/null || fail '请输入本机内网 IPv4，留空可自动识别。'
fi
if [[ "$0" != *config_callback || -n "${fb_password:-}" ]]; then
  /usr/bin/python3 -B -E -s -c 'import os,sys
s=os.getenv("fb_password","")
sys.exit(len(s)<6 or any(ord(c)<32 for c in s) or not s.strip())' || fail '管理口令至少 6 个字符，不能全为空格。'
  printf '%s' "$fb_password" >"$TRIM_PKGVAR/password"
  printf '{}' >"$TRIM_PKGVAR/trusted-browsers.json"
fi
printf '%s' "${fb_lan:-}" >"$TRIM_PKGVAR/lan"
EOF
cp cmd/install_callback cmd/config_callback
cat >cmd/main <<'EOF'
#!/bin/bash
set -eu
umask 077
state="$TRIM_PKGVAR"
pid="$state/pid"
app="$TRIM_APPDEST/server/native.py"
running(){
 test -s "$pid" && [[ $(cat "$pid") =~ ^[1-9][0-9]+$ ]] && grep -Fxq -- "$app" < <(tr '\0' '\n' <"/proc/$(cat "$pid")/cmdline")
}
case "$1" in
 start)
  if running; then exit 0; fi
  unset fb_password fb_lan fb_root FB_CONTAINER FB_P4
  : >"$state/ready"
  /usr/bin/python3 -B -E -s "$app" </dev/null >/dev/null 2>"$state/start-error" &
  child=$!
  echo "$child" >"$pid"
  for i in {1..100}; do
    sleep .1
    if ! kill -0 "$child" 2>/dev/null; then break; fi
    if [[ $(cat "$state/ready") = "$child" ]]; then exit 0; fi
  done
  if running; then kill "$child"; fi
  msg=$(head -1 "$state/start-error")
  if [[ -z "$msg" || "$msg" == Traceback* ]]; then msg='启动失败，请检查依赖、网络和应用权限。'; fi
  if [[ -n "${TRIM_TEMP_LOGFILE:-}" ]]; then printf '%s\n' "$msg" >"$TRIM_TEMP_LOGFILE"; fi
  echo "$msg" >&2; exit 1 ;;
 stop) if running; then kill "$(cat "$pid")"; fi ;;
 status) running || exit 3 ;;
 *) exit 1 ;;
esac
EOF
chmod 755 cmd/*
fnpack build --nosign
