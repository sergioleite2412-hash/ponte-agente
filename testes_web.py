#!/usr/bin/env python3
"""Testes da ligação ao browser e do instalador. Nada vai à internet: o túnel é um programa falso.

  testes_web.py            corre tudo
  testes_web.py Ligacao    corre só um grupo (Ligacao, Tunel, Instalador)
"""
import hashlib
import http.client
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import unittest
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer

sys.dont_write_bytecode = True
AQUI = os.path.dirname(os.path.realpath(__file__))
sys.path.insert(0, AQUI)
import testes as T  # noqa: E402
import ponte_web as W  # noqa: E402

P = T.P
NOME = "abc-def-123.trycloudflare.com"
TUNEL_FALSO = """#!/bin/sh
echo "$HOME|$*" > "%s"
echo "INF |  https://""" + NOME + """  |" >&2
echo "INF Registered tunnel connection connIndex=0" >&2
exec sleep 60
"""


class Base(unittest.TestCase):
    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="testes-ponte-", dir="/private/tmp"))
        self.casa, self.proj = T.montar(self.base)
        os.makedirs(P.DADOS)
        W.gravar_json("config.json", {"pastas": [self.proj]})
        T.janelas.clear()
        T.resposta[0] = "Autorizar"
        self.programa = self.base + "/programa"
        os.mkdir(self.programa)
        shutil.copy(AQUI + "/painel.html", self.programa)
        self.marca = self.base + "/tunel.txt"
        with open(self.programa + "/cloudflared", "w") as f:
            f.write(TUNEL_FALSO % self.marca)
        os.chmod(self.programa + "/cloudflared", 0o755)
        self.reais = W.AQUI, W.Web.responde, W.escolher_pasta
        W.AQUI, W.Web.responde, W.escolher_pasta = self.programa, staticmethod(lambda e: True), lambda: None
        self.web = None

    def tearDown(self):
        if self.web:
            self.web.fechar()
        W.AQUI, W.Web.responde, W.escolher_pasta = self.reais[0], staticmethod(self.reais[1]), self.reais[2]
        shutil.rmtree(self.base)

    def liga(self):
        self.web = W.Web()
        self.web.ligar()
        return self.web

    def pede(self, servidor, metodo, caminho, corpo=None, **cab):
        c = http.client.HTTPConnection("127.0.0.1", servidor.server_port, timeout=20)
        cab = {k.replace("_", "-"): v for k, v in cab.items()}
        c.request(metodo, caminho, None if corpo is None else json.dumps(corpo), cab)
        r = c.getresponse()
        dados = r.read()
        c.close()
        return r, dados

    def rpc(self, metodo, p=None, **cab):
        cab.setdefault("Host", NOME)
        cab.setdefault("Authorization", "Bearer " + self.web.chave)
        r, d = self.pede(self.web.claude, "POST", "/mcp", {"jsonrpc": "2.0", "id": 1, "method": metodo, "params": p or {}}, **cab)
        return r.status, json.loads(d) if d else None


