<img src="assets/icone.png" width="72" alt="">

# Baixador de Vídeos

Interface gráfica para Windows feita sobre o [yt-dlp](https://github.com/yt-dlp/yt-dlp). Cole o link do YouTube, escolha 720p ou 1080p e receba um arquivo MP4. O programa instala e atualiza sozinho tudo o que precisa.

**[⬇ Baixar o BaixadorDeVideos.exe](https://github.com/Tjwj113/baixador-de-videos/releases/latest)** · Windows 10/11 · não precisa de Python

> Projeto independente. Não é afiliado ao yt-dlp. O programa baixa as versões oficiais do yt-dlp, do Deno e do FFmpeg e as usa como estão.

![Tela de download](docs/screenshots/baixar.png)

## Recursos

- **Download em 720p ou 1080p**, sempre salvo em MP4 (o FFmpeg converte quando necessário).
- **Legendas em português e/ou inglês embutidas no MP4.** Usa a legenda do criador do vídeo; se ela não existir, usa a automática ou a tradução automática do YouTube. Ótimo para tutoriais em inglês.
- **Instalação automática** do yt-dlp, do Deno e do FFmpeg, com verificação SHA-256 de cada arquivo baixado. Cada executável novo é testado antes de substituir o que já funciona.
- **Progresso por etapa**: Lendo, Baixando, Juntando e Pronto. O medidor fica âmbar quando o programa está numa tentativa de recuperação.
- **Recuperação automática do HTTP 403**: tenta uma versão Nightly temporária do yt-dlp e outros clientes do YouTube (TV, android_vr, web_embedded e HLS), sem trocar a sua versão estável.
- **PO Token opcional** através do plugin [bgutil](https://github.com/Brainicism/bgutil-ytdlp-pot-provider), usando o Deno que já está instalado. Não precisa de Docker.
- **Cookies do navegador opcionais** para vídeos que pedem login. Se o navegador bloquear a leitura, o programa tenta de novo sem cookies.
- **Atualização do próprio programa** em Recursos: baixa a versão nova da release, confere o SHA-256, roda o autoteste e reabre já atualizado. Ao abrir, o programa avisa no máximo uma vez por dia quando há versão nova, mas nunca atualiza sozinho.
- **Diagnóstico em português** para os erros mais comuns, log técnico persistente e relatório de diagnóstico, que não inclui cookies nem senhas.

![Tela de recursos](docs/screenshots/recursos.png)

## Como usar

1. Baixe o **`BaixadorDeVideos.exe`** na [página de releases](https://github.com/Tjwj113/baixador-de-videos/releases/latest) e abra.
2. Na primeira vez, abra **Recursos** e clique em **Instalar / atualizar tudo**. O programa baixa o yt-dlp, o Deno e o FFmpeg oficiais (cerca de 150 MB).
3. Volte para **Baixar**, cole o link e clique em **Baixar vídeo**. O Enter também inicia o download.

Requer Windows 10 ou 11 x64.

### "O Windows protegeu o computador"

O `.exe` ainda não tem assinatura digital, então o SmartScreen pode avisar na primeira vez. Clique em **Mais informações → Executar assim mesmo**. Para conferir se o arquivo é o mesmo publicado aqui, compare o SHA-256 com o arquivo `.sha256` da release:

```powershell
Get-FileHash .\BaixadorDeVideos.exe -Algorithm SHA256
```

Se preferir, rode direto pelo código-fonte (veja abaixo).

### Rodar pelo código-fonte

Requer [Python 3.10 ou mais novo](https://www.python.org/downloads/) (o Tkinter já vem no instalador oficial). Não há dependências pip.

```bash
python baixador_youtube.py
```

### Gerar o .exe

```powershell
.\build.ps1
```

O script cria um ambiente virtual, roda os autotestes, gera `dist\BaixadorDeVideos.exe` com o PyInstaller e grava o SHA-256 ao lado.

### Legendas no VLC

Em **Baixar**, escolha a legenda: *Sem legenda*, *Português*, *Inglês* ou *Português + Inglês*. A legenda vai dentro do MP4 e começa desligada. No VLC, ligue em **Legenda → Faixa de legenda** ou apertando a tecla **V**, que também alterna entre os idiomas. Para guardar também um arquivo `.srt` ao lado do vídeo, ative a opção em **Recursos → Legendas**.

A tradução automática do YouTube costuma dar para entender bem um tutorial, mas um termo técnico ou outro pode sair estranho.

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

## Desafios técnicos

- **Recuperação de HTTP 403 em cadeia.** Quando o YouTube recusa a mídia, o programa percorre rotas em ordem de custo: Nightly temporária, PO Token, MP4 progressivo, clientes TV, android_vr e web_embedded, e por fim HLS. Se tudo falhar, um diagnóstico verbose mostra se o bloqueio exige PO Token.
- **Atualização segura de executáveis.** Cada download é conferido por SHA-256 (o `digest` da API do GitHub ou o checksum oficial). O executável novo é testado antes da troca, e a troca é atômica, com backup do anterior.
- **Interface que não trava.** Downloads e instalações rodam em threads. A interface é atualizada só pela thread do Tk (`after`), e o cancelamento encerra a árvore de processos inteira.
- **Interface própria em Tkinter.** Tema `ttk` customizado, suporte à escala do Windows (DPI) e um medidor desenhado em Canvas que acompanha as etapas reais do yt-dlp.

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
