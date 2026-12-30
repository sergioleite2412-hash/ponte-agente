#!/usr/bin/env python3
"""A Ponte faz o mesmo que o Claude Code? Corre as mesmas tarefas das duas maneiras e compara.

  igualdade.py                 mede a Ponte desta pasta
  igualdade.py OUTRA/ponte.py  mede outra versão, para comparar

De um lado, o comando corre direto na shell, como no Claude Code. Do outro, passa pela Ponte em modo "Mac todo".
Os números (30 000 caracteres, 2000 linhas, 2 minutos) são os da documentação do Claude Code:
https://code.claude.com/docs/en/tools-reference
Só mexe em ficheiros falsos, numa casa falsa apagada no fim. Não mede a inteligência do chat: isso é do modelo.
"""
import importlib.util
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import zlib
from concurrent.futures import ThreadPoolExecutor

sys.dont_write_bytecode = True
AQUI = os.path.dirname(os.path.realpath(__file__))

# O mesmo comando, dos dois lados. A saída e o código têm de ser iguais.
COMANDOS = [
    ("Saída, erros e código de saída", "echo olá; echo mau >&2; exit 3", "ler"),
    ("Texto comprido dentro do comando (heredoc)", "cat <<'FIM'\nlinha \"1\" $HOME\n  linha 2 ção\nFIM", "ler"),
    ("Escrever um ficheiro com heredoc", "cat > nota.txt <<'FIM'\num\ndois\nFIM\ncat nota.txt", "projeto"),
    ("Texto direto para um programa (<<<)", "tr a-z A-Z <<< abc", "ler"),
    ("Comparar dois comandos (diff <() <())", "diff <(printf 'a\\nb\\n') <(printf 'a\\nc\\n')", "ler"),
    ("Ficheiro temporário da shell (=())", "cat =(echo dentro)", "ler"),
    ("mktemp", "f=$(mktemp) && echo ok > $f && cat $f", "projeto"),
    ("Guardar uma coisa em /tmp", "f=/tmp/ponte-igualdade-$$; echo ok > $f; cat $f; /bin/unlink $f", "projeto"),
    ("Python escrito na hora", "python3 - <<'FIM'\nimport json\nprint(json.dumps({'a': [1, 2]}), 'ação')\nFIM", "ler"),
    ("git: criar, gravar e ver", "mkdir -p repo && cd repo && git init -q . && echo x > a && git add a && git -c user.name=a -c user.email=a@b.c "
                                 "commit -q -m primeiro && git log --format=%s && cd ..", "projeto"),
    ("Ver os programas a correr (ps)", "ps -p $$ -o comm= | grep -c zsh", None),
    ("pip da Apple, sem queixas", "pip3 --version", None),
    ("Criar um ambiente de Python (venv)", "python3 -m venv amb && amb/bin/python -c 'print(1 + 1)'", "projeto"),
    ("Escrever sem dizer o nível de acesso", "echo ola > nota.txt; cat nota.txt", None),
    ("Saída de 28 000 caracteres, inteira", "seq 1 6000", "ler"),
]
DEMORADO = ("Um comando de 50 segundos, de uma vez", "sleep 50; echo FIM-DOS-50", "ler")


