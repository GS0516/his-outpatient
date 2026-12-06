#!/usr/bin/env bash
# ==========================================================================
# 前端部署（防呆版）
#
# 背景：之前手工 scp + 删旧包时把顺序搞反了 —— index.html 已指向新包，
# 却把新包删掉、留下旧包，导致 CSS 404、页面裸奔（没有样式）。
#
# 本脚本的正确顺序：
#   1. 备份整个 dist
#   2. 全量覆盖新 dist（不清空 assets，靠后面按引用清理）
#   3. **按 index.html 的实际引用**删除未被引用的旧资源
#   4. 校验：每个被引用的文件都必须存在
#   5. 校验不过就回滚
#
# 用法：bash deploy-web.sh <本地dist目录>
# ==========================================================================
set -euo pipefail

SRC="${1:?用法: deploy-web.sh <本地dist目录>}"
DIST="/opt/his/web/dist"
WEB_USER="www-data"

say() { printf "\033[1;36m==> %s\033[0m\n" "$*"; }
die() { printf "\033[1;31m[失败] %s\033[0m\n" "$*" >&2; exit 1; }

[ -f "$SRC/index.html" ] || die "源目录没有 index.html：$SRC"

SRC=$(cd "$SRC" && pwd)
DIST=$(cd "$(dirname "$DIST")" && pwd)/$(basename "$DIST")
[ "$SRC" != "$DIST" ] || die "源目录与目标目录相同，请先上传到临时目录再执行"

TS=$(date +%Y%m%d-%H%M%S)
BAK="/root/his-backup/web-$TS.tgz"
mkdir -p /root/his-backup
say "1/5 备份当前 dist → $BAK"
tar czf "$BAK" -C "$(dirname "$DIST")" "$(basename "$DIST")"

say "2/5 覆盖新产物"
mkdir -p "$DIST"
cp -rf "$SRC/." "$DIST/"

say "3/5 清理未被 index.html 引用的旧资源"
cd "$DIST"
for f in assets/*; do
  [ -f "$f" ] || continue
  b=$(basename "$f")
  if ! grep -q "$b" index.html; then
    echo "    删除未引用：$b"
    rm -f "$f"
  fi
done

say "4/5 校验引用完整性"
missing=0
for b in $(grep -oE 'assets/[^"'"'"' ]+' index.html | sort -u); do
  if [ ! -f "$b" ]; then
    echo "    \033[1;31m缺失：$b\033[0m"
    missing=1
  fi
done
if [ "$missing" -ne 0 ]; then
  say "校验失败，回滚"
  rm -rf "$DIST"
  mkdir -p "$(dirname "$DIST")"
  tar xzf "$BAK" -C "$(dirname "$DIST")"
  die "已回滚到 $BAK"
fi

say "5/5 权限与结果"
chown -R "$WEB_USER":"$WEB_USER" "$DIST" 2>/dev/null || true
echo "    资源列表："
ls -1 assets/ | sed 's/^/      /'
echo "    index.html 引用："
grep -oE 'index-[A-Za-z0-9_-]+\.(js|css)' index.html | sed 's/^/      /'

say "部署完成"