class Ligacao(Base):
    def test_sem_chave_nada(self):
        web = self.liga()
        for cab in ({"Authorization": ""}, {"Authorization": "Bearer errada"}, {"Authorization": "Bearer " + web.chave[:-1]},
                    {"Authorization": "Bearer " + web.segredo}, {"Authorization": "Bearer é"}):
            s, r = self.rpc("tools/call", {"name": "terminal", "arguments": {"comando": "echo ENTROU"}}, **cab)
            self.assertEqual(s, 401, cab)
            self.assertNotIn("ENTROU", json.dumps(r))
        self.assertEqual((web.pedidos, web.ligado), (0, False))
        for metodo in ("GET", "POST", "DELETE", "OPTIONS"):
            self.assertEqual(self.pede(web.claude, metodo, "/mcp", Host=NOME)[0].status, 401)
        r, d = self.pede(web.claude, "GET", "/mcp?key=" + web.chave, Host=NOME)
        self.assertEqual(r.status, 401)  # no endereço não vale: ficaria em registos
        self.assertEqual(r.getheader("WWW-Authenticate"), "Bearer")

    def test_conversa_com_chave(self):
        self.liga()
        s, r = self.rpc("initialize", {"protocolVersion": "2025-11-25"})
        self.assertEqual((s, r["result"]["serverInfo"]["name"]), (200, "ponte-agente"))
        self.assertEqual(self.rpc("initialize", Authorization=self.web.chave)[0], 200)
        self.assertEqual(self.rpc("ping", Authorization="", X_Api_Key=self.web.chave)[0], 200)
        self.assertEqual(len(self.rpc("tools/list")[1]["result"]["tools"]), len(P.FERRAMENTAS))
        s, r = self.rpc("tools/call", {"name": "terminal", "arguments": {"comando": "cat .env; pwd"}})
        t = r["result"]["content"][0]["text"]
        self.assertIn("Loja", t)
        self.assertNotIn(T.SEGREDO, t)
        T.resposta[0] = "Recusar"
        s, r = self.rpc("tools/call", {"name": "terminal", "arguments": {"comando": "touch x", "acesso": "projeto"}})
        self.assertTrue(r["result"]["isError"])
        self.assertTrue(self.web.ligado)
        r, d = self.pede(self.web.claude, "POST", "/mcp", {"jsonrpc": "2.0", "method": "notifications/initialized"},
                         Host=NOME, Authorization="Bearer " + self.web.chave)
        self.assertEqual((r.status, d), (202, b""))
        self.assertEqual(self.pede(self.web.claude, "GET", "/mcp", Host=NOME, Authorization="Bearer " + self.web.chave)[0].status, 405)

    def test_painel_nao_sai_pelo_tunel(self):
        web = self.liga()
        for c in ("/", "/%s/" % web.segredo, "/%s/estado" % web.segredo, "/.well-known/oauth-protected-resource"):
            r, d = self.pede(web.claude, "GET", c, Host=NOME, Authorization="Bearer " + web.chave)
            self.assertEqual((r.status, d), (404, b""), c)
        self.assertEqual(self.pede(web.claude, "POST", "/mcp", {}, Host="mau.com", Authorization="Bearer " + web.chave)[0].status, 403)

    def test_painel(self):
        web = self.liga()
        local = "127.0.0.1:%d" % web.painel.server_port
        s = "/" + web.segredo + "/"
        r, d = self.pede(web.painel, "GET", s, Host=local)
        self.assertEqual(r.status, 200)
        self.assertIn(b"Ponte Agente", d)
        self.assertNotIn(web.chave.encode(), d)
        e = json.loads(self.pede(web.painel, "GET", s + "estado", Host=local)[1])
        self.assertEqual((e["fase"], e["endereco"], e["chave"]), ("pronta", "https://%s/mcp" % NOME, web.chave))
        for host, caminho in ((local, "/"), (local, "/errado/estado"), ("mau.com", s + "estado"), (NOME, s)):
            self.assertEqual(self.pede(web.painel, "GET", caminho, Host=host)[0].status, 404)
        for origem in (None, "https://mau.com"):  # outro site não consegue desligar nem mudar a pasta
            cab = {"Host": local, **({"Origin": origem} if origem else {})}
            self.assertEqual(self.pede(web.painel, "POST", s + "desligar", {}, **cab)[0].status, 404)
        self.assertFalse(web.fim.is_set())
        self.assertEqual(self.pede(web.painel, "POST", s + "desligar", {}, Host=local, Origin="http://" + local)[0].status, 200)
        self.assertTrue(web.fim.wait(2))

    def test_pedidos_estranhos(self):
        web = self.liga()
        c = http.client.HTTPConnection("127.0.0.1", web.claude.server_port, timeout=10)
        for tamanho in (str(W.MAX_PEDIDO + 1), "-5", "abc"):
            c.putrequest("POST", "/mcp", skip_host=True)
            for k, v in (("Host", NOME), ("Authorization", "Bearer " + web.chave), ("Content-Length", tamanho)):
                c.putheader(k, v)
            c.endheaders()
            self.assertEqual(c.getresponse().status, 413)
            c.close()
        c.request("POST", "/mcp", "isto não é json".encode(), {"Host": NOME, "Authorization": "Bearer " + web.chave})
        self.assertEqual(c.getresponse().status, 400)
        c.close()

    def test_varios_ao_mesmo_tempo(self):
        self.liga()
        feitos, inicio = [], time.time()

        def um(i):
            feitos.append(self.rpc("tools/call", {"name": "terminal", "arguments": {"comando": "sleep 1; echo R%d" % i}})[1])
        fios = [threading.Thread(target=um, args=(i,)) for i in range(5)]
        [f.start() for f in fios]
        [f.join() for f in fios]
        self.assertEqual(len(feitos), 5)
        self.assertLess(time.time() - inicio, 4)


