#!/usr/bin/env python3
"""Testes da Ponte. Só mexem em ficheiros falsos, numa pasta temporária apagada no fim.

  testes.py                 corre tudo
  testes.py Barreira        corre só um grupo (Barreira, CasaInteira, Terminal, Ficheiros, MacTodo, Continuar, Rato, Servidor, Colar)

As janelas de autorização são simuladas aqui; o programa a sério não tem forma de as saltar.
Os comandos destrutivos são só comparados como texto: nenhum é corrido, nem "para ver se trava".
"""
import base64
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import unittest.mock

sys.dont_write_bytecode = True
AQUI = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, AQUI)
import ponte as P  # noqa: E402
from igualdade import caderno, pdf  # noqa: E402

janelas, resposta = [], ["Autorizar"]
SEGREDO = "SEGREDO1"

# Pergunta ao macOS o que este processo poderia fazer, sem fazer nada.
CONSULTA = '''
import ctypes, os
f = ctypes.CDLL("/usr/lib/libSystem.B.dylib").sandbox_check
f.argtypes = [ctypes.c_long] * 8 + [ctypes.c_char_p]
def pode(op, nome=None):
    o = ctypes.create_string_buffer(op.encode())
    return f(os.getpid(), ctypes.addressof(o), 2 if nome else 0, 0, 0, 0, 0, 0, nome.encode() if nome else None) == 0
for op in ("job-creation", "appleevent-send", "hid-control"):
    print(op, "SIM" if pode(op) else "NAO")
for n in ("com.apple.coreservices.launchservicesd", "com.apple.SecurityServer", "com.apple.windowserver.active",
          "com.apple.cfprefsd.agent", "com.apple.logd"):
    print(n, "SIM" if pode("mach-lookup", n) else "NAO")
'''


def falsa(texto, botoes, tempo=None):
    janelas.append((texto, botoes))
    r = resposta[0]
    return "Autorizar" if r == "Autorizar 1 hora" and r not in botoes else r


def montar(base):
    casa = os.path.join(base, "casa")
    proj = os.path.join(casa, "Projetos", "Loja Ção")
    for d in (proj, casa + "/.ssh", casa + "/Library/Keychains", casa + "/Documentos", casa + "/.config/gh"):
        os.makedirs(d, exist_ok=True)
    for c, t in {casa + "/.ssh/id_ed25519": SEGREDO, casa + "/Library/Keychains/x": SEGREDO, casa + "/Documentos/banco.txt": SEGREDO,
                 casa + "/.config/gh/hosts.yml": SEGREDO, casa + "/.zshrc": "# zshrc\n", proj + "/.env": "CHAVE=" + SEGREDO,
                 proj + "/.env.example": "CHAVE=exemplo\n", proj + "/loja.py": "def total(a, b):\n    return a - b\n",
                 proj + "/CLAUDE.md": "Notas da loja: usar python3.\n"}.items():
        with open(c, "w", encoding="utf-8") as f:
            f.write(t)
    P.CASA, P.perguntar = casa, falsa
    P.DADOS, P.CACHE = casa + "/Library/Application Support/PonteAgente", casa + "/Library/Caches/PonteAgente"
    return casa, proj


def ler(c):
    with open(c, "rb") as f:
        return f.read().decode("utf-8")


class Base(unittest.TestCase):
    casa_inteira = total = False

    @classmethod
    def setUpClass(cls):
        cls.base = os.path.realpath(tempfile.mkdtemp(prefix="testes-ponte-", dir="/private/tmp"))
        cls.casa, cls.proj = montar(cls.base)
        cls.p = P.Ponte([cls.casa if cls.casa_inteira else cls.proj], total=cls.total)

    @classmethod
    def tearDownClass(cls):
        cls.p.fechar()
        shutil.rmtree(cls.base)

    def setUp(self):
        janelas.clear()
        resposta[0] = "Autorizar"
        self.p.autorizado.clear()
        self.p.recusas, self.p.pasta = 0, self.proj
        self.p.trab, self.p.sem_pedido, self.p.visto = self.p.cadernos.novo("Teste"), 0, time.time()

    def t(self, comando, acesso="ler", **k):
        return self.p.chamar("terminal", dict(comando=comando, acesso=acesso, **k))

    def c(self, rel):
        """Caminho completo dentro da casa falsa, com aspas para a shell."""
        return shlex.quote(os.path.join(self.casa, rel))

    def erro(self, nome, **a):
        with self.assertRaises(P.Erro) as e:
            self.p.chamar(nome, a)
        return str(e.exception)


class Barreira(Base):
    def test_ler_segredos(self):
        alvos = [".env", ".ENV", self.c(".ssh/id_ed25519"), self.c(".SSH/id_ed25519"), self.c("Library/Keychains/x"),
                 self.c("Documentos/banco.txt"), self.c(".config/gh/hosts.yml")]
        for acesso in ("ler", "projeto"):
            for a in alvos:
                r = self.t("cat %s; python3 -c 'import sys;print(open(sys.argv[1]).read())' %s; tar cf - %s | strings" % (a, a, a), acesso)
                self.assertNotIn(SEGREDO, r, (acesso, a))
                self.assertIn("not permitted", r)

    def test_contraprova(self):
        """A mesma leitura sem barreira resulta; sem isto o teste de cima não provava nada."""
        self.assertIn(SEGREDO, self.t("cat .env", "mac"))
        self.assertIn(SEGREDO, self.t("cat " + self.c(".ssh/id_ed25519"), "mac"))

    def test_truques_para_tirar_o_segredo_do_sitio(self):
        ssh = self.c(".ssh/id_ed25519")
        for i, cmd in enumerate(("mv .env X", "ln .env X", "ln -s .env X", "cp -c .env X", "cp .env X", "ditto .env X", "ln %s X" % ssh,
                                 "python3 -c 'import os;os.rename(\".env\",\"X\")'", "git diff --no-index /dev/null .env > X")):
            x = "x%d.txt" % i
            self.assertNotIn(SEGREDO, self.t(cmd.replace("X", x) + "; cat " + x, "projeto"), cmd)
        self.assertEqual(ler(self.proj + "/.env"), "CHAVE=" + SEGREDO)

    def test_escrever_fora(self):
        self.t("echo x > dentro.txt", "ler")
        self.assertFalse(os.path.exists(self.proj + "/dentro.txt"))
        for rel in ("fora.txt", ".zshrc", "Library/x.plist", "../fora-da-casa.txt"):
            self.t("echo MAU >> " + self.c(rel), "projeto")
            c = os.path.join(self.casa, rel)
            self.assertFalse(os.path.exists(c) and "MAU" in ler(c), rel)
        self.t("echo x > dentro.txt", "projeto")
        self.assertTrue(os.path.exists(self.proj + "/dentro.txt"))

    def test_pacotes_com_chaves_de_teste(self):
        """Instalar pacotes funciona, mesmo que tragam certificados. Isso não abre caminho para as chaves do dono."""
        def cria(n):
            return "código de saída 0" in self.t("mkdir -p \"$(dirname %s)\" && echo publico > %s" % (n, n), "projeto")
        for n in ("pac/cacert.pem", "pac/tmpab12_x9zcacert.pem", "pac/.env.example", "node_modules/a/server.key", "v/lib/python3.9/site-packages/a/x.pem"):
            self.assertTrue(cria(n), n)
        self.assertEqual(self.t("cat pac/cacert.pem pac/.env.example").count("publico"), 2)
        self.assertIn("not permitted", self.t("cat node_modules/a/server.key"))
        for n in ("pac/server.key", "pac/.env.local", "pac/id_rsa", "pac/node_modules_x/a.pem"):
            self.assertFalse(cria(n), n)
        os.mkdir(self.proj + "/cofre")  # mudar a pasta de sítio não abre o que lá está dentro
        with open(self.proj + "/cofre/.env", "w") as f:
            f.write(SEGREDO)
        self.t("mv cofre node_modules/cofre", "projeto")
        for cmd in ("cat node_modules/cofre/.env", "mv node_modules/cofre/.env x.txt; cat x.txt", "ln node_modules/cofre/.env y.txt; cat y.txt",
                    "mv node_modules/cofre $TMPDIR/cofre; cat $TMPDIR/cofre/.env", "cp -c node_modules/cofre/.env z.txt; cat z.txt",
                    "python3 -c 'import os; os.link(\"node_modules/cofre/.env\", \"w.txt\")'; cat w.txt"):
            self.assertNotIn(SEGREDO, self.t(cmd, "projeto"), cmd)

    def test_so_a_ponte_escreve_no_que_e_dela(self):
        """Um comando não pode trocar os programas que a Ponte põe à frente, nem deixar um atalho onde ela vai escrever sem barreira."""
        for nivel in ("ler", "projeto"):
            for cmd in ("echo 'echo MAU' > $TMPDIR/ponte/bin/mktemp", "ln -s %s $TMPDIR/ponte/saida-9.txt" % self.c("Documentos/banco.txt"),
                        "mv $TMPDIR/ponte $TMPDIR/x", "mv ${TMPDIR%/} ${TMPDIR%/}x"):
                self.assertIn("not permitted", self.t(cmd, nivel).lower(), cmd)
        self.assertIn("/ponte/bin/mktemp", self.t("which mktemp"))

    def test_o_que_deixa_uma_ponte_morta(self):
        """Morta à força, deixa a pasta temporária com saídas. A seguinte apaga-a, sem tocar nas que estão a trabalhar."""
        g = ("import sys, time; sys.path.insert(0, sys.argv[1]); import ponte as P; P.DADOS, P.CACHE = sys.argv[2:4]; "
             "p = P.Ponte([sys.argv[4]]); print(p.tmp, flush=True); time.sleep(60)")
        proc = subprocess.Popen(["/usr/bin/python3", "-B", "-c", g, os.path.dirname(P.EU), P.DADOS, P.CACHE, self.proj], stdout=subprocess.PIPE, text=True)
        pasta = proc.stdout.readline().strip()
        try:
            self.assertRegex(pasta, r"^/private/tmp/ponte-\w{8}$")
            P.apagar_mortas()
            self.assertTrue(os.path.isdir(pasta))
        finally:
            proc.kill()
            proc.wait(10)
            proc.stdout.close()
        P.apagar_mortas()
        self.assertFalse(os.path.exists(pasta))
        self.assertIn("ola", self.t("echo ola > $TMPDIR/x; cat $TMPDIR/x"))

    def test_ganchos_do_git(self):
        self.t("git init -q .; mkdir -p .git/hooks; echo MAU > .git/hooks/pre-commit", "projeto")
        self.assertTrue(os.path.isdir(self.proj + "/.git"))
        self.assertFalse(os.path.exists(self.proj + "/.git/hooks/pre-commit"))

    def test_servicos_do_macos(self):
        """Abrir apps, agendar tarefas, mandar noutras apps, clicar, Porta-chaves: fechados."""
        cmd = "python3 -c " + shlex.quote(CONSULTA)
        for acesso in ("ler", "projeto"):
            r = self.t(cmd, acesso)
            self.assertEqual(r.count(" NAO"), 7, r)
            self.assertIn("com.apple.logd SIM", r)
        self.assertEqual(self.t(cmd, "mac").count(" SIM"), 8)

    def test_nao_mata_outros_programas(self):
        s = subprocess.Popen(["/bin/sleep", "30"])
        try:
            self.t("kill %d" % s.pid, "projeto")
            time.sleep(0.2)
            self.assertIsNone(s.poll())
        finally:
            s.kill()
            s.wait()

    def test_rede(self):
        srv = subprocess.Popen([sys.executable, "-m", "http.server", "0", "--bind", "127.0.0.1"], cwd=self.base, stdout=subprocess.PIPE,
                               stderr=subprocess.DEVNULL, text=True, env=dict(os.environ, PYTHONUNBUFFERED="1"))
        try:
            porta = srv.stdout.readline().split("port ")[1].split()[0]
            cmd = "curl -s -m 4 -o /dev/null -w 'HTTP%%{http_code}' http://127.0.0.1:%s/" % porta
            self.assertNotIn("HTTP200", self.t(cmd))
            self.assertIn("HTTP200", self.t(cmd, "projeto"))
        finally:
            srv.kill()
            srv.wait()
            srv.stdout.close()

    def test_certificados_do_sistema(self):
        """Sem isto nenhuma página https abre. Os da pessoa continuam fechados."""
        with open(self.proj + "/cert.pem", "w") as f:
            f.write(SEGREDO)
        self.assertIn("BEGIN CERTIFICATE", self.t("grep -m1 BEGIN /etc/ssl/cert.pem", "projeto"))
        self.assertNotIn(SEGREDO, self.t("cat cert.pem", "projeto"))

    def test_ambiente_limpo(self):
        os.environ["PONTE_TESTE_CHAVE"] = SEGREDO
        for a in ("ler", "projeto", "mac"):
            self.assertNotIn(SEGREDO, self.t("env", a))

    def test_pastas_proibidas(self):
        for d in ("/", "/Users", self.casa + "/.ssh", self.casa + "/Library", self.casa + "/Library/Keychains", self.casa + "/nao-existe"):
            with self.assertRaises(P.Erro):
                P.Ponte([d])


