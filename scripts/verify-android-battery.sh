#!/usr/bin/env bash
set -euo pipefail

# Utilitário para validação de consumo de bateria em standby do MemCard Android.
# Uso:
#   ./scripts/verify-android-battery.sh --reset
#   ./scripts/verify-android-battery.sh --report

PKG="com.memcard.android"
TARGET_PCT="0.5"

usage() {
  echo "Uso: $0 [--reset | --report]"
  echo "  --reset   Zera as estatísticas de bateria (iniciar janela de 24h em standby)."
  echo "  --report  Coleta batterystats, wake-locks e verifica processos :memcard_shizuku órfãos."
}

if ! command -v adb >/dev/null 2>&1; then
  echo "ERRO: adb não encontrado no PATH."
  exit 1
fi

MODE="${1:---report}"

case "${MODE}" in
  --reset)
    adb shell dumpsys batterystats --reset
    echo "Estatísticas de bateria zeradas."
    echo "Deixe o aparelho desconectado em standby por ~24h sem jogar e execute:"
    echo "  $0 --report"
    ;;
  --report)
    echo "=== 1. Batterystats (${PKG}) ==="
    STATS="$(adb shell dumpsys batterystats --charged "${PKG}" 2>/dev/null || true)"
    if [[ -z "${STATS}" ]]; then
      echo "AVISO: Nenhum dado retornado por dumpsys batterystats para ${PKG}."
    else
      echo "${STATS}" | grep -E "Uid |Capacity:|Computed drain:|Screen off|Wake lock|CPU:|Sensor|Wifi|Mobile" | head -n 40 || true
    fi

    echo ""
    echo "=== 2. Wake-locks ativos (dumpsys power) ==="
    WAKELOCKS="$(adb shell dumpsys power 2>/dev/null | grep -i "memcard" || true)"
    if [[ -z "${WAKELOCKS}" ]]; then
      echo "OK: Nenhum wake-lock ativo retido pelo MemCard."
    else
      echo "ATENÇÃO: wake-locks encontrados:"
      echo "${WAKELOCKS}"
    fi

    echo ""
    echo "=== 3. Processos :memcard_shizuku ==="
    SHZ_PROCS="$(adb shell ps -A 2>/dev/null | grep "memcard_shizuku" || true)"
    SHZ_COUNT=0
    if [[ -n "${SHZ_PROCS}" ]]; then
      echo "${SHZ_PROCS}"
      SHZ_COUNT="$(echo "${SHZ_PROCS}" | wc -l | tr -d ' ')"
    else
      echo "Nenhum processo :memcard_shizuku ativo."
    fi

    echo ""
    echo "=== Veredito ==="
    if [[ "${SHZ_COUNT}" -gt 1 ]]; then
      echo "FALHA: Detectados ${SHZ_COUNT} processos :memcard_shizuku (possível órfão)."
      exit 1
    fi
    echo "Meta de consumo em standby: < ${TARGET_PCT}% / 24h (confirme o valor de 'Uid' em mAh vs 'Capacity' acima)."
    ;;
  -h|--help)
    usage
    ;;
  *)
    usage
    exit 2
    ;;
esac
