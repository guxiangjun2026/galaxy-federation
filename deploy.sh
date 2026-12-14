#!/bin/bash
# 星际联邦 Galaxy Federation —— 一键部署脚本
# 用法：bash deploy.sh           默认端口 8080
#       PORT=9901 bash deploy.sh 自定义端口
set -e

PORT="${PORT:-8080}"
DIR="$(cd "$(dirname "$0")" && pwd)"
SVC="galaxy"
PY3=$(command -v python3)

echo "=========================================="
echo "  🪐 星际联邦 · 一键部署"
echo "=========================================="
[ "$(id -u)" != "0" ] && { echo "建议用 root 运行（sudo bash deploy.sh）"; }

# 1. 检查文件
[ -f "$DIR/server.py" ] || { echo "错误：缺少 server.py"; exit 1; }
[ -f "$DIR/web/index.html" ] || { echo "错误：缺少 web/index.html"; exit 1; }
chmod +x "$DIR/server.py"

# 2. 写 systemd 服务
cat > /etc/systemd/system/${SVC}.service <<EOF
[Unit]
Description=Galaxy Federation Game Server
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$DIR
Environment=PORT=$PORT
ExecStart=$PY3 $DIR/server.py
Restart=always
RestartSec=3
StandardOutput=journal
StandardError=journal

[Install]
WantedBy=multi-user.target
EOF

# 3. 防火墙放行
if command -v firewall-cmd >/dev/null 2>&1 && systemctl is-active firewalld >/dev/null 2>&1; then
  firewall-cmd --permanent --add-port=${PORT}/tcp >/dev/null 2>&1 || true
  firewall-cmd --reload >/dev/null 2>&1 || true
elif command -v ufw >/dev/null 2>&1 && ufw status 2>/dev/null | grep -q "Status: active"; then
  ufw allow ${PORT}/tcp >/dev/null 2>&1 || true
fi

# 4. 启动
systemctl daemon-reload
systemctl enable "$SVC" >/dev/null 2>&1 || true
systemctl restart "$SVC"
sleep 2

# 5. 状态
IP=$(curl -s --max-time 4 ifconfig.me 2>/dev/null || echo "服务器IP")
echo ""
echo "=========================================="
echo "  ✅ 部署完成！"
echo "=========================================="
echo "  游戏地址:  http://${IP}:${PORT}/"
echo "  服务状态:  $(systemctl is-active $SVC)"
echo "  数据文件:  $DIR/galaxy.db"
echo "  管理命令:  systemctl {start|stop|restart|status} $SVC"
echo "  查看日志:  journalctl -u $SVC -f"
echo "=========================================="
echo "  打开网址注册账号即可开始游戏 🎮"
echo "=========================================="