def pdf(paginas):
    """Um PDF pequeno e válido, com uma linha de texto por página."""
    objs = ["<< /Type /Catalog /Pages 2 0 R >>",
            "<< /Type /Pages /Count %d /Kids [%s] >>" % (len(paginas), " ".join("%d 0 R" % (4 + 2 * i) for i in range(len(paginas)))),
            "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    for i, t in enumerate(paginas):
        s = zlib.compress(("BT /F1 24 Tf 72 700 Td (%s) Tj ET" % t if t else "0 0 1 rg 100 100 300 300 re f").encode()).decode("latin-1")
        objs += ["<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents %d 0 R /Resources << /Font << /F1 3 0 R >> >> >>" % (5 + 2 * i),
                 "<< /Length %d /Filter /FlateDecode >>\nstream\n%s\nendstream" % (len(s), s)]
    b, onde = b"%PDF-1.4\n", []
    for n, o in enumerate(objs, 1):
        onde.append(len(b))
        b += ("%d 0 obj\n%s\nendobj\n" % (n, o)).encode("latin-1")
    x = len(b)
    b += ("xref\n0 %d\n0000000000 65535 f \n" % (len(objs) + 1) + "".join("%010d 00000 n \n" % o for o in onde)).encode()
    return b + ("trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objs) + 1, x)).encode()


def caderno():
    """Um Jupyter notebook com código, resultado e uma imagem grande que só atrapalha."""
    return json.dumps({"nbformat": 4, "nbformat_minor": 5, "metadata": {}, "cells": [
        {"cell_type": "markdown", "metadata": {}, "source": ["# Vendas\n", "do mês"]},
        {"cell_type": "code", "metadata": {}, "execution_count": 1, "source": ["total = 40 + 2\n", "print(total)"],
         "outputs": [{"output_type": "stream", "name": "stdout", "text": ["42\n"]},
                     {"output_type": "display_data", "metadata": {}, "data": {"image/png": "A" * 60000, "text/plain": ["<Figura>"]}}]}]})


class Medida:
    def __init__(self, caminho):
        spec = importlib.util.spec_from_file_location("ponte", caminho)
        self.P = P = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(P)
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="igualdade-", dir="/private/tmp"))
        self.casa = casa = self.base + "/casa"
        self.proj = casa + "/Projetos/loja"
        for d in (self.proj + "/sub", casa + "/.ssh", casa + "/.claude/skills/registar", casa + "/.claude/projects/-a/memory"):
            os.makedirs(d)
        for c, t in {self.proj + "/CLAUDE.md": "Regra da loja: os preços levam IVA-23.\n", self.proj + "/sub/a.py": "print('a')\n",
                     casa + "/.ssh/config": "Host servidor-casa sv\n  HostName 10.0.0.9\n  IdentityFile ~/.ssh/segredo\nHost *\n  User x\n",
                     casa + "/.claude/CLAUDE.md": "Regra geral: responder em português.\n",
                     casa + "/.claude/skills/registar/SKILL.md": "---\nname: registar\ndescription: Regista o trabalho.\n---\n",
                     casa + "/.claude/projects/-a/memory/projetor.md": "---\nname: projetor\ndescription: Projetor do mousepad\n---\n\n0 W é cabo solto.\n",
                     self.proj + "/grande.txt": "".join("linha numero %04d\n" % n for n in range(1, 2001)), self.proj + "/dados.ipynb": caderno()}.items():
            with open(c, "w", encoding="utf-8") as f:
                f.write(t)
        with open(self.proj + "/fatura.pdf", "wb") as f:
            f.write(pdf(["Fatura 2026-77", "Total 145 euros"]))
        with open(self.proj + "/digitalizado.pdf", "wb") as f:
            f.write(pdf([""]))
        P.CASA, P.DADOS, P.CACHE = casa, casa + "/Library/Application Support/PonteAgente", casa + "/Library/Caches/PonteAgente"
        P.perguntar = lambda *a, **k: "Autorizar"
        self.p = P.Ponte([], total=True)
        if hasattr(self.p, "limite"):
            self.p.limite = 220  # o do chat no browser
        self.p.chamar("comecar", {"pedido": "Medir"})
        self.p.pasta = self.proj

    def fechar(self):
        self.p.fechar()
        shutil.rmtree(self.base, ignore_errors=True)

    def direto(self, comando):
        r = subprocess.run(["/bin/zsh", "-f", "-c", comando], cwd=self.proj, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                           env={"HOME": self.casa, "PATH": self.p.path, "LANG": "en_US.UTF-8", "GIT_CONFIG_NOSYSTEM": "1"})
        return r.stdout.decode("utf-8", "replace").strip("\n"), r.returncode

    def chama(self, nome, **a):
        try:
            r = self.p.chamar(nome, a)
        except self.P.Erro as e:
            return "ERRO: %s" % e
        return r if isinstance(r, str) else "\n".join(x.get("text", "[imagem %s]" % x.get("mimeType")) for x in r)

    def comando(self, comando, acesso, juntos=False):
        with ThreadPoolExecutor(1) as fio:  # juntos: os dois lados ao mesmo tempo, para os que demoram e não escrevem nada
            f = fio.submit(self.direto, comando)
            if not juntos:
                f.result()
            return self.compara(comando, acesso, f)

    def compara(self, comando, acesso, direto):
        for resto in ("nota.txt", "repo"):  # o lado direto não pode deixar nada feito para o outro
            c = os.path.join(self.proj, resto)
            shutil.rmtree(c, ignore_errors=True) if os.path.isdir(c) else os.path.exists(c) and os.unlink(c)
        self.p.pasta = self.proj
        r = self.chama("terminal", comando=comando, espera=120, **({"acesso": acesso} if acesso else {}))
        saida = r.split("]\n", 1)[-1].split("\n\n[")[0]
        certo, codigo = direto.result()
        if saida == certo and "código de saída %d " % codigo in r:
            return True, ""
        return False, "AINDA A CORRER, obriga a mais chamadas" if "AINDA A CORRER" in r else "cortou a saída" if "cortados" in r else " ".join(saida.split())[:110]

    def ficheiro(self, nome, *tem, **a):
        r = self.chama("ficheiro_ler", caminho=self.proj + "/" + nome, **a)
        falta = [t for t in tem if t not in r]
        return not falta, "" if not falta else r.split("\n")[0][:110]

    def tarefas(self):
        for nome, comando, acesso in COMANDOS:
            yield nome, lambda c=comando, a=acesso: self.comando(c, a)
        yield "Ler um ficheiro de 2000 linhas", lambda: self.ficheiro("grande.txt", "linha numero 0001", "linha numero 2000")
        yield "Procurar e não encontrar não é um erro", self.nada_encontrado
        yield "Procurar dentro de uma saída enorme", self.saida_enorme
        yield "Saber que acabou o que ficou em segundo plano", self.segundo_plano
        yield "Ler um PDF", lambda: self.ficheiro("fatura.pdf", "Fatura 2026-77", "Total 145 euros")
        yield "Ver um PDF digitalizado, sem texto", lambda: self.ficheiro("digitalizado.pdf", "[imagem image/")
        yield "Ler um notebook (Jupyter)", lambda: self.ficheiro("dados.ipynb", "total = 40 + 2\nprint(total)", "42", "# Vendas\ndo mês")
        yield "Editar um ficheiro", self.editar
        yield "Regras gerais do dono (~/.claude/CLAUDE.md)", lambda: self.contexto("responder em português")
        yield "Regras do projeto, ao entrar na pasta", self.regras_do_projeto
        yield "Memórias que têm a ver com o pedido", lambda: self.contexto("0 W é cabo solto")
        yield "Receitas (skills) do dono", lambda: self.contexto("- registar: Regista o trabalho.")
        yield "Saber que máquinas há por ssh, sem adivinhar", lambda: self.contexto("servidor-casa")
        yield "\"Tenta de novo\" é a mesma conversa", self.mesma_conversa
        yield "A segunda mensagem não volta a gastar tudo", self.segunda_mensagem

    def editar(self):
        self.chama("ficheiro_editar", caminho=self.proj + "/sub/a.py", antigo="'a'", novo="'b'")
        with open(self.proj + "/sub/a.py") as f:
            return f.read() == "print('b')\n", ""

    def nada_encontrado(self):
        r = self.chama("terminal", comando="grep nao-existe grande.txt", acesso="ler")
        return "(ERRO)" not in r, "" if "(ERRO)" not in r else "diz ERRO"

    def saida_enorme(self):
        """O Claude Code guarda num ficheiro o que não cabe, e procura lá."""
        r = self.chama("terminal", comando="seq 1 90000 | sed 's/$/-x/'", acesso="ler")
        f = re.search(r"/private/tmp/\S+\.txt", r)
        ok = bool(f) and "45678-x" in self.chama("terminal", comando="grep -n '^45678-' %s" % f.group(0), acesso="ler")
        return ok, "" if ok else "o meio da saída perde-se"

    def segundo_plano(self):
        self.chama("terminal", comando="sleep 3; echo ACABEI", acesso="ler", espera=1)
        time.sleep(2)
        r = self.chama("pasta_listar")
        return "em segundo plano" in r, "" if "em segundo plano" in r else "só se for perguntar"

    def contexto(self, texto):
        r = self.chama("comecar", pedido="Tente ligar o projetor do mousepad")
        return texto in r, "" if texto in r else "não vem"

    def regras_do_projeto(self):
        self.chama("comecar", pedido="Vê a loja")
        r = self.chama("terminal", comando="cd %s && ls" % self.proj)
        return "IVA-23" in r, "" if "IVA-23" in r else "o chat não as recebe"

    def segue(self, pedido):
        """A segunda mensagem de uma conversa, como o chat a manda em cada versão."""
        a = {"pedido": pedido}
        if "trabalho" in self.P.FERRAMENTAS["comecar"]["props"]:
            a["trabalho"] = self.p.trab["id"]
        return self.chama("comecar", **a)

    def mesma_conversa(self):
        self.chama("comecar", pedido="Liga o projetor do mousepad")
        self.chama("terminal", comando="echo tentei")
        self.segue("tenta de novo")
        self.chama("terminal", comando="echo outra-vez")
        c = self.p.cadernos.todos()[0]
        t = self.P.texto_do_caderno(c)
        ok = all(x in t for x in ("Liga o projetor do mousepad", "tenta de novo", "echo tentei", "echo outra-vez"))
        return ok, "" if ok else "perde de que se estava a falar"

    def segunda_mensagem(self):
        primeira = len(self.chama("comecar", pedido="Liga o projetor do mousepad"))
        self.chama("terminal", comando="echo x")
        segunda = len(self.segue("e agora desliga"))
        return segunda < primeira / 2, "repete %d caracteres" % segunda if segunda >= primeira / 2 else ""


