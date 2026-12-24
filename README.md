# Ilha

Central de edição de vídeo para Mac e Windows: sincronizar câmeras pelo áudio, reconectar mídias, tratar voz, cortar pausas e erros, criar legendas animadas e baixar vídeos públicos. Inclui um painel para o Premiere Pro.

- `app/`: o aplicativo (Python, com janela WebKit no Mac).
- `app/leg/`: o motor de legendas.
- `painel-premiere/`: o painel UXP do Premiere.

## O que não está no repositório

- O Python embutido e os programas `ffmpeg`, `ffprobe` e `whisper-cli`, que ficam em `python/` e `bin/` no app instalado.
- O `yt-dlp.pyz`, que fica em `app/baixar/`. Baixe em <https://github.com/yt-dlp/yt-dlp/releases>.
- As fontes Switzer, Clash Display e Clash Grotesk. Baixe em <https://www.fontshare.com>.

O código do servidor de assinaturas também não está aqui.

## Terceiros

As fontes incluídas mantêm as licenças que as acompanham em `app/fontes/` e `app/leg/fonts/`.

## Assinatura

O app pede login por e-mail em um servidor próprio, que não faz parte deste repositório. Defina o endereço do seu em `ILHA_SERVIDOR`; o padrão é `http://127.0.0.1:8787`.

## Licença

O código deste repositório está sob a licença MIT (veja `LICENSE`). Os itens de terceiros seguem as licenças deles.
