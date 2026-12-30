#!/bin/zsh -f
# Corre todos os grupos de testes ao mesmo tempo (menos de 1 minuto). Só usa ficheiros falsos.
cd "${0:A:h}" || exit 1
R=$(mktemp -d /private/tmp/ponte-res-XXXXXX)
GRUPOS=(Barreira CasaInteira Terminal Ficheiros MacTodo Continuar Rato Servidor Colar Ligacao Origem Tunel Instalador)
for g in $GRUPOS; do
  f=testes.py; [[ $g == (Ligacao|Origem|Tunel|Instalador) ]] && f=testes_web.py
  ( /usr/bin/python3 $f $g > "$R/$g" 2>&1; echo $? > "$R/$g.codigo" ) &
done
wait
mau=0
for g in $GRUPOS; do
  if [[ "$(cat "$R/$g.codigo")" == 0 ]]; then
    echo "✓ $g: $(grep '^Ran' "$R/$g")"
  else
    echo "✗ $g"; tail -c 3500 "$R/$g"; mau=1
  fi
done
rm -r "$R"
exit $mau
