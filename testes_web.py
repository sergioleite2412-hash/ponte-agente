#!/usr/bin/env python3
"""Testes da ligação ao browser e do instalador. Nada vai à internet: o túnel é um programa falso.

  testes_web.py            corre tudo
  testes_web.py Ligacao    corre só um grupo (Ligacao, Origem, Tunel, Instalador)
"""
import hashlib
import http.client
import io
import json
import os
import random
import re
import shutil
import signal
import socket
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
echo "$HOME|$*|$$" > "%s"
echo "INF |  https://""" + NOME + """  |" >&2
echo "INF Registered tunnel connection connIndex=0" >&2
exec sleep 60
"""


def vivo(pid):
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False


def espera_que(f, segundos=6):
    fim = time.time() + segundos
    while not f() and time.time() < fim:
        time.sleep(0.05)
    return f()


def duas_portas():
    """Uma porta livre com a seguinte também livre, fora das que o Mac dá sozinho aos outros testes."""
    while True:
        porta = random.randrange(20000, 48000)
        try:
            with socket.socket() as a, socket.socket() as b:
                a.bind(("127.0.0.1", porta))
                b.bind(("127.0.0.1", porta + 1))
            return porta
        except OSError:
            pass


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
        s, r = self.rpc("tools/call", {"name": "terminal", "arguments": {"comando": "pwd"}})
        self.assertIn("falta guardar o pedido", r["result"]["content"][0]["text"])
        self.rpc("tools/call", {"name": "comecar", "arguments": {"pedido": "Teste"}})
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

    def test_mac_todo_so_pelo_painel_e_com_sim(self):
        w = self.liga()
        o = "http://127.0.0.1:%d" % w.painel.server_port
        pagina = "/%s/" % w.segredo

        def manda(acao, total):
            self.assertEqual(self.pede(w.painel, "POST", pagina + acao, Origin=o)[0].status, 200)
            fim = time.time() + 8
            while time.time() < fim and (w.ponte.total != total or w.a_escolher.locked()):
                time.sleep(0.05)
        self.assertEqual(self.pede(w.painel, "POST", pagina + "total", Origin="http://mau.example")[0].status, 404)
        self.assertEqual(self.pede(w.claude, "POST", pagina + "total", {}, X_Api_Key=w.chave)[0].status, 404)  # nunca pelo túnel
        T.resposta[0] = "Recusar"
        manda("total", False)
        self.assertEqual((len(T.janelas), w.ponte.total, w.config.get("total")), (1, False, None))
        self.assertIn("O RISCO", T.janelas[0][0])
        T.resposta[0] = "Dar acesso"
        w.ponte.chamar("comecar", {"pedido": "Trabalho a meio"})
        w.ponte.chamar("terminal", {"comando": "echo ola"})
        manda("total", True)
        e = w.estado()
        self.assertEqual((e["total"], w.ponte.pastas, set(e["permissoes"])), (True, [self.casa], {"disco", "ecra", "rato"}))
        self.assertEqual(w.ponte.trab["pedido"], "Trabalho a meio")  # a troca não perde o trabalho
        self.assertEqual(W.ler_json("config.json"), {"pastas": [self.proj], "total": True})
        self.assertEqual(self.pede(w.claude, "POST", pagina + "livre", {}, X_Api_Key=w.chave)[0].status, 404)  # nem isto pelo túnel
        for resposta, fica in (("Recusar", False), ("Tirar tudo", True)):
            T.janelas.clear()
            T.resposta[0] = resposta
            manda("livre", True)
            self.assertTrue(espera_que(lambda: len(T.janelas) == 1 and w.estado()["livre"] == fica), resposta)
            self.assertIn("O RISCO", T.janelas[0][0])
        self.assertTrue(W.ler_json("config.json")["livre"])
        manda("perguntar", True)
        self.assertTrue(espera_que(lambda: not w.estado()["livre"]))
        w.mudar_livre(True)
        manda("so-pasta", False)
        self.assertFalse(w.ponte.livre or w.estado()["livre"] or W.ler_json("config.json").get("livre"))
        self.assertEqual((w.ponte.pastas, w.estado()["permissoes"], W.ler_json("config.json")["total"]), ([self.proj], None, False))

    def test_cada_chat_com_a_sua_sessao(self):
        w = self.liga()
        ids = []
        for n in (1, 2):
            r, c = self.pede(w.claude, "POST", "/mcp", {"jsonrpc": "2.0", "id": n, "method": "initialize", "params": {}}, X_Api_Key=w.chave)
            ids.append(r.headers["Mcp-Session-Id"])
        self.assertTrue(all(len(x) == 32 for x in ids) and ids[0] != ids[1])

        def chama(sessao, nome, **a):
            c = self.pede(w.claude, "POST", "/mcp", {"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": nome, "arguments": a}},
                          X_Api_Key=w.chave, Mcp_Session_Id=sessao)[1]
            return json.loads(c)["result"]["content"][0]["text"]
        os.makedirs(self.proj + "/um", exist_ok=True)
        chama(ids[0], "comecar", pedido="Chat 1")
        chama(ids[0], "terminal", comando="cd um")
        chama(ids[1], "comecar", pedido="Chat 2")
        self.assertNotIn("/um", chama(ids[1], "terminal", comando="pwd"))
        self.assertIn("/um", chama(ids[0], "terminal", comando="pwd"))

    def test_descarregar_o_trabalho(self):
        w = self.liga()
        pagina = "/%s/trabalho" % w.segredo
        self.assertEqual(self.pede(w.painel, "GET", pagina)[0].status, 404)
        self.assertIsNone(w.estado()["trabalho"])
        w.ponte.chamar("comecar", {"pedido": "Arruma a loja"})
        w.ponte.chamar("guardar_ponto", {"feito": ["um"], "falta": ["dois", "três"]})
        e = w.estado()["trabalho"]
        self.assertEqual((e["titulo"], e["feito"], e["falta"], e["acabado"]), ("Arruma a loja", 1, 2, False))
        r, corpo = self.pede(w.painel, "GET", pagina)
        self.assertEqual((r.status, r.headers["Content-Disposition"][:32]), (200, 'attachment; filename="continuar-'))
        self.assertIn("- três", corpo.decode())
        self.assertEqual(self.pede(w.claude, "GET", pagina, X_Api_Key=w.chave)[0].status, 404)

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
        self.rpc("tools/call", {"name": "comecar", "arguments": {"pedido": "Teste"}})
        feitos, juntos = {}, threading.Barrier(10)

        def um(i):
            for volta in range(3):
                juntos.wait(20)  # partem todos no mesmo instante
                r = self.rpc("tools/call", {"name": "terminal", "arguments": {"comando": "sleep 0.5; echo R$((%d + 100))" % i}})[1]["result"]
                feitos[i, volta] = (r["isError"], "\nR%d" % (i + 100) in r["content"][0]["text"])
        inicio = time.time()
        fios = [threading.Thread(target=um, args=(i,)) for i in range(10)]
        [f.start() for f in fios]
        [f.join() for f in fios]
        self.assertEqual(feitos, {(i, v): (False, True) for i in range(10) for v in range(3)})
        self.assertLess(time.time() - inicio, 10)  # um de cada vez demoraria mais de 15 s

    def test_muitas_ligacoes_no_mesmo_instante(self):
        """Com o servidor ocupado, as ligações ficam à espera em vez de serem recusadas."""
        class Calado(W.Servidor):
            def __init__(self):
                super().__init__(("127.0.0.1", 0), W.Claude)
        s, abertas = Calado(), []  # ninguém atende: só conta a fila
        try:
            for _ in range(40):
                c = socket.socket()
                c.settimeout(2)
                abertas.append(c)
                c.connect(("127.0.0.1", s.server_port))
        finally:
            [c.close() for c in abertas]
            s.server_close()

    def test_limite_de_comandos(self):
        """Muitos pedidos no mesmo instante não passam do limite, nem com os lugares ainda reservados."""
        self.liga()
        p, juntos, r = self.web.ponte, threading.Barrier(20), []
        p.chamar("comecar", {"pedido": "Teste"})

        def um():
            juntos.wait(20)
            try:
                p.chamar("terminal", {"comando": "sleep 4", "espera": 1})
                r.append("correu")
            except P.Erro as e:
                r.append("cheio" if "12 comandos" in str(e) else str(e))
        fios = [threading.Thread(target=um) for _ in range(20)]
        [f.start() for f in fios]
        [f.join() for f in fios]
        self.assertEqual((r.count("correu"), r.count("cheio")), (12, 8), r)

    def test_um_comando_que_falha_nao_rouba_o_numero_de_outro(self):
        self.liga()
        p = self.web.ponte
        p.chamar("comecar", {"pedido": "Teste"})
        real, a_meio, segue = P.Trabalho, threading.Event(), threading.Event()

        def falha(num, comando, *a):
            if comando == "FALHA":
                a_meio.set()
                segue.wait(10)
                raise P.Erro("não arrancou")
            return real(num, comando, *a)

        def falhado():
            try:
                p.chamar("terminal", {"comando": "FALHA"})
            except P.Erro:
                pass
        P.Trabalho = falha
        try:
            f = threading.Thread(target=falhado)
            f.start()
            self.assertTrue(a_meio.wait(10))
            p.chamar("terminal", {"comando": "echo PRIMEIRO"})
            segue.set()
            f.join()
            p.chamar("terminal", {"comando": "echo SEGUNDO"})
        finally:
            segue.set()
            P.Trabalho = real
        lista = p.chamar("terminal_ver", {})
        self.assertIn("echo PRIMEIRO", lista)
        self.assertIn("echo SEGUNDO", lista)