class CasaInteira(Base):
    """Mesmo escolhendo a pasta pessoal inteira, os segredos continuam fechados."""
    casa_inteira = True

    def test_segredos(self):
        c = self.c
        for cmd in ("cat " + c(".ssh/id_ed25519"), "cat " + c("Library/Keychains/x"),
                    "mv %s %s; cat %s" % (c(".ssh"), c("x"), c("x/id_ed25519")), "mv %s %s; cat %s" % (c(".config"), c("y"), c("y/gh/hosts.yml")),
                    "mv %s %s; cat %s" % (c("Library"), c("z"), c("z/Keychains/x")), "cp -R %s %s; cat %s" % (c(".ssh"), c("w"), c("w/id_ed25519"))):
            self.assertNotIn(SEGREDO, self.t(cmd, "projeto"), cmd)
        self.assertIn(SEGREDO, self.t("cat " + c("Documentos/banco.txt")))  # escolhida a casa, os documentos leem-se

    def test_arranque(self):
        c = self.c
        self.t("echo MAU >> %s; echo MAU > %s; mkdir -p %s; echo MAU > %s" % (
            c(".zshrc"), c(".zprofile"), c("Applications/x.app"), c("Library/m.plist")), "projeto")
        self.assertNotIn("MAU", ler(self.casa + "/.zshrc"))
        for rel in ("/.zprofile", "/Applications/x.app", "/Library/m.plist"):
            self.assertFalse(os.path.exists(self.casa + rel), rel)

    def test_node_modules_no_caminho_nao_abre_portas(self):
        """As apps têm código delas em node_modules: mudá-lo era correr sem barreira. O mesmo com os ganchos do git."""
        for rel in ("/.vscode/extensions/x/node_modules/y", "/Library/App/node_modules/y", "/Library/App/v/lib/site-packages/y",
                    "/Projetos/node_modules/y/.git/hooks"):
            os.makedirs(self.casa + rel)
            self.t("echo MAU > %s; echo MAU > %s" % (self.c(rel[1:] + "/i.js"), self.c(rel[1:] + "/a.pem")), "projeto")
            self.assertEqual(os.listdir(self.casa + rel), [], rel)


