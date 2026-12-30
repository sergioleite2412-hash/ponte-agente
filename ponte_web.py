#!/usr/bin/env python3
"""Ponte Agente no browser: liga o site claude.ai a este Mac enquanto estiver aberta.

  ponte_web.py            liga e abre o painel no browser (se já estiver ligada, só abre o painel)
  ponte_web.py servico    fica sempre a correr por trás, sem abrir nada (precisa de endereço fixo)
  ponte_web.py desligar   desliga

Há dois servidores, os dois só neste Mac (127.0.0.1):
  - o do Claude (/mcp): é o único que o túnel mostra à internet, e só responde a quem tiver a chave e vier dos servidores
    da Anthropic (ver Claude.origem);
  - o painel: nunca passa pelo túnel e o endereço dele tem um segredo.
Endereço e chave novos de cada vez que liga. Desliga-se sozinha ao fim de 2 horas sem uso.
Com um endereço próprio no config.json ("endereco" e "porta"), o endereço e a chave ficam sempre os mesmos.
"""
import hmac
import http.client
import ipaddress
import json
import os
import re
import secrets
import shutil
import signal
import socket
import ssl
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import ponte as P

AQUI = os.path.dirname(os.path.realpath(__file__))
SEM_USO = 2 * 3600
MAX_PEDIDO = 8_000_000
ESPERA_ENDERECO = 120  # um endereço novo costuma demorar segundos, mas já se viram 40
ESPERA_FIXO = 30
SEM_CONFIRMAR = 12  # segundos que se dão ao endereço quando não dá para o confirmar daqui
# Segundos que uma ferramenta pode demorar. O Claude espera 240; o túnel temporário da Cloudflare corta aos 100.
LIMITE_FIXO, LIMITE_TUNEL = 220, 85
CEDO, PULSO = 8, 15  # se demorar mais do que CEDO, dá sinal de vida a cada PULSO para nada pelo caminho cortar a ligação
# De onde o Claude chama os conectores: https://platform.claude.com/docs/en/api/ip-addresses
ANTHROPIC = [ipaddress.ip_network(r) for r in ("160.79.104.0/21", "153.61.208.0/20")]
DEFINICOES = {"disco": "Privacy_AllFiles", "ecra": "Privacy_ScreenCapture", "rato": "Privacy_Accessibility"}
PERGUNTA_TOTAL = """Dar ao chat acesso ao Mac todo?

Passa a ler, mudar e correr o que quiser neste Mac, sem te perguntar. Recebe também o que já falaste com o Claude Code e as tuas notas do Obsidian sobre cada assunto.

Continua a perguntar antes de apagar, publicar, mexer em senhas ou chaves, mandar mensagens, pôr programas a arrancar sozinhos ou usar poderes de administrador.

O RISCO: essas perguntas apanham enganos, não ataques. Se uma página ou um ficheiro enganar o chat, ou se alguém tiver o endereço e a chave, pode copiar ou estragar coisas sem tu veres.

Voltas atrás no painel, quando quiseres."""
PERGUNTA_LIVRE = """Tirar as perguntas todas e a barreira?

O chat passa a fazer tudo neste Mac sem te perguntar: apagar de vez, publicar, mandar mensagens, ler e usar as tuas senhas e chaves, e mexer nas outras máquinas a que este Mac se liga.

O RISCO: deixa de haver travão. Se o chat se enganar, ou se uma página ou um ficheiro o enganar a ele, o estrago faz-se sem tu veres. O mesmo se alguém tiver o endereço e a chave.

Só continuam travados os comandos que apagam o disco ou a tua pasta pessoal inteira. O registo continua a guardar tudo o que se faz.

Voltas atrás no painel, quando quiseres."""
ENDERECO = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com\b")
# O túnel vive agarrado à Ponte: se ela morrer, mesmo à força, o "read" acaba e o túnel é fechado.
GUARDA = '"$@" & t=$!; exec 2>/dev/null; read -r _; kill $t; (sleep 3; kill -9 $t) & wait $t; kill $!'


def em_servico():
    return sys.argv[1:] == ["servico"]


def ficheiro(nome):
    return os.path.join(P.DADOS, nome)


def ler_json(nome):
    try:
        with open(ficheiro(nome), encoding="utf-8") as f:
            r = json.load(f)
        return r if isinstance(r, dict) else {}
    except (OSError, ValueError):
        return {}


