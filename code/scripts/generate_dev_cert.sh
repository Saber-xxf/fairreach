#!/usr/bin/env bash
set -euo pipefail

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
CERT_DIR="$ROOT_DIR/.certs"
mkdir -p "$CERT_DIR"

if [[ -s "$CERT_DIR/fullchain.pem" || -s "$CERT_DIR/privkey.pem" ]]; then
  echo "证书已存在，为避免覆盖私钥而停止：$CERT_DIR"
  exit 1
fi

openssl req -x509 -newkey rsa:3072 -sha256 -days 365 -nodes \
  -keyout "$CERT_DIR/privkey.pem" \
  -out "$CERT_DIR/fullchain.pem" \
  -subj "/CN=localhost/O=FairReach Local Development" \
  -addext "subjectAltName=DNS:localhost,IP:127.0.0.1,IP:0:0:0:0:0:0:0:1" \
  -addext "basicConstraints=critical,CA:TRUE" \
  -addext "keyUsage=critical,digitalSignature,keyEncipherment,keyCertSign" \
  -addext "extendedKeyUsage=serverAuth"
chmod 600 "$CERT_DIR/privkey.pem"
chmod 644 "$CERT_DIR/fullchain.pem"

echo "本地自签名证书已生成：$CERT_DIR"
echo "该证书仅用于开发测试；生产环境请替换为域名对应的受信任证书。"
