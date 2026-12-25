#!/usr/bin/env python3
"""Ponte Agente no browser: liga o site claude.ai a este Mac enquanto estiver aberta.

  ponte_web.py            liga e abre o painel no browser (se já estiver ligada, só abre o painel)
  ponte_web.py desligar   desliga

Há dois servidores, os dois só neste Mac (127.0.0.1):
  - o do Claude (/mcp): é o único que o túnel mostra à internet, e só responde a quem tiver a chave;
  - o painel: nunca passa pelo túnel e o endereço dele tem um segredo.
Endereço e chave novos de cada vez que liga. Desliga-se sozinha ao fim de 2 horas sem uso.
"""
import hmac
import http.client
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
SEM_CONFIRMAR = 12  # segundos que se dão ao endereço quando não dá para o confirmar daqui
ENDERECO = re.compile(r"https://(?!api\.)[a-z0-9-]+\.trycloudflare\.com\b")


def ficheiro(nome):
    return os.path.join(P.DADOS, nome)


def ler_json(nome):
    try:
        with open(ficheiro(nome), encoding="utf-8") as f:
            r = json.load(f)
        return r if isinstance(r, dict) else {}
    except (OSError, ValueError):
        return {}


def gravar_json(nome, dados):
    os.makedirs(P.DADOS, mode=0o700, exist_ok=True)
    t = ficheiro(nome) + ".novo"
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
        r = []
        for x in lote[:20]:
            if isinstance(x, dict) and x.get("method") == "tools/call":
                web.pedidos += 1
            resposta = P.tratar(web.ponte, web.problema, x)
            if resposta is not None:
                r.append(resposta)
        web.ultimo_uso = time.time()
        if not r:
            return self.responder(202)
        self.responder(200, r if isinstance(m, list) else r[0])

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
        if self.command == "POST" and self.headers.get("Origin") == "http://" + local and corpo is not None:
            if acao == "desligar":
                self.responder(200, {"ok": True})
                return web.fim.set()
            if acao == "pasta":
                threading.Thread(target=web.mudar_pasta, daemon=True).start()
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
        if self.fixo and not self.config.get("chave"):
            self.config["chave"] = secrets.token_urlsafe(32)
            gravar_json("config.json", self.config)
        self.chave = self.config["chave"] if self.fixo else secrets.token_urlsafe(32)
        self.segredo = secrets.token_hex(16)
        self.fase, self.problema, self.endereco = "a ligar", None, None
        self.ponte, self.tunel, self.casa_tunel = None, None, None
        self.ligado, self.pedidos, self.recusados, self.ultimo_uso = False, 0, 0, time.time()
        self.fim, self.tranca, self.a_escolher = threading.Event(), threading.Lock(), threading.Lock()
        self.claude = Servidor(("127.0.0.1", int(self.config.get("porta") or 0) if self.fixo else 0), Claude)
        self.painel = Servidor(("127.0.0.1", 0), Painel)
        for s in (self.claude, self.painel):
            s.web = self
            threading.Thread(target=s.serve_forever, daemon=True).start()
        self.url_painel = "http://127.0.0.1:%d/%s/" % (self.painel.server_port, self.segredo)

    def nomes(self):
        n = ["127.0.0.1:%d" % self.claude.server_port]
        if self.endereco:
            n.append(self.endereco[8:].lower())
        return n

    def estado(self):
        return {"fase": self.fase, "problema": self.problema, "endereco": self.endereco + "/mcp" if self.endereco else None,
                "chave": self.chave, "pastas": [P.curto(p) for p in self.ponte.pastas] if self.ponte else [],
                "ligado": self.ligado, "pedidos": self.pedidos, "fixo": bool(self.fixo), "versao": P.VERSAO}

    def ligar(self):
        """Pasta, barreira e túnel, por esta ordem. Se algo falhar, o painel explica."""
        if not self.tranca.acquire(blocking=False):
            return
        try:
            self.problema = None
            if not self.ponte:
                pastas = [p for p in self.config.get("pastas") or [] if isinstance(p, str) and os.path.isdir(p)]
                if not pastas:
                    self.fase = "pasta"
                    p = escolher_pasta()
                    if not p:
                        self.fase, self.problema = "parada", "Falta escolher a pasta de trabalho."
                        return
                    pastas = [p]
                self.fase = "a ligar"
                self.ponte = P.Ponte(pastas)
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

    def mudar_pasta(self):
        if not self.a_escolher.acquire(blocking=False):
            return
        try:
            p = escolher_pasta()
            if p:
                nova = P.Ponte([p])
                velha, self.ponte = self.ponte, nova
                self.config["pastas"] = nova.pastas
                gravar_json("config.json", self.config)
                self.problema = None
                if velha:
                    velha.fechar()
        except P.Erro as e:
            self.problema = str(e)
        finally:
            self.a_escolher.release()
        if self.fase == "parada":
            self.ligar()

    # — túnel —

    def abrir_tunel(self):
        if self.fixo:
            self.endereco = self.fixo
            return
        self.fechar_tunel()
        prog = os.path.join(AQUI, "cloudflared")
        if not os.access(prog, os.X_OK):
            raise P.Erro("Falta o programa do túnel (cloudflared). Corre outra vez o comando de instalação.")
        # Casa vazia: não usa nem mexe numa configuração do Cloudflare que a pessoa já tenha.
        self.casa_tunel = tempfile.mkdtemp(prefix="ponte-tunel-")
        self.tunel = subprocess.Popen(
            [prog, "tunnel", "--no-autoupdate", "--url", "http://127.0.0.1:%d" % self.claude.server_port],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, text=True, errors="replace",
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
            proc.wait()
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

    def fechar_tunel(self):
        t, self.tunel, self.endereco = self.tunel, None, None
        if t and t.poll() is None:
            t.terminate()
            try:
                t.wait(5)
            except subprocess.TimeoutExpired:
                t.kill()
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
    url = pedir_ao_painel("estado")
    if url:
        return abrir(url)
    web = Web()
    gravar_json("painel.json", {"url": web.url_painel})
    for s in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
        signal.signal(s, lambda *_: web.fim.set())
    abrir(web.url_painel)
    threading.Thread(target=web.ligar, daemon=True).start()
    try:
        while not web.fim.wait(5):
            if time.time() - web.ultimo_uso > SEM_USO:
                break
    finally:
        time.sleep(0.3)  # deixa o painel receber a última resposta
        web.fechar()
        try:
            os.unlink(ficheiro("painel.json"))
        except OSError:
            pass


if __name__ == "__main__":
    main()
