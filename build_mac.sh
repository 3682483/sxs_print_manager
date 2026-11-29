#!/usr/bin/env bash
# 打印机管理器 - macOS 打包脚本
# 必须在 macOS 上执行（PyInstaller 不支持跨系统交叉编译）
# 产物：dist/打印机管理器.dmg
set -euo pipefail
cd "$(dirname "$0")"

APP_NAME="打印机管理器"
BUNDLE_ID="com.sxs.printerbridge"
PY="${PYTHON:-python3}"

# CI 里失败时把关键日志输出成注解，便于在 Actions 页面和 API 里看到原因
LOG_FILE="build_mac.log"
exec > >(tee "$LOG_FILE") 2>&1
_ci_on_error() {
    local code=$?
    [ $code -eq 0 ] && return
    echo "::error::build_mac.sh 退出码 $code，最后 20 行日志："
    tail -20 "$LOG_FILE" 2>/dev/null | sed 's/^/::error::/'
    exit $code
}
trap _ci_on_error EXIT


echo "==> 1/5 检查环境"
"$PY" - <<'EOF'
import sys
print("Python", sys.version.split()[0])
if sys.version_info < (3, 9):
    raise SystemExit("需要 Python 3.9 及以上")
EOF
echo "架构：$(uname -m)"

echo "==> 2/5 安装依赖"
"$PY" -m pip install --upgrade pip >/dev/null
"$PY" -m pip install -r requirements.txt

echo "==> 3/5 生成图标（.icns）"
"$PY" assets/gen_icon.py
ICONSET="build_tmp/AppIcon.iconset"
rm -rf "$ICONSET"
mkdir -p "$ICONSET"
for s in 16 32 128 256 512; do
  sips -z "$s" "$s" assets/app.png --out "$ICONSET/icon_${s}x${s}.png" >/dev/null
  d=$((s * 2))
  sips -z "$d" "$d" assets/app.png --out "$ICONSET/icon_${s}x${s}@2x.png" >/dev/null
done
iconutil -c icns "$ICONSET" -o assets/app.icns
[ -f "$PWD/assets/app.icns" ] || { echo "::error::图标生成失败"; exit 1; }
echo "    图标：assets/app.icns"

if [ ! -d "$PWD/skill" ]; then echo "缺少 skill 目录"; exit 1; fi
echo "==> 4/5 PyInstaller 打包 .app"
"$PY" -m PyInstaller --noconfirm --clean --windowed \
  --name "$APP_NAME" \
  --icon "$PWD/assets/app.icns" \
  --osx-bundle-identifier "$BUNDLE_ID" \
  --distpath dist --workpath build_tmp --specpath build_tmp \
  --hidden-import pymupdf --hidden-import fitz \
  --hidden-import qrcode --hidden-import werkzeug.serving \
  --hidden-import flask --hidden-import jinja2 --hidden-import PIL._tkinter_finder \
  --add-data "$PWD/skill:skill" \
  run.py

echo "==> 5/5 生成 DMG"
rm -f "dist/${APP_NAME}.dmg"
hdiutil create -volname "$APP_NAME" -srcfolder "dist/${APP_NAME}.app" \
  -ov -format UDZO "dist/${APP_NAME}.dmg"
cp 使用说明.txt dist/ 2>/dev/null || true

echo
echo "✅ 完成：dist/${APP_NAME}.dmg"
du -sh "dist/${APP_NAME}.dmg" 2>/dev/null || true
cat <<'TIP'

提示：
  · 首次打开若提示“无法验证开发者”，右键点图标选「打开」，或执行：
      xattr -dr com.apple.quarantine "/Applications/打印机管理器.app"
  · Office 文档（Word/Excel/PPT）转换依赖 LibreOffice：
      brew install --cask libreoffice
  · 远程打印需要放行入站端口（系统设置 → 网络 → 防火墙 → 选项，允许本程序）
TIP
