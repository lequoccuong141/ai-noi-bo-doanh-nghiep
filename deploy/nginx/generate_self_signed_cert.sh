#!/usr/bin/env bash
# Sinh chứng chỉ TLS tự ký nội bộ để chạy thử HTTPS trong LAN/VPN.
# Khi triển khai chính thức, hãy thay server.crt và server.key bằng chứng chỉ do CA nội bộ công ty cấp.
set -euo pipefail

CERT_DIR="$(cd "$(dirname "$0")" && pwd)/certs"
mkdir -p "${CERT_DIR}"

LAN_HOST="${1:-ai.corp.local}"
LAN_IP="${2:-127.0.0.1}"

openssl req -x509 -nodes -days 825 -newkey rsa:2048 \
  -keyout "${CERT_DIR}/server.key" \
  -out "${CERT_DIR}/server.crt" \
  -subj "/CN=${LAN_HOST}" \
  -addext "subjectAltName=DNS:${LAN_HOST},DNS:localhost,IP:${LAN_IP},IP:127.0.0.1"

chmod 600 "${CERT_DIR}/server.key"
echo "Đã tạo chứng chỉ TLS nội bộ tại ${CERT_DIR}/ (CN=${LAN_HOST}, IP=${LAN_IP})"
