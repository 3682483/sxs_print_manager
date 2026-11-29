#!/usr/bin/env bash
# 打印机管理器 - Linux 打包脚本
# 必须在 Linux 上执行（PyInstaller 不支持跨系统交叉编译）
# 产物：dist/printer-manager（单文件可执行） + dist/printer-manager_1.1.0_<arch>.deb
set -euo pipefail
cd "$(dirname "$0")"

APP="printer-manager"
CN_NAME="打印机管理器"
VERSION="1.1.0"
ARCH="$(dpkg --print-architecture 2>/dev/null || echo amd64)"
PY="${PYTHON:-python3}"

echo "==> 1/5 检查环境"
"$PY" - <<'EOF'
import sys
print("Python", sys.version.split()[0])
if sys.version_info < (3, 9):
    raise SystemExit("需要 Python 3.9 及以上")
EOF
echo "架构：$ARCH"

echo "==> 2/5 安装依赖"
"$PY" -m pip install --upgrade pip >/dev/null
"$PY" -m pip install -r requirements.txt

echo "==> 3/5 生成图标"
"$PY" assets/gen_icon.py

if [ ! -d "$PWD/skill" ]; then echo "缺少 skill 目录"; exit 1; fi
echo "==> 4/5 PyInstaller 打包"
"$PY" -m PyInstaller --noconfirm --clean --onefile \
  --name "$APP" \
  --icon "$PWD/assets/app.png" \
  --distpath dist --workpath build_tmp --specpath build_tmp \
  --hidden-import pymupdf --hidden-import fitz \
  --hidden-import qrcode --hidden-import werkzeug.serving \
  --hidden-import flask --hidden-import jinja2 --hidden-import PIL._tkinter_finder \
  --add-data "$PWD/skill:skill" \
  run.py

echo "==> 5/5 生成 .deb"
PKG="build_tmp/deb"
rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" \
         "$PKG/opt/printer-manager" \
         "$PKG/usr/bin" \
         "$PKG/usr/share/applications" \
         "$PKG/usr/share/icons/hicolor/256x256/apps"

install -m 755 "dist/$APP" "$PKG/opt/printer-manager/$APP"
ln -sf "/opt/printer-manager/$APP" "$PKG/usr/bin/$APP"
cp assets/app.png "$PKG/usr/share/icons/hicolor/256x256/apps/$APP.png"

cat > "$PKG/usr/share/applications/$APP.desktop" <<EOF
[Desktop Entry]
Type=Application
Name=$CN_NAME
Comment=本机打印队列管理 + 局域网远程打印
Exec=/opt/printer-manager/$APP
Icon=$APP
Terminal=false
Categories=Office;Utility;
StartupNotify=true
EOF

cat > "$PKG/DEBIAN/control" <<EOF
Package: $APP
Version: $VERSION
Section: utils
Priority: optional
Architecture: $ARCH
Maintainer: SXS工作室 <3682483@qq.com>
Depends: cups-client, libgl1, libegl1, libxkbcommon-x11-0, libxcb-icccm4,
 libxcb-image0, libxcb-keysyms1, libxcb-randr0, libxcb-render-util0,
 libxcb-shape0, libxcb-xinerama0, libdbus-1-3, libfontconfig1
Recommends: libreoffice-writer, libreoffice-calc, libreoffice-impress, fonts-noto-cjk
Description: $CN_NAME - 本机打印队列 + 远程打印网关
 支持 PDF / Word / Excel / PPT / 图片 / 文本，可从手机或其他电脑
 上传文件直接在本机打印机输出。
EOF

chmod 644 "$PKG/usr/share/applications/$APP.desktop"
chmod 644 "$PKG/usr/share/icons/hicolor/256x256/apps/$APP.png"
dpkg-deb --build --root-owner-group "$PKG" "dist/${APP}_${VERSION}_${ARCH}.deb" >/dev/null

cp 使用说明.txt dist/ 2>/dev/null || true
echo
echo "✅ 完成："
echo "   dist/$APP"
echo "   dist/${APP}_${VERSION}_${ARCH}.deb"
ls -lh "dist/$APP" "dist/${APP}_${VERSION}_${ARCH}.deb" 2>/dev/null | awk '{print "   ", $5, $9}'
cat <<'TIP'

提示：
  · 直接运行：./dist/printer-manager
  · 安装 deb： sudo apt install ./dist/printer-manager_1.1.0_amd64.deb
  · Office 文档转换依赖 LibreOffice： sudo apt install libreoffice
  · 中文字体缺失会显示方块： sudo apt install fonts-noto-cjk
TIP
