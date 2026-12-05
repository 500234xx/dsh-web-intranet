#!/usr/bin/env bash
# 渝电小信（dsh-web-intranet）内网一键自签根证书（Root CA）与多 SAN 服务端 TLS 证书生成脚本
# 读取 deploy/.env 中的 DSH_PUBLIC_ORIGIN / DSH_TRUSTED_HOSTS，使用 openssl 生成：
#   - yudian-xiaoxin-root-ca.crt / yudian-xiaoxin-root-ca.key（20 年有效期，供 /api/public/root-ca.crt 下载导入受信任根）
#   - server.crt / server.key（10 年有效期，完整包含 IP: 与 DNS: subjectAltName）

set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
DEPLOY_DIR="$(cd "${SCRIPT_DIR}/.." && pwd)"
ENV_FILE="${DSH_ENV_FILE:-${DEPLOY_DIR}/.env}"
OUT_DIR="${DSH_TLS_OUT_DIR:-${SCRIPT_DIR}/certs}"
FORCE_REGEN="${DSH_TLS_FORCE:-0}"

if [[ -f "${ENV_FILE}" ]]; then
  while IFS= read -r raw_line || [[ -n "${raw_line}" ]]; do
    line="${raw_line%%#*}"
    line="$(printf '%s' "${line}" | sed -e 's/^[[:space:]]*//' -e 's/[[:space:]]*$//')"
    [[ -z "${line}" || "${line}" != *=* ]] && continue
    key="${line%%=*}"
    val="${line#*=}"
    val="${val%\"}"
    val="${val#\"}"
    val="${val%\'}"
    val="${val#\'}"
    case "${key}" in
      DSH_PUBLIC_ORIGIN|DSH_TRUSTED_HOSTS|DSH_PRODUCT_NAME)
        if [[ -z "${!key:-}" ]]; then
          export "${key}=${val}"
        fi
        ;;
    esac
  done < "${ENV_FILE}"
fi

PUBLIC_ORIGIN="${DSH_PUBLIC_ORIGIN:-https://127.0.0.1:31081}"
TRUSTED_HOSTS="${DSH_TRUSTED_HOSTS:-}"
PRODUCT_NAME="${DSH_PRODUCT_NAME:-渝电小信}"

mkdir -p "${OUT_DIR}"
chmod 755 "${OUT_DIR}"

# 提取主机名或 IP 并去重归类为 IP / DNS SAN
extract_host() {
  local raw="$1"
  raw="${raw#http://}"
  raw="${raw#https://}"
  raw="${raw%%/*}"
  if [[ "${raw}" == \[*\]* ]]; then
    raw="${raw#\[}"
    raw="${raw%%\]*}"
  else
    raw="${raw%%:*}"
  fi
  printf '%s' "${raw}" | tr -d '[:space:]'
}

is_ipv4() {
  [[ "$1" =~ ^([0-9]{1,3}\.){3}[0-9]{1,3}$ ]]
}

is_ipv6() {
  [[ "$1" == *:* ]]
}

declare -a IP_SANS=("127.0.0.1")
declare -a DNS_SANS=("localhost" "hub" "platform")

add_host_san() {
  local h
  h="$(extract_host "$1")"
  [[ -z "${h}" ]] && return 0
  local item
  if is_ipv4 "${h}" || is_ipv6 "${h}"; then
    for item in "${IP_SANS[@]}"; do
      [[ "${item}" == "${h}" ]] && return 0
    done
    IP_SANS+=("${h}")
  else
    for item in "${DNS_SANS[@]}"; do
      [[ "${item}" == "${h}" ]] && return 0
    done
    DNS_SANS+=("${h}")
  fi
}

add_host_san "${PUBLIC_ORIGIN}"
if [[ -n "${TRUSTED_HOSTS}" ]]; then
  IFS=',' read -ra EXTRA_ARR <<< "${TRUSTED_HOSTS}"
  for entry in "${EXTRA_ARR[@]}"; do
    add_host_san "${entry}"
  done