class Tunel(Base):
    def test_tunel(self):
        web = self.liga()
        self.assertEqual((web.fase, web.endereco), ("pronta", "https://" + NOME))
        casa, args = T.ler(self.marca).strip().split("|")
        self.assertNotIn(web.chave, args)
        self.assertNotEqual(os.path.realpath(casa), P.CASA)
        self.assertIn("http://127.0.0.1:%d" % web.claude.server_port, args)
        web.tunel.kill()  # se cair, o painel diz e volta a ligar
        for _ in range(40):
            if web.fase == "parada":
                break
            time.sleep(0.1)
        self.assertIn("caiu", web.problema)
        self.assertEqual(self.rpc("ping")[0], 403)
        web.ligar()
        self.assertEqual(web.fase, "pronta")
        proc, casa = web.tunel, web.casa_tunel
        web.fechar()
        self.web = None
        self.assertIsNotNone(proc.poll())
        self.assertFalse(os.path.exists(casa))

    def test_rede_que_nao_deixa_confirmar(self):
        """Se o DNS da Cloudflare estiver bloqueado, confia no túnel, que diz estar ligado."""
        W.Web.responde, antes = staticmethod(lambda e: None), W.SEM_CONFIRMAR
        W.SEM_CONFIRMAR = 1
        try:
            self.assertEqual(self.liga().fase, "pronta")
        finally:
            W.SEM_CONFIRMAR = antes

    def test_endereco_que_demora(self):
        r = [False, None, False, True]
        W.Web.responde = staticmethod(lambda e: r.pop(0))
        self.assertEqual((self.liga().fase, r), ("pronta", []))

    def test_falhas_explicadas(self):
        os.unlink(self.programa + "/cloudflared")
        self.assertIn("instalação", self.liga().problema)

    def test_sem_pasta(self):
        W.gravar_json("config.json", {})
        web = self.liga()
        self.assertEqual((web.fase, web.problema), ("parada", "Falta escolher a pasta de trabalho."))
        W.escolher_pasta = lambda: self.casa + "/.ssh"
        web.ligar()
        self.assertIn("não pode ser", web.problema)
        W.escolher_pasta = lambda: self.proj
        web.ligar()
        self.assertEqual(web.fase, "pronta")
        self.assertEqual(W.ler_json("config.json")["pastas"], [self.proj])

    def test_mudar_pasta(self):
        web = self.liga()
        nova = self.casa + "/Documentos"
        W.escolher_pasta = lambda: nova
        web.mudar_pasta()
        self.assertEqual(web.ponte.pastas, [nova])
        W.escolher_pasta = lambda: None
        web.mudar_pasta()
        self.assertEqual(web.ponte.pastas, [nova])

    def test_endereco_fixo(self):
        W.gravar_json("config.json", {"pastas": [self.proj], "endereco": "https://mac.exemplo.ts.net"})
        web = self.liga()
        self.assertEqual((web.endereco, web.tunel), ("https://mac.exemplo.ts.net", None))
        self.assertEqual(self.rpc("ping", Host="mac.exemplo.ts.net")[0], 200)
        self.assertEqual(W.ler_json("config.json")["chave"], web.chave)
        self.assertEqual(os.stat(W.ficheiro("config.json")).st_mode & 0o777, 0o600)

    def test_a_barreira_fecha_as_chaves(self):
        web = self.liga()
        W.gravar_json("painel.json", {"url": web.url_painel})
        t = web.ponte.chamar("terminal", {"comando": "cat '%s'; ls '%s'" % (W.ficheiro("painel.json"), P.DADOS), "acesso": "projeto"})
        self.assertNotIn(web.segredo, t)
        self.assertEqual(t.count("not permitted"), 2)

    def test_so_uma_de_cada_vez(self):
        web = self.liga()
        self.assertIsNone(W.pedir_ao_painel("estado"))
        W.gravar_json("painel.json", {"url": web.url_painel})
        self.assertEqual(W.pedir_ao_painel("estado"), web.url_painel)
        self.assertTrue(W.pedir_ao_painel("desligar", "POST"))
        self.assertTrue(web.fim.wait(2))
        W.gravar_json("painel.json", {"url": "http://mau.com/x/"})
        self.assertIsNone(W.pedir_ao_painel("estado"))


