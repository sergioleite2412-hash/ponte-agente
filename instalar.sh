#!/bin/bash
# Instala a Ponte Agente neste Mac, só para este utilizador. Não pede senha de administrador.
#   curl -fsSL https://ENDEREÇO/instalar.sh | bash -s https://ENDEREÇO
# O que faz: descarrega a Ponte e o programa do túnel (Cloudflare), confirma que o túnel é o original
# e cria a app "Ponte Agente" na tua pasta Aplicações. Para remover tudo: ver "Remover" no README.

TUNEL_VERSAO="2026.12.2"
TUNEL_ARM="9a01239dc2fbdb1af4b7ea7230db612069ae2e6a2ca4466ee70e18b04b7156e3"
TUNEL_INTEL="f64432dc7b116f78f70853900cc2bb2fd8bc2d9b38acd704b23dcdce2cacfa97"
PY_VERSAO="3.13.18"
PY_DATA="20261215"
PY_ARM="d48c41b0e03bb060c3a87e18b00e4b1947671fb0286fa6c9066e1637f40c82c8"
PY_INTEL="f42a1c210e73a27dcbecb5bafc0ef6733b5d9f2606c73fc714ecef3e3428cfc0"

parar() { echo; echo "Não foi instalada: $1" >&2; exit 1; }

baixar() {  # endereço, destino, soma esperada (opcional)
  # Sem --retry: com ele, o curl do macOS devolve "correu bem" mesmo quando falha.
  local vez
  for vez in 1 2 3; do
    curl -fsSL --proto '=https,http' --connect-timeout 15 "$1" -o "$2" && [ -s "$2" ] && break
    rm -f "$2"
    [ "$vez" = 3 ] || sleep 1
  done
  [ -s "$2" ] || parar "não consegui descarregar $1"
  if [ -n "${3:-}" ]; then
    [ "$(shasum -a 256 "$2" | cut -d' ' -f1)" = "$3" ] || parar "o ficheiro $(basename "$1") não é o original. Nada foi mudado."
  fi
}

# Tudo dentro de uma função: se a descarga deste ficheiro ficar a meio, nada corre.
principal() {
  set -uo pipefail
  local base="${1:-}"; base="${base%/}"
  case "$base" in
    https://*|http://127.0.0.1:*) ;;
    *) parar "falta o endereço. Copia o comando inteiro da página." ;;
  esac
  [ "$(uname -s)" = "Darwin" ] || parar "por agora só funciona em Mac."
  [ "$(id -u)" != "0" ] || parar "corre sem sudo."

  local arq soma_tunel soma_py py_arq
  if [ "$(uname -m)" = "arm64" ]; then arq=arm64; py_arq=aarch64; soma_tunel=$TUNEL_ARM; soma_py=$PY_ARM
  else arq=amd64; py_arq=x86_64; soma_tunel=$TUNEL_INTEL; soma_py=$PY_INTEL; fi

  local dados="$HOME/Library/Application Support/PonteAgente"
  local destino="$dados/programa" apps="$HOME/Applications"
  TMP="$(mktemp -d)" || parar "não consegui criar uma pasta temporária."
  trap 'rm -rf "$TMP"' EXIT
  mkdir "$TMP/novo"

  echo "Ponte Agente"
  echo "  1/4 a descarregar a Ponte"
  local f
  for f in ponte.py ponte_web.py painel.html; do baixar "$base/$f" "$TMP/novo/$f"; done
  grep -q '^VERSAO = ' "$TMP/novo/ponte.py" || parar "o endereço não tem a Ponte."

  echo "  2/4 a descarregar o túnel (20 MB)"
  baixar "https://github.com/cloudflare/cloudflared/releases/download/$TUNEL_VERSAO/cloudflared-darwin-$arq.tgz" "$TMP/tunel.tgz" "$soma_tunel"
  tar -xzf "$TMP/tunel.tgz" -C "$TMP/novo" cloudflared || parar "o túnel veio estragado."
  chmod 755 "$TMP/novo/cloudflared"

  echo "  3/4 a preparar o Python"
  local python="/usr/bin/python3"
  # Sem as ferramentas da Apple, /usr/bin/python3 é só um atalho que abre uma janela de instalação.
  if ! xcode-select -p >/dev/null 2>&1 || ! "$python" -c 'import sys; sys.exit(sys.version_info < (3, 9))' >/dev/null 2>&1; then
    baixar "https://github.com/astral-sh/python-build-standalone/releases/download/$PY_DATA/cpython-$PY_VERSAO%2B$PY_DATA-$py_arq-apple-darwin-install_only_stripped.tar.gz" "$TMP/python.tgz" "$soma_py"
    tar -xzf "$TMP/python.tgz" -C "$TMP/novo" || parar "o Python veio estragado."
    python="$destino/python/bin/python3"
  fi

  echo "  4/4 a criar a app"
  if [ -f "$destino/ponte_web.py" ]; then "$python" "$destino/ponte_web.py" desligar >/dev/null 2>&1; fi
  mkdir -p "$dados" "$apps" && chmod 700 "$dados"
  rm -rf "$dados/programa.velho"
  [ -d "$destino" ] && mv "$destino" "$dados/programa.velho"
  mv "$TMP/novo" "$destino" || { [ -d "$dados/programa.velho" ] && mv "$dados/programa.velho" "$destino"; parar "não consegui escrever em $destino."; }
  rm -rf "$dados/programa.velho"

  cat > "$TMP/app.applescript" <<FIM
do shell script quoted form of "$python" & " -B " & quoted form of "$destino/ponte_web.py" & " >/dev/null 2>&1 &"
FIM
  rm -rf "$apps/Ponte Agente.app"
  osacompile -o "$apps/Ponte Agente.app" "$TMP/app.applescript" 2>/dev/null || parar "não consegui criar a app."

  echo
  echo "Pronto. A app \"Ponte Agente\" está em $apps."
  if [ -z "${PONTE_NAO_ABRIR:-}" ]; then
    echo "Vai abrir agora: escolhe a pasta de trabalho e segue os passos no browser."
    open "$apps/Ponte Agente.app"
  fi
}

principal "$@"