fi

PRIMARY_CN="$(extract_host "${PUBLIC_ORIGIN}")"
[[ -z "${PRIMARY_CN}" ]] && PRIMARY_CN="127.0.0.1"

CA_KEY="${OUT_DIR}/yudian-xiaoxin-root-ca.key"
CA_CRT="${OUT_DIR}/yudian-xiaoxin-root-ca.crt"
SRV_KEY="${OUT_DIR}/server.key"
SRV_CSR="${OUT_DIR}/server.csr"
SRV_CRT="${OUT_DIR}/server.crt"

if [[ "${FORCE_REGEN}" == "1" || ! -s "${CA_CRT}" || ! -s "${CA_KEY}" ]]; then
  openssl genrsa -out "${CA_KEY}" 4096 2>/dev/null
  chmod 600 "${CA_KEY}"
  TMP_CA_CNF="$(mktemp)"
  cat > "${TMP_CA_CNF}" <<EOF
[req]
distinguished_name = req_dn
x509_extensions = v3_ca
prompt = no

[req_dn]
C = CN
ST = Chongqing
L = Chongqing
O = SGCC Chongqing Intranet
OU = DSH Platform
CN = Yudian Xiaoxin Intranet Root CA

[v3_ca]
subjectKeyIdentifier = hash
authorityKeyIdentifier = keyid:always,issuer
basicConstraints = critical, CA:true
keyUsage = critical, digitalSignature, cRLSign, keyCertSign
EOF
  openssl req -x509 -new -nodes -key "${CA_KEY}" -sha256 -days 7300 \
    -config "${TMP_CA_CNF}" -out "${CA_CRT}"
  rm -f "${TMP_CA_CNF}"
  chmod 644 "${CA_CRT}"
fi

TMP_EXT_CNF="$(mktemp)"
{
  cat <<EOF
[req]
default_bits = 2048
prompt = no
default_md = sha256
distinguished_name = dn
req_extensions = req_ext

[dn]
C = CN
ST = Chongqing
L = Chongqing
O = SGCC Chongqing Intranet
OU = Yudian Xiaoxin Portal
CN = ${PRIMARY_CN}

[req_ext]
subjectAltName = @alt_names
basicConstraints = CA:FALSE
keyUsage = critical, digitalSignature, keyEncipherment
extendedKeyUsage = serverAuth

[alt_names]
EOF
  idx=1
  for ip in "${IP_SANS[@]}"; do
    echo "IP.${idx} = ${ip}"
    idx=$((idx + 1))
  done
  idx=1
  for dns in "${DNS_SANS[@]}"; do
    echo "DNS.${idx} = ${dns}"
    idx=$((idx + 1))
  done
} > "${TMP_EXT_CNF}"

openssl genrsa -out "${SRV_KEY}" 2048 2>/dev/null
chmod 600 "${SRV_KEY}"
openssl req -new -key "${SRV_KEY}" -out "${SRV_CSR}" -config "${TMP_EXT_CNF}"
openssl x509 -req -in "${SRV_CSR}" -CA "${CA_CRT}" -CAkey "${CA_KEY}" -CAcreateserial \
  -out "${SRV_CRT}" -days 3650 -sha256 -extensions req_ext -extfile "${TMP_EXT_CNF}" 2>/dev/null
rm -f "${SRV_CSR}" "${TMP_EXT_CNF}" "${OUT_DIR}/yudian-xiaoxin-root-ca.srl"
chmod 644 "${SRV_CRT}"

echo "[tls] ${PRODUCT_NAME} 内网自签 TLS 证书生成完毕："
echo "  Root CA : ${CA_CRT}"
echo "  Server  : ${SRV_CRT} (CN=${PRIMARY_CN}, IP_SAN=${IP_SANS[*]}, DNS_SAN=${DNS_SANS[*]})"
echo "  Key     : ${SRV_KEY}"
