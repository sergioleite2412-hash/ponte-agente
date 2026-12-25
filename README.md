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

O endereço e a chave mudam de cada vez que abres a Ponte, e o Claude não deixa mudá-los num conector já criado: apaga o antigo e adiciona outro. Ela desliga-se sozinha ao fim de 2 horas sem uso.

## O que pergunta e o que não pergunta

| Acesso | Pergunta? | Pode |
|---|---|---|
| ler | Não | Ler as pastas escolhidas e correr comandos que não mudam nada. Sem internet. |
| projeto | Sim, dá para autorizar 1 hora | Escrever nas pastas escolhidas, instalar pacotes, correr testes. Apagar pergunta sempre. |
| mac | Sim, sempre | Tudo o que o teu terminal pode. Lê o comando antes de autorizar. |

Fechar a janela, carregar em Enter ou não responder em 40 segundos conta como **não**.

Senhas, chaves e ficheiros `.env` ficam fechados. Só se abrem no acesso "mac", com o teu sim.

## Antes de usares, convém saberes

- Quem tiver o endereço **e** a chave consegue usar este Mac como o chat. Não os partilhes. Se tiveres dúvidas, desliga a Ponte: deixam logo de servir.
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
| `empacotar.sh` | Gera `ponte-agente.mcpb` |

Só usa o Python que vem com as ferramentas da Apple. Se o Mac não as tiver, o instalador descarrega um Python próprio.

Projeto independente, sem ligação à Anthropic nem à Cloudflare. Licença MIT.
