package main

import (
	"bufio"
	"io"
	"net"
	"net/http"
	"net/http/httptest"
	"net/netip"
	"strings"
	"testing"
	"time"

	"tailscale.com/ipn"
)

type comoFunnel struct{ net.Listener }

func (l comoFunnel) Accept() (net.Conn, error) {
	c, err := l.Listener.Accept()
	if err != nil {
		return nil, err
	}
	return &ipn.FunnelConn{Conn: c, Src: netip.MustParseAddrPort("160.79.104.10:4321")}, nil
}

func ligar(t *testing.T, ponte http.HandlerFunc) func(string) *http.Response {
	p := httptest.NewServer(ponte)
	ln, err := net.Listen("tcp", "127.0.0.1:0")
	if err != nil {
		t.Fatal(err)
	}
	s := servidor(strings.TrimPrefix(p.URL, "http://"))
	go s.Serve(comoFunnel{ln})
	t.Cleanup(func() { s.Close(); p.Close() })
	c := &http.Client{Timeout: 5 * time.Second, CheckRedirect: func(*http.Request, []*http.Request) error { return http.ErrUseLastResponse }}
	return func(caminho string) *http.Response {
		r, _ := http.NewRequest("POST", "http://"+ln.Addr().String()+caminho, strings.NewReader("{}"))
		r.Host = "ponte-mini.exemplo.ts.net"
		r.Header.Set("X-Forwarded-For", "127.0.0.1")
		r.Header.Set("Authorization", "Bearer x")
		resp, err := c.Do(r)
		if err != nil {
			t.Fatal(caminho, err)
		}
		return resp
	}
}

func TestSoSeChegaAPonte(t *testing.T) {
	var vistos []*http.Request
	pedir := ligar(t, func(w http.ResponseWriter, r *http.Request) { vistos = append(vistos, r); io.WriteString(w, "olá") })
	for _, c := range []string{"/", "/painel", "/mcp/", "/mcp/estado", "/mcp/../x", "//mcp", "/MCP", "/.well-known/oauth-authorization-server"} {
		if r := pedir(c); r.StatusCode == 200 || len(vistos) != 0 {
			t.Errorf("%s passou (%d)", c, r.StatusCode)
		}
	}
	if r := pedir("/mcp"); r.StatusCode != 200 || len(vistos) != 1 {
		t.Fatal("/mcp não passou:", r.StatusCode)
	}
	v := vistos[0]
	if v.Host != "ponte-mini.exemplo.ts.net" || strings.Join(v.Header.Values("X-Forwarded-For"), ",") != "160.79.104.10" || v.Header.Get("Authorization") != "Bearer x" {
		t.Error("a Ponte recebeu outra coisa:", v.Host, v.Header)
	}
}

func TestOsSinaisDeVidaPassamLogo(t *testing.T) {
	soltar := make(chan bool)
	pedir := ligar(t, func(w http.ResponseWriter, r *http.Request) {
		w.Header().Set("Content-Type", "text/event-stream")
		io.WriteString(w, ": vivo\n")
		w.(http.Flusher).Flush()
		<-soltar
	})
	r := pedir("/mcp")
	l, err := bufio.NewReader(r.Body).ReadString('\n')
	close(soltar)
	if err != nil || l != ": vivo\n" {
		t.Error(l, err)
	}
}

func TestPonteParadaNaoContaNada(t *testing.T) {
	s := servidor("127.0.0.1:1")
	w := httptest.NewRecorder()
	s.Handler.ServeHTTP(w, httptest.NewRequest("POST", "/mcp", nil))
	if w.Code != 502 || w.Body.Len() != 0 {
		t.Error(w.Code, w.Body)
	}
}