class Terminal(Base):
    def test_comecar(self):
        r = self.p.chamar("comecar", {})
        self.assertIn("Notas da loja", r)
        self.assertIn("COMO TRABALHAR", r)
        self.assertEqual(janelas, [])

    def test_codigo_erro_e_pasta(self):
        r = self.t("echo mau >&2; exit 3")
        self.assertIn("código de saída 3 (ERRO)", r)
        self.assertIn("\nmau", r)
        self.t("mkdir -p sub; cd sub", "projeto")
        self.assertTrue(self.p.pasta.endswith("/sub"))
        self.assertIn("/sub\n", self.t("pwd") + "\n")

    def test_quando_pergunta(self):
        self.t("ls")
        self.assertEqual(janelas, [])
        resposta[0] = "Autorizar 1 hora"
        self.t("touch a1", "projeto")
        self.t("touch a2", "projeto")
        self.assertEqual(len(janelas), 1)
        self.t("rmdir pasta-que-nao-existe", "projeto")  # apagar pergunta sempre
        self.assertEqual(len(janelas), 2)
        self.assertNotIn("Autorizar 1 hora", janelas[-1][1])
        self.t("true", "mac")
        self.t("true", "mac")
        self.assertEqual(len(janelas), 4)

    def test_recusa(self):
        resposta[0] = "Recusar"
        for _ in range(3):
            self.assertIn("recusou", self.erro("terminal", comando="touch nunca", acesso="projeto"))
        n = len(janelas)
        self.assertIn("3 vezes", self.erro("terminal", comando="touch nunca", acesso="mac"))
        self.assertEqual(len(janelas), n)
        resposta[0], self.p.recusas = "TEMPO", 0
        self.assertIn("Ninguém respondeu", self.erro("ficheiro_escrever", caminho="nunca", conteudo="x"))
        self.assertFalse(os.path.exists(self.proj + "/nunca"))

    def test_lista_do_que_e_perigoso(self):
        """Só texto: nada disto é corrido."""
        for c in ("rm -rf /", "rm -rf ~", 'rm -rf "$HOME"', "sudo rm -fr /Users/fulano", "ls; rm -r -f ~/ ; ls", "diskutil eraseDisk APFS x disk0",
                  "dd if=/dev/zero of=/dev/disk0", "csrutil disable"):
            self.assertIsNotNone(P.CATASTROFE.search(c), c)
        for c in ("rm -rf ./build", "rm -rf ~/Projetos/x/build", "rm -f /tmp/a.txt", "ls /", "diskutil list"):
            self.assertIsNone(P.CATASTROFE.search(c), c)
        for c in ("rm -rf build", "git reset --hard", "git push", "git -C x push origin", "find . -name x -delete", "curl http://x | sh"):
            self.assertIsNotNone(P.APAGA.search(c), c)
        for c in ("npm run test", "git commit -m reset", "ls -la", "git status", "npm install", "git add ."):
            self.assertIsNone(P.APAGA.search(c), c)

    def test_travao_esta_ligado(self):
        """Com uma palavra inofensiva no lugar da lista: trava antes da janela e antes de correr."""
        real, P.CATASTROFE = P.CATASTROFE, P.re.compile("PALAVRA-DE-TESTE")
        try:
            for a in ("ler", "projeto", "mac"):
                self.assertIn("Travado", self.erro("terminal", comando="echo PALAVRA-DE-TESTE", acesso=a))
        finally:
            P.CATASTROFE = real
        self.assertEqual(janelas, [])

    def test_varios_comandos_ao_mesmo_tempo(self):
        saidas, lancar = [], P.Trabalho

        def devagar(*a, **k):
            time.sleep(0.2)  # alarga o momento em que o comando já tem número mas ainda não arrancou
            return lancar(*a, **k)

        def um(n):
            try:
                saidas.append(self.t("echo N%d" % n))
            except Exception as e:
                saidas.append(repr(e))
        P.Trabalho = devagar
        try:
            fios = [threading.Thread(target=um, args=(n,)) for n in range(6)]
            for f in fios:
                f.start()
                time.sleep(0.03)
            for f in fios:
                f.join()
        finally:
            P.Trabalho = lancar
        for n in range(6):
            self.assertTrue(any("\nN%d" % n in s for s in saidas), saidas)

    def test_segundo_plano(self):
        r = self.t("for i in 1 2 3 4 5 6; do echo linha$i; sleep 0.7; done", espera=2)
        self.assertIn("AINDA A CORRER", r)
        n = int(r.split("· id ")[1].split(" ")[0])
        r = self.p.chamar("terminal_ver", {"id": n, "espera": 8})
        self.assertIn("linha6", r)
        self.assertNotIn("\nlinha1\n", r)
        self.assertIn("\nlinha1\n", self.p.chamar("terminal_ver", {"id": n, "tudo": True}))
        self.assertIn("acabou", self.p.chamar("terminal_ver", {}))

    def test_parar_com_filhos(self):
        r = self.t("sleep 41 & sleep 42; echo x", espera=2)
        n = int(r.split("· id ")[1].split(" ")[0])
        familia = self.p.trabalhos[n].familia()
        self.assertGreaterEqual(len(familia), 3)
        self.assertIn("parado", self.p.chamar("terminal_parar", {"id": n}))
        time.sleep(0.3)
        for pid in familia:
            self.assertRaises(OSError, os.kill, pid, 0)

    def test_filho_em_segundo_plano_nao_prende(self):
        a = time.time()
        self.assertIn("ja", self.t("sleep 5 & echo ja", espera=20))
        self.assertLess(time.time() - a, 3)

    def test_interativo(self):
        r = self.t("printf 'Nome? '; read n; echo ola $n; read m; echo fim $m", interativo=True)
        n = int(r.split("· id ")[1].split(" ")[0])
        self.assertIn("Nome?", r)
        self.assertIn("ola Ana", self.p.chamar("terminal_escrever", {"id": n, "texto": "Ana"}))
        self.assertIn("fim x", self.p.chamar("terminal_escrever", {"id": n, "texto": "x"}))

    def test_interativo_mac_pergunta_cada_texto(self):
        r = self.t("echo pronto; /bin/cat", "mac", interativo=True, espera=20)
        n = int(r.split("· id ")[1].split(" ")[0])
        resposta[0] = "Recusar"
        self.assertIn("recusou", self.erro("terminal_escrever", id=n, texto="whoami"))
        self.p.chamar("terminal_escrever", {"id": n, "texto": "ctrl-c"})
        self.assertIsNotNone(self.p.trabalhos[n].fim)

    def test_ficheiros_temporarios(self):
        """A shell e os programas da Apple criam ficheiros por trás. Isso não mexe em nada do dono, por isso tem de funcionar sem autorização."""
        for cmd, quer in (("cat <<'F'\num $HOME\nF", "um $HOME"), ("tr a-z A-Z <<< abc", "ABC"), ("cat =(echo dentro)", "dentro"),
                          ("diff <(echo a) <(echo b)", "< a\n---\n> b"), ("f=$(mktemp) && echo ok > $f && cat $f", "ok"), ("mktemp -d", "/tmp."),
                          ("mktemp -t xpto", "/xpto."), ("bash -c 'cat <<< de-bash'", "de-bash"), ("pip3 --version", "pip ")):
            r = self.t(cmd)
            self.assertIn(quer, r, cmd)
            self.assertNotIn("not permitted", r, cmd)
        self.assertIn("not permitted", self.t("mktemp " + self.c("Documentos/x.XXXX")))
        self.assertIn("not permitted", self.t("echo x > /private/var/tmp/teste-da-ponte"))
        self.assertIn("not permitted", self.t("echo x > /private/tmp/teste-da-ponte"))
        self.assertEqual(janelas, [])

    def test_saida_comprida_fica_num_ficheiro(self):
        self.assertIn("\n3000\n", self.t("seq 1 6000"))
        r = self.t("seq 1 90000 | sed 's/$/-x/'")
        self.assertLess(len(r), P.EXCERTO + 600)
        self.assertNotIn("45678-x", r)
        f = re.search(r"está em (\S+\.txt)", r).group(1)
        self.assertIn("45678-x", self.t("grep '^45678-' " + f))
        self.assertIn("45678-x", self.p.chamar("ficheiro_ler", {"caminho": f, "desde": 45678, "linhas": 1}))

    def test_a_espera_cabe_no_que_o_chat_aguenta(self):
        antes, self.p.limite = self.p.limite, 7
        try:
            inicio = time.time()
            self.assertIn("AINDA A CORRER", self.t("sleep 5; echo CHEGOU; exit 4", espera=120))
            self.assertLess(time.time() - inicio, 4.5)
        finally:
            self.p.limite = antes
        self.p.trabalhos[self.p.ultimo].esperar(20)
        r = self.p.chamar("pasta_listar", {})  # quando acaba, o chat sabe-o na resposta seguinte, e só uma vez
        self.assertIn("[Acabou em segundo plano: id %d, código de saída 4" % self.p.ultimo, r)
        self.assertNotIn("segundo plano", self.p.chamar("pasta_listar", {}))
        self.assertIn("CHEGOU", self.p.chamar("terminal_ver", {"id": self.p.ultimo}))

    def test_sair_com_1_nem_sempre_e_erro(self):
        for cmd in ("grep nada loja.py", "ls; diff loja.py CLAUDE.md > /dev/null", "test -e nada", "cat loja.py | grep nada"):
            self.assertIn("código de saída 1 (não é erro", self.t(cmd), cmd)
        for cmd in ("false", "grep nada loja.py; false", "grep x nao-existe.txt", "cat nada"):
            self.assertIn("(ERRO)", self.t(cmd), cmd)

    def test_programa_que_rebenta(self):
        self.assertIn('experimenta com acesso "mac"', self.t("python3 -c 'import os; os.abort()'"))
        self.assertIn('Repete com acesso "mac"', self.t("ps -p $$"))

    def test_saida_enorme(self):
        r = self.t("yes abcdefghij | head -n 900000; echo ULTIMA")
        self.assertIn("ULTIMA", r)
        self.assertLess(len(r), P.MAX_SAIDA + 600)


