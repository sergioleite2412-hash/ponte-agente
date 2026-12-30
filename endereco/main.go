// Dá à Ponte Agente um endereço só dela: um nome próprio no Tailscale, aberto à internet pelo Funnel.
//
// Serve para quando a porta 443 deste Mac já está ocupada no Tailscale por outra coisa: o claude.ai só aceita essa porta,
// e ligar o Funnel nela mostrava a outra coisa à internet.
//
// Da internet só se chega a /mcp, e daí só à Ponte deste Mac. Os outros programas do Mac não ficam visíveis,
// nem à internet nem aos outros aparelhos da rede.
package main

import (
	"context"
	"crypto/tls"
	"log"
	"net"
	"net/http"
	"net/http/httputil"
	"net/url"
	"os"
	"time"

	"tailscale.com/ipn"
	"tailscale.com/tsnet"
)

type origem struct{}

// servidor passa /mcp à Ponte e diz-lhe de onde veio o pedido. Tudo o resto é "não existe".
func servidor(ponte string) *http.Server {
	alvo := &url.URL{Scheme: "http", Host: ponte}
	mux := http.NewServeMux()
	mux.Handle("/mcp", &httputil.ReverseProxy{
		FlushInterval: -1, // nas tarefas longas, a Ponte vai mandando sinais de vida
		Rewrite: func(r *httputil.ProxyRequest) {
			r.SetURL(alvo)
			r.Out.Host = r.In.Host
			r.Out.Header.Del("X-Forwarded-For") // quem pede não escolhe de onde diz que vem
			if de, ok := r.In.Context().Value(origem{}).(string); ok {
				r.Out.Header.Set("X-Forwarded-For", de)
			}
		},
		ErrorHandler: func(w http.ResponseWriter, _ *http.Request, err error) {
			log.Print("a Ponte não respondeu: ", err)
			w.WriteHeader(http.StatusBadGateway)
		},
	})
	return &http.Server{
		Handler:           mux,
		ReadHeaderTimeout: 15 * time.Second,
		IdleTimeout:       5 * time.Minute,
		MaxHeaderBytes:    64 << 10,
		ConnContext: func(ctx context.Context, c net.Conn) context.Context {
			if t, ok := c.(*tls.Conn); ok {
				c = t.NetConn()
			}
			if f, ok := c.(*ipn.FunnelConn); ok {
				return context.WithValue(ctx, origem{}, f.Src.Addr().Unmap().String())
			}
			return ctx
		},
	}
}

func main() {
	if len(os.Args) != 4 {
		log.Fatal("uso: ponte-endereco NOME PASTA 127.0.0.1:PORTA")
	}
	nome, pasta, ponte := os.Args[1], os.Args[2], os.Args[3]
	if h, _, err := net.SplitHostPort(ponte); err != nil || h != "127.0.0.1" {
		log.Fatal("a Ponte tem de estar neste Mac (127.0.0.1)")
	}
	s := &tsnet.Server{Hostname: nome, Dir: pasta, UserLogf: log.Printf}
	defer s.Close()
	ln, err := s.ListenFunnel("tcp", ":443", tsnet.FunnelOnly()) // espera aqui até o dono entrar no Tailscale
	if err != nil {
		log.Fatal("não consegui abrir o endereço: ", err)
	}
	log.Print("endereço ligado: ", s.CertDomains())
	log.Fatal(servidor(ponte).Serve(ln))
}