class Origem(Base):
    """Quem pede: só o Claude entra, isso fica escrito, e as chamadas demoradas aguentam-se."""
    CLAUDE, FORA = "160.79.106.35", "8.8.8.8"

    def liga_fixa(self):
        W.gravar_json("config.json", {"pastas": [self.proj], "endereco": "https://mac.exemplo.ts.net", "porta": duas_portas()})
        return self.liga()

    def de(self, ip, metodo="ping", p=None, **cab):
        return self.rpc(metodo, p, Host="mac.exemplo.ts.net", **dict({"X_Forwarded_For": ip} if ip else {}, **cab))

    def painel(self, acao):
        o = "127.0.0.1:%d" % self.web.painel.server_port
        self.assertEqual(self.pede(self.web.painel, "POST", "/%s/%s" % (self.web.segredo, acao), Host=o, Origin="http://" + o)[0].status, 200)

    def test_so_o_claude_entra(self):
        web = self.liga_fixa()
        self.assertEqual(self.de(self.FORA)[0], 200)  # até o Claude aparecer não há prova de que o cabeçalho diga a verdade
        self.assertEqual((web.estado()["quem"]["quem"], web.estado()["estranhos"]), ("fora", None))
        self.assertEqual(self.de(self.CLAUDE)[0], 200)
        self.assertEqual(web.estado()["quem"]["quem"], "claude")
        self.assertEqual(self.de(self.FORA)[0], 403)
        self.assertEqual(self.de("%s, %s" % (self.CLAUDE, self.FORA))[0], 403)  # quem chama pode inventar os primeiros, não o último
        self.assertEqual(self.de(self.FORA, Authorization="Bearer errada")[0], 401)
        self.assertEqual((web.estado()["quem"]["quem"], web.estado()["estranhos"]["quantos"]), ("claude", 2))
        for ip in ("::ffff:153.61.217.4", "100.101.102.103", "127.0.0.1", "", "lixo"):
            self.assertEqual(self.de(ip)[0], 200, ip)
        web.fechar()
        web = self.liga()  # e não se esquece quando volta a abrir
        self.assertEqual(self.de(self.FORA)[0], 403)
        self.painel("todos")
        self.assertTrue(espera_que(lambda: self.de(self.FORA)[0] == 200))
        self.painel("so-claude")
        self.assertTrue(espera_que(lambda: self.de(self.FORA)[0] == 403))
        web.mudar_chave()
        self.assertIsNone(web.estado()["estranhos"])

    def test_no_tunel_temporario(self):
        web = self.liga()
        self.assertEqual(web.ponte.limite, W.LIMITE_TUNEL)
        self.assertEqual(self.rpc("ping", Cf_Connecting_Ip=self.CLAUDE)[0], 200)
        self.assertEqual(self.rpc("ping", Cf_Connecting_Ip=self.FORA, X_Forwarded_For=self.CLAUDE)[0], 403)
        self.assertNotIn("visto_claude", W.ler_json("config.json"))  # o endereço seguinte é outro

    def test_fica_escrito_quem_foi(self):
        self.liga_fixa()
        r = self.de(self.CLAUDE, "tools/call", {"name": "comecar", "arguments": {"pedido": "x"}})[1]
        self.assertIn("Pedido vindo de: Claude (Anthropic) " + self.CLAUDE, r["result"]["content"][0]["text"])
        self.de(self.CLAUDE, "tools/call", {"name": "terminal", "arguments": {"comando": "echo ola"}})
        pasta = os.path.join(P.DADOS, "registo")
        linhas = [json.loads(l) for f in os.listdir(pasta) for l in T.ler(os.path.join(pasta, f)).splitlines()]
        self.assertEqual([l["de"] for l in linhas if l.get("terminal") == "echo ola"], ["Claude (Anthropic) " + self.CLAUDE])

    def test_json_que_nao_e_um_pedido(self):
        web = self.liga_fixa()
        for corpo in (5, "x", [], [5], {}):
            r, _ = self.pede(web.claude, "POST", "/mcp", corpo, Host="mac.exemplo.ts.net", Authorization="Bearer " + web.chave,
                             Accept="application/json, text/event-stream")
            self.assertIn(r.status, (200, 202, 400), corpo)

    def test_chamada_demorada(self):
        web = self.liga_fixa()
        self.assertEqual(web.ponte.limite, W.LIMITE_FIXO)
        self.de(self.CLAUDE, "tools/call", {"name": "comecar", "arguments": {"pedido": "x"}})

        def chama(comando, aceita):
            r, d = self.pede(web.claude, "POST", "/mcp", {"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "terminal", "arguments": {"comando": comando}}},
                             Host="mac.exemplo.ts.net", Authorization="Bearer " + web.chave, Accept=aceita)
            return r.getheader("Content-Type"), d.decode()
        antes, (W.CEDO, W.PULSO) = (W.CEDO, W.PULSO), (0.8, 0.3)
        try:
            tipo, d = chama("sleep 3; echo CHEGOU ção", "application/json, text/event-stream")
            self.assertEqual(tipo, "text/event-stream")
            self.assertGreater(d.count(": a trabalhar\n\n"), 3)
            m = json.loads(re.search(r"(?m)^event: message\ndata: (.*)\n\n", d).group(1))
            self.assertEqual(m["id"], 7)
            self.assertIn("CHEGOU ção", m["result"]["content"][0]["text"])
            W.CEDO = 15
            for comando, aceita in (("echo ja", "application/json, text/event-stream"), ("sleep 1; echo ja", "application/json")):
                tipo, d = chama(comando, aceita)
                self.assertEqual(tipo, "application/json")
                self.assertIn("ja", json.loads(d)["result"]["content"][0]["text"])
        finally:
            W.CEDO, W.PULSO = antes


class Tunel(Base):
    def test_tunel(self):
        web = self.liga()
        self.assertEqual((web.fase, web.endereco), ("pronta", "https://" + NOME))
        casa, args, pid = T.ler(self.marca).strip().split("|")
        self.assertNotIn(web.chave, args)
        self.assertNotEqual(os.path.realpath(casa), P.CASA)
        self.assertIn("http://127.0.0.1:%d" % web.claude.server_port, args)
        os.kill(int(pid), signal.SIGKILL)  # se cair, o painel diz e volta a ligar
        self.assertTrue(espera_que(lambda: web.fase == "parada"))
        self.assertIn("caiu", web.problema)
        self.assertEqual(self.rpc("ping")[0], 403)
        web.ligar()
        self.assertEqual(web.fase, "pronta")
        proc, casa = web.tunel, web.casa_tunel
        pid = int(T.ler(self.marca).strip().split("|")[2])
        self.assertTrue(vivo(pid))
        web.fechar()
        self.web = None
        self.assertIsNotNone(proc.poll())
        self.assertTrue(espera_que(lambda: not vivo(pid)))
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

    def test_endereco_fixo_guarda_a_chave_e_deixa_muda_la(self):
        porta = duas_portas()
        W.gravar_json("config.json", {"pastas": [self.proj], "endereco": "https://mac.exemplo.ts.net", "porta": porta})
        velha = self.liga().chave
        self.assertEqual(self.rpc("ping", Host="mac.exemplo.ts.net")[0], 200)
        self.web.fechar()
        web = self.liga()  # fechou e voltou a abrir: o conector do Claude continua a servir
        self.assertEqual((web.chave, web.estado()["fixo"]), (velha, True))
        o = "http://127.0.0.1:%d" % web.painel.server_port
        self.assertEqual(self.pede(web.painel, "POST", "/%s/chave" % web.segredo, Origin=o)[0].status, 200)
        fim = time.time() + 5
        while web.chave == velha and time.time() < fim:
            time.sleep(0.02)
        self.assertEqual(self.rpc("ping", Host="mac.exemplo.ts.net", Authorization="Bearer " + velha)[0], 401)
        self.assertEqual(self.rpc("ping", Host="mac.exemplo.ts.net")[0], 200)
        self.assertEqual(W.ler_json("config.json")["chave"], web.chave)

    def test_servico(self):
        """Arranca sem internet, não abre nada, não se desliga por falta de uso e liga quando a internet chega."""
        porta = duas_portas()
        W.gravar_json("config.json", {"pastas": [self.proj], "endereco": "https://mac.exemplo.ts.net", "porta": porta})
        ha_rede, abertos, webs, argv = [False], [], [], sys.argv
        antes = W.ESPERA_FIXO, W.SEM_USO, W.abrir, W.signal.signal, W.Web.__init__

        def nasce(web):
            antes[4](web)
            webs.append(web)
            real = web.fim.wait
            web.fim.wait = lambda t=None: real(min(t or 0.05, 0.05))
        W.Web.responde = staticmethod(lambda e: ha_rede[0])
        W.ESPERA_FIXO, W.SEM_USO, W.abrir, W.signal.signal, W.Web.__init__ = 0.05, 0, abertos.append, lambda *_: None, nasce
        sys.argv = ["ponte_web.py", "servico"]
        try:
            saida = []

            def corre():
                try:
                    W.main()
                except SystemExit as e:
                    saida.append(e.code)
            t = threading.Thread(target=corre)
            t.start()
            time.sleep(1.5)
            self.assertEqual((webs[0].fase == "pronta", t.is_alive()), (False, True))
            ha_rede[0] = True
            fim = time.time() + 10
            while webs[0].fase != "pronta" and time.time() < fim:
                time.sleep(0.05)
            e = webs[0].estado()
            self.assertEqual((e["fase"], e["servico"], abertos), ("pronta", True, []))
            self.assertEqual(webs[0].painel.server_port, porta + 1)
            time.sleep(0.5)
            self.assertTrue(t.is_alive())
            webs[0].pedir_reinicio()
            t.join(10)
            self.assertEqual(saida, [1])  # com erro, para o macOS a voltar a lançar
        finally:
            for w in webs:
                w.fim.set()
            t.join(10)
            sys.argv = argv
            W.ESPERA_FIXO, W.SEM_USO, W.abrir, W.signal.signal, W.Web.__init__ = antes
        self.assertFalse(t.is_alive())
        self.assertFalse(os.path.exists(W.ficheiro("painel.json")))

    def test_endereco_fixo_que_nao_responde(self):
        W.gravar_json("config.json", {"pastas": [self.proj], "endereco": "https://mac.exemplo.ts.net"})
        W.Web.responde, antes, W.ESPERA_FIXO = staticmethod(lambda e: False), W.ESPERA_FIXO, 0.1
        try:
            web = self.liga()
        finally:
            W.ESPERA_FIXO = antes
        self.assertEqual((web.fase, web.endereco), ("parada", None))
        self.assertIn("Tailscale", web.problema)

    def test_a_barreira_fecha_as_chaves(self):
        web = self.liga()
        W.gravar_json("painel.json", {"url": web.url_painel})
        web.ponte.chamar("comecar", {"pedido": "Teste"})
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
        self.assertEqual(sorted(os.listdir(d)), ["programa"])
        self.assertTrue(os.access(d + "/programa/cloudflared", os.X_OK))
        app = self.casa + "/Applications/Ponte Agente.app"
        guiao = subprocess.run(["/usr/bin/osadecompile", app + "/Contents/Resources/Scripts/main.scpt"], capture_output=True, text=True).stdout
        self.assertIn(d + "/programa/ponte_web.py", guiao)
        self.assertEqual(subprocess.run(["/usr/bin/codesign", "-v", app], capture_output=True).returncode, 0)

    def test_instalada_liga_trabalha_e_desliga(self):
        """A partir da pasta onde fica instalada, que é uma das que a barreira fecha."""
        self.usar_instalada(morre=False)

    def test_se_a_ponte_morrer_o_tunel_morre(self):
        """Um túnel sem a Ponte deixaria à vista da internet o que viesse a usar aquela porta."""
        self.usar_instalada(morre=True)

    def usar_instalada(self, morre):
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
        amb = {"HOME": self.casa, "PATH": "/usr/bin:/bin:/usr/sbin:/sbin", "LANG": "en_US.UTF-8", "TMPDIR": self.base}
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
            self.assertIn("falta guardar o pedido", usa("terminal", comando="cat ola.txt")[1])
            self.assertFalse(usa("comecar", pedido="Teste")[0])
            self.assertIn("OLA-DA-PASTA", usa("terminal", comando="cat ola.txt")[1])
            self.assertIn("OLA-DA-PASTA", usa("ficheiro_ler", caminho="ola.txt")[1])
            self.assertNotIn(seg, usa("terminal", comando="cat '%s/painel.json'" % d)[1])
            tunel = int(T.ler(marca).strip().split("|")[2])
            self.assertTrue(vivo(tunel))
            if morre:
                proc.kill()
                proc.wait(10)
                self.assertTrue(espera_que(lambda: not vivo(tunel)))
                P.apagar_mortas()
                return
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