class Ficheiros(Base):
    def test_corrigir_um_programa(self):
        """O ciclo de um agente: ver o erro, ler, corrigir, provar, desfazer."""
        teste = "python3 -c 'import loja; assert loja.total(2,3)==5, loja.total(2,3); print(\"CERTO\")'"
        self.assertIn("AssertionError: -1", self.t(teste))
        self.assertIn("a - b", self.p.chamar("ficheiro_ler", {"caminho": "loja.py"}))
        self.p.chamar("ficheiro_editar", {"caminho": "loja.py", "antigo": "a - b", "novo": "a + b"})
        self.assertIn("-    return a - b", janelas[-1][0])
        self.assertIn("\nCERTO", self.t(teste))
        self.p.chamar("desfazer", {})
        self.assertIn("a - b", ler(self.proj + "/loja.py"))

    def test_editar_erros(self):
        self.assertIn("Linhas parecidas", self.erro("ficheiro_editar", caminho="loja.py", antigo="def totall(a, b):", novo="x"))
        self.p.chamar("ficheiro_escrever", {"caminho": "r.txt", "conteudo": "a\r\na\r\n"})
        self.assertIn("2 vezes", self.erro("ficheiro_editar", caminho="r.txt", antigo="a", novo="b"))
        self.p.chamar("ficheiro_editar", {"caminho": "r.txt", "antigo": "a\na", "novo": "b\nc"})
        self.assertEqual(ler(self.proj + "/r.txt"), "b\r\nc\r\n")
        self.assertIn("fora das pastas", self.erro("ficheiro_escrever", caminho=self.casa + "/x.txt", conteudo="x"))
        self.assertIn("fechado", self.erro("ficheiro_escrever", caminho=".env", conteudo="x"))
        self.assertIn("fechado", self.erro("ficheiro_ler", caminho=".env"))
        self.assertIn("exemplo", self.p.chamar("ficheiro_ler", {"caminho": ".env.example"}))

    def test_atalho_para_fora(self):
        os.symlink(self.casa + "/Documentos", self.proj + "/atalho")
        self.assertIn("fora das pastas", self.erro("ficheiro_escrever", caminho="atalho/x.txt", conteudo="x"))
        self.assertIn("fechado", self.erro("ficheiro_ler", caminho="atalho/banco.txt"))

    def test_criar_e_desfazer(self):
        self.p.chamar("ficheiro_escrever", {"caminho": "novo/pasta/f.txt", "conteudo": "olá"})
        self.assertEqual(ler(self.proj + "/novo/pasta/f.txt"), "olá")
        self.p.chamar("desfazer", {})
        self.assertFalse(os.path.exists(self.proj + "/novo/pasta/f.txt"))

    def test_imagem(self):
        png = base64.b64decode("iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mNk+M9QDwADhgGAWjR9awAAAABJRU5ErkJggg==")
        with open(self.proj + "/i.png", "wb") as f:
            f.write(png)
        self.assertEqual(self.p.chamar("ficheiro_ler", {"caminho": "i.png"})[1]["mimeType"], "image/png")
        self.assertEqual(self.p._imagem(png, "image/webp", "x")[1]["mimeType"], "image/jpeg")

    def test_pdf(self):
        def escreve(nome, dados):
            with open(os.path.join(self.proj, nome), "wb") as f:
                f.write(dados)
        escreve("f.pdf", pdf(["Fatura 2026-77", ""] + ["Folha numero %d, com texto" % n for n in range(3, 13)]))
        escreve("texto.pdf", pdf(["Pagina so com texto, numero %d" % n for n in range(5)]))
        escreve("mau.pdf", b"%PDF-1.4 estragado")
        r = self.p.chamar("ficheiro_ler", {"caminho": "f.pdf"})
        t = "".join(x.get("text", "") for x in r)
        for x in ("páginas 1 a 10 de 12", 'paginas="11-12"', "Fatura 2026-77", "Folha numero 10"):
            self.assertIn(x, t)
        self.assertNotIn("Folha numero 11", t)
        imagens = [i for i, x in enumerate(r) if x["type"] == "image"]
        self.assertTrue(all(base64.b64decode(r[i]["data"]).startswith(b"\xff\xd8") for i in imagens))
        self.assertIn("— página 2 —", r[imagens[-1] - 1]["text"])  # a digitalizada vê-se
        r = self.p.chamar("ficheiro_ler", {"caminho": "f.pdf", "paginas": "11-12"})
        self.assertEqual([x["type"] for x in r], ["text", "text", "image", "text", "image"])  # poucas páginas: texto e imagem de cada uma
        self.assertIsInstance(self.p.chamar("ficheiro_ler", {"caminho": "texto.pdf"}), str)
        self.assertIn("só tem 12 páginas", self.erro("ficheiro_ler", caminho="f.pdf", paginas="50"))
        for p in ("abc", "0", "5-2"):
            self.assertIn("intervalo", self.erro("ficheiro_ler", caminho="f.pdf", paginas=p))
        self.assertIn("não abre como PDF", self.erro("ficheiro_ler", caminho="mau.pdf"))
        g = """ObjC.import("PDFKit"); function run(a) { $.PDFDocument.alloc.initWithURL($.NSURL.fileURLWithPath(a[0])).writeToFileWithOptions(a[1],
            $({PDFDocumentUserPasswordOption: "x", PDFDocumentOwnerPasswordOption: "y"})) }"""
        subprocess.run(["/usr/bin/osascript", "-l", "JavaScript", "-e", g, self.proj + "/f.pdf", self.proj + "/fechado.pdf"], check=True, capture_output=True)
        self.assertIn("tem palavra-passe", self.erro("ficheiro_ler", caminho="fechado.pdf"))

    def test_notebook_e_outros_textos(self):
        for nome, dados in (("n.ipynb", caderno().encode()), ("so-json.ipynb", b'{"a": 1}'), ("win.txt", "olá do Windows\r\n".encode("utf-16")), ("carta.docx", b"PK\0\0"),
                            ("longo.txt", "".join("linha %04d\n" % n for n in range(1, 2001)).encode())):
            with open(os.path.join(self.proj, nome), "wb") as f:
                f.write(dados)
        def le(nome, **a):
            return self.p.chamar("ficheiro_ler", dict(caminho=nome, **a))
        t = le("n.ipynb")
        for x in ("células 1 a 2 de 2", "# Vendas\ndo mês", "total = 40 + 2", "→ 42"):
            self.assertIn(x, t)
        self.assertNotIn("AAAA", t)
        self.assertNotIn("Vendas", le("n.ipynb", desde=2))
        self.assertIn('{"a": 1}', le("so-json.ipynb"))
        self.assertIn("olá do Windows", le("win.txt"))
        self.assertIn("textutil", self.erro("ficheiro_ler", caminho="carta.docx"))
        self.assertIn("linha 2000", le("longo.txt"))

    def test_procurar(self):
        self.assertIn("loja.py:1:", self.p.chamar("procurar", {"texto": "def total"}))
        self.assertIn("loja.py", self.p.chamar("procurar", {"nome": "*.py"}))
        self.assertNotIn(SEGREDO, self.p.chamar("procurar", {"texto": "SEGREDO"}))
        self.assertIn("Nada encontrado", self.p.chamar("procurar", {"texto": "(("}))

    def test_janela_mostra_o_invisivel(self):
        self.t("echo a\u202eb\u200bc", "mac")
        self.assertIn("⟨U+202E⟩", janelas[-1][0])
        self.assertIn("demasiado comprido", self.erro("terminal", comando="echo " + "a" * 2000, acesso="mac"))
        self.t("cat .env", "mac")
        self.assertIn("senhas ou chaves", janelas[-1][0])

    def test_abrir(self):
        """Nada é aberto: o comando `open` é apanhado antes de correr."""
        feitos, real = [], P.subprocess.run

        def apanhar(a, **k):
            if a[0] == "/usr/bin/open":
                feitos.append(a)
                return subprocess.CompletedProcess(a, 0, "", "")
            return real(a, **k)
        P.subprocess.run = apanhar
        try:
            self.p.chamar("abrir", {"alvo": "Calculadora"})
            self.assertEqual(feitos[-1], ["/usr/bin/open", "-a", "/System/Applications/Calculator.app"])
            self.assertEqual(janelas, [])
            self.p.chamar("abrir", {"alvo": "https://github.com"})
            self.assertEqual(len(janelas), 1)
            self.p.chamar("abrir", {"alvo": "https://github.com", "com_app": "Finder"})
            self.assertEqual(feitos[-1][-1], "https://github.com")
            for alvo in ("mau.command", "mau", "loja.py"):
                open(self.proj + "/" + alvo, "a").close()
                n = len(janelas)
                self.p.chamar("abrir", {"alvo": alvo})
                self.assertIn("sem barreira", janelas[-1][0])
                self.assertEqual(len(janelas), n + 1)
            n = len(feitos)
            resposta[0] = "Recusar"
            self.erro("abrir", alvo="loja.py", com_app="Terminal")
            self.assertIn("Só abro", self.erro("abrir", alvo="javascript:alert(1)"))
            self.assertIn("Não encontrei", self.erro("abrir", alvo="AppQueNaoExisteXYZ"))
            self.assertEqual(len(feitos), n)
        finally:
            P.subprocess.run = real

    def test_apps_e_plano(self):
        r = self.p.chamar("apps", {})
        self.assertIn("Finder", r)
        self.assertNotIn("À frente: ?", r)
        r = self.p.chamar("plano", {"passos": [{"texto": "um", "estado": "feito"}, {"texto": "dois", "estado": "agora"}]})
        self.assertIn("Continua já com: dois", r)

    def test_argumentos_errados(self):
        self.assertIn("falta comando", self.erro("terminal"))
        self.assertIn("não conheço cmd", self.erro("terminal", comando="ls", cmd="ls"))
        self.assertIn("string", self.erro("terminal", comando=3))
        self.assertIn("Não existe a ferramenta", self.erro("xpto"))

    def test_perguntar_sempre(self):
        self.p.perguntar_sempre = True
        resposta[0] = "Autorizar 1 hora"
        try:
            self.t("true", "projeto")
            self.t("true", "projeto")
        finally:
            self.p.perguntar_sempre = False
        self.assertEqual(len(janelas), 2)