class Instalador(unittest.TestCase):
    """Instala numa casa falsa, a partir de um site falso neste Mac."""

    def setUp(self):
        self.base = os.path.realpath(tempfile.mkdtemp(prefix="testes-ponte-", dir="/private/tmp"))
        self.casa, self.site = self.base + "/casa", self.base + "/site"
        os.mkdir(self.casa)
        os.mkdir(self.site)
        for f in ("ponte.py", "ponte_web.py", "painel.html"):
            shutil.copy(os.path.join(AQUI, f), self.site)
        b = io.BytesIO()
        with tarfile.open(fileobj=b, mode="w:gz") as t:
            i = tarfile.TarInfo("cloudflared")
            corpo = b"#!/bin/sh\nexit 0\n"
            i.size = len(corpo)
            t.addfile(i, io.BytesIO(corpo))
        with open(self.site + "/tunel.tgz", "wb") as f:
            f.write(b.getvalue())
        self.soma = hashlib.sha256(b.getvalue()).hexdigest()
        site = self.site

        class Site(SimpleHTTPRequestHandler):
            def __init__(self, *a, **k):
                super().__init__(*a, directory=site, **k)

            def log_message(self, *_):
                pass
        self.srv = ThreadingHTTPServer(("127.0.0.1", 0), Site)
        self.url = "http://127.0.0.1:%d" % self.srv.server_port
        threading.Thread(target=self.srv.serve_forever, daemon=True).start()

    def tearDown(self):
        self.srv.shutdown()
        self.srv.server_close()
        shutil.rmtree(self.base)

    def correr(self, soma, *args):
        """O instalador verdadeiro; só o endereço e a soma do túnel são trocados pelos falsos."""
        s = T.ler(AQUI + "/instalar.sh")
        s, n = re.subn(r'https://github\.com/cloudflare/[^"]+', self.url + "/tunel.tgz", s)
        self.assertEqual(n, 1)
        s = re.sub(r'(TUNEL_(ARM|INTEL))="[0-9a-f]{64}"', r'\1="%s"' % soma, s)
        return subprocess.run(["/bin/bash", "-s"] + list(args), input=s, capture_output=True, text=True, timeout=50,
                              env={"HOME": self.casa, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "PONTE_NAO_ABRIR": "1", "LANG": "en_US.UTF-8"})

    def test_instala_e_atualiza(self):
        for _ in range(2):  # a segunda vez é uma atualização
            r = self.correr(self.soma, self.url)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        d = self.casa + "/Library/Application Support/PonteAgente"
        self.assertEqual(sorted(os.listdir(d + "/programa")), ["cloudflared", "painel.html", "ponte.py", "ponte_web.py"])
        self.assertEqual(os.listdir(d), ["programa"])
        self.assertTrue(os.access(d + "/programa/cloudflared", os.X_OK))
        app = self.casa + "/Applications/Ponte Agente.app"
        guiao = subprocess.run(["/usr/bin/osadecompile", app + "/Contents/Resources/Scripts/main.scpt"], capture_output=True, text=True).stdout
        self.assertIn(d + "/programa/ponte_web.py", guiao)
        self.assertEqual(subprocess.run(["/usr/bin/codesign", "-v", app], capture_output=True).returncode, 0)

    def test_instalada_liga_trabalha_e_desliga(self):
        """A partir da pasta onde fica instalada, que é uma das que a barreira fecha."""
        self.assertEqual(self.correr(self.soma, self.url).returncode, 0)
        d = self.casa + "/Library/Application Support/PonteAgente"
        prog, marca, proj = d + "/programa", self.base + "/tunel.txt", self.casa + "/Projetos"
        with open(prog + "/cloudflared", "w") as f:
            f.write(TUNEL_FALSO % marca)
        os.mkdir(proj)
        with open(proj + "/ola.txt", "w") as f:
            f.write("OLA-DA-PASTA")
        with open(d + "/config.json", "w") as f:
            json.dump({"pastas": [proj]}, f)
        amb = {"HOME": self.casa, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8"}
        guiao = ("import sys; sys.path.insert(0, sys.argv.pop(1)); import ponte_web as W; W.abrir = lambda u: None; "
                 "W.Web.responde = staticmethod(lambda e: True); W.main()")
        proc = subprocess.Popen(["/usr/bin/python3", "-B", "-c", guiao, prog], env=amb, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
        try:
            e = {}
            for _ in range(100):
                try:
                    porta, seg = re.fullmatch(r"http://127\.0\.0\.1:(\d+)/(\w+)/", json.loads(T.ler(d + "/painel.json"))["url"]).groups()
                    c = http.client.HTTPConnection("127.0.0.1", int(porta), timeout=5)
                    c.request("GET", "/%s/estado" % seg)
                    e = json.loads(c.getresponse().read())
                    c.close()
                except (OSError, ValueError):
                    pass
                if e.get("fase") in ("pronta", "parada"):
                    break
                time.sleep(0.2)
            self.assertEqual((e.get("fase"), e.get("problema")), ("pronta", None))
            porta = int(re.search(r"127\.0\.0\.1:(\d+)", T.ler(marca)).group(1))

            def usa(nome, **a):
                c = http.client.HTTPConnection("127.0.0.1", porta, timeout=20)
                c.request("POST", "/mcp", json.dumps({"jsonrpc": "2.0", "id": 1, "method": "tools/call", "params": {"name": nome, "arguments": a}}),
                          {"Host": NOME, "Authorization": "Bearer " + e["chave"]})
                r = json.loads(c.getresponse().read())["result"]
                c.close()
                return r["isError"], r["content"][0]["text"]
            self.assertIn("OLA-DA-PASTA", usa("terminal", comando="cat ola.txt")[1])
            self.assertIn("OLA-DA-PASTA", usa("ficheiro_ler", caminho="ola.txt")[1])
            self.assertNotIn(seg, usa("terminal", comando="cat '%s/painel.json'" % d)[1])
            r = subprocess.run(["/usr/bin/python3", "-B", prog + "/ponte_web.py", "desligar"], env=amb, capture_output=True, text=True, timeout=20)
            self.assertEqual(r.stdout.strip(), "Desligada.")
            self.assertEqual(proc.wait(15), 0)
            self.assertFalse(os.path.exists(d + "/painel.json"))
        finally:
            if proc.poll() is None:
                proc.terminate()
                proc.wait(15)
            proc.stdout.close()

    def test_tunel_trocado_e_recusado(self):
        r = self.correr("0" * 64, self.url)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("não é o original", r.stderr)
        self.assertEqual(os.listdir(self.casa), [])

    def test_enderecos_errados(self):
        for a in ([], ["ftp://x"], ["http://mau.com"]):
            self.assertIn("falta o endereço", self.correr(self.soma, *a).stderr)
        self.assertIn("não consegui descarregar", self.correr(self.soma, self.url + "/nada").stderr)
        self.assertEqual(os.listdir(self.casa), [])


if __name__ == "__main__":
    unittest.main(verbosity=1)
