# Ponte Agente

[English](README.en.md)

Põe o chat do Claude, no browser, a trabalhar no teu Mac: corre comandos, vê os erros, corrige e mexe nos teus projetos. Sem mandares capturas de ecrã.

**Instalar:** abre https://sergioleite2412-hash.github.io/ponte-agente/ num Mac e segue o que lá está.

Precisas de um Mac e de uma conta no claude.ai. A grátis serve, mas só aceita um conector próprio.

> **Primeira versão pública.** O instalador, o túnel e as ferramentas foram testados pela internet. Falta uso a sério dentro do claude.ai: se algo falhar, abre um [issue](https://github.com/sergioleite2412-hash/ponte-agente/issues). Começa por uma pasta de teste.

## Como funciona

1. O comando da página instala a Ponte só para o teu utilizador, sem senha de administrador, e cria a app "Ponte Agente".
2. Quando abres a app, escolhes uma pasta de trabalho. Ela cria um endereço temporário na internet e uma chave.
3. Colas os dois no claude.ai, em Conectores. A partir daí, o chat consegue usar este Mac.
4. Na página do conector, em **Tool permissions**, escolhe **Always allow**. Assim o Claude não te pede licença a cada passo. Nem todas as contas têm essa opção.

O endereço e a chave mudam de cada vez que abres a Ponte, e o Claude não deixa mudá-los num conector já criado: apaga o antigo e adiciona outro. Ela desliga-se sozinha ao fim de 2 horas sem uso.

### Endereço fixo

Se tens um endereço próprio que chegue a este Mac (o Funnel do Tailscale, por exemplo), só fazes o conector uma vez. Com a Ponte desligada, junta ao `config.json`, em `~/Library/Application Support/PonteAgente`, `"endereco": "https://o-teu-mac.exemplo.ts.net"` e `"porta": 8791`, e corre:

```bash
tailscale funnel --bg --set-path=/mcp http://127.0.0.1:8791/mcp
```

A chave passa a ser sempre a mesma. Se achares que alguém a viu, carrega em **Mudar a chave** no painel.

O claude.ai só aceita a porta 443. Se essa porta do Mac já servir outra coisa no Tailscale, não ligues o Funnel nela: abria essa coisa à internet. Usa antes a pasta `endereco/`, um programa pequeno que entra no Tailscale com um nome só da Ponte e mostra apenas o `/mcp`. Monta-se com o Go (`go build`) e corre assim:

```bash
ponte-endereco NOME PASTA-PRIVADA 127.0.0.1:8791
```

Da primeira vez escreve um endereço do Tailscale para tu autorizares o nome novo.

## O que o chat sabe de ti

Com o Mac todo ligado, cada conversa já começa a saber quem és. A Ponte junta, no teu Mac, as regras do `~/.claude/CLAUDE.md`, as memórias do Claude Code, as conversas que já tiveste com ele e as notas do Obsidian, e manda só o que fala do teu pedido: entre 4.000 e 5.500 tokens no começo e entre 30 e 900 em cada mensagem a seguir. O resto fica à distância de uma procura.

- **Serve em qualquer conta.** A noção está no Mac e não na conta: basta pôr o conector na outra conta. Os trabalhos também: escreve "continua" na outra conta e ela segue de onde esta parou.
- **Duas conversas ao mesmo tempo não se misturam**, mesmo de contas diferentes: cada uma tem a sua pasta e o seu trabalho.
- **Senhas.** Das conversas antigas ficam só as tuas mensagens e a resposta final, sem as saídas dos comandos. O que tem forma de senha ou de chave vai tapado, mas uma senha escrita de maneira estranha pode escapar. Estas cópias apagam-se quando a Ponte fecha (ou, se ela cair, quando volta a abrir).
- **As notas contam como as coisas estavam naquele dia.** O chat tem ordem para dizer de onde tirou cada facto, para ir ver antes de afirmar e para dizer "não encontrei" em vez de inventar.

## Tirar as perguntas

Com o Mac todo ligado, o painel tem o botão "Tirar todas as perguntas". A partir daí nada abre janela e não há barreira: apagar de vez, publicar, mandar mensagens, ler senhas e chaves. Só continuam travados os comandos que apagam o disco ou a tua pasta pessoal inteira. Se o chat se enganar, ou se uma página o enganar a ele, o estrago faz-se sem tu veres. O botão só existe no painel deste Mac e pede confirmação; pela internet ninguém o liga. "Voltar a perguntar" repõe tudo.

## É igual ao Claude Code?

A trabalhar no Mac, faz o mesmo. `igualdade.py` corre 31 trabalhos do dia a dia (heredocs, git, venv, saídas grandes, PDF, notebooks, comandos demorados, regras de cada projeto) e vê se o resultado é o que o Claude Code dá. A versão 3.3.0 passa em todos.

O resto não depende da Ponte e nunca vai ser igual:

- O modelo e as instruções de base são os do claude.ai. O modelo escolhes tu no chat.
- É o claude.ai que decide quanto trabalha em cada resposta e quando acaba o teu limite de uso.
- Não há subagentes, hooks nem modo de plano.
- Os ficheiros que anexas no chat não chegam ao Mac. Põe-nos numa pasta.
- Cada chamada pode demorar até 3 minutos e meio, ou 80 segundos com o endereço temporário. Um comando mais comprido continua em segundo plano, e o chat é avisado quando acaba.
- O Mac tem de estar ligado. Enquanto o chat trabalha, e até 15 minutos depois, a Ponte não o deixa adormecer sozinho.

Se queres mesmo o Claude Code no browser ou no telemóvel, usa o [Remote Control](https://code.claude.com/docs/en/remote-control): corre `claude remote-control` numa pasta deste Mac. Precisa de um plano pago.

## Como sabes que é o Claude

O painel mostra de onde veio o último pedido, e o registo guarda isso ao lado de cada comando. Depois de o Claude entrar pela primeira vez, a Ponte só aceita pedidos [dos servidores da Anthropic](https://platform.claude.com/docs/en/api/ip-addresses) ou de aparelhos da tua rede Tailscale. Se tentarem entrar de outro lado com a tua chave, recusa e avisa-te no painel. Se foste tu, há lá um botão para deixar entrar.

Duas coisas que isto não faz:

- Esses servidores são os mesmos para todos os clientes do Claude. Quem tiver o endereço e a chave ainda os pode pôr no Claude dele.
- A Ponte sabe que o pedido vem do Claude, mas não de que modelo. Isso vês no chat.

## O que pergunta e o que não pergunta

| Acesso | Pergunta? | Pode |
|---|---|---|
| ler | Não | Ler as pastas escolhidas e correr comandos que não mudam nada. Sem internet. |
| projeto | Sim, dá para autorizar 1 hora | Escrever nas pastas escolhidas, instalar pacotes, correr testes. Apagar pergunta sempre. |
| mac | Sim, sempre | Tudo o que o teu terminal pode. Lê o comando antes de autorizar. |

### Dar acesso ao Mac todo

No painel há um botão para isso. O chat passa a ler, mudar e correr o que quiser, sem perguntar. Continua a perguntar antes de apagar, publicar, mexer em senhas ou chaves, mandar mensagens, pôr programas a arrancar sozinhos ou usar poderes de administrador. Para apagar tem a ferramenta `lixo`, que não pergunta e se recupera.

Só neste modo pode clicar e escrever dentro das apps. O chat manda o comando e a Ponte escolhe o nível de acesso. Segue também o que já tens para o Claude Code: `~/.claude/CLAUDE.md`, skills, comandos e memórias. Das máquinas a que ligas por ssh, só vê os nomes. O macOS pede-te três permissões, que ligas uma vez: Acesso total ao disco, Gravação do ecrã e Acessibilidade.

**O risco:** as perguntas reconhecem o comando pelo texto. Apanham enganos, não ataques. Se uma página ou um ficheiro enganar o chat, ou se alguém tiver o endereço e a chave, pode copiar ou estragar coisas sem tu veres. Liga-o só no teu Mac e volta a uma pasta quando não precisares.

Fechar a janela, carregar em Enter ou não responder a tempo conta como **não**. Tens 40 segundos, ou 2 minutos com o endereço fixo.

Senhas, chaves e ficheiros `.env` ficam fechados. Só se abrem no acesso "mac", com o teu sim.

Se um projeto tiver `CLAUDE.md` ou `AGENTS.md`, o chat recebe essas regras quando lá entra.

## Se a conversa acabar a meio

A Ponte grava o trabalho a cada passo: o que pediste, o que decidiste, o que está feito, o que falta, os ficheiros mexidos e os últimos comandos. Não grava a conversa palavra por palavra, porque não a vê.

- Num chat novo com a Ponte ligada, escreve só `continua`. Serve com outra conta e depois de desligares a Ponte.
- Num chat sem a Ponte, copia ou descarrega o ficheiro no painel e cola-o lá.

Cada conversa é um trabalho com um número, e as mensagens seguintes ficam no mesmo. Se já se fez algo parecido, o chat recebe um resumo. Usa um chat de cada vez. Os trabalhos ficam em `~/Library/Application Support/PonteAgente/trabalhos`.

## Antes de usares, convém saberes

- Quem tiver o endereço **e** a chave consegue usar este Mac a partir de um Claude. Não os partilhes. Se tiveres dúvidas, desliga a Ponte: deixam logo de servir.
- O que o chat lê passa pela Cloudflare, que faz o túnel, e fica na tua conversa no Claude.
- Um ficheiro ou uma página que o chat leia pode ter texto escrito para o enganar. É por isso que as mudanças perguntam: se um pedido não tiver a ver com o que querias, recusa.
- No acesso "projeto" o chat tem internet e escreve na pasta. Não ponhas lá nada que não possa sair do teu Mac.
- O que ele escreve num projeto (scripts, `package.json`, configuração do git ou do editor) só fica preso à barreira enquanto é a Ponte a corrê-lo. Se o correres tu, corre com os teus poderes. Vê as mudanças antes.
- O endereço temporário é o [Quick Tunnel da Cloudflare](https://developers.cloudflare.com/tunnel/get-started/quick-tunnels/), pensado para testes e sem garantias.

## Na app Claude, sem endereço nem túnel

Se tens a app Claude para Mac, descarrega `ponte-agente.mcpb`, faz duplo clique e escolhe a pasta. As ferramentas são as mesmas e nada passa pela Cloudflare.

## Outros chats

Funciona por copiar e colar texto:

```bash
python3 ponte.py chat ~/Documents/Ponte-Teste
```

## Cópias e registo

Cada ficheiro mudado pelas ferramentas de ficheiros fica com cópia em `~/Library/Application Support/PonteAgente/copias`. Mudanças feitas por comandos do terminal não têm cópia. O registo de tudo está em `registo`, ao lado.

## Remover

1. No painel da Ponte, carrega em **Desligar**.
2. Apaga a app "Ponte Agente", na pasta Aplicações do teu utilizador.
3. Apaga a pasta `~/Library/Application Support/PonteAgente`. As cópias dos ficheiros também estão lá.
4. No claude.ai, apaga o conector.

## Para mexer no código

| Ficheiro | O que é |
|---|---|
| `ponte.py` | As ferramentas, a barreira e as janelas de autorização |
| `ponte_web.py`, `painel.html` | A ligação ao browser e o painel |
| `instalar.sh`, `index.html` | O instalador e a página |
| `testar.sh` | Corre os testes, só com ficheiros falsos e sem internet |
| `igualdade.py` | Compara a Ponte com o Claude Code, em 31 trabalhos |
| `empacotar.sh` | Gera `ponte-agente.mcpb` |

Só usa o Python que vem com as ferramentas da Apple. Se o Mac não as tiver, o instalador descarrega um Python próprio.

Projeto independente, sem ligação à Anthropic nem à Cloudflare. Licença MIT.