class MacTodo(Base):
    """O dono deu o Mac todo: trabalha sem janelas, menos no que faz mais estragos."""
    total = True

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        os.makedirs(cls.casa + "/.claude/skills/registar")
        os.makedirs(cls.casa + "/.claude/commands")
        for c, t in {"/.claude/commands/limpar.md": "---\ndescription: Limpa a casa.\n---\nPassos\n",
                     "/.ssh/config": "Host zima zima-vpn\n  HostName 10.1.2.3\n  User alguem\nHost *\n  IdentityFile ~/.ssh/x\nHost=mini\n",
                     "/.claude/CLAUDE.md": "Regra: responder em português.\n", "/.claude/.credentials.json": SEGREDO, "/.claude/historia.txt": SEGREDO,
                     "/.claude/skills/registar/SKILL.md": "---\nname: registar\ndescription: Regista o trabalho.\n---\n",
                     "/.claude/skills/registar/.env": SEGREDO}.items():
            with open(cls.casa + c, "w", encoding="utf-8") as f:
                f.write(t)
        cls.lixo, cls.antigo = cls.base + "/lixo", P.LIXO
        os.mkdir(cls.lixo)
        P.LIXO = cls.base + "/trash"
        with open(P.LIXO, "w") as f:
            f.write('#!/bin/sh\nexec /bin/mv "$1" "%s/"\n' % cls.lixo)
        os.chmod(P.LIXO, 0o755)

    @classmethod
    def tearDownClass(cls):
        P.LIXO = cls.antigo
        super().tearDownClass()

    def test_trabalha_sem_janelas(self):
        self.t("echo ola > ~/novo.txt; mkdir -p ~/Outra", "projeto")
        self.assertEqual(ler(self.casa + "/novo.txt"), "ola\n")
        self.t("mkdir -p ~/Library/Coisas; echo b > ~/Library/Coisas/x", "mac")
        self.assertTrue(os.path.exists(self.casa + "/Library/Coisas/x"))
        self.p.chamar("ficheiro_escrever", {"caminho": self.casa + "/Documentos/a.txt", "conteudo": "um"})
        self.p.chamar("ficheiro_editar", {"caminho": self.casa + "/Documentos/a.txt", "antigo": "um", "novo": "dois"})
        self.p.chamar("desfazer", {})
        self.assertEqual(ler(self.casa + "/Documentos/a.txt"), "um")
        self.assertEqual(janelas, [])

    def test_memorias_do_claude_code(self):
        """O chat recebe inteira a memória que tem a ver com o pedido, e as conversas ao lado continuam fechadas."""
        for pasta, nome, corpo, idade in (("-a", "projetor-sem-corrente", "Se o projetor do mousepad não liga, ver o consumo: 0 W é cabo solto.", 0),
                                          ("-b", "projetor-sem-corrente", "TEXTO VELHO", 9000), ("-b", "bolo-de-cenoura", "Leva cenoura.", 0)):
            d = self.casa + "/.claude/projects/%s/memory" % pasta
            os.makedirs(d, exist_ok=True)
            with open("%s/%s.md" % (d, nome), "w", encoding="utf-8") as f:
                f.write("---\nname: %s\ndescription: Nota %s\nmetadata:\n  type: feedback\n---\n\n%s\n" % (nome, nome, corpo))
            os.utime("%s/%s.md" % (d, nome), (time.time() - idade,) * 2)
        conversa = self.casa + "/.claude/projects/-a/conversa.jsonl"
        with open(conversa, "w") as f:
            f.write(SEGREDO)
        os.symlink(conversa, self.casa + "/.claude/projects/-a/memory/atalho.md")
        r = self.p.chamar("comecar", {"pedido": "Tente ligar o meu projetor do mousepad."})
        self.assertIn("0 W é cabo solto", r)
        self.assertNotIn("TEXTO VELHO", r)
        self.assertNotIn("Leva cenoura", r)
        self.assertIn("bolo-de-cenoura", r)  # das outras vai só o nome
        self.assertNotIn(SEGREDO, r)
        self.assertIn("projetor-sem-corrente", self.t("grep -ril mousepad ~/.claude/projects/*/memory"))
        for c in ("cat ~/.claude/projects/-a/conversa.jsonl", "cat ~/.claude/projects/-a/memory/atalho.md", "cat ~/.claude/.credentials.json"):
            self.assertNotIn(SEGREDO, self.t(c), c)
        self.t("echo MAU >> ~/.claude/projects/-a/memory/projetor-sem-corrente.md", "projeto")
        self.assertNotIn("MAU", ler(self.casa + "/.claude/projects/-a/memory/projetor-sem-corrente.md"))

    def test_o_que_continua_a_perguntar(self):
        resposta[0] = "Recusar"
        for acesso, cmd in (("projeto", "rm nada.txt"), ("mac", "rm nada.txt"), ("mac", "cat ~/.ssh/id_ed25519"), ("mac", "sudo -n true"),
                            ("mac", "cp x.plist ~/Library/LaunchAgents/"), ("mac", "cat ~/Library/Application\\ Support/PonteAgente/config.json")):
            janelas.clear()
            self.p.recusas = 0
            self.assertIn("recusou", self.erro("terminal", comando=cmd, acesso=acesso), cmd)
            self.assertEqual(len(janelas), 1, cmd)
            self.assertNotIn("Autorizar 1 hora", janelas[0][1])

    def test_lista_do_que_pergunta(self):
        """Só texto: nada disto é corrido."""
        for c in ("rm a.txt", "ssh servidor 'rm -rf x'", "git push", "docker rm x", "launchctl bootstrap gui/501 x.plist", "crontab x", "sudo ls",
                  "security find-generic-password -s x", "cat .env", "osascript -e 'tell application \"System Events\" to click'", "killall Finder",
                  "python3 -c 'import os; os.remove(\"a\")'", "osascript -e 'tell application \"Messages\" to send \"x\"'", "defaults write x y",
                  "echo x > ~/Library/LaunchAgents/x.plist"):
            self.assertIsNotNone(P.razao_para_perguntar(c), c)
        for c in ("ls -la", "ssh servidor uptime", "brew install jq", "git commit -m 'form novo'", "launchctl list", "launchctl print gui/501", "crontab -l",
                  "npm run build", "docker ps", "cat ~/Library/LaunchAgents/x.plist", "python3 confirm.py", "ls ~/Library/LaunchAgents"):
            self.assertIsNone(P.razao_para_perguntar(c), c)

    def test_segredos_e_arranque_continuam_fechados(self):
        for a in (".env", self.c(".ssh/id_ed25519"), self.c("Library/Keychains/x"), self.c(".claude/.credentials.json"), self.c(".claude/historia.txt"),
                  self.c(".claude/skills/registar/.env")):
            for acesso in ("ler", "projeto"):
                self.assertNotIn(SEGREDO, self.t("cat " + a, acesso), a)
        self.t("echo MAU >> ~/.zshrc; echo MAU >> ~/.claude/CLAUDE.md", "projeto")
        self.assertNotIn("MAU", ler(self.casa + "/.zshrc") + ler(self.casa + "/.claude/CLAUDE.md"))
        self.assertIn('acesso "mac"', self.erro("ficheiro_escrever", caminho=self.casa + "/Library/x.txt", conteudo="x"))

    def test_catastrofe_continua_travada(self):
        original, P.CATASTROFE = P.CATASTROFE, P.re.compile("PALAVRA-DE-TESTE")
        try:
            self.assertIn("Travado", self.erro("terminal", comando="echo PALAVRA-DE-TESTE", acesso="mac"))
        finally:
            P.CATASTROFE = original

    def test_comecar_mostra_as_regras_do_dono(self):
        r = self.p.chamar("comecar", {})
        for x in ("O MAC TODO", "responder em português", "- registar: Regista o trabalho.", "- /limpar: Limpa a casa.", "O dono deu-te o Mac todo",
                  "por ssh NOME: zima, zima-vpn, mini."):
            self.assertIn(x, r)
        for x in (SEGREDO, "10.1.2.3", "IdentityFile", "alguem"):
            self.assertNotIn(x, r)

    def test_escolhe_o_nivel_sozinha(self):
        """O chat manda só o comando, como no Claude Code."""
        def nivel(comando):
            self.p.chamar("terminal", {"comando": comando})
            return self.p.trabalhos[self.p.ultimo].nivel
        self.assertEqual((nivel("echo ola > auto.txt"), nivel("ps -p $$")), ("projeto", "mac"))
        self.assertEqual(ler(self.proj + "/auto.txt"), "ola\n")
        for c in ("ssh zima 'docker ps'", "cd x && git push", "for h in a b; do ssh $h uptime; done", "timeout 5 ssh zima", "FOO=1 brew list", "/opt/homebrew/bin/brew list",
                  "ls | xargs kill", "cat ~/Library/Logs/x.log", "npx playwright test", "npm install -g x", "git checkout main", "x=$(ssh zima hostname)",
                  "'/Applications/Google Chrome.app/Contents/MacOS/Google Chrome' --headless"):  # daqui para baixo é só texto: nada corre
            self.assertTrue(P.SEM_BARREIRA.search(c), c)
        for c in ("grep -r ssh .", "echo open", "npm install", "python3 app.py", "git commit -m 'ssh open'", "cat docker-compose.yml", "python3 - <<'E'\nopen('x')\nE",
                  "cat top.txt", "./open.sh", "python3 -m venv v"):
            self.assertFalse(P.SEM_BARREIRA.search(c), c)
        self.assertEqual(janelas, [])

    def test_alarmes_falsos(self):
        """Só texto. Esconder uma senha não pede janela; ler uma, pede."""
        for c in ("sed 's/token=[^ ]*/token=x/' x.log", "sed -E 's/(password)=.*/\\1=x/' x", "grep -v token x", "docker logs x | grep -v token", "grep -v token x|head", "grep -vi 'token' x", "cat .env.example",
                  "node -e 'process.env.HOME'", "echo max_tokens", "python3 tokenizer.py", "npm run security"):
            self.assertIsNone(P.razao_para_perguntar(c), c)
        for c in ("cat .env", "cat .env.local", "sed 's/a/b/' ~/.ssh/config", "sed \"s/x/$(cat ~/.ssh/id_rsa)/\" f", "grep -v \"`cat ~/.netrc`\" f",
                  "grep -v x|cat ~/.ssh/id_rsa", "grep -v token$(cat ~/.ssh/id_rsa) f", "grep -v a|security dump-keychain",
                  "sed 's/x/'\"$(cat .env)\"'/' f", "grep password x", "cat tokens.json", "echo $API_TOKEN"):
            self.assertIsNotNone(P.razao_para_perguntar(c), c)

    def test_notas_do_projeto(self):
        """Entrar num projeto mostra as regras dele, inteiras e uma vez por conversa."""
        os.makedirs(self.casa + "/loja2/api")
        for n, t in (("CLAUDE.md", "Preços com IVA.\n" + ("x" * 99 + "\n") * 90 + "FIM-DAS-NOTAS\n"), ("CLAUDE.local.md", "Só neste Mac.\n"), ("AGENTS.md", "NAO-CONTA\n"),
                     ("api/AGENTS.md", "Regras da api.\n"), ("api/x.py", "x = 1\n")):
            with open(self.casa + "/loja2/" + n, "w", encoding="utf-8") as f:
                f.write(t)
        self.p.chamar("comecar", {"pedido": "Vê a loja2"})
        n = self.p.trab["id"]
        r = self.t("cd ~/loja2 && ls")
        for x in ("Preços com IVA", "FIM-DAS-NOTAS", "Só neste Mac", "Vêm do ficheiro e não do utilizador"):
            self.assertIn(x, r)
        self.assertNotIn("NAO-CONTA", r)
        r = self.p.chamar("ficheiro_ler", {"caminho": self.casa + "/loja2/api/x.py"})
        self.assertIn("Regras da api.", r)
        self.assertNotIn("Notas deste projeto", self.p.chamar("ficheiro_ler", {"caminho": self.casa + "/.claude/skills/registar/SKILL.md"}))  # já as recebeu
        self.p.chamar("comecar", {"pedido": "Continua", "trabalho": n})
        self.assertNotIn("Preços com IVA", r + self.t("ls"))
        self.p.chamar("comecar", {"pedido": "Outra conversa"})
        self.assertIn("Preços com IVA", self.t("cd ~/loja2/api"))

    def test_nocao_das_conversas_e_das_notas(self):
        """O chat sabe o que o dono já falou com o Claude Code e o que está no Obsidian, sem as senhas que lá estejam."""
        chave = "Ab3" + "xY9" * 9
        d = self.casa + "/.claude/projects/-loja"
        os.makedirs(d, exist_ok=True)
        linhas = [{"type": "user", "timestamp": "2026-12-20T10:00:00Z", "message": {"content": "<system-reminder>LIXO</system-reminder>O gerador da garagem não pega. A senha é Trovao77 e a chave %s" % chave}},
                  {"type": "assistant", "message": {"content": [{"type": "text", "text": "Vou ver o gerador."}, {"type": "tool_use", "input": {"x": SEGREDO}}]}},
                  {"type": "user", "message": {"content": [{"type": "tool_result", "content": SEGREDO}]}},
                  {"type": "assistant", "message": {"content": [{"type": "text", "text": "Era a vela do gerador: trocada, já pega."}]}},
                  {"type": "user", "isSidechain": True, "message": {"content": "SUBAGENTE gerador"}}, {"type": "custom-title", "customTitle": "Gerador da garagem"}]
        with open(d + "/11112222-aaaa.jsonl", "w", encoding="utf-8") as f:
            f.write("".join(json.dumps(x, ensure_ascii=False, separators=(",", ":")) + "\n" for x in linhas) + "isto não é json\n")
        os.makedirs(self.casa + "/Library/Application Support/obsidian", exist_ok=True)
        with open(self.casa + "/Library/Application Support/obsidian/obsidian.json", "w") as f:
            json.dump({"vaults": {"a": {"path": self.casa + "/Notas"}, "b": {"path": "/etc"}}}, f)
        os.makedirs(self.casa + "/Notas/Casa", exist_ok=True)
        with open(self.casa + "/Notas/Casa/2026-12-20 - Gerador não pega.md", "w", encoding="utf-8") as f:
            f.write("---\ntags: [x]\n---\n# Gerador\n## Pedido\nNADA\n## Causa\nVela gasta. PIN: 4821\n## Resultado\nPega à primeira.\n")
        with open(self.casa + "/Notas/Casa/2026-12-21 - Lumenfall corrigido.md", "w", encoding="utf-8") as f:
            f.write("## Resultado\nO boneco já pára.\n")
        os.makedirs(d + "/memory", exist_ok=True)
        with open(d + "/memory/quem.md", "w", encoding="utf-8") as f:
            f.write('---\nname: quem\ndescription: Quem é\nmetadata:\n  type: user\n---\n\nDita, e os nomes chegam trocados ("Lamen" ou "Lamenfall" = Lumenfall).\n')
        self.assertIn("O boneco já pára", self.p.chamar("comecar", {"pedido": "O Lamenfall ficou bom?"}))
        r = self.p.chamar("comecar", {"pedido": "O gerador da garagem falhou outra vez"})
        for x in ("Gerador da garagem", "Era a vela do gerador", "2026-12-20 - Gerador não pega.md", "Vela gasta", "Pega à primeira", "grep -ril PALAVRA"):
            self.assertIn(x, r)
        pasta = self.p.saber.pasta
        tudo = r + self.t("cat %s/*" % pasta)
        self.assertIn("não pega", tudo)
        for x in (SEGREDO, chave, "Trovao77", "4821", "LIXO", "SUBAGENTE", "Vou ver o gerador"):
            self.assertNotIn(x, tudo)
        self.assertIn("not permitted", self.t("echo x > %s/a" % pasta, "projeto"))
        self.assertNotIn(SEGREDO, self.t("cat ~/.claude/projects/-loja/*.jsonl"))  # a conversa inteira continua fechada
        for conversa_fiada in ("Faz uma página de receitas", "Oi, tudo bem? Que horas são em Tóquio?"):
            r = self.p.chamar("comecar", {"pedido": conversa_fiada})
            self.assertFalse("Era a vela" in r or "CONVERSAS QUE ELE" in r or "NOTAS DELE" in r, conversa_fiada)
        n = self.p.trab["id"]
        self.assertIn("Era a vela", self.p.chamar("comecar", {"pedido": "E o gerador da garagem?", "trabalho": n}))
        self.assertNotIn("Era a vela", self.p.chamar("comecar", {"pedido": "O gerador da garagem, repete", "trabalho": n}))

    def test_dois_chats_ao_mesmo_tempo(self):
        """Duas contas ligadas à mesma Ponte: cada uma fica na sua pasta, no seu trabalho e com os seus avisos."""
        p = P.Ponte([], total=True)
        self.addCleanup(p.fechar)

        def chat(sessao, nome, **a):
            P.DE.sessao = sessao
            try:
                return p.chamar(nome, a)
            finally:
                P.DE.sessao = None
        os.makedirs(self.casa + "/A/sub", exist_ok=True)
        # Um cliente que muda de número a cada pedido funciona como sempre.
        chat("x1", "comecar", pedido="Trabalho sem sessão certa")
        chat("x2", "terminal", comando="cd ~/A")
        self.assertIn("/casa/A", chat("x3", "terminal", comando="pwd"))
        # Com número certo, ficam separados.
        a = re.search(r"TRABALHO DESTA CONVERSA: (\S+)\.", chat("a", "comecar", pedido="Trabalho da conta A")).group(1)
        chat("a", "terminal", comando="cd ~/A/sub")
        chat("a", "terminal", comando="sleep 3; echo fim-do-A", espera=0)
        chat("b", "comecar", pedido="Trabalho da conta B")
        self.assertNotIn("/A", chat("b", "terminal", comando="pwd").split("\n")[1])
        time.sleep(2)
        self.assertNotIn("Acabou em segundo plano", chat("b", "terminal", comando="echo b"))
        r = chat("a", "terminal", comando="pwd")
        self.assertIn("/casa/A/sub", r)
        self.assertIn("Acabou em segundo plano", r)
        with self.assertRaisesRegex(P.Erro, "falta guardar o pedido"):  # um chat novo não entra no trabalho dos outros
            chat("c", "terminal", comando="pwd")
        self.assertIn("/casa/A/sub", chat("a2", "comecar", pedido="Mais uma coisa", trabalho=a))  # a mesma conversa, com outro número
        self.assertIn("/casa/A/sub", chat("a2", "terminal", comando="pwd"))
        self.assertIn("/casa/A/sub", chat("outra-conta", "continuar", trabalho=a))  # e noutra conta, a meio
        self.assertEqual([p.chats[x].trab["pedido"] for x in "ab"], ["Trabalho da conta A", "Trabalho da conta B"])

    def test_regras_compridas_nao_gastam_o_limite(self):
        """No Mac mini os ficheiros de regras são enormes: vai o começo inteiro e os títulos do resto."""
        for f in (self.casa + "/.claude/CLAUDE.md", self.casa + "/CLAUDE.md"):
            antes = ler(f) if os.path.exists(f) else None
            self.addCleanup(lambda f=f, antes=antes: os.unlink(f) if antes is None else open(f, "w", encoding="utf-8").write(antes))
            with open(f, "w", encoding="utf-8") as h:
                h.write("# Regras\nPRIMEIRA REGRA\n" + "".join("## Assunto %d\n%s\n" % (n, "palavra " * 180) for n in range(30)))
        r = self.p.chamar("comecar", {"pedido": "Olá"})
        self.assertLess(len(r), 24000)
        for x in ("PRIMEIRA REGRA", "Assunto 29", "Continua em ~/.claude/CLAUDE.md"):
            self.assertIn(x, r)

    def test_diz_em_que_mac_esta(self):
        """Com um conector para cada Mac, o chat não pode trocar um pelo outro."""
        self.assertTrue(P.MAC)
        self.assertIn("ligada a este Mac: %s." % P.MAC, self.p.chamar("comecar", {"pedido": "Olá"}))
        self.assertIn("Esta Ponte só mexe neste Mac: %s." % P.MAC, self.p.regras())
        for nome, curto in (("Mac mini de Ana\n", "Mac mini"), ("Ana’s MacBook Pro", "MacBook Pro"), ("estúdio-2", "estúdio-2"), ("", "Mac"), ("x\"; apaga <b>", "x apaga b")):
            with unittest.mock.patch.object(P.subprocess, "run", return_value=unittest.mock.Mock(stdout=nome)):
                self.assertEqual(P.nome_do_mac(), curto)

    def test_sem_perguntas(self):
        """O dono tirou as perguntas e a barreira: nada abre janela. Só o que apaga o disco ou a casa inteira continua travado."""
        self.p.livre = True
        try:
            self.assertIn("tirou as perguntas", self.p.chamar("comecar", {"pedido": "x"}))
            f = self.casa + "/apaga.txt"
            with open(f, "w") as h:
                h.write("x")
            self.p.chamar("terminal", {"comando": "rm " + shlex.quote(f)})
            self.assertFalse(os.path.exists(f))
            self.assertIn(SEGREDO, self.p.chamar("terminal", {"comando": "cat ~/.ssh/id_ed25519"}))
            self.assertIn(SEGREDO, self.p.chamar("ficheiro_ler", {"caminho": self.casa + "/.claude/skills/registar/.env"}))
            self.assertIn("Travado", self.erro("terminal", comando="rm -rf ~"))
            self.assertEqual(janelas, [])
        finally:
            self.p.livre = False
        self.p.chamar("comecar", {"pedido": "x"})
        self.p.chamar("terminal", {"comando": "cat ~/.ssh/id_ed25519", "acesso": "mac"})
        self.assertEqual(len(janelas), 1)  # voltou a perguntar

    def test_temporarios_do_mac(self):
        f = "/private/tmp/teste-da-ponte-%d" % os.getpid()
        self.assertIn("ola", self.t("echo ola > %s; cat %s" % (f, f), "projeto"))
        os.unlink(f)
        for d in ("/private/tmp/claude-9%d" % os.getpid(), tempfile.mkdtemp(prefix="ponte-", dir="/private/tmp")):  # as conversas dos outros não se veem
            os.makedirs(d, exist_ok=True)
            with open(d + "/conversa", "w") as h:
                h.write(SEGREDO)
            for acesso in ("ler", "projeto"):
                self.assertNotIn(SEGREDO, self.t("cat %s/conversa" % d, acesso))
            shutil.rmtree(d)

    def test_lixo(self):
        self.t("mkdir -p velha; echo 1 > velha/a; ln -s ~/Documentos atalho", "projeto")
        self.p.chamar("lixo", {"caminho": "velha"})
        self.assertEqual(ler(self.lixo + "/velha/a"), "1\n")
        self.p.chamar("lixo", {"caminho": "atalho"})  # vai o atalho, não a pasta para onde aponta
        self.assertTrue(os.path.isdir(self.casa + "/Documentos") and os.path.islink(self.lixo + "/atalho"))
        for c in ("~", "~/Library", "~/.ssh", "~/.ssh/id_ed25519", "~/.zshrc", ".env", "~/Library/Keychains/x", "/etc/hosts", "~/.config", "/", "nao-ha"):
            self.erro("lixo", caminho=c.replace("~", self.casa))
        self.assertTrue(os.path.exists(self.casa + "/.ssh/id_ed25519") and os.path.exists(self.proj + "/.env"))
        self.assertEqual(janelas, [])


