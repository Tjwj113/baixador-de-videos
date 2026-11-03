# Baixador de Vídeos do YouTube

Interface gráfica para Windows feita sobre o [yt-dlp](https://github.com/yt-dlp/yt-dlp). Cole o link, escolha 720p ou 1080p e receba um arquivo MP4. O programa instala e atualiza sozinho tudo o que precisa.

> Projeto independente. Não é afiliado ao yt-dlp. O programa baixa as versões oficiais do yt-dlp, do Deno e do FFmpeg e as usa como estão.

![Tela de download](docs/screenshots/baixar.png)

## Recursos

- **Download em 720p ou 1080p**, sempre salvo em MP4 (o FFmpeg converte quando necessário).
- **Instalação automática** do yt-dlp, do Deno e do FFmpeg, com verificação SHA-256 de cada arquivo baixado. Cada executável novo é testado antes de substituir o que já funciona.
- **Progresso por etapa**: Lendo, Baixando, Juntando e Pronto. O medidor fica âmbar quando o programa está numa tentativa de recuperação.
- **Recuperação automática do HTTP 403**: tenta uma versão Nightly temporária do yt-dlp e outros clientes do YouTube (TV, android_vr, web_embedded e HLS), sem trocar a sua versão estável.
- **PO Token opcional** através do plugin [bgutil](https://github.com/Brainicism/bgutil-ytdlp-pot-provider), usando o Deno que já está instalado. Não precisa de Docker.
- **Cookies do navegador opcionais** para vídeos que pedem login. Se o navegador bloquear a leitura, o programa tenta de novo sem cookies.
- **Diagnóstico em português** para os erros mais comuns, log técnico persistente e relatório de diagnóstico, que não inclui cookies nem senhas.

![Tela de recursos](docs/screenshots/recursos.png)

## Requisitos

- Windows 10 ou 11 (x64; o FFmpeg automático é só para x64)
- [Python 3.10 ou mais novo](https://www.python.org/downloads/). O Tkinter já vem com o instalador oficial.

Não há dependências pip.

## Como usar

1. Baixe o arquivo `baixador_youtube.py`.
2. Dê dois cliques nele ou rode:
   ```bash
   python baixador_youtube.py
   ```
3. Na primeira vez, abra **Recursos** e clique em **Instalar / atualizar tudo**.
4. Volte para **Baixar**, cole o link e clique em **Baixar vídeo**. O Enter também inicia o download.

### Cookies e login

Deixe a opção de cookies **desligada** para vídeos públicos. Ligue só para vídeos com restrição de idade ou que exigem conta. No Windows, use o **Firefox**: Chrome, Edge e Brave travam e criptografam os cookies, e o yt-dlp normalmente não consegue lê-los.

## Onde ficam os arquivos

| O quê | Local |
|---|---|
| Configuração | `%APPDATA%\BaixadorYouTube\config.json` |
| Log | `%APPDATA%\BaixadorYouTube\baixador.log` |
| yt-dlp, Deno, FFmpeg | `%APPDATA%\BaixadorYouTube\bin\` |

Executáveis colocados na mesma pasta do `.py` também são reconhecidos.

![Log técnico](docs/screenshots/log.png)

## Autoteste

Verifica a montagem dos comandos e os detectores de erro sem abrir a janela:

```bash
python baixador_youtube.py --self-test
```

## Créditos

- [yt-dlp](https://github.com/yt-dlp/yt-dlp) (Unlicense): faz todo o trabalho de download.
- [Deno](https://deno.com) (MIT): runtime JavaScript usado pelo yt-dlp para os desafios do YouTube.
- [FFmpeg](https://ffmpeg.org), builds de [gyan.dev](https://www.gyan.dev/ffmpeg/builds/) (GPL): junta áudio e vídeo e converte para MP4.
- [bgutil-ytdlp-pot-provider](https://github.com/Brainicism/bgutil-ytdlp-pot-provider): provedor opcional de PO Token.

Nenhum desses programas é distribuído neste repositório. Todos são baixados das fontes oficiais quando você pede.

## Aviso

Use apenas para baixar conteúdo que você tenha permissão para salvar. Respeite os direitos autorais e os termos de uso dos sites.

## Licença

[MIT](LICENSE) © 2026 Matheus Marinho