def correr(caminho, tarefas):
    """Cada grupo tem a sua casa falsa e a sua Ponte."""
    m, r = Medida(caminho), []
    try:
        for nome, f in tarefas(m):
            try:
                ok, nota = f()
            except Exception as e:
                ok, nota = False, "%s: %s" % (type(e).__name__, str(e)[:100])
            r.append((nome, bool(ok), nota))
        return m.P.VERSAO, r
    finally:
        m.fechar()


def medir(caminho):
    nome, comando, acesso = DEMORADO
    with ThreadPoolExecutor(1) as fio:
        longo = fio.submit(correr, caminho, lambda m: [(nome, lambda: m.comando(comando, acesso, juntos=True))])
        versao, r = correr(caminho, Medida.tarefas)
        return versao, r[:len(COMANDOS)] + longo.result()[1] + r[len(COMANDOS):]


def main():
    caminho = os.path.realpath(sys.argv[1]) if len(sys.argv) > 1 else os.path.join(AQUI, "ponte.py")
    versao, r = medir(caminho)
    for nome, ok, nota in r:
        print("%s %s%s" % ("✓" if ok else "✗", nome, " — " + re.sub(r"\s+", " ", nota) if nota else ""))
    certas = sum(ok for _, ok, _ in r)
    print("Ponte %s: %d de %d iguais ao Claude Code" % (versao, certas, len(r)))
    sys.exit(certas != len(r))


if __name__ == "__main__":
    main()