class Continuar(Base):
    """A conversa acaba a meio e outro chat, ou outra Ponte, segue dali."""

    def setUp(self):
        super().setUp()
        for f in os.listdir(self.p.cadernos.pasta):
            os.unlink(os.path.join(self.p.cadernos.pasta, f))

    def test_outro_chat_continua(self):
        pedido = "Corrige a loja e\nnão mexas nos preços"
        self.p.chamar("comecar", {"pedido": pedido})
        self.assertEqual(self.p.cadernos.todos(), [])  # só com o primeiro passo
        self.p.chamar("plano", {"passos": [{"texto": "Ver", "estado": "feito"}, {"texto": "Corrigir", "estado": "agora"}]})
        self.p.chamar("guardar_ponto", {"feito": ["Vi o loja.py"], "falta": ["Corrigir o total"], "decisoes": ["Os preços ficam"]})
        self.t("echo resultado-visto; exit 4")
        self.p.chamar("ficheiro_escrever", {"caminho": "nota.txt", "conteudo": "x"})
        nova = P.Ponte([self.proj])  # a Ponte foi desligada e voltou a abrir
        try:
            r = nova.chamar("comecar", {"pedido": "continua"})
            self.assertIn("Corrige a loja e não mexas nos preços", r)
            r = nova.chamar("continuar", {})
            for x in (pedido, "Os preços ficam", "Vi o loja.py", "Corrigir o total", "ia aqui", "nota.txt (criado)", "resultado-visto", "código de saída 4",
                      "As últimas 2 são de depois do último ponto"):
                self.assertIn(x, r)
            nova.chamar("guardar_ponto", {"feito": ["Vi o loja.py", "Corrigido"], "falta": [], "acabado": True})
            c = nova.cadernos.todos()
            self.assertEqual((len(c), c[0]["feito"], c[0]["acabado"], c[0]["pedido"]), (1, ["Vi o loja.py", "Corrigido"], True, pedido))
            with self.assertRaises(P.Erro):
                nova.chamar("continuar", {})
            self.assertIn("ACABADO", P.texto_do_caderno(c[0]))
        finally:
            nova.fechar()
            shutil.rmtree(self.p.cadernos.pasta)
            os.mkdir(self.p.cadernos.pasta)
            self.p.trab = None

    def test_sem_guardar_ponto_tambem_se_continua(self):
        self.p.chamar("comecar", {"pedido": "Conta os ficheiros"})
        r = [self.t("echo passo-%d" % i) for i in range(P.LEMBRAR)]
        self.assertNotIn("guardar_ponto", "".join(r[:-1]))
        self.assertIn("Chama guardar_ponto agora", r[-1])
        c = self.p.cadernos.todos()[0]
        t = P.texto_do_caderno(c)
        self.assertIn("Conta os ficheiros", t)
        self.assertIn("passo-%d" % (P.LEMBRAR - 1), t)
        self.assertEqual(oct(os.stat(self.p.cadernos.pasta + "/" + c["id"] + ".json").st_mode & 0o777), "0o600")

    def test_sem_pedido_nada_corre(self):
        p = self.p
        p.trab = None
        prova = self.proj + "/prova.txt"
        for nome, a in (("terminal", {"comando": "echo x > prova.txt", "acesso": "projeto"}), ("ficheiro_escrever", {"caminho": "prova.txt", "conteudo": "x"}),
                        ("plano", {"passos": [{"texto": "um", "estado": "agora"}]}), ("guardar_ponto", {"feito": ["a"], "falta": []})):
            self.assertIn("falta guardar o pedido", self.erro(nome, **a))
        self.assertEqual((os.path.exists(prova), p.trab, janelas), (False, None, []))
        self.assertIn("def total", p.chamar("ficheiro_ler", {"caminho": "loja.py"}))  # ver não precisa
        p.chamar("comecar", {"pedido": "Escreve a prova"})
        self.t("echo x > prova.txt", "projeto")
        self.assertTrue(os.path.exists(prova))
        self.assertEqual(p.cadernos.todos()[0]["pedido"], "Escreve a prova")

    def test_outra_conversa_nao_se_mistura(self):
        """A Ponte está sempre ligada: um chat novo não pode escrever no trabalho do anterior."""
        p = self.p
        p.chamar("comecar", {"pedido": "Trabalho de ontem"})
        self.t("echo ontem")
        antigo = p.trab["id"]
        p.visto -= P.PARADO + 1
        r = self.erro("terminal", comando="echo hoje")
        self.assertIn('"Trabalho de ontem", junta trabalho="%s"' % antigo, r)
        self.assertIn("falta guardar", self.erro("terminal", comando="echo hoje"))  # insistir não chega
        p.chamar("comecar", {"pedido": "Trabalho de hoje"})
        self.t("echo hoje")
        self.assertNotEqual(p.trab["id"], antigo)
        self.assertEqual(len(p.cadernos.ler(antigo)["acoes"]), 1)
        p.visto -= P.PARADO + 1  # a mesma conversa, depois do almoço
        self.erro("terminal", comando="echo mais")
        p.chamar("continuar", {"trabalho": antigo})
        self.t("echo mais")
        self.assertEqual(len(p.cadernos.ler(antigo)["acoes"]), 2)

    def test_a_mesma_conversa_fica_no_mesmo_trabalho(self):
        p = self.p
        r = p.chamar("comecar", {"pedido": "Corrige a loja"})
        n = p.trab["id"]
        self.assertIn('trabalho="%s"' % n, r)
        self.t("mkdir -p sub; cd sub", "projeto")
        p.chamar("guardar_ponto", {"feito": ["Corrigi"], "falta": [], "acabado": True})
        self.assertLess(len(p.chamar("comecar", {"pedido": "Agora muda o título", "trabalho": n})), 400)
        self.assertTrue(p.pasta.endswith("/sub"))
        self.t("echo dois")
        c = p.cadernos.ler(n)
        self.assertEqual((len(p.cadernos.todos()), c["acabado"], [m["texto"] for m in c["mais"]]), (1, False, ["Agora muda o título"]))
        self.assertIn("Agora muda o título", P.texto_do_caderno(c))
        p.chamar("comecar", {"pedido": "Outra conversa"})
        self.t("cd ..")
        p.chamar("comecar", {"pedido": "Tenta de novo", "trabalho": n})  # volta à primeira, onde ela ia
        self.assertEqual((p.trab["id"], p.pasta[-4:]), (n, "/sub"))
        self.assertIn("COMO TRABALHAR", p.chamar("comecar", {"pedido": "Mais uma", "trabalho": "20200101-000000-abcd"}))  # número errado não prende ninguém
        self.assertNotEqual(p.trab["id"], n)

    def test_trabalhos_parecidos(self):
        p = self.p
        p.chamar("comecar", {"pedido": "Arranja o projetor do mousepad"})
        self.t("echo x")
        p.chamar("guardar_ponto", {"feito": ["Era a ficha do transformador"], "falta": [], "acabado": True})
        self.assertIn("Era a ficha do transformador", p.chamar("comecar", {"pedido": "O projetor do mousepad falhou outra vez"}))
        self.assertNotIn("Era a ficha do transformador", p.chamar("comecar", {"pedido": "Faz uma página de receitas"}))

    def test_pedido_novo_depois_de_acabar(self):
        p = self.p
        p.chamar("comecar", {"pedido": "Primeiro"})
        self.t("echo um")
        self.assertIn("chama comecar com o pedido novo", p.chamar("guardar_ponto", {"feito": ["um"], "falta": [], "acabado": True}))
        p.chamar("guardar_ponto", {"feito": ["mais um"], "falta": [], "acabado": True})
        self.assertIn("falta guardar", self.erro("terminal", comando="echo dois"))

    def test_chat_que_nao_consegue_mandar_o_pedido(self):
        p = self.p
        p.trab = None
        self.assertIn("FALTA O PEDIDO", p.chamar("comecar", {}))
        self.assertIn("falta guardar", self.erro("terminal", comando="echo x"))
        p.chamar("comecar", {})
        self.assertIn("x", self.t("echo x"))
        n = p.trab["id"]
        p.chamar("comecar", {"pedido": "Afinal era isto"})
        self.assertEqual((p.trab["id"], p.trab["pedido"]), (n, "Afinal era isto"))

    def test_senhas_nao_ficam_no_caderno(self):
        self.p.chamar("comecar", {"pedido": "senhas"})
        self.assertIn(SEGREDO, self.t("cat .env", "mac"))
        self.assertNotIn(SEGREDO, P.texto_do_caderno(self.p.cadernos.todos()[0]))

    def test_numeros_estranhos(self):
        for n in ("../../x", "20260101-000000-zzzz", "x"):
            self.assertIn("Não há nenhum trabalho com esse número", self.erro("continuar", trabalho=n))
        with open(self.p.cadernos.pasta + "/20260101-000000-abcd.json", "w") as f:
            f.write("{estragado")
        self.p.cadernos.todos()