A_GRAVAR = threading.Lock()


def gravar_json(nome, dados):
    os.makedirs(P.DADOS, mode=0o700, exist_ok=True)
    t = ficheiro(nome) + ".novo"
    with A_GRAVAR:
        fd = os.open(t, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(dados, f, ensure_ascii=False)
        os.replace(t, ficheiro(nome))


def escolher_pasta():
    """Janela normal do Mac para escolher uma pasta. Devolve None se for cancelada."""
    g = ('POSIX path of (choose folder with prompt "Escolhe a pasta onde o chat pode trabalhar. '
         'O resto do teu Mac fica fechado." default location (path to documents folder))')
    p = subprocess.run(["/usr/bin/osascript", "-e", "activate", "-e", g], capture_output=True, text=True, stdin=subprocess.DEVNULL)
    return p.stdout.strip().rstrip("/") or None if p.returncode == 0 else None


class Servidor(ThreadingHTTPServer):
    daemon_threads = True
    allow_reuse_address = False
    request_queue_size = 64  # por omissão são 5, e vários pedidos ao mesmo tempo seriam recusados

    def __init__(self, sitio, tratador):
        self.allow_reuse_address = bool(sitio[1])  # porta fixa: senão, fechar e abrir logo a seguir falhava
        super().__init__(sitio, tratador)

    def handle_error(self, *_):
        pass  # ligações cortadas a meio são normais


class Pedido(BaseHTTPRequestHandler):
    server_version, sys_version, protocol_version = "Ponte", "", "HTTP/1.1"
    timeout = 60

    def log_message(self, *_):
        pass

    def responder(self, codigo, corpo=b"", tipo="application/json", **cab):
        if isinstance(corpo, (dict, list)):
            corpo = json.dumps(corpo, ensure_ascii=False).encode()
        self.send_response(codigo)
        if corpo:
            self.send_header("Content-Type", tipo)
        self.send_header("Content-Length", str(len(corpo)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        for k, v in cab.items():
            self.send_header(k.replace("_", "-"), v)
        self.end_headers()
        self.wfile.write(corpo)

    def corpo(self):
        """O corpo do pedido, ou None se for grande demais ou mal declarado."""
        n = self.headers.get("Content-Length", "0")
        if self.headers.get("Transfer-Encoding") or not n.isdigit() or int(n) > MAX_PEDIDO:
            self.close_connection = True
            return None
        return self.rfile.read(int(n))


class Claude(Pedido):
    """O lado que a internet vê. Sem a chave certa não diz nada."""

    def autorizado(self):
        web = self.server.web
        dada = self.headers.get("Authorization") or self.headers.get("X-Api-Key") or ""
        if dada[:7].lower() == "bearer ":
            dada = dada[7:]
        return hmac.compare_digest(dada.strip().encode("utf-8", "replace"), web.chave.encode())

    def origem(self):
        """(de quem é, endereço). Vale o cabeçalho que a última paragem antes deste Mac escreve; quem chama não o consegue mudar."""
        dito = self.headers.get("X-Forwarded-For" if self.server.web.fixo else "Cf-Connecting-Ip") or ""
        try:
            ip = ipaddress.ip_address(dito.split(",")[-1].strip())
        except ValueError:
            return "?", ""
        ip = getattr(ip, "ipv4_mapped", None) or ip
        if any(ip in rede for rede in ANTHROPIC):
            return "claude", str(ip)
        return "casa" if not ip.is_global else "fora", str(ip)  # os aparelhos do Tailscale (100.64.0.0/10) não são globais

    def tratar(self):
        web = self.server.web
        corpo = self.corpo()
        if self.path.split("?")[0] != "/mcp":
            return self.responder(404)
        if self.headers.get("Host", "").lower() not in web.nomes():
            return self.responder(403)
        if not self.autorizado():
            web.recusados += 1
            return self.responder(401, {"error": "Falta a chave da Ponte."}, WWW_Authenticate="Bearer")
        quem, ip = self.origem()
        if not web.deixar(quem, ip):
            return self.responder(403, {"error": "Esta Ponte só aceita pedidos do Claude."})
        if self.command != "POST":
            return self.responder(405, Allow="POST")
        if corpo is None:
            return self.responder(413)
        try:
            m = json.loads(corpo)
        except ValueError:
            return self.responder(400, {"jsonrpc": "2.0", "id": None, "error": {"code": -32700, "message": "JSON inválido"}})
        web.ultimo_uso, web.ligado = time.time(), True
        lote = m if isinstance(m, list) else [m]
        P.DE.quem, P.DE.sessao = web.nome_de(quem, ip), self.headers.get("Mcp-Session-Id", "")[:200] or None
        novo = {"Mcp_Session_Id": secrets.token_hex(16)} if isinstance(m, dict) and m.get("method") == "initialize" else {}
        for x in lote:
            if isinstance(x, dict) and x.get("method") == "tools/call":
                web.pedidos += 1
        if web.fixo and isinstance(m, dict) and m.get("method") == "tools/call" and "text/event-stream" in self.headers.get("Accept", ""):
            return self.com_pulso(m, dict(P.DE.__dict__))
        r = [y for y in (P.tratar(web.ponte, web.problema, x) for x in lote[:20]) if y is not None]
        web.ultimo_uso = time.time()
        if not r:
            return self.responder(202)
        self.responder(200, r if isinstance(m, list) else r[0], **novo)  # com o número de sessão, cada chat fica na sua pasta

    def com_pulso(self, m, de):
        """Se a ferramenta for rápida, responde como sempre. Se demorar, passa a um fluxo (SSE, previsto no MCP) com sinais de vida."""
        web, pronto, r = self.server.web, threading.Event(), []

        def corre():
            P.DE.__dict__.update(de)
            try:
                r.append(P.tratar(web.ponte, web.problema, m))
            finally:
                web.ultimo_uso = time.time()
                pronto.set()
        threading.Thread(target=corre, daemon=True).start()
        if pronto.wait(CEDO):
            return self.responder(200, r[0]) if r and r[0] is not None else self.responder(202)
        self.close_connection = True
        self.send_response(200)
        for k, v in (("Content-Type", "text/event-stream"), ("Cache-Control", "no-store"), ("X-Accel-Buffering", "no"), ("Connection", "close")):
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(b": a trabalhar\n\n")
        while not pronto.wait(PULSO):
            self.wfile.write(b": a trabalhar\n\n")
        if r and r[0] is not None:  # sem acentos à vista: há leitores que partem as linhas em caracteres Unicode raros
            self.wfile.write(b"event: message\ndata: " + json.dumps(r[0]).encode() + b"\n\n")

    do_GET = do_POST = do_DELETE = do_PUT = do_OPTIONS = do_HEAD = tratar


class Painel(Pedido):
    """A página que o dono do Mac vê. Só neste Mac."""

    def tratar(self):
        web = self.server.web
        corpo = self.corpo()
        local = "127.0.0.1:%d" % self.server.server_port
        partes = self.path.split("?")[0].strip("/").split("/")
        # O Host impede que um site use o nome dele para chegar aqui; o segredo impede o resto.
        if self.headers.get("Host") != local or not hmac.compare_digest(partes[0].encode(), web.segredo.encode()):
            return self.responder(404)
        acao = partes[1] if len(partes) > 1 else ""
        if self.command == "GET" and acao == "":
            with open(os.path.join(AQUI, "painel.html"), "rb") as f:
                return self.responder(200, f.read(), "text/html; charset=utf-8", Referrer_Policy="no-referrer", X_Frame_Options="DENY",
                                      Content_Security_Policy="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; "
                                      "connect-src 'self'; base-uri 'none'; form-action 'none'")
        if self.command == "GET" and acao == "estado":
            return self.responder(200, web.estado())
        if self.command == "GET" and acao == "trabalho":
            c = web.trabalho()
            if c:
                return self.responder(200, P.texto_do_caderno(c).encode(), "text/markdown; charset=utf-8",
                                      Content_Disposition='attachment; filename="continuar-%s.md"' % c["id"])
        if self.command == "POST" and self.headers.get("Origin") == "http://" + local and corpo is not None:
            if acao == "desligar":
                self.responder(200, {"ok": True})
                return web.fim.set()
            tarefas = {"pasta": web.mudar_pasta, "total": web.dar_tudo, "so-pasta": web.tirar_tudo, "chave": web.mudar_chave, "reiniciar": web.pedir_reinicio,
                       "todos": lambda: web.mudar_origem(False), "so-claude": lambda: web.mudar_origem(True),
                       "livre": web.tirar_perguntas, "perguntar": lambda: web.mudar_livre(False)}
            tarefas.update({"permissao-" + k: lambda k=k: web.pedir_permissao(k) for k in DEFINICOES})
            if acao in tarefas:
                threading.Thread(target=tarefas[acao], daemon=True).start()
                return self.responder(200, {"ok": True})
            if acao == "ligar":
                threading.Thread(target=web.ligar, daemon=True).start()
                return self.responder(200, {"ok": True})
        self.responder(404)

    do_GET = do_POST = tratar


class Web:
    def __init__(self):
        self.config = ler_json("config.json")
        fixo = self.config.get("endereco")  # endereço próprio (Tailscale Funnel, por exemplo) em vez do temporário
        self.fixo = fixo if isinstance(fixo, str) and re.fullmatch(r"https://[a-z0-9.-]+", fixo) else None
        self.limite = LIMITE_FIXO if self.fixo else LIMITE_TUNEL
        porta = int(self.config.get("porta") or 0) if self.fixo else 0
        if self.fixo:  # o painel também fica sempre no mesmo sítio, para se poder guardar nos favoritos
            falta = {"chave": secrets.token_urlsafe(32), "painel": secrets.token_hex(16)}
            if any(not self.config.get(k) for k in falta):
                self.config.update({k: v for k, v in falta.items() if not self.config.get(k)})
                gravar_json("config.json", self.config)
        self.chave = self.config["chave"] if self.fixo else secrets.token_urlsafe(32)
        self.segredo = self.config["painel"] if self.fixo else secrets.token_hex(16)
        self.fase, self.problema, self.endereco, self.reiniciar = "a ligar", None, None, False
        self.ponte, self.tunel, self.casa_tunel = None, None, None
        self.ligado, self.pedidos, self.recusados, self.ultimo_uso = False, 0, 0, time.time()
        self.quem, self.estranhos = None, None  # o último pedido aceite, e os que traziam a chave mas não vinham da Anthropic
        self.visto = bool(self.fixo) and self.config.get("visto_claude") == self.fixo  # o Claude já entrou por este endereço
        self.fim, self.tranca, self.a_escolher = threading.Event(), threading.Lock(), threading.Lock()
        self.claude = Servidor(("127.0.0.1", porta), Claude)
        self.painel = Servidor(("127.0.0.1", porta + 1 if porta else 0), Painel)
        for s in (self.claude, self.painel):
            s.web = self
            threading.Thread(target=s.serve_forever, daemon=True).start()
        self.url_painel = "http://127.0.0.1:%d/%s/" % (self.painel.server_port, self.segredo)

    def nomes(self):
        n = ["127.0.0.1:%d" % self.claude.server_port]
        if self.endereco:
            n.append(self.endereco[8:].lower())
        return n

    @staticmethod
    def nome_de(quem, ip):
        return {"claude": "Claude (Anthropic) ", "casa": "aparelho da tua rede ", "fora": "fora da Anthropic ", "?": "origem desconhecida"}[quem] + ip

    def deixar(self, quem, ip):
        """Só o Claude entra, mesmo que alguém roube a chave. Só fecha depois de já ter visto o Claude chegar por aqui: até lá não há
        prova de que o caminho diga a verdade sobre a origem. O dono pode desligá-lo no painel."""
        if quem == "claude" and not self.visto:
            self.visto = True
            if self.fixo:  # o temporário é outro de cada vez que se liga
                self.config["visto_claude"] = self.fixo
                gravar_json("config.json", self.config)
        if quem == "fora" and self.visto and self.so_claude():
            self.estranhos = {"quantos": (self.estranhos or {}).get("quantos", 0) + 1, "ip": ip, "hora": time.strftime("%d/%m às %H:%M")}
            return False
        self.quem = {"quem": quem, "ip": ip, "hora": time.strftime("%d/%m às %H:%M")}
        return True

    def so_claude(self):
        return self.config.get("so_claude") is not False

    def mudar_origem(self, so_claude):
        self.config["so_claude"], self.estranhos = so_claude, None
        gravar_json("config.json", self.config)

    def trabalho(self):
        """O último trabalho em que se mexeu, para continuar noutro chat."""
        return next(iter(P.Cadernos().todos()), None)

    def estado(self):
        c = self.trabalho()
        total = bool(self.ponte and self.ponte.total)
        return {"fase": self.fase, "problema": self.problema, "endereco": self.endereco + "/mcp" if self.endereco else None,
                "chave": self.chave, "pastas": [P.curto(p) for p in self.ponte.pastas] if self.ponte else [],
                "ligado": self.ligado, "pedidos": self.pedidos, "quem": self.quem, "estranhos": self.estranhos, "so_claude": self.so_claude(),
                "fixo": bool(self.fixo), "servico": em_servico(), "versao": P.VERSAO, "mac": P.MAC,
                "total": total, "livre": bool(total and self.ponte.livre), "permissoes": P.permissoes() if total else None,
                "trabalho": {"titulo": P.titulo_do(c), "quando": P.ha_quanto(c["atualizado"]), "acabado": c["acabado"],
                             "feito": len(c["feito"]), "falta": len(c["falta"])} if c else None}

    def ligar(self):
        """Pasta, barreira e túnel, por esta ordem. Se algo falhar, o painel explica."""
        if not self.tranca.acquire(blocking=False):
            return
        try:
            self.problema = None
            if not self.ponte:
                pastas, total = self.pastas_guardadas(), self.config.get("total") is True
                if not pastas and not total:
                    self.fase = "pasta"
                    p = escolher_pasta()
                    if not p:
                        self.fase, self.problema = "parada", "Falta escolher a pasta de trabalho."
                        return
                    pastas = [p]
                self.fase = "a ligar"
                self.ponte = P.Ponte(pastas, total=total, limite=self.limite, livre=self.config.get("livre") is True)
                if not total:
                    self.config["pastas"] = self.ponte.pastas
                gravar_json("config.json", self.config)
            self.fase = "tunel"
            self.abrir_tunel()
            self.fase = "pronta"
        except P.Erro as e:
            self.fase, self.problema = "parada", str(e)
        except Exception as e:
            self.fase, self.problema = "parada", "%s: %s" % (type(e).__name__, e)
        finally:
            self.tranca.release()

    def pedir_reinicio(self):
        """Só como serviço: sai com erro de propósito e o macOS volta a lançá-la, já com as permissões novas."""
        if em_servico():
            self.reiniciar = True
            self.fim.set()

    def mudar_chave(self):
        """Só com endereço fixo: a chave velha deixa logo de servir."""
        if self.fixo:
            self.config["chave"] = nova = secrets.token_urlsafe(32)
            gravar_json("config.json", self.config)
            self.chave, self.ligado, self.estranhos = nova, False, None

    def pastas_guardadas(self):
        return [p for p in self.config.get("pastas") or [] if isinstance(p, str) and os.path.isdir(p)]

    def trocar(self, escolher):
        """Troca o que o chat pode usar. `escolher` devolve (pastas, total), ou None se o dono desistir."""
        if not self.a_escolher.acquire(blocking=False):
            return
        try:
            r = escolher()
            if r:
                nova = P.Ponte(r[0], total=r[1], limite=self.limite)
                velha, self.ponte = self.ponte, nova
                self.config["total"] = r[1]
                self.config.pop("livre", None)
                if not r[1]:
                    self.config["pastas"] = nova.pastas
                gravar_json("config.json", self.config)
                self.problema = None
                if velha:
                    nova.herdar(velha)
                    velha.fechar()
        except P.Erro as e:
            self.problema = str(e)
        finally:
            self.a_escolher.release()
        if self.fase == "parada":
            self.ligar()

    def mudar_pasta(self):
        def escolher():
            p = escolher_pasta()
            return ([p], False) if p else None
        self.trocar(escolher)

    def dar_tudo(self):
        """Só o dono do Mac o liga: o painel não passa pelo túnel e a janela é do macOS."""
        def escolher():
            tranca = self.ponte.uma_janela if self.ponte else threading.Lock()
            with tranca:
                r = P.perguntar(PERGUNTA_TOTAL, ["Recusar", "Dar acesso"], 120)
            return ([], True) if r == "Dar acesso" else None
        if not (self.ponte and self.ponte.total):
            self.trocar(escolher)

    def tirar_perguntas(self):
        """Como o Mac todo: só o dono, no painel, com uma janela do macOS que diz o que perde."""
        p = self.ponte
        if p and p.total and not p.livre and self.a_escolher.acquire(blocking=False):
            try:
                with p.uma_janela:
                    r = P.perguntar(PERGUNTA_LIVRE, ["Recusar", "Tirar tudo"], 120)
                if r == "Tirar tudo" and p is self.ponte:
                    self.mudar_livre(True)
            finally:
                self.a_escolher.release()

    def mudar_livre(self, livre):
        if self.ponte and self.ponte.total:
            self.ponte.livre = self.config["livre"] = livre
            gravar_json("config.json", self.config)
            self.ponte.registar(sem_perguntas=livre)

    def tirar_tudo(self):
        def escolher():
            pastas = self.pastas_guardadas()
            if not pastas:
                p = escolher_pasta()
                pastas = [p] if p else []
            return (pastas, False) if pastas else None
        if self.ponte and self.ponte.total:
            self.trocar(escolher)

    @staticmethod
    def pedir_permissao(qual):
        """Abre as Definições do macOS no sítio certo. Quem liga é o dono."""
        if qual == "ecra":
            P._quadro("CoreGraphics").CGRequestScreenCaptureAccess()
        if qual == "rato":
            P.pedir_rato()
        abrir("x-apple.systempreferences:com.apple.preference.security?" + DEFINICOES[qual])
        python = os.path.join(P.PYTHON, "Resources/Python.app")
        if qual == "disco" and os.path.isdir(python):
            subprocess.run(["/usr/bin/open", "-R", python], capture_output=True)

    # — túnel —

    def abrir_tunel(self):
        if self.fixo:
            self.endereco, inicio = self.fixo, time.time()
            while time.time() - inicio < ESPERA_FIXO:
                if self.responde(self.fixo) is not False or self.fim.is_set():  # None: esta rede não deixa confirmar
                    return
                time.sleep(1.5)
            self.endereco = None
            raise P.Erro("O endereço fixo não responde. Vê se o Tailscale está ligado neste Mac e carrega em \"Ligar outra vez\".")
        self.fechar_tunel()
        prog = os.path.join(AQUI, "cloudflared")
        if not os.access(prog, os.X_OK):
            raise P.Erro("Falta o programa do túnel (cloudflared). Corre outra vez o comando de instalação.")
        # Casa vazia: não usa nem mexe numa configuração do Cloudflare que a pessoa já tenha.
        self.casa_tunel = tempfile.mkdtemp(prefix="ponte-tunel-")
        self.tunel = subprocess.Popen(
            ["/bin/sh", "-c", GUARDA, "tunel", prog, "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:%d" % self.claude.server_port],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace",
            env={"HOME": self.casa_tunel, "PATH": "/usr/bin:/bin"}, cwd=self.casa_tunel, start_new_session=True)
        achado, registado, linhas, proc = threading.Event(), threading.Event(), [], self.tunel

        def ouvir():
            for l in proc.stderr:
                linhas.append(l.strip()[-300:])
                del linhas[:-30]
                if "Registered tunnel connection" in l:
                    registado.set()
                m = ENDERECO.search(l)
                if m and not achado.is_set():
                    self.endereco = m.group(0)
                    achado.set()
            proc.stderr.close()
            self.largar(proc)
            achado.set()
            if proc is self.tunel and not self.fim.is_set() and self.fase == "pronta":
                self.endereco, self.fase, self.ligado = None, "parada", False
                self.problema = "A ligação à internet caiu. Carrega em \"Ligar outra vez\"; o endereço vai mudar."
        threading.Thread(target=ouvir, daemon=True).start()
        achado.wait(40)
        if not self.endereco:
            self.fechar_tunel()
            erro = next((l for l in reversed(linhas) if " ERR " in l), "")
            raise P.Erro("Não consegui abrir o túnel. Vê se tens internet e tenta outra vez. " + erro[-160:])
        inicio = time.time()
        while time.time() - inicio < ESPERA_ENDERECO and self.endereco:
            r = self.responde(self.endereco)
            if r or self.fim.is_set() or (r is None and registado.is_set() and time.time() - inicio >= SEM_CONFIRMAR):
                return
            time.sleep(1.5)
        self.fechar_tunel()
        raise P.Erro("O endereço foi criado mas não responde. Tenta outra vez daqui a um minuto.")

    @staticmethod
    def responde(endereco):
        """O endereço já chega cá pela internet? None se esta rede não deixar confirmar.

        Pergunta ao DNS da Cloudflare e não ao do Mac: se se pergunta ao do Mac cedo de mais, ele guarda
        "não existe" durante minutos e um endereço bom parece avariado.
        """
        nome, tls = endereco[8:], ssl.create_default_context()
        c = http.client.HTTPSConnection("1.1.1.1", timeout=6, context=tls)
        try:
            c.request("GET", "/dns-query?type=A&name=" + nome, headers={"Accept": "application/dns-json"})
            r = json.loads(c.getresponse().read())
            ips = [a["data"] for a in r.get("Answer") or [] if a.get("type") == 1]
        except (OSError, http.client.HTTPException, ValueError, KeyError, AttributeError):
            return None
        finally:
            c.close()
        if not ips:
            return False
        c = http.client.HTTPConnection(nome, timeout=8)
        try:
            c.sock = tls.wrap_socket(socket.create_connection((ips[0], 443), 8), server_hostname=nome)
            c.request("GET", "/mcp")
            return c.getresponse().status == 401  # chegou cá e pediu a chave
        except (OSError, http.client.HTTPException):
            return False
        finally:
            c.close()

    @staticmethod
    def largar(proc):
        """Solta o "read" da GUARDA, que fecha o túnel, e espera que acabe."""
        try:
            proc.stdin.close()
        except OSError:
            pass
        try:
            proc.wait(6)
        except subprocess.TimeoutExpired:
            os.killpg(proc.pid, signal.SIGKILL)
            proc.wait(5)

    def fechar_tunel(self):
        t, self.tunel, self.endereco = self.tunel, None, None
        if t:
            self.largar(t)
        if self.casa_tunel:
            shutil.rmtree(self.casa_tunel, ignore_errors=True)
            self.casa_tunel = None

    def fechar(self):
        self.fim.set()
        self.fechar_tunel()
        for s in (self.claude, self.painel):
            s.shutdown()
            s.server_close()
        if self.ponte:
            self.ponte.fechar()


def pedir_ao_painel(acao, metodo="GET"):
    """Fala com uma Ponte que já esteja ligada. None se não houver nenhuma."""
    url = ler_json("painel.json").get("url", "")
    m = re.fullmatch(r"http://(127\.0\.0\.1:\d+)/([0-9a-f]{32})/", url)
    if not m:
        return None
    c = http.client.HTTPConnection(m.group(1), timeout=3)
    try:
        c.request(metodo, "/%s/%s" % (m.group(2), acao), headers={"Origin": "http://" + m.group(1)})
        r = c.getresponse()
        return url if r.status == 200 else None
    except (OSError, http.client.HTTPException):
        return None
    finally:
        c.close()


def abrir(url):
    subprocess.run(["/usr/bin/open", url], capture_output=True)


def main():
    if sys.argv[1:] == ["desligar"]:
        print("Desligada." if pedir_ao_painel("desligar", "POST") else "Não estava ligada.")
        return
    servico = em_servico()
    url = pedir_ao_painel("estado")
    if url:
        return None if servico else abrir(url)
    web = Web()
    if servico and not web.fixo:
        web.fechar()
        sys.exit("O serviço precisa de um endereço fixo no config.json.")
    gravar_json("painel.json", {"url": web.url_painel})
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, lambda *_: web.fim.set())
    if not servico:
        abrir(web.url_painel)
    threading.Thread(target=web.ligar, daemon=True).start()
    try:
        while not web.fim.wait(5):
            if servico:
                if web.fase == "parada" and web.ponte:  # ao arrancar, a internet pode chegar depois da Ponte
                    web.ligar()
            elif time.time() - web.ultimo_uso > SEM_USO:
                break
    finally:
        time.sleep(0.3)  # deixa o painel receber a última resposta
        web.fechar()
        try:
            os.unlink(ficheiro("painel.json"))
        except OSError:
            pass
    if web.reiniciar:
        sys.exit(1)


if __name__ == "__main__":
    main()