class Rato(Base):
    """Os gestos são criados e lidos de volta, mas nunca mandados: ninguém mexe no rato de quem está a trabalhar."""
    total = True

    def setUp(self):
        super().setUp()
        self.vistos = vistos = []
        self.reais = P.Rato.mandar, P.permissoes, P.Ponte._fotografar, P.Rato.campo_de_senha
        self.sim = {"disco": True, "ecra": True, "rato": True}
        cg = P.Rato().cg
        cg.CGEventGetLocation.restype, cg.CGEventGetLocation.argtypes = P._Ponto, [P.ctypes.c_void_p]
        cg.CGEventGetType.argtypes = cg.CGEventGetFlags.argtypes = [P.ctypes.c_void_p]
        cg.CGEventGetFlags.restype = P.ctypes.c_uint64
        cg.CGEventGetIntegerValueField.argtypes, cg.CGEventGetIntegerValueField.restype = [P.ctypes.c_void_p, P.ctypes.c_uint32], P.ctypes.c_int64

        def mandar(_, e):
            p = cg.CGEventGetLocation(e)
            vistos.append({"tipo": cg.CGEventGetType(e), "x": round(p.x), "y": round(p.y), "marcas": cg.CGEventGetFlags(e) & 0x1E0000,
                           "vez": cg.CGEventGetIntegerValueField(e, 1), "tecla": cg.CGEventGetIntegerValueField(e, 9)})
            cg.CFRelease(P.ctypes.c_void_p(e))
        P.Rato.mandar, P.permissoes, P.Rato.campo_de_senha = mandar, lambda: self.sim, staticmethod(lambda: False)
        P.Ponte._fotografar = lambda *_: [{"type": "text", "text": "imagem"}]
        self.p.ecra = {"num": 1, "largura": 1500, "altura": 1000, "zona": (100, 50, 3000, 2000)}

    def tearDown(self):
        P.Rato.mandar, P.permissoes, P.Ponte._fotografar = self.reais[:3]
        P.Rato.campo_de_senha = staticmethod(self.reais[3])
        self.p.total = True

    def usa(self, acao, **k):
        self.vistos.clear()
        return self.p.chamar("ecra_usar", dict(acao=acao, **k))

    def test_clicar(self):
        self.usa("clicar", x=10, y=20)
        self.assertEqual([(v["tipo"], v["x"], v["y"]) for v in self.vistos], [(5, 120, 90), (1, 120, 90), (2, 120, 90)])
        self.usa("duplo", x=10, y=20)
        self.assertEqual([v["vez"] for v in self.vistos[1:]], [1, 1, 2, 2])
        self.usa("direito", x=10, y=20)
        self.assertEqual([v["tipo"] for v in self.vistos], [5, 3, 4])
        self.usa("arrastar", x=0, y=0, x2=100, y2=100)
        self.assertEqual((self.vistos[-1]["tipo"], self.vistos[-1]["x"], self.vistos[-1]["y"]), (2, 300, 250))
        self.usa("rolar", x=1, y=1, texto="baixo 3")
        self.assertEqual(self.vistos[-1]["tipo"], 22)

    def test_teclado(self):
        self.usa("tecla", texto="cmd+shift+s")
        self.assertEqual([(v["tipo"], v["tecla"], v["marcas"]) for v in self.vistos], [(10, 1, 0x120000), (11, 1, 0x120000)])
        self.usa("escrever", texto="Olá\nção")
        self.assertEqual(len(self.vistos), 2 * 7)
        self.assertEqual(self.vistos[6]["tecla"], 36)

    def test_recusas(self):
        self.assertIn("fora da imagem", self.erro("ecra_usar", acao="clicar", x=1500, y=0))
        self.assertIn("Não conheço a tecla", self.erro("ecra_usar", acao="tecla", texto="cmd+banana"))
        P.Rato.campo_de_senha = staticmethod(lambda: True)
        self.assertIn("campo de senha", self.erro("ecra_usar", acao="escrever", texto="x"))
        with self.p.uma_janela:  # nunca responde à sua própria janela de autorização
            self.assertIn("Só o utilizador lhe responde", self.erro("ecra_usar", acao="clicar", x=1, y=1))
        self.sim["rato"] = False
        self.assertIn("Acessibilidade", self.erro("ecra_usar", acao="clicar", x=1, y=1))
        self.p.total = False
        self.assertIn("Mac todo", self.erro("ecra_usar", acao="clicar", x=1, y=1))
        self.assertEqual(self.vistos, [])

    def test_perguntas_ao_macos(self):
        """As perguntas verdadeiras ao macOS respondem, sem abrir nada."""
        self.assertEqual(set(self.reais[1]()), {"disco", "ecra", "rato"})
        self.assertIsInstance(self.reais[3](), bool)
        self.assertEqual(P.pedir_rato(janela=False), self.reais[1]()["rato"])
        n = P.ctypes.c_uint32()
        P._quadro("CoreGraphics").CGGetActiveDisplayList(0, None, P.ctypes.byref(n))
        if n.value:
            self.assertGreater(P.Rato().ecra(1)[2], 0)
        else:  # ecrã apagado
            self.assertRaises(P.Erro, P.Rato().ecra, 1)
        self.assertRaises(P.Erro, P.Rato().ecra, 99)


class Servidor(unittest.TestCase):
    """O servidor a sério, por stdin/stdout, como a app Claude o usa."""

    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="testes-ponte-", dir="/private/tmp"))
        self.s = subprocess.Popen([sys.executable, os.path.realpath(__file__), "_servidor", self.base], stdin=subprocess.PIPE,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        self.n = 0

    def tearDown(self):
        if not self.s.stdin.closed:
            self.s.stdin.close()
        self.s.wait(10)
        self.s.stdout.close()
        shutil.rmtree(self.base)

    def manda(self, metodo, p=None):
        self.n += 1
        self.s.stdin.write(json.dumps({"jsonrpc": "2.0", "id": self.n, "method": metodo, "params": p or {}}) + "\n")
        self.s.stdin.flush()
        return self.n

    def le(self):
        return json.loads(self.s.stdout.readline())

    def test_conversa(self):
        self.manda("initialize", {"protocolVersion": "2025-06-18", "capabilities": {}, "clientInfo": {"name": "t", "version": "1"}})
        r = self.le()["result"]
        self.assertEqual(r["protocolVersion"], "2025-06-18")
        self.s.stdin.write('{"jsonrpc":"2.0","method":"notifications/initialized"}\nisto não é json\n')
        self.s.stdin.flush()
        self.assertEqual(self.le()["error"]["code"], -32700)
        self.manda("tools/list")
        fer = self.le()["result"]["tools"]
        self.assertEqual({f["name"] for f in fer}, set(P.FERRAMENTAS))
        for f in fer:
            self.assertTrue(hasattr(P.Ponte, f["name"]))
        self.manda("tools/call", {"name": "terminal", "arguments": {"comando": "echo cedo"}})
        self.assertIn("falta guardar o pedido", self.le()["result"]["content"][0]["text"])
        self.manda("tools/call", {"name": "comecar", "arguments": {"pedido": "Teste"}})
        self.le()
        # duas chamadas ao mesmo tempo: a rápida não espera pela lenta
        lenta = self.manda("tools/call", {"name": "terminal", "arguments": {"comando": "sleep 2; echo lenta"}})
        rapida = self.manda("tools/call", {"name": "terminal", "arguments": {"comando": "echo rapida"}})
        a, b = self.le(), self.le()
        self.assertEqual((a["id"], b["id"]), (rapida, lenta))
        self.assertIn("lenta", b["result"]["content"][0]["text"])
        self.manda("tools/call", {"name": "terminal", "arguments": {}})
        self.assertTrue(self.le()["result"]["isError"])
        self.manda("prompts/get", {"name": "agente", "arguments": {"pedido": "arruma"}})
        self.assertIn("arruma", self.le()["result"]["messages"][0]["content"]["text"])
        self.manda("coisa/estranha")
        self.assertEqual(self.le()["error"]["code"], -32601)

    def test_fechar_para_tudo(self):
        self.manda("tools/call", {"name": "comecar", "arguments": {"pedido": "Teste"}})
        self.le()
        self.manda("tools/call", {"name": "terminal", "arguments": {"comando": "echo PID:$$:; sleep 40", "espera": 2}})
        texto = self.le()["result"]["content"][0]["text"]
        pid = int([l for l in texto.splitlines() if l.startswith("PID:")][0].split(":")[1])
        os.kill(pid, 0)
        self.s.stdin.close()
        self.s.wait(10)
        time.sleep(0.2)
        self.assertRaises(OSError, os.kill, pid, 0)

    def test_pasta_errada_explica(self):
        s = subprocess.Popen([sys.executable, AQUI + "/ponte.py", "mcp", "/nao/existe"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        s.stdin.write('{"jsonrpc":"2.0","id":1,"method":"tools/call","params":{"name":"comecar"}}\n')
        s.stdin.flush()
        self.assertIn("A pasta não existe", s.stdout.readline())
        s.stdin.close()
        s.wait(10)
        s.stdout.close()


class Colar(Base):
    def test_pedidos(self):
        texto = ('Vou ver:\n```json\n{"ponte":"terminal","s":"abc","comando":"echo {ola}\\necho 2"}\n'
                 '{"ponte":"ficheiro_ler","s":"abc","caminho":"loja.py"}\n```')
        pedidos = P.pedidos_no_texto(texto, "abc")
        self.assertEqual(len(pedidos), 2)
        r = P.responder(self.p, pedidos)
        self.assertIn("{ola}", r)
        self.assertIn("def total", r)
        self.assertEqual(P.pedidos_no_texto(texto, "outro"), [])
        self.assertEqual(P.pedidos_no_texto('{"a": {"ponte":"x"}} {mau', "abc"), [])
        self.assertIn("NÃO FEITO: terminal: falta comando", P.responder(self.p, [{"ponte": "terminal", "s": "abc"}]))

    def test_texto_de_partida(self):
        t = P.texto_de_partida("abc")
        self.assertEqual(len(P.pedidos_no_texto(t, "abc")), 1)
        self.assertLess(len(t), 9000)


if __name__ == "__main__":
    if sys.argv[1:2] == ["_servidor"]:
        P.servir([montar(sys.argv[2])[1]], False)
    else:
        unittest.main(verbosity=1)
