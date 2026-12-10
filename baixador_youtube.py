#!/usr/bin/env python3
r"""
Baixador de Vídeos do YouTube - v5.0
====================================
Interface simples para Windows usando yt-dlp, Deno e FFmpeg.

Principais recursos:
- Download em 720p ou 1080p.
- Pasta de destino persistente.
- Status simplificado e log técnico persistente.
- Central de Recursos dentro da interface.
- Verificação de versões e atualizações com um clique.
- Instalação/atualização automática de yt-dlp, Deno e FFmpeg no Windows.
- Verificação SHA-256 dos downloads.
- Cancelamento do download de vídeo e da manutenção de recursos.
- Modo opcional de cookies do navegador para bloqueios de login.
- Canal yt-dlp Estável/Nightly, Nightly temporário e matriz automática de recuperação para HTTP 403.
- Saída final sempre em MP4, com conversão pelo FFmpeg quando necessária.
- Legendas (manual, automática ou traduzida) embutidas no MP4, em português e/ou inglês.
- Diagnóstico verbose automático quando todas as rotas sem PO Token falham.
- Suporte opcional a PO Token via bgutil em modo script com o Deno já instalado.
- Teste real de carregamento/saúde do PO Token Provider pelo yt-dlp.
- PO Token priorizado após Nightly quando disponível; cliente TV testa mídia completa.
- Rotação automática do log e recuperação de executáveis alternativos.
- Teste do executável novo antes de substituir a versão funcional.

Arquivos/configurações persistentes no Windows:
    %APPDATA%\BaixadorYouTube\config.json
    %APPDATA%\BaixadorYouTube\baixador.log
    %APPDATA%\BaixadorYouTube\bin\

O programa também reconhece executáveis colocados na mesma pasta deste .py.
Use apenas para baixar conteúdo que você tenha permissão para salvar.
"""

from __future__ import annotations

import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
import zipfile
import tkinter as tk
import tkinter.font as tkfont
from dataclasses import dataclass
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from typing import Callable

APP_TITLE = "Baixador de Vídeos do YouTube"
APP_VERSION = "5.0"
DENO_MIN = (2, 3, 0)
NODE_MIN = (22, 0, 0)
LOG_MAX_BYTES = 2 * 1024 * 1024
LOG_BACKUPS = 3
NAVEGADORES_COOKIES = ("firefox", "chrome", "edge", "brave", "chromium", "opera", "vivaldi")
CANAIS_YTDLP = {
    "Estável": "yt-dlp/yt-dlp",
    "Nightly (compatibilidade)": "yt-dlp/yt-dlp-nightly-builds",
}
CANAL_YTDLP_PADRAO = "Estável"
GITHUB_CACHE_TTL = 300
POT_PROVIDER_REPO = "Brainicism/bgutil-ytdlp-pot-provider"
POT_PROVIDER_PLUGIN_ASSET = "bgutil-ytdlp-pot-provider.zip"
# Atualização do próprio programa (releases deste repositório).
APP_REPO = "Tjwj113/baixador-de-videos"
APP_ASSET_EXE = "BaixadorDeVideos.exe"
APP_ASSET_PY = "baixador_youtube.py"
APP_VERIFICACAO_INTERVALO = 24 * 3600  # verificação silenciosa: no máximo 1x por dia
_GITHUB_RELEASE_CACHE: dict[str, tuple[float, dict]] = {}
_GITHUB_CACHE_LOCK = threading.Lock()

QUALIDADES = {
    "HD (720p)": (
        "bv*[height<=720][vcodec^=avc1][ext=mp4]+ba[acodec^=mp4a][ext=m4a]/"
        "bv*[height<=720][ext=mp4]+ba[ext=m4a]/"
        "b[height<=720][ext=mp4]/"
        "bv*[height<=720]+ba/b[height<=720]"
    ),
    "Full HD (1080p)": (
        "bv*[height<=1080][vcodec^=avc1][ext=mp4]+ba[acodec^=mp4a][ext=m4a]/"
        "bv*[height<=1080][ext=mp4]+ba[ext=m4a]/"
        "b[height<=1080][ext=mp4]/"
        "bv*[height<=1080]+ba/b[height<=1080]"
    ),
}

# Formatos de compatibilidade usados apenas depois de HTTP 403 persistente.
# O cliente web_safari fornece HLS (m3u8), que atualmente pode evitar a rota
# GVS direta responsável por alguns 403. O modo normal continua prioritário.
QUALIDADES_HLS = {
    "HD (720p)": (
        "b[height<=720][vcodec^=avc1]/b[height<=720]/"
        "bv*[height<=720][vcodec^=avc1]+ba/bv*[height<=720]+ba"
    ),
    "Full HD (1080p)": (
        "b[height<=1080][vcodec^=avc1]/b[height<=1080]/"
        "bv*[height<=1080][vcodec^=avc1]+ba/bv*[height<=1080]+ba"
    ),
}

# Fallback de arquivo único. Em alguns vídeos o formato progressivo MP4 usa uma
# rota diferente dos fluxos DASH separados e pode continuar disponível quando
# um formato como 298+140 é recusado pelo CDN.
QUALIDADES_PROGRESSIVAS = {
    "HD (720p)": (
        "b[ext=mp4][height<=720][vcodec!=none][acodec!=none]/"
        "b[height<=720][vcodec!=none][acodec!=none]"
    ),
    "Full HD (1080p)": (
        "b[ext=mp4][height<=1080][vcodec!=none][acodec!=none]/"
        "b[height<=1080][vcodec!=none][acodec!=none]"
    ),
}

# Legendas: rótulo na tela -> códigos pedidos ao yt-dlp. Só códigos exatos (nada
# de "all" ou "pt.*"): pedir muitos idiomas faz o YouTube responder 429.
# A legenda manual tem prioridade; a automática/traduzida entra só se faltar.
# Tradução automática do YouTube aparece como "<destino>-<origem>": "pt-en" é
# português traduzido do inglês (o caso dos tutoriais em inglês).
LEGENDAS = {
    "Sem legenda": [],
    "Português": ["pt-BR", "pt", "pt-en"],
    "Inglês": ["en", "en-US"],
    "Português + Inglês": ["pt-BR", "pt", "pt-en", "en", "en-US"],
}
LEGENDA_PADRAO = "Sem legenda"
# Códigos de tradução automática (o YouTube limita esses pedidos com mais força).
TRADUCOES_AUTOMATICAS = {"pt-en"}
NOMES_IDIOMAS = {"pt": "Português", "en": "Inglês", "es": "Espanhol"}


def nome_idioma(codigo: str) -> str:
    """'pt-BR' -> 'Português'; 'en-orig' -> 'Inglês'; desconhecido volta como veio."""
    return NOMES_IDIOMAS.get((codigo or "").split("-")[0].lower(), codigo)

EMPACOTADO = bool(getattr(sys, "frozen", False))
# No .exe do PyInstaller, __file__ aponta para a pasta temporária de extração;
# os executáveis "ao lado do programa" ficam na pasta do próprio .exe.
PASTA_SCRIPT = Path(sys.executable).resolve().parent if EMPACOTADO else Path(__file__).resolve().parent
# Arquivos embutidos no .exe (ícone) ficam em sys._MEIPASS.
PASTA_ARQUIVOS_APP = Path(getattr(sys, "_MEIPASS", PASTA_SCRIPT))
ARQUIVO_ICONE = PASTA_ARQUIVOS_APP / "assets" / "icone.ico"
USER_AGENT = f"BaixadorYouTube/{APP_VERSION} (+https://github.com/yt-dlp/yt-dlp)"


def pasta_dados_app() -> Path:
    if os.name == "nt":
        base = Path(os.environ.get("APPDATA") or Path.home())
        pasta = base / "BaixadorYouTube"
    else:
        base = Path(os.environ.get("XDG_CONFIG_HOME") or (Path.home() / ".config"))
        pasta = base / "baixador_youtube"
    pasta.mkdir(parents=True, exist_ok=True)
    return pasta


PASTA_DADOS = pasta_dados_app()
PASTA_COMPONENTES = PASTA_DADOS / "bin"
PASTA_COMPONENTES.mkdir(parents=True, exist_ok=True)
ARQUIVO_CONFIG = PASTA_DADOS / "config.json"
ARQUIVO_LOG = PASTA_DADOS / "baixador.log"
YTDLP_NIGHTLY_RECOVERY = PASTA_COMPONENTES / "yt-dlp-nightly-recuperacao.exe"
POT_PROVIDER_HOME = PASTA_DADOS / "pot-provider"
POT_PROVIDER_SERVER = POT_PROVIDER_HOME / "server"
POT_PROVIDER_VERSION_FILE = POT_PROVIDER_HOME / "version.json"
PASTA_YTDLP_PLUGINS = (Path(os.environ.get("APPDATA") or Path.home()) / "yt-dlp" / "plugins") if os.name == "nt" else (Path.home() / ".config" / "yt-dlp" / "plugins")
POT_PROVIDER_PLUGIN_PATH = PASTA_YTDLP_PLUGINS / POT_PROVIDER_PLUGIN_ASSET


@dataclass
class ComponenteInfo:
    nome: str
    caminho: str | None = None
    versao_instalada: str = "—"
    versao_latest: str = "Não verificada"
    estado: str = "Verificando..."
    origem: str = "—"


# ---------------------------------------------------------------------------
# Funções puras / utilitárias
# ---------------------------------------------------------------------------

def kwargs_sem_janela(novo_grupo: bool = False) -> dict:
    kwargs: dict = {}
    if os.name == "nt":
        flags = subprocess.CREATE_NO_WINDOW
        if novo_grupo:
            flags |= subprocess.CREATE_NEW_PROCESS_GROUP
        kwargs["creationflags"] = flags
    return kwargs


def candidatos_programa(nome: str) -> list[tuple[str, str]]:
    """Lista candidatos sem deixar um executável quebrado esconder outro funcional."""
    nomes = [f"{nome}.exe", nome] if os.name == "nt" else [nome, f"{nome}.exe"]
    vistos: set[str] = set()
    saida: list[tuple[str, str]] = []

    for pasta, origem in ((PASTA_COMPONENTES, "Gerenciado pelo programa"), (PASTA_SCRIPT, "Pasta do programa")):
        for candidato in nomes:
            caminho = pasta / candidato
            if caminho.is_file():
                absoluto = str(caminho.resolve())
                chave = os.path.normcase(absoluto)
                if chave not in vistos:
                    vistos.add(chave)
                    saida.append((absoluto, origem))

    encontrado = shutil.which(nome)
    if encontrado:
        absoluto = str(Path(encontrado).resolve())
        chave = os.path.normcase(absoluto)
        if chave not in vistos:
            saida.append((absoluto, "PATH do sistema"))
    return saida


def localizar_programa(nome: str) -> tuple[str | None, str]:
    """Compatibilidade: devolve o primeiro candidato; a aplicação testa todos."""
    candidatos = candidatos_programa(nome)
    return candidatos[0] if candidatos else (None, "Não encontrado")


def executar_curto(comando: list[str], timeout: int = 8) -> tuple[bool, str]:
    try:
        resultado = subprocess.run(
            comando,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            errors="replace",
            timeout=timeout,
            **kwargs_sem_janela(),
        )
        saida = (resultado.stdout or "").strip()
        primeira = saida.splitlines()[0] if saida else "sem saída"
        return resultado.returncode == 0, primeira
    except Exception as erro:
        return False, str(erro)


_RE_ANSI = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")


def remover_ansi(texto: str) -> str:
    """Remove códigos de cor de terminal (ex.: saída do Deno) antes de gravar no log."""
    return _RE_ANSI.sub("", texto or "")


def versao_numerica(texto: str) -> tuple[int, int, int] | None:
    achado = re.search(r"(?<!\d)(\d+)\.(\d+)(?:\.(\d+))?", texto or "")
    if not achado:
        return None
    return tuple(int(x or 0) for x in achado.groups())


def versao_ytdlp(texto: str) -> tuple[int, int, int, int] | None:
    """Versão do yt-dlp: estável AAAA.MM.DD ou nightly AAAA.MM.DD.HHMMSS."""
    achado = re.search(r"(?<!\d)(\d{4})\.(\d{1,2})\.(\d{1,2})(?:\.(\d+))?", texto or "")
    if not achado:
        return None
    ano, mes, dia, build = achado.groups()
    return int(ano), int(mes), int(dia), int(build or 0)


def comparar_versoes_ytdlp(instalada: str, latest: str) -> int | None:
    a = versao_ytdlp(instalada)
    b = versao_ytdlp(latest)
    if a is None or b is None:
        return None
    return (a > b) - (a < b)


def comparar_versoes(instalada: str, latest: str) -> int | None:
    """-1 instalada antiga, 0 igual, 1 instalada maior; None se não interpretar."""
    a = versao_numerica(instalada)
    b = versao_numerica(latest)
    if a is None or b is None:
        return None
    return (a > b) - (a < b)


def sha256_arquivo(caminho: str | Path) -> str:
    h = hashlib.sha256()
    with open(caminho, "rb") as arquivo:
        for bloco in iter(lambda: arquivo.read(1024 * 1024), b""):
            h.update(bloco)
    return h.hexdigest().lower()


def extrair_hash(texto: str, nome_arquivo: str | None = None) -> str | None:
    """Extrai SHA-256 de formatos GNU, BSD e textos simples.

    Exemplos aceitos:
      <hash>  arquivo.zip
      <hash> *arquivo.zip
      SHA256 (arquivo.zip) = <hash>
      sha256:<hash>
    """
    texto = texto or ""
    nome_base = Path(nome_arquivo).name.lower() if nome_arquivo else None

    for linha in texto.splitlines():
        linha_limpa = linha.strip()
        if not linha_limpa:
            continue

        hashes = re.findall(r"(?i)(?<![0-9a-f])([0-9a-f]{64})(?![0-9a-f])", linha_limpa)
        if not hashes:
            continue

        if nome_base is None:
            return hashes[0].lower()

        # Só aceita a linha se ela mencionar o arquivo esperado. Isso evita
        # selecionar acidentalmente o hash de outro asset numa lista de somas.
        if nome_base in linha_limpa.lower():
            return hashes[0].lower()

    # Alguns endpoints devolvem apenas "sha256:<hash>" sem nome de arquivo.
    if nome_base is None:
        achado = re.search(r"(?i)sha256\s*:\s*([0-9a-f]{64})", texto)
        if achado:
            return achado.group(1).lower()
    return None


def abrir_no_sistema(caminho: str | Path) -> None:
    caminho = str(caminho)
    if os.name == "nt":
        os.startfile(caminho)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        subprocess.Popen(["open", caminho])
    else:
        subprocess.Popen(["xdg-open", caminho])


def requisicao(url: str) -> urllib.request.Request:
    return urllib.request.Request(
        url,
        headers={
            "User-Agent": USER_AGENT,
            "Accept": "application/vnd.github+json, application/json, text/plain, */*",
        },
    )


def baixar_texto(url: str, timeout: int = 20, tentativas: int = 3) -> str:
    ultimo_erro: Exception | None = None
    for tentativa in range(max(1, tentativas)):
        try:
            with urllib.request.urlopen(requisicao(url), timeout=timeout) as resposta:
                return resposta.read().decode("utf-8", errors="replace")
        except urllib.error.HTTPError as erro:
            ultimo_erro = erro
            # 4xx normalmente não melhora ao repetir imediatamente; 429 pode ser
            # temporário, mas insistir em sequência tende a piorar o bloqueio.
            if 400 <= erro.code < 500:
                break
        except (urllib.error.URLError, TimeoutError, OSError) as erro:
            ultimo_erro = erro
        if tentativa + 1 < tentativas:
            time.sleep(0.6 * (2 ** tentativa))
    raise RuntimeError(f"Falha de rede ao acessar {url}: {ultimo_erro}")


def github_release_latest(repo: str) -> dict:
    agora = time.monotonic()
    with _GITHUB_CACHE_LOCK:
        cache = _GITHUB_RELEASE_CACHE.get(repo)
        if cache and agora - cache[0] < GITHUB_CACHE_TTL:
            return cache[1]

    try:
        dados = json.loads(baixar_texto(f"https://api.github.com/repos/{repo}/releases/latest", timeout=20))
    except Exception as erro:
        raise RuntimeError(f"Não foi possível consultar a release de {repo}: {erro}") from erro
    if not isinstance(dados, dict):
        raise RuntimeError(f"Resposta inválida do GitHub para {repo}.")
    tag = str(dados.get("tag_name") or "").strip()
    if not tag:
        raise RuntimeError(f"GitHub não retornou a versão mais recente de {repo}.")
    if not isinstance(dados.get("assets"), list):
        raise RuntimeError(f"GitHub não retornou a lista de arquivos da release de {repo}.")

    with _GITHUB_CACHE_LOCK:
        _GITHUB_RELEASE_CACHE[repo] = (agora, dados)
    return dados


def github_latest(repo: str) -> str:
    return str(github_release_latest(repo).get("tag_name") or "").strip().lstrip("v")


def github_asset_latest(repo: str, nome_asset: str) -> tuple[str, str, str]:
    """Retorna (versão, URL, sha256) de um asset da release mais recente.

    Prioriza o campo `digest` fornecido pela API do GitHub. Se ele não estiver
    disponível, usa um asset .sha256sum/.sha256 da MESMA release como fallback.
    """
    release = github_release_latest(repo)
    versao = str(release.get("tag_name") or "").strip().lstrip("v")
    assets = release.get("assets") or []

    alvo = next((a for a in assets if str(a.get("name") or "") == nome_asset), None)
    if not alvo:
        raise RuntimeError(f"Asset oficial não encontrado no GitHub: {nome_asset}")

    url = str(alvo.get("browser_download_url") or "").strip()
    if not url:
        raise RuntimeError(f"GitHub não retornou a URL de download de {nome_asset}.")

    digest = str(alvo.get("digest") or "").strip()
    achado = re.fullmatch(r"(?i)sha256:([0-9a-f]{64})", digest)
    if achado:
        return versao, url, achado.group(1).lower()

    # Fallback compatível com releases antigas ou APIs que não exponham digest.
    nomes_checksum = (f"{nome_asset}.sha256sum", f"{nome_asset}.sha256")
    checksum_asset = next(
        (a for a in assets if str(a.get("name") or "") in nomes_checksum),
        None,
    )
    if checksum_asset:
        checksum_url = str(checksum_asset.get("browser_download_url") or "").strip()
        if checksum_url:
            texto = baixar_texto(checksum_url, timeout=20)
            esperado = extrair_hash(texto, nome_asset) or extrair_hash(texto)
            if esperado:
                return versao, url, esperado

    raise RuntimeError(
        f"GitHub não forneceu um SHA-256 verificável para {nome_asset}. "
        "O arquivo não será instalado por segurança."
    )


def github_tag_commit(repo: str, tag: str) -> str:
    ultimo_erro: Exception | None = None
    ref = None
    for candidato in (tag, f"v{tag}" if not tag.startswith("v") else tag[1:]):
        try:
            ref = json.loads(baixar_texto(
                f"https://api.github.com/repos/{repo}/git/ref/tags/{urllib.parse.quote(candidato, safe='')}",
                timeout=20,
            ))
            break
        except Exception as erro:
            ultimo_erro = erro
    if not isinstance(ref, dict):
        raise RuntimeError(f"Não foi possível localizar a tag {tag} de {repo}: {ultimo_erro}")
    obj = ref.get("object") or {}
    sha = str(obj.get("sha") or "").strip()
    tipo = str(obj.get("type") or "").strip()
    if tipo == "tag" and sha:
        tag_obj = json.loads(baixar_texto(f"https://api.github.com/repos/{repo}/git/tags/{sha}", timeout=20))
        obj = tag_obj.get("object") or {}
        sha = str(obj.get("sha") or "").strip()
        tipo = str(obj.get("type") or "").strip()
    if tipo != "commit" or not re.fullmatch(r"[0-9a-fA-F]{40}", sha):
        raise RuntimeError(f"Não foi possível resolver a tag {tag} de {repo} para um commit.")
    return sha.lower()


# ---------------------------------------------------------------------------
# Atualização do próprio programa
# ---------------------------------------------------------------------------

class SemVersaoNova(RuntimeError):
    """A release publicada não é mais nova que a versão em uso."""

    def __init__(self, mensagem: str, versao_publicada: str = "") -> None:
        super().__init__(mensagem)
        self.versao_publicada = versao_publicada


# O autoteste da versão nova recebe a versão que a release diz ter. Se o arquivo
# se identificar com outra (tag e APP_VERSION diferentes), ele sai com este
# código e a atualização é recusada, em vez de entrar num ciclo de "versão nova".
CODIGO_VERSAO_DIFERENTE = 3
ARG_VERSAO_ESPERADA = "--versao-esperada"


def valor_argumento(argv: list[str], nome: str) -> str | None:
    """'--nome valor' ou '--nome=valor'; None se o argumento não vier."""
    for indice, item in enumerate(argv):
        if item == nome and indice + 1 < len(argv):
            return argv[indice + 1]
        if item.startswith(nome + "="):
            return item.split("=", 1)[1]
    return None


def arquivo_programa_atual() -> Path:
    """O .exe em uso (versão empacotada) ou o próprio .py."""
    return Path(sys.executable).resolve() if EMPACOTADO else Path(__file__).resolve()


def asset_atualizacao_app() -> str:
    return APP_ASSET_EXE if EMPACOTADO else APP_ASSET_PY


def app_versao_mais_nova(latest: str, atual: str = APP_VERSION) -> bool:
    """True só se `latest` for claramente maior que a versão em uso (4.10 > 4.9)."""
    return comparar_versoes(atual, latest) == -1


def caminho_programa_novo(atual: Path) -> Path:
    # Mantém a extensão no fim (.exe/.py) para o arquivo poder ser executado no autoteste.
    return atual.with_name(f"{atual.stem}.novo{atual.suffix}")


def caminho_programa_antigo(atual: Path) -> Path:
    return atual.with_name(f"{atual.name}.old")


def comando_programa(caminho: Path, *args: str, isolado: bool = False) -> list[str]:
    if caminho.suffix.lower() == ".py":
        return [sys.executable, *(["-I"] if isolado else []), str(caminho), *args]
    return [str(caminho), *args]


def flags_processo_desanexado() -> dict:
    """O programa reaberto não fica preso ao processo que está fechando."""
    if os.name == "nt":
        return {"creationflags": subprocess.DETACHED_PROCESS | subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def ambiente_programa_filho() -> dict[str, str]:
    """Ambiente para abrir OUTRO .exe do PyInstaller a partir deste.

    Sem isso, o .exe novo herda as variáveis do atual e pode tentar usar a
    pasta temporária de extração do .exe antigo, que some quando ele fecha.
    """
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith(("_PYI_", "_MEIPASS"))}
    env["PYINSTALLER_RESET_ENVIRONMENT"] = "1"
    return env


def pasta_permite_escrita(pasta: Path) -> bool:
    try:
        fd, teste = tempfile.mkstemp(prefix=".baixador_teste_", dir=str(pasta))
        os.close(fd)
        os.remove(teste)
        return True
    except OSError:
        return False


def trocar_arquivo_programa(novo: Path, atual: Path) -> Path:
    """Coloca `novo` no lugar de `atual` e devolve o caminho do antigo (.old).

    O Windows não deixa sobrescrever um .exe em execução, mas deixa renomeá-lo.
    Se a segunda etapa falhar, o arquivo original volta para o lugar.
    """
    antigo = caminho_programa_antigo(atual)
    if antigo.exists():
        try:
            antigo.unlink()
        except OSError:
            antigo = atual.with_name(f"{atual.name}.{int(time.time())}.old")
    os.replace(atual, antigo)
    try:
        os.replace(novo, atual)
    except Exception:
        os.replace(antigo, atual)
        raise
    return antigo


def limpar_restos_atualizacao(atual: Path, tentativas: int = 10, espera: float = 1.0) -> None:
    """Apaga o .old (e .novo abandonado) deixados por uma atualização.

    Logo após reiniciar, o processo antigo pode ainda estar saindo e segurar o
    arquivo; por isso tenta algumas vezes.
    """
    try:
        antigos = [p for p in atual.parent.iterdir() if p.name.startswith(atual.name) and p.name.endswith(".old")]
    except OSError:
        antigos = []
    alvos = list(antigos)
    novo = caminho_programa_novo(atual)
    try:
        # Recente = outra janela do programa pode estar no meio de uma atualização.
        if novo.exists() and time.time() - novo.stat().st_mtime > 15 * 60:
            alvos.append(novo)
    except OSError:
        pass
    for alvo in alvos:
        for tentativa in range(tentativas):
            try:
                if alvo.exists():
                    alvo.unlink()
                break
            except OSError:
                if tentativa + 1 < tentativas:
                    time.sleep(espera)


def extrair_zip_seguro(caminho_zip: str | Path, destino: str | Path) -> None:
    destino = Path(destino).resolve()
    with zipfile.ZipFile(caminho_zip, "r") as z:
        for membro in z.infolist():
            alvo = (destino / membro.filename).resolve()
            try:
                alvo.relative_to(destino)
            except ValueError as erro:
                raise RuntimeError("ZIP contém caminho inseguro e foi recusado.") from erro
        z.extractall(destino)


def detectar_arquitetura_windows() -> str:
    maquina = platform.machine().lower()
    if maquina in ("arm64", "aarch64"):
        return "arm64"
    if maquina in ("amd64", "x86_64", "x64"):
        return "x64"
    raise RuntimeError(f"Arquitetura do Windows não suportada automaticamente: {maquina}")


# ---------------------------------------------------------------------------
# Tema visual
# ---------------------------------------------------------------------------
COR = {
    "grafite": "#18202B",       # barra lateral
    "grafite_2": "#232E3D",     # item ativo / hover da barra lateral
    "grafite_txt": "#94A1B2",
    "grafite_claro": "#D5DCE6",
    "nevoa": "#EEF1F5",         # fundo
    "papel": "#FFFFFF",         # cartões
    "borda": "#DCE1E8",
    "hover": "#F4F6F9",
    "cobalto": "#2F5BEA",       # ação e progresso
    "cobalto_escuro": "#2249C4",
    "cobalto_off": "#A9B8E8",
    "menta": "#1F9D74",         # OK
    "ambar": "#C98404",         # aviso / recuperação
    "tijolo": "#C2412D",        # erro
    "texto": "#1C2430",
    "cinza": "#5B6676",
    "cinza_off": "#A3ACB9",
}


def cor_do_estado(texto: str) -> str:
    """Cor da pílula/ponto a partir do texto de estado já usado pela lógica."""
    t = (texto or "").strip().upper()
    if t.startswith("OK") or "OPERACIONAL" in t:
        return COR["menta"]
    if t.startswith(("ERRO", "FALTANDO", "FALHA")):
        return COR["tijolo"]
    if t.startswith("OPCIONAL"):
        return COR["cinza"]
    return COR["ambar"]


def estado_curto(texto: str) -> str:
    """'OK — atualizado' -> 'OK'; 'ATUALIZAÇÃO DISPONÍVEL' -> 'Atualizar'."""
    t = (texto or "").strip()
    cabeca = re.split(r"\s+[—-]\s+", t, maxsplit=1)[0]
    mapa = {
        "ATUALIZAÇÃO DISPONÍVEL": "Atualizar",
        "BAIXANDO / ATUALIZANDO...": "Instalando",
        "INSTALANDO / ATUALIZANDO...": "Instalando",
        "Verificando...": "Verificando",
    }
    if cabeca in mapa:
        return mapa[cabeca]
    return cabeca[:1].upper() + cabeca[1:].lower() if cabeca.isupper() and len(cabeca) > 2 else cabeca


class MedidorProgresso(tk.Canvas):
    """Medidor segmentado com a linha de etapas reais do yt-dlp acima dele."""

    ETAPAS = ("Lendo", "Baixando", "Juntando", "Pronto")
    SEGMENTOS = 40
    CORES_MODO = {"normal": "cobalto", "recuperacao": "ambar", "erro": "tijolo", "concluido": "menta"}

    def __init__(self, pai, fontes: dict, escala: float = 1.0, **kw):
        self._k = escala
        super().__init__(pai, height=int(66 * escala), bg=COR["papel"], highlightthickness=0, bd=0, **kw)
        self._fontes = fontes
        self._pct = 0.0
        self._etapa = -1
        self._modo = "normal"
        self.bind("<Configure>", lambda _e: self._desenhar())

    # API usada pela aplicação -------------------------------------------
    def definir(self, pct: float) -> None:
        self._pct = max(0.0, min(100.0, float(pct)))
        self._desenhar()

    def etapa(self, indice: int) -> None:
        # Só avança: o yt-dlp baixa vídeo e depois áudio, repetindo "Destination".
        if indice > self._etapa:
            self._etapa = indice
            self._desenhar()

    def modo(self, nome: str) -> None:
        if nome in self.CORES_MODO and nome != self._modo:
            self._modo = nome
            self._desenhar()

    def reiniciar(self) -> None:
        self._pct, self._etapa = 0.0, -1
        self._desenhar()

    # Desenho ---------------------------------------------------------------
    def _desenhar(self) -> None:
        self.delete("all")
        k = self._k
        largura = max(self.winfo_width(), 120)
        acento = COR[self.CORES_MODO[self._modo]]
        margem = 6 * k

        # Linha de etapas: pontos ligados por um trilho que se preenche.
        y_ponto = 32 * k
        n = len(self.ETAPAS)
        xs = [margem + i * (largura - 2 * margem) / (n - 1) for i in range(n)]
        self.create_line(xs[0], y_ponto, xs[-1], y_ponto, fill=COR["borda"], width=2 * k)
        if self._etapa > 0:
            self.create_line(xs[0], y_ponto, xs[min(self._etapa, n - 1)], y_ponto, fill=acento, width=2 * k)
        for i, (x, nome) in enumerate(zip(xs, self.ETAPAS)):
            feito = i <= self._etapa
            atual = i == self._etapa
            r = (5 if atual else 4) * k
            self.create_oval(x - r, y_ponto - r, x + r, y_ponto + r,
                             fill=acento if feito else COR["papel"],
                             outline=acento if feito else COR["borda"], width=2 * k)
            ancora = "w" if i == 0 else ("e" if i == n - 1 else "center")
            x_txt = x - 5 * k if i == 0 else (x + 5 * k if i == n - 1 else x)
            self.create_text(
                x_txt, 12 * k, text=nome, anchor=ancora,
                fill=COR["texto"] if feito else COR["cinza_off"],
                font=self._fontes["corpo_b"] if atual else self._fontes["pequena"],
            )

        # Segmentos de progresso.
        y0, y1 = 48 * k, 64 * k
        espaco = 3 * k
        larg_seg = (largura - 2 * margem - espaco * (self.SEGMENTOS - 1)) / self.SEGMENTOS
        cheios = round(self._pct / 100 * self.SEGMENTOS)
        for i in range(self.SEGMENTOS):
            x0 = margem + i * (larg_seg + espaco)
            self.create_rectangle(x0, y0, x0 + larg_seg, y1, width=0,
                                  fill=acento if i < cheios else COR["borda"])


class _Navegacao:
    """Substitui o ttk.Notebook mantendo a chamada .select(tela) usada pela lógica."""

    def __init__(self, app: "BaixadorApp"):
        self._app = app

    def select(self, tela) -> None:
        self._app._mostrar_tela(tela)


# ---------------------------------------------------------------------------
# Aplicação
# ---------------------------------------------------------------------------
class BaixadorApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.root.title(f"{APP_TITLE} {APP_VERSION}")
        if os.name == "nt" and ARQUIVO_ICONE.is_file():
            try:
                self.root.iconbitmap(default=str(ARQUIVO_ICONE))
            except tk.TclError:
                pass
        # Tamanhos em "pixels de 96 DPI" convertidos pela escala real do Windows
        # (125%, 150%...), sem passar do tamanho da tela.
        self.escala = max(1.0, self.root.winfo_fpixels("1i") / 96)
        tela_l, tela_a = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        largura = min(self._px(1000), tela_l - 40)
        altura = min(self._px(760), tela_a - 90)
        self.root.geometry(f"{largura}x{altura}")
        # Altura mínima: a tela Baixar inteira (até o Diagnóstico) precisa caber.
        self.root.minsize(min(self._px(860), largura), min(self._px(750), altura))

        self._lock_tarefa = threading.Lock()
        self._lock_log = threading.Lock()
        self.tarefa_ativa: str | None = None
        self.processo_download: subprocess.Popen | None = None
        self.cancelar_solicitado = threading.Event()
        self.cancelar_recursos_solicitado = threading.Event()
        self.fechando = False
        # Fechar a janela e trocar o .exe nunca acontecem ao mesmo tempo: sem
        # isso, fechar entre os dois renomeios deixaria a pasta sem o programa.
        self._lock_troca_programa = threading.Lock()

        self.ytdlp = ComponenteInfo("yt-dlp")
        self.deno = ComponenteInfo("Deno")
        self.ffmpeg = ComponenteInfo("FFmpeg")
        self.runtime_js_caminho: str | None = None
        self.runtime_js_nome: str | None = None
        self.processo_recurso: subprocess.Popen | None = None
        self.pot_provider_instalado = False
        self.pot_provider_operacional = False
        self.pot_provider_estado = "Opcional — não instalado"
        self.pot_provider_versao = "—"
        # Quando uma manutenção termina com falha/aviso, a revalidação automática
        # que vem logo depois não deve apagar essa mensagem do Diagnóstico.
        self._preservar_diagnostico = False

        config = self._carregar_config()
        pasta_inicial = config.get("pasta_destino") or str(Path.home() / "Downloads")
        if not Path(pasta_inicial).is_dir():
            pasta_inicial = str(Path.home() / "Downloads")
        qualidade_inicial = config.get("qualidade", "HD (720p)")
        if qualidade_inicial not in QUALIDADES:
            qualidade_inicial = "HD (720p)"

        self.pasta_destino = tk.StringVar(value=pasta_inicial)
        self.qualidade = tk.StringVar(value=qualidade_inicial)
        self.ultima_url = tk.StringVar(value=str(config.get("ultima_url") or ""))
        self.ultimo_arquivo = tk.StringVar(value=str(config.get("ultimo_arquivo") or ""))
        self.usar_cookies_browser = tk.BooleanVar(value=bool(config.get("usar_cookies_browser", False)))
        navegador_config = str(config.get("navegador_cookies") or "firefox").lower()
        if navegador_config not in NAVEGADORES_COOKIES:
            navegador_config = "firefox"
        self.navegador_cookies = tk.StringVar(value=navegador_config)
        canal_config = str(config.get("canal_ytdlp") or CANAL_YTDLP_PADRAO)
        if canal_config not in CANAIS_YTDLP:
            canal_config = CANAL_YTDLP_PADRAO
        self.canal_ytdlp = tk.StringVar(value=canal_config)
        self.usar_fallback_hls = tk.BooleanVar(value=bool(config.get("usar_fallback_hls", True)))
        self.usar_fallback_pot = tk.BooleanVar(value=bool(config.get("usar_fallback_pot", True)))
        legenda_config = str(config.get("legenda") or LEGENDA_PADRAO)
        if legenda_config not in LEGENDAS:
            legenda_config = LEGENDA_PADRAO
        self.legenda = tk.StringVar(value=legenda_config)
        self.salvar_srt = tk.BooleanVar(value=bool(config.get("salvar_srt", False)))
        # Atualização do programa: data da última consulta e a versão nova já
        # encontrada (para avisar ao abrir sem consultar o GitHub de novo).
        try:
            self._ultima_verificacao_app = float(config.get("ultima_verificacao_app") or 0)
        except (TypeError, ValueError):
            self._ultima_verificacao_app = 0.0
        versao_guardada = str(config.get("app_versao_disponivel") or "")
        self._app_versao_disponivel = versao_guardada if app_versao_mais_nova(versao_guardada) else ""
        self._legendas_baixadas: list[str] = []
        self._legenda_indisponivel = False

        self.status_resumo = tk.StringVar(value="Iniciando...")
        self.status_detalhe = tk.StringVar(value="Verificando os recursos do programa.")
        self.progresso_texto = tk.StringVar(value="0%")
        self.arquivo_atual = tk.StringVar(value="—")
        self.velocidade_atual = tk.StringVar(value="—")
        self.eta_atual = tk.StringVar(value="—")
        self.ultimo_diagnostico = tk.StringVar(value="Nenhum problema detectado.")
        self.status_runtime = tk.StringVar(value="Verificando...")
        self.status_pot_provider = tk.StringVar(value="Opcional — verificando...")

        self.recurso_tarefa = tk.StringVar(value="Nenhuma tarefa em andamento.")
        self.recurso_progresso_texto = tk.StringVar(value="")
        self.app_estado = tk.StringVar(value="")
        self.app_latest = tk.StringVar(value="Não verificada")
        self.app_notas = tk.StringVar(value="")

        # Variáveis de tela dos componentes
        self.vars_componentes: dict[str, dict[str, tk.StringVar]] = {}
        for chave in ("ytdlp", "deno", "ffmpeg"):
            self.vars_componentes[chave] = {
                "estado": tk.StringVar(value="Verificando..."),
                "instalada": tk.StringVar(value="—"),
                "latest": tk.StringVar(value="Não verificada"),
                "caminho": tk.StringVar(value="—"),
            }

        self._montar_interface()
        self.qualidade.trace_add("write", lambda *_: self._salvar_config())
        self.usar_cookies_browser.trace_add("write", lambda *_: self._salvar_config())
        self.navegador_cookies.trace_add("write", lambda *_: self._salvar_config())
        self.canal_ytdlp.trace_add("write", self._canal_ytdlp_alterado)
        self.usar_fallback_hls.trace_add("write", lambda *_: self._salvar_config())
        self.usar_fallback_pot.trace_add("write", lambda *_: self._salvar_config())
        self.legenda.trace_add("write", lambda *_: self._salvar_config())
        self.salvar_srt.trace_add("write", lambda *_: self._salvar_config())
        self.root.protocol("WM_DELETE_WINDOW", self._fechar)

        self._log_sistema(f"\n{'=' * 72}\nInício do programa - versão {APP_VERSION}\n")
        self.root.after(150, self._verificar_componentes_assincrono)
        threading.Thread(target=limpar_restos_atualizacao, args=(arquivo_programa_atual(),), daemon=True).start()
        if self._app_versao_disponivel:
            self._mostrar_versao_nova(self._app_versao_disponivel, "")
        self.root.after(6000, self._verificar_programa_silencioso)

    # ------------------------------------------------------------------
    # Configuração persistente
    # ------------------------------------------------------------------
    def _carregar_config(self) -> dict:
        try:
            with open(ARQUIVO_CONFIG, "r", encoding="utf-8") as arquivo:
                dados = json.load(arquivo)
            return dados if isinstance(dados, dict) else {}
        except (FileNotFoundError, json.JSONDecodeError, OSError):
            return {}

    def _salvar_config(self) -> None:
        try:
            PASTA_DADOS.mkdir(parents=True, exist_ok=True)
            dados = {
                "pasta_destino": self.pasta_destino.get(),
                "qualidade": self.qualidade.get(),
                "ultima_url": self.ultima_url.get(),
                "ultimo_arquivo": self.ultimo_arquivo.get(),
                "usar_cookies_browser": bool(self.usar_cookies_browser.get()),
                "navegador_cookies": self.navegador_cookies.get(),
                "canal_ytdlp": self.canal_ytdlp.get(),
                "usar_fallback_hls": bool(self.usar_fallback_hls.get()),
                "usar_fallback_pot": bool(self.usar_fallback_pot.get()),
                "legenda": self.legenda.get(),
                "salvar_srt": bool(self.salvar_srt.get()),
                "ultima_verificacao_app": getattr(self, "_ultima_verificacao_app", 0.0),
                "app_versao_disponivel": getattr(self, "_app_versao_disponivel", ""),
                "versao_config": 8,
            }
            temporario = ARQUIVO_CONFIG.with_suffix(".tmp")
            with open(temporario, "w", encoding="utf-8") as arquivo:
                json.dump(dados, arquivo, ensure_ascii=False, indent=2)
            os.replace(temporario, ARQUIVO_CONFIG)
        except Exception as erro:
            self._log_sistema(f"AVISO: não foi possível salvar a configuração: {erro}\n")

    def _canal_ytdlp_alterado(self, *_args) -> None:
        """Persiste o canal; a troca do executável só ocorre quando o usuário atualizar."""
        self._salvar_config()
        if hasattr(self, "vars_componentes"):
            self.vars_componentes["ytdlp"]["latest"].set("Não verificada")
            canal = self.canal_ytdlp.get()
            if hasattr(self, "recurso_tarefa"):
                self.recurso_tarefa.set(
                    f"Canal yt-dlp selecionado: {canal}. Clique em 'Instalar / Atualizar yt-dlp' para aplicar."
                )

    def _repo_ytdlp(self, canal: str) -> str:
        return CANAIS_YTDLP.get(canal, CANAIS_YTDLP[CANAL_YTDLP_PADRAO])

    def _fechar(self) -> None:
        if self.fechando:
            return

        if self.processo_download and self.processo_download.poll() is None:
            if not messagebox.askyesno(APP_TITLE, "Há um download em andamento. Deseja fechar e cancelar o download?"):
                return
            self.cancelar_solicitado.set()
            self._cancelar_processo_download(silencioso=True)

        if self.tarefa_ativa and self.tarefa_ativa != "download de vídeo":
            if not messagebox.askyesno(
                APP_TITLE,
                "Há uma manutenção/verificação em andamento. Deseja cancelar a tarefa e fechar o programa?",
            ):
                return
            self.cancelar_recursos_solicitado.set()
            if self.processo_recurso and self.processo_recurso.poll() is None:
                self._cancelar_processo_recurso(silencioso=True)

        # Se a troca do arquivo estiver acontecendo, espera ela terminar (leva
        # milissegundos); se ainda não começou, o cancelamento a impede.
        with self._lock_troca_programa:
            if self.tarefa_ativa == "instalação do programa":
                self.cancelar_recursos_solicitado.set()
            self.fechando = True
        self._salvar_config()
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    # ------------------------------------------------------------------
    # Interface
    # ------------------------------------------------------------------
    def _px(self, valor: float) -> int:
        return int(round(valor * getattr(self, "escala", 1.0)))

    def _aplicar_tema(self) -> None:
        familias = set(tkfont.families(self.root))

        def escolher(*opcoes: str) -> str:
            return next((nome for nome in opcoes if nome in familias), opcoes[-1])

        display = escolher("Segoe UI Variable Display", "Segoe UI Semibold", "Segoe UI", "Helvetica")
        corpo = escolher("Segoe UI Variable Text", "Segoe UI", "Helvetica")
        mono = escolher("Cascadia Mono", "Cascadia Code", "Consolas", "Courier New")
        self.fontes = {
            "marca": (display, 16, "bold"),
            "titulo": (display, 22, "bold"),
            "secao": (display, 12, "bold"),
            "status": (display, 14, "bold"),
            "corpo": (corpo, 10),
            "corpo_b": (corpo, 10, "bold"),
            "pequena": (corpo, 9),
            "rotulo": (corpo, 8, "bold"),
            "link": (corpo, 13),
            "botao": (corpo, 10, "bold"),
            "botao_grande": (corpo, 12, "bold"),
            "mono": (mono, 9),
            "pct": (mono, 22, "bold"),
            "log": (mono, 9),
            "nav": (corpo, 11),
        }
        f = self.fontes
        c = COR
        self.root.configure(bg=c["nevoa"])
        st = ttk.Style(self.root)
        st.theme_use("clam")

        st.configure(".", background=c["nevoa"], foreground=c["texto"], font=f["corpo"],
                     bordercolor=c["borda"], lightcolor=c["papel"], darkcolor=c["papel"],
                     focuscolor=c["cobalto"], troughcolor=c["nevoa"])
        st.configure("TFrame", background=c["nevoa"])
        st.configure("Card.TFrame", background=c["papel"])

        # Textos
        st.configure("TLabel", background=c["nevoa"], foreground=c["texto"])
        st.configure("Title.TLabel", font=f["titulo"])
        st.configure("H2.TLabel", font=f["secao"], foreground=c["texto"])
        st.configure("Muted.TLabel", foreground=c["cinza"])
        st.configure("Card.TLabel", background=c["papel"])
        st.configure("CardMuted.TLabel", background=c["papel"], foreground=c["cinza"], font=f["pequena"])
        st.configure("Section.TLabel", background=c["papel"], font=f["secao"])
        st.configure("Eyebrow.TLabel", background=c["papel"], foreground=c["cinza"], font=f["rotulo"])
        st.configure("Mono.TLabel", background=c["papel"], font=f["mono"])
        st.configure("Status.TLabel", background=c["papel"], font=f["status"])
        st.configure("Pct.TLabel", background=c["papel"], font=f["pct"], foreground=c["texto"])

        # Botões
        st.configure("TButton", background=c["papel"], foreground=c["texto"], font=f["botao"],
                     padding=(12, 6), bordercolor=c["borda"], lightcolor=c["papel"], darkcolor=c["papel"],
                     focusthickness=1)
        st.map("TButton",
               background=[("disabled", c["papel"]), ("pressed", c["borda"]), ("active", c["hover"])],
               foreground=[("disabled", c["cinza_off"])],
               lightcolor=[("active", c["hover"])], darkcolor=[("active", c["hover"])])
        for nome, fonte, pad in (("Primary.TButton", f["botao_grande"], (26, 10)),
                                 ("Accent.TButton", f["botao"], (14, 6))):
            st.configure(nome, background=c["cobalto"], foreground="#FFFFFF", font=fonte, padding=pad,
                         bordercolor=c["cobalto"], lightcolor=c["cobalto"], darkcolor=c["cobalto"])
            st.map(nome,
                   background=[("disabled", c["cobalto_off"]), ("pressed", c["cobalto_escuro"]),
                               ("active", c["cobalto_escuro"])],
                   foreground=[("disabled", "#F3F6FD")],
                   bordercolor=[("disabled", c["cobalto_off"]), ("active", c["cobalto_escuro"])],
                   lightcolor=[("disabled", c["cobalto_off"]), ("active", c["cobalto_escuro"])],
                   darkcolor=[("disabled", c["cobalto_off"]), ("active", c["cobalto_escuro"])])
        st.configure("Danger.TButton", foreground=c["tijolo"])
        st.map("Danger.TButton", foreground=[("disabled", c["cinza_off"])])

        # Seletor segmentado de qualidade
        st.configure("Seg.Toolbutton", background=c["papel"], foreground=c["texto"], font=f["botao"],
                     padding=(18, 6), bordercolor=c["borda"], lightcolor=c["papel"], darkcolor=c["papel"],
                     relief="solid", borderwidth=1)
        st.map("Seg.Toolbutton",
               background=[("selected", c["cobalto"]), ("active", c["hover"])],
               foreground=[("selected", "#FFFFFF")],
               bordercolor=[("selected", c["cobalto"])],
               lightcolor=[("selected", c["cobalto"])], darkcolor=[("selected", c["cobalto"])])

        # Campos
        st.configure("TEntry", fieldbackground=c["papel"], bordercolor=c["borda"],
                     lightcolor=c["papel"], darkcolor=c["papel"], padding=(10, 7))
        st.map("TEntry", bordercolor=[("focus", c["cobalto"])], lightcolor=[("focus", c["cobalto"])])
        st.configure("TCombobox", fieldbackground=c["papel"], background=c["papel"], arrowcolor=c["cinza"],
                     bordercolor=c["borda"], padding=(6, 4))
        st.map("TCombobox", fieldbackground=[("readonly", c["papel"])],
               selectbackground=[("readonly", c["papel"])], selectforeground=[("readonly", c["texto"])],
               bordercolor=[("focus", c["cobalto"])])
        self.root.option_add("*TCombobox*Listbox.font", f["corpo"])
        self.root.option_add("*TCombobox*Listbox.selectBackground", c["cobalto"])
        st.configure("Card.TCheckbutton", background=c["papel"], indicatorbackground=c["papel"],
                     indicatorforeground="#FFFFFF", indicatormargin=(0, 0, 6, 0))
        st.map("Card.TCheckbutton", background=[("active", c["papel"])],
               indicatorbackground=[("selected", c["cobalto"]), ("active", c["hover"])])

        # Barras
        st.configure("Recurso.Horizontal.TProgressbar", troughcolor=c["borda"], background=c["cobalto"],
                     bordercolor=c["borda"], lightcolor=c["cobalto"], darkcolor=c["cobalto"], thickness=6)
        st.configure("Vertical.TScrollbar", troughcolor=c["nevoa"], background="#C9D0DA",
                     bordercolor=c["nevoa"], lightcolor="#C9D0DA", darkcolor="#C9D0DA", arrowcolor=c["cinza"])

    # Pequenos construtores -------------------------------------------------
    def _cartao(self, pai, padding: int = 16, **pack) -> ttk.Frame:
        """Cartão branco com borda fina. Devolve o quadro interno, onde vai o conteúdo."""
        borda = tk.Frame(pai, bg=COR["papel"], highlightthickness=1,
                         highlightbackground=COR["borda"], highlightcolor=COR["borda"])
        borda.pack(**({"fill": "x"} | pack))
        interno = ttk.Frame(borda, style="Card.TFrame", padding=padding)
        interno.pack(fill="both", expand=True)
        return interno

    @staticmethod
    def _texto_fluido(rotulo, margem: int = 4) -> None:
        """Faz o rótulo quebrar linha na largura real do pai (reajusta ao redimensionar)."""
        rotulo.master.bind(
            "<Configure>",
            lambda e, r=rotulo: r.configure(wraplength=max(160, e.width - margem)),
            add="+",
        )

    @staticmethod
    def _ligar_cor_estado(variavel: tk.StringVar, aplicar: Callable[[str], None]) -> None:
        variavel.trace_add("write", lambda *_: aplicar(variavel.get()))
        aplicar(variavel.get())

    def _campo(self, pai, rotulo: str, variavel: tk.StringVar, coluna: int, peso: int = 1) -> None:
        ttk.Label(pai, text=rotulo.upper(), style="Eyebrow.TLabel").grid(row=0, column=coluna, sticky="w", padx=(0, 18))
        ttk.Label(pai, textvariable=variavel, style="Mono.TLabel").grid(row=1, column=coluna, sticky="w", padx=(0, 18), pady=(2, 0))
        pai.columnconfigure(coluna, weight=peso)

    # Estrutura geral -------------------------------------------------------
    def _montar_interface(self) -> None:
        self._aplicar_tema()
        self.root.columnconfigure(1, weight=1)
        self.root.rowconfigure(0, weight=1)

        self._montar_barra_lateral()

        self.area_telas = tk.Frame(self.root, bg=COR["nevoa"])
        self.area_telas.grid(row=0, column=1, sticky="nsew")
        self.area_telas.rowconfigure(0, weight=1)
        self.area_telas.columnconfigure(0, weight=1)

        self.aba_status = ttk.Frame(self.area_telas, padding=(28, 22, 28, 22))
        self.aba_recursos = ttk.Frame(self.area_telas, padding=(28, 22, 12, 0))
        self.aba_log = ttk.Frame(self.area_telas, padding=(28, 22, 28, 18))
        for tela in (self.aba_status, self.aba_recursos, self.aba_log):
            tela.grid(row=0, column=0, sticky="nsew")
        self.abas = _Navegacao(self)

        self._montar_aba_status()
        self._montar_aba_recursos()
        self._montar_aba_log()
        self._mostrar_tela(self.aba_status)

    def _montar_barra_lateral(self) -> None:
        c = COR
        lateral = tk.Frame(self.root, bg=c["grafite"], width=self._px(206))
        lateral.grid(row=0, column=0, sticky="ns")
        lateral.grid_propagate(False)
        lateral.pack_propagate(False)

        tk.Label(lateral, text="Baixador", bg=c["grafite"], fg="#FFFFFF", font=self.fontes["marca"],
                 anchor="w").pack(fill="x", padx=22, pady=(24, 0))
        tk.Label(lateral, text=f"YouTube para MP4 · v{APP_VERSION}", bg=c["grafite"], fg=c["grafite_txt"],
                 font=self.fontes["pequena"], anchor="w").pack(fill="x", padx=22, pady=(0, 26))
        # Aviso discreto de versão nova: só aparece quando há uma (ver _mostrar_versao_nova).
        self.aviso_versao_nova = tk.Label(
            lateral, text="", bg=c["grafite"], fg=c["ambar"], font=self.fontes["pequena"],
            anchor="w", cursor="hand2",
        )
        self.aviso_versao_nova.bind("<Button-1>", lambda _e: self._mostrar_tela(self.aba_recursos))

        self._itens_nav: dict[str, tuple[tk.Frame, tk.Frame, tk.Label]] = {}
        for chave, texto in (("status", "Baixar"), ("recursos", "Recursos"), ("log", "Log técnico")):
            linha = tk.Frame(lateral, bg=c["grafite"], cursor="hand2")
            linha.pack(fill="x")
            marca = tk.Frame(linha, bg=c["grafite"], width=3)
            marca.pack(side="left", fill="y")
            rotulo = tk.Label(linha, text=texto, bg=c["grafite"], fg=c["grafite_txt"], font=self.fontes["nav"],
                              anchor="w", padx=19, pady=9, cursor="hand2")
            rotulo.pack(side="left", fill="x", expand=True)
            self._itens_nav[chave] = (linha, marca, rotulo)

            def ir(_e=None, chave=chave):
                self._mostrar_tela(getattr(self, f"aba_{chave}"))

            def hover(_e, chave=chave, dentro=True):
                if getattr(self, "_tela_atual_chave", None) == chave:
                    return
                fundo = c["grafite_2"] if dentro else c["grafite"]
                linha_h, _marca_h, rotulo_h = self._itens_nav[chave]
                linha_h.configure(bg=fundo)
                rotulo_h.configure(bg=fundo)

            for w in (linha, rotulo):
                w.bind("<Button-1>", ir)
                w.bind("<Enter>", hover)
                w.bind("<Leave>", lambda e, h=hover: h(e, dentro=False))

        # Prontidão: sempre visível, qualquer tela.
        rodape = tk.Frame(lateral, bg=c["grafite"])
        rodape.pack(side="bottom", fill="x", padx=22, pady=(0, 22))
        tk.Label(rodape, text="PRONTIDÃO", bg=c["grafite"], fg=c["grafite_txt"], font=self.fontes["rotulo"],
                 anchor="w").pack(fill="x", pady=(0, 6))
        for nome, variavel in (
            ("yt-dlp", self.vars_componentes["ytdlp"]["estado"]),
            ("Runtime JS", self.status_runtime),
            ("FFmpeg", self.vars_componentes["ffmpeg"]["estado"]),
            ("PO Token", self.status_pot_provider),
        ):
            linha = tk.Frame(rodape, bg=c["grafite"])
            linha.pack(fill="x", pady=2)
            ponto = tk.Canvas(linha, width=8, height=8, bg=c["grafite"], highlightthickness=0)
            ponto.pack(side="left", pady=(1, 0))
            item = ponto.create_oval(0, 0, 8, 8, width=0, fill=c["cinza"])
            tk.Label(linha, text=nome, bg=c["grafite"], fg=c["grafite_claro"], font=self.fontes["pequena"],
                     anchor="w").pack(side="left", padx=(8, 0))
            curto = tk.Label(linha, bg=c["grafite"], fg=c["grafite_txt"], font=self.fontes["pequena"], anchor="e")
            curto.pack(side="right")

            def aplicar(texto, ponto=ponto, item=item, curto=curto):
                ponto.itemconfigure(item, fill=cor_do_estado(texto))
                curto.configure(text=estado_curto(texto))

            self._ligar_cor_estado(variavel, aplicar)

    def _mostrar_tela(self, tela) -> None:
        tela.tkraise()
        mapa = {str(self.aba_status): "status", str(self.aba_recursos): "recursos", str(self.aba_log): "log"}
        self._tela_atual_chave = mapa.get(str(tela))
        for chave, (linha, marca, rotulo) in self._itens_nav.items():
            ativo = chave == self._tela_atual_chave
            fundo = COR["grafite_2"] if ativo else COR["grafite"]
            linha.configure(bg=fundo)
            rotulo.configure(bg=fundo, fg="#FFFFFF" if ativo else COR["grafite_txt"])
            marca.configure(bg=COR["cobalto"] if ativo else fundo)

    # Tela: Baixar ----------------------------------------------------------
    def _montar_aba_status(self) -> None:
        tela = self.aba_status
        ttk.Label(tela, text="Baixar vídeo", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            tela,
            text="Cole o link do YouTube e escolha a qualidade. O arquivo sai sempre em MP4.",
            style="Muted.TLabel",
        ).pack(anchor="w", pady=(0, 16))

        # Link + opções
        card = self._cartao(tela, padding=18)
        ttk.Label(card, text="LINK DO VÍDEO", style="Eyebrow.TLabel").pack(anchor="w")
        linha_url = ttk.Frame(card, style="Card.TFrame")
        linha_url.pack(fill="x", pady=(6, 0))
        self.entrada_url = ttk.Entry(linha_url, font=self.fontes["link"])
        self.entrada_url.pack(side="left", fill="x", expand=True)
        self.entrada_url.bind("<Return>", self._enter_no_link)
        self.entrada_url.bind("<KP_Enter>", self._enter_no_link)
        ttk.Button(linha_url, text="Colar", command=self._colar_link).pack(side="left", padx=(8, 0), fill="y")

        opcoes = ttk.Frame(card, style="Card.TFrame")
        opcoes.pack(fill="x", pady=(16, 0))
        bloco_q = ttk.Frame(opcoes, style="Card.TFrame")
        bloco_q.pack(side="left", anchor="n")
        ttk.Label(bloco_q, text="QUALIDADE", style="Eyebrow.TLabel").pack(anchor="w")
        segmentos = ttk.Frame(bloco_q, style="Card.TFrame")
        segmentos.pack(anchor="w", pady=(5, 0))
        for nome in QUALIDADES:
            curto = re.search(r"\((\d+p)\)", nome)
            ttk.Radiobutton(
                segmentos, text=curto.group(1) if curto else nome, value=nome,
                variable=self.qualidade, style="Seg.Toolbutton", takefocus=True,
            ).pack(side="left")

        bloco_l = ttk.Frame(opcoes, style="Card.TFrame")
        bloco_l.pack(side="left", anchor="n", padx=(28, 0))
        ttk.Label(bloco_l, text="LEGENDA", style="Eyebrow.TLabel").pack(anchor="w")
        self.combo_legenda = ttk.Combobox(
            bloco_l, textvariable=self.legenda, values=list(LEGENDAS), state="readonly", width=22,
        )
        self.combo_legenda.pack(anchor="w", pady=(5, 0))

        # "Salvar em" numa linha própria: o caminho da pasta precisa da largura toda.
        linha_pasta = ttk.Frame(card, style="Card.TFrame")
        linha_pasta.pack(fill="x", pady=(12, 0))
        ttk.Label(linha_pasta, text="SALVAR EM", style="Eyebrow.TLabel").pack(side="left", padx=(0, 10))
        ttk.Button(linha_pasta, text="Escolher pasta", command=self._escolher_pasta).pack(side="right", padx=(8, 0))
        caixa_pasta = ttk.Frame(linha_pasta, style="Card.TFrame")
        caixa_pasta.pack(side="left", fill="x", expand=True)
        rotulo_pasta = ttk.Label(caixa_pasta, textvariable=self.pasta_destino, style="Mono.TLabel")
        rotulo_pasta.pack(fill="x", pady=(2, 0))
        self._texto_fluido(rotulo_pasta)
        self._status_pasta_var = self.pasta_destino

        # Ações
        acoes = ttk.Frame(tela)
        acoes.pack(fill="x", pady=(14, 14))
        self.botao_baixar = ttk.Button(
            acoes, text="Baixar vídeo", style="Primary.TButton", command=self._iniciar_download, state="disabled"
        )
        self.botao_baixar.pack(side="left")
        self.botao_repetir = ttk.Button(
            acoes, text="Baixar novamente", command=self._repetir_download, state="disabled"
        )
        self.botao_repetir.pack(side="left", padx=(10, 0), fill="y")
        self.botao_cancelar = ttk.Button(
            acoes, text="Cancelar download", style="Danger.TButton", command=self._cancelar_download, state="disabled"
        )
        self.botao_cancelar.pack(side="right", fill="y")

        # Andamento
        andamento = self._cartao(tela, padding=18)
        topo = ttk.Frame(andamento, style="Card.TFrame")
        topo.pack(fill="x")
        ttk.Label(topo, textvariable=self.progresso_texto, style="Pct.TLabel").pack(side="right", anchor="ne")
        textos = ttk.Frame(topo, style="Card.TFrame")
        textos.pack(side="left", fill="x", expand=True)
        ttk.Label(textos, textvariable=self.status_resumo, style="Status.TLabel").pack(anchor="w", fill="x")
        detalhe = ttk.Label(textos, textvariable=self.status_detalhe, style="CardMuted.TLabel")
        detalhe.pack(anchor="w", fill="x", pady=(2, 0))
        self._texto_fluido(detalhe, margem=12)

        self.medidor = MedidorProgresso(andamento, self.fontes, escala=self.escala)
        self.medidor.pack(fill="x", pady=(12, 14))
        self.barra = self.medidor

        dados = ttk.Frame(andamento, style="Card.TFrame")
        dados.pack(fill="x")
        self._campo(dados, "Arquivo", self.arquivo_atual, 0, peso=4)
        self._campo(dados, "Velocidade", self.velocidade_atual, 1)
        self._campo(dados, "Tempo restante", self.eta_atual, 2)

        rodape = ttk.Frame(andamento, style="Card.TFrame")
        rodape.pack(fill="x", pady=(14, 0))
        self.botao_abrir_pasta = ttk.Button(rodape, text="Abrir pasta", command=self._abrir_pasta_destino)
        self.botao_abrir_pasta.pack(side="left")
        self.botao_abrir_video = ttk.Button(
            rodape,
            text="Abrir último vídeo",
            command=self._abrir_ultimo_video,
            state="normal" if self.ultimo_arquivo.get() and Path(self.ultimo_arquivo.get()).is_file() else "disabled",
        )
        self.botao_abrir_video.pack(side="left", padx=(8, 0))

        # Diagnóstico
        diag = self._cartao(tela, padding=16, fill="both", expand=True, pady=(14, 0))
        cab = ttk.Frame(diag, style="Card.TFrame")
        cab.pack(fill="x")
        ttk.Label(cab, text="DIAGNÓSTICO", style="Eyebrow.TLabel").pack(side="left")
        ttk.Button(cab, text="Abrir log técnico", command=lambda: self._mostrar_tela(self.aba_log)).pack(side="right")
        ttk.Button(cab, text="Ver recursos", command=lambda: self._mostrar_tela(self.aba_recursos)).pack(
            side="right", padx=(0, 8)
        )
        texto_diag = ttk.Label(diag, textvariable=self.ultimo_diagnostico, style="Card.TLabel", justify="left")
        texto_diag.pack(anchor="w", fill="x", pady=(8, 0))
        self._texto_fluido(texto_diag)

    def _enter_no_link(self, _evento=None) -> str:
        if str(self.botao_baixar["state"]) != "disabled":
            self._iniciar_download()
        return "break"

    # Tela: Recursos --------------------------------------------------------
    def _montar_aba_recursos(self) -> None:
        # Conteúdo rolável: evita que botões desapareçam com escala de 125%/150%.
        exterior = ttk.Frame(self.aba_recursos)
        exterior.pack(fill="both", expand=True)

        canvas = tk.Canvas(exterior, highlightthickness=0, borderwidth=0, bg=COR["nevoa"])
        scroll = ttk.Scrollbar(exterior, orient="vertical", command=canvas.yview)
        canvas.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True, padx=(0, 10))

        conteudo = ttk.Frame(canvas, padding=(0, 0, 6, 18))
        self.recursos_conteudo = conteudo
        janela = canvas.create_window((0, 0), window=conteudo, anchor="nw")
        conteudo.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(janela, width=e.width))

        def roda_mouse(evento):
            # bind_all + checagem: a roda funciona com o cursor sobre qualquer
            # cartão/botão da tela, não só sobre o fundo vazio.
            alvo = self.root.winfo_containing(evento.x_root, evento.y_root)
            if alvo is None or not str(alvo).startswith(str(canvas)):
                return
            if getattr(self, "_tela_atual_chave", None) != "recursos":
                return
            if os.name == "nt" or sys.platform == "darwin":
                passos = int(-1 * (evento.delta / 120)) or (-1 if evento.delta > 0 else 1)
            else:
                passos = -1 if getattr(evento, "num", 5) == 4 else 1
            canvas.yview_scroll(passos, "units")

        self.root.bind_all("<MouseWheel>", roda_mouse, add="+")
        self.root.bind_all("<Button-4>", roda_mouse, add="+")
        self.root.bind_all("<Button-5>", roda_mouse, add="+")
        self.canvas_recursos = canvas

        ttk.Label(conteudo, text="Recursos", style="Title.TLabel").pack(anchor="w")
        intro = ttk.Label(
            conteudo,
            text="Componentes que o programa usa para baixar e converter. Deno é um runtime JavaScript, não é Java.",
            style="Muted.TLabel",
        )
        intro.pack(anchor="w", fill="x")
        self._texto_fluido(intro)

        self._montar_cartao_programa(conteudo)

        linha_principal = ttk.Frame(conteudo)
        linha_principal.pack(fill="x", pady=(14, 14))
        self.botao_atualizar_tudo = ttk.Button(
            linha_principal, text="Instalar / atualizar tudo", style="Accent.TButton",
            command=self._instalar_atualizar_tudo,
        )
        self.botao_atualizar_tudo.pack(side="left")
        self.botao_verificar_updates = ttk.Button(
            linha_principal, text="Verificar atualizações", command=self._verificar_atualizacoes,
        )
        self.botao_verificar_updates.pack(side="left", padx=(8, 0), fill="y")

        self._cartao_recurso("ytdlp", "yt-dlp", "Localiza e baixa o vídeo.",
                             self._baixar_ou_atualizar_ytdlp, "Atualizar yt-dlp")
        self._cartao_recurso("deno", "Deno", "Resolve os desafios JavaScript do YouTube. Mínimo 2.3.0.",
                             self._baixar_ou_atualizar_deno, "Atualizar Deno")
        self._cartao_recurso("ffmpeg", "FFmpeg", "Junta vídeo e áudio e gera o MP4 final.",
                             self._baixar_ou_atualizar_ffmpeg, "Atualizar FFmpeg")

        # Legendas
        ttk.Label(conteudo, text="Legendas", style="H2.TLabel").pack(anchor="w", pady=(18, 8))
        cartao_leg = self._cartao(conteudo, padding=14, pady=(0, 10))
        linha_leg = ttk.Frame(cartao_leg, style="Card.TFrame")
        linha_leg.pack(fill="x")
        ttk.Label(linha_leg, text="Idioma padrão", style="Section.TLabel").pack(side="left")
        ttk.Combobox(
            linha_leg, textvariable=self.legenda, values=list(LEGENDAS), state="readonly", width=20,
        ).pack(side="right")
        ttk.Checkbutton(
            cartao_leg, text="Também salvar a legenda como arquivo .srt ao lado do vídeo",
            variable=self.salvar_srt, style="Card.TCheckbutton",
        ).pack(anchor="w", pady=(10, 0))
        txt = ttk.Label(
            cartao_leg,
            text=(
                "A legenda fica embutida no MP4: no VLC, ligue em Legenda → Faixa de legenda ou com a tecla V. "
                "O programa usa a legenda feita pelo criador do vídeo; se não houver, usa a automática do YouTube "
                "ou a tradução automática (por exemplo, inglês traduzido para português)."
            ),
            style="CardMuted.TLabel",
        )
        txt.pack(anchor="w", fill="x", pady=(6, 0))
        self._texto_fluido(txt)

        ttk.Label(conteudo, text="Compatibilidade", style="H2.TLabel").pack(anchor="w", pady=(18, 8))

        # Canal do yt-dlp + HLS
        compat_ytdlp = self._cartao(conteudo, padding=14, pady=(0, 10))
        linha_canal = ttk.Frame(compat_ytdlp, style="Card.TFrame")
        linha_canal.pack(fill="x")
        ttk.Label(linha_canal, text="Canal do yt-dlp", style="Section.TLabel").pack(side="left")
        self.combo_canal_ytdlp = ttk.Combobox(
            linha_canal, textvariable=self.canal_ytdlp, values=list(CANAIS_YTDLP), state="readonly", width=26,
        )
        self.combo_canal_ytdlp.pack(side="right")
        ttk.Checkbutton(
            compat_ytdlp, text="Tentar modo HLS automaticamente se houver HTTP 403",
            variable=self.usar_fallback_hls, style="Card.TCheckbutton",
        ).pack(anchor="w", pady=(10, 0))
        txt = ttk.Label(
            compat_ytdlp,
            text=(
                "Use Estável normalmente. Em HTTP 403 o programa testa sozinho uma Nightly temporária e outros "
                "clientes do YouTube, sem trocar a sua versão estável."
            ),
            style="CardMuted.TLabel",
        )
        txt.pack(anchor="w", fill="x", pady=(6, 0))
        self._texto_fluido(txt)

        # PO Token
        pot = self._cartao(conteudo, padding=14, pady=(0, 10))
        linha_pot = ttk.Frame(pot, style="Card.TFrame")
        linha_pot.pack(fill="x")
        ttk.Label(linha_pot, text="PO Token (HTTP 403)", style="Section.TLabel").pack(side="left")
        pilula_pot = tk.Label(linha_pot, font=self.fontes["rotulo"], fg="#FFFFFF", padx=8, pady=2)
        pilula_pot.pack(side="left", padx=(10, 0))
        self._ligar_cor_estado(
            self.status_pot_provider,
            lambda t, p=pilula_pot: p.configure(text=estado_curto(t), bg=cor_do_estado(t)),
        )
        self.botao_instalar_pot = ttk.Button(
            linha_pot, text="Instalar / atualizar", command=self._instalar_atualizar_pot_provider,
        )
        self.botao_instalar_pot.pack(side="right")
        self.botao_testar_pot = ttk.Button(
            linha_pot, text="Testar", command=self._testar_pot_provider, state="disabled",
        )
        self.botao_testar_pot.pack(side="right", padx=(0, 8))
        estado_pot = ttk.Label(pot, textvariable=self.status_pot_provider, style="Mono.TLabel")
        estado_pot.pack(anchor="w", pady=(8, 0))
        ttk.Checkbutton(
            pot, text="Usar automaticamente o PO Token Provider se o HTTP 403 persistir",
            variable=self.usar_fallback_pot, style="Card.TCheckbutton",
        ).pack(anchor="w", pady=(8, 0))
        txt = ttk.Label(
            pot,
            text=(
                "Só é necessário quando o YouTube continua respondendo 403. Instala o plugin bgutil e usa o Deno "
                "já instalado. Não exige Docker, Chrome nem token manual."
            ),
            style="CardMuted.TLabel",
        )
        txt.pack(anchor="w", fill="x", pady=(6, 0))
        self._texto_fluido(txt)

        # Cookies
        compat = self._cartao(conteudo, padding=14, pady=(0, 10))
        linha_compat = ttk.Frame(compat, style="Card.TFrame")
        linha_compat.pack(fill="x")
        ttk.Label(linha_compat, text="Login pelo navegador", style="Section.TLabel").pack(side="left")
        self.combo_navegador = ttk.Combobox(
            linha_compat, textvariable=self.navegador_cookies, values=list(NAVEGADORES_COOKIES),
            state="readonly", width=12,
        )
        self.combo_navegador.pack(side="right")
        ttk.Label(linha_compat, text="Navegador", style="CardMuted.TLabel").pack(side="right", padx=(0, 8))
        ttk.Checkbutton(
            compat, text="Usar os cookies do meu navegador",
            variable=self.usar_cookies_browser, style="Card.TCheckbutton",
        ).pack(anchor="w", pady=(10, 0))
        txt = ttk.Label(
            compat,
            text=(
                "Deixe desligado para vídeos públicos. Ligue só se o YouTube pedir login ou confirmação de idade. "
                "No Windows, prefira o Firefox: Chrome, Edge e Brave bloqueiam a leitura dos cookies. "
                "O programa não salva senhas nem exporta cookies."
            ),
            style="CardMuted.TLabel",
        )
        txt.pack(anchor="w", fill="x", pady=(6, 0))
        self._texto_fluido(txt)

        # Manutenção
        ttk.Label(conteudo, text="Manutenção", style="H2.TLabel").pack(anchor="w", pady=(18, 8))
        rodape = self._cartao(conteudo, padding=14)
        self.barra_recursos = ttk.Progressbar(
            rodape, mode="determinate", maximum=100, style="Recurso.Horizontal.TProgressbar"
        )
        self.barra_recursos.pack(fill="x")
        tarefa = ttk.Label(rodape, textvariable=self.recurso_tarefa, style="Card.TLabel")
        tarefa.pack(anchor="w", fill="x", pady=(8, 0))
        self._texto_fluido(tarefa)
        linha = ttk.Frame(rodape, style="Card.TFrame")
        linha.pack(fill="x", pady=(10, 0))
        ttk.Button(linha, text="Abrir pasta dos recursos", command=lambda: abrir_no_sistema(PASTA_COMPONENTES)).pack(
            side="left"
        )
        ttk.Button(linha, text="Verificar novamente", command=self._verificar_componentes_assincrono).pack(
            side="left", padx=(8, 0)
        )
        self.botao_cancelar_recursos = ttk.Button(
            linha, text="Cancelar manutenção", style="Danger.TButton", command=self._cancelar_manutencao,
            state="disabled",
        )
        self.botao_cancelar_recursos.pack(side="right")

    def _montar_cartao_programa(self, conteudo) -> None:
        card = self._cartao(conteudo, padding=14, pady=(14, 0))
        topo = ttk.Frame(card, style="Card.TFrame")
        topo.pack(fill="x")
        ttk.Label(topo, text="Baixador de Vídeos", style="Section.TLabel").pack(side="left")
        pilula = tk.Label(topo, font=self.fontes["rotulo"], fg="#FFFFFF", padx=8, pady=2)

        def aplicar_estado(texto: str, p=pilula) -> None:
            if texto:
                p.configure(text=estado_curto(texto), bg=cor_do_estado(texto))
                p.pack(side="left", padx=(10, 0))
            else:
                p.pack_forget()

        self._ligar_cor_estado(self.app_estado, aplicar_estado)
        self.botao_app = ttk.Button(topo, text="Verificar atualização", command=self._acao_botao_programa)
        self.botao_app.pack(side="right")

        ttk.Label(
            card, text="O próprio programa. A versão nova vem do GitHub, é conferida e testada antes de entrar.",
            style="CardMuted.TLabel",
        ).pack(anchor="w", pady=(2, 10))
        dados = ttk.Frame(card, style="Card.TFrame")
        dados.pack(fill="x")
        self.app_instalada = tk.StringVar(value=APP_VERSION)
        self._campo(dados, "Instalada", self.app_instalada, 0, peso=2)
        self._campo(dados, "Mais recente", self.app_latest, 1)
        notas = ttk.Label(card, textvariable=self.app_notas, style="CardMuted.TLabel")
        notas.pack(anchor="w", fill="x", pady=(8, 0))
        self._texto_fluido(notas)

    def _cartao_recurso(
        self,
        chave: str,
        titulo: str,
        descricao: str,
        comando: Callable[[], None],
        texto_botao: str,
    ) -> None:
        card = self._cartao(self.recursos_conteudo, padding=14, pady=(0, 10))
        topo = ttk.Frame(card, style="Card.TFrame")
        topo.pack(fill="x")
        ttk.Label(topo, text=titulo, style="Section.TLabel").pack(side="left")
        pilula = tk.Label(topo, font=self.fontes["rotulo"], fg="#FFFFFF", padx=8, pady=2)
        pilula.pack(side="left", padx=(10, 0))
        self._ligar_cor_estado(
            self.vars_componentes[chave]["estado"],
            lambda t, p=pilula: p.configure(text=estado_curto(t), bg=cor_do_estado(t)),
        )
        botao = ttk.Button(topo, text=texto_botao, command=comando)
        botao.pack(side="right")
        setattr(self, f"botao_recurso_{chave}", botao)

        ttk.Label(card, text=descricao, style="CardMuted.TLabel").pack(anchor="w", pady=(2, 10))

        dados = ttk.Frame(card, style="Card.TFrame")
        dados.pack(fill="x")
        self._campo(dados, "Instalada", self.vars_componentes[chave]["instalada"], 0, peso=2)
        self._campo(dados, "Mais recente", self.vars_componentes[chave]["latest"], 1)
        local = ttk.Label(card, textvariable=self.vars_componentes[chave]["caminho"], style="CardMuted.TLabel")
        local.pack(anchor="w", fill="x", pady=(8, 0))
        self._texto_fluido(local)

    # Tela: Log -------------------------------------------------------------
    def _montar_aba_log(self) -> None:
        topo = ttk.Frame(self.aba_log)
        topo.pack(fill="x", pady=(0, 14))
        ttk.Label(topo, text="Log técnico", style="Title.TLabel").pack(side="left")
        ttk.Button(topo, text="Copiar log", command=self._copiar_log).pack(side="right")
        ttk.Button(topo, text="Gerar diagnóstico", command=self._gerar_relatorio_diagnostico).pack(side="right", padx=(0, 8))
        ttk.Button(topo, text="Abrir arquivo", command=self._abrir_log).pack(side="right", padx=(0, 8))
        ttk.Button(topo, text="Limpar tela", command=self._limpar_log_tela).pack(side="right", padx=(0, 8))

        quadro = tk.Frame(self.aba_log, bg=COR["grafite"])
        quadro.pack(fill="both", expand=True)
        self.texto_log = tk.Text(
            quadro,
            font=self.fontes["log"],
            state="disabled",
            wrap="word",
            bg=COR["grafite"],
            fg=COR["grafite_claro"],
            insertbackground=COR["grafite_claro"],
            selectbackground=COR["cobalto"],
            relief="flat",
            borderwidth=0,
            highlightthickness=0,
            padx=16,
            pady=12,
        )
        scroll = ttk.Scrollbar(quadro, orient="vertical", command=self.texto_log.yview)
        self.texto_log.configure(yscrollcommand=scroll.set)
        scroll.pack(side="right", fill="y")
        self.texto_log.pack(side="left", fill="both", expand=True)

        ttk.Label(self.aba_log, text=f"Arquivo do log: {ARQUIVO_LOG}", style="Muted.TLabel",
                  font=self.fontes["pequena"]).pack(anchor="w", pady=(8, 0))

    # ------------------------------------------------------------------
    # Ações simples
    # ------------------------------------------------------------------
    def _colar_link(self) -> None:
        try:
            self.entrada_url.delete(0, tk.END)
            self.entrada_url.insert(0, self.root.clipboard_get())
        except tk.TclError:
            messagebox.showinfo(APP_TITLE, "Não há nada copiado para colar.")

    def _escolher_pasta(self) -> None:
        pasta = filedialog.askdirectory(initialdir=self.pasta_destino.get())
        if pasta:
            self.pasta_destino.set(pasta)
            self._status_pasta_var.set(pasta)
            self._salvar_config()
            self.status_detalhe.set(f"Os próximos vídeos serão salvos em: {pasta}")
            self._log_sistema(f"Pasta de destino alterada para: {pasta}\n")

    def _abrir_pasta_destino(self) -> None:
        pasta = Path(self.pasta_destino.get())
        try:
            pasta.mkdir(parents=True, exist_ok=True)
            abrir_no_sistema(pasta)
        except Exception as erro:
            messagebox.showerror(APP_TITLE, f"Não foi possível abrir a pasta:\n{erro}")

    def _abrir_ultimo_video(self) -> None:
        caminho = Path(self.ultimo_arquivo.get()) if self.ultimo_arquivo.get() else None
        if not caminho or not caminho.is_file():
            self.ultimo_arquivo.set("")
            self._salvar_config()
            self.botao_abrir_video.config(state="disabled")
            messagebox.showinfo(APP_TITLE, "O último arquivo baixado não foi encontrado.")
            return
        try:
            abrir_no_sistema(caminho)
        except Exception as erro:
            messagebox.showerror(APP_TITLE, f"Não foi possível abrir o vídeo:\n{erro}")

    def _copiar_log(self) -> None:
        texto = self.texto_log.get("1.0", tk.END).strip()
        if not texto:
            messagebox.showinfo(APP_TITLE, "O log está vazio.")
            return
        self.root.clipboard_clear()
        self.root.clipboard_append(texto)
        messagebox.showinfo(APP_TITLE, "Log copiado.")

    def _abrir_log(self) -> None:
        try:
            ARQUIVO_LOG.touch(exist_ok=True)
            abrir_no_sistema(ARQUIVO_LOG)
        except Exception as erro:
            messagebox.showerror(APP_TITLE, f"Não foi possível abrir o log:\n{erro}")

    def _limpar_log_tela(self) -> None:
        self.texto_log.config(state="normal")
        self.texto_log.delete("1.0", tk.END)
        self.texto_log.config(state="disabled")

    def _gerar_relatorio_diagnostico(self) -> None:
        try:
            carimbo = time.strftime("%Y%m%d_%H%M%S")
            destino = PASTA_DADOS / f"diagnostico_{carimbo}.txt"
            linhas_log: list[str] = []
            if ARQUIVO_LOG.exists():
                try:
                    with open(ARQUIVO_LOG, "r", encoding="utf-8", errors="replace") as arquivo:
                        linhas_log = arquivo.readlines()[-250:]
                except OSError:
                    linhas_log = []

            conteudo = [
                f"{APP_TITLE} - Relatório de diagnóstico\n",
                f"Versão do aplicativo: {APP_VERSION}\n",
                f"Gerado em: {time.strftime('%Y-%m-%d %H:%M:%S')}\n",
                f"Sistema: {platform.platform()}\n",
                f"Python: {sys.version.split()[0]}\n",
                f"Arquitetura: {platform.machine()}\n",
                "\nRECURSOS\n",
                f"yt-dlp: {self.ytdlp.versao_instalada} | {self.ytdlp.caminho or 'não encontrado'} | {self.ytdlp.origem}\n",
                f"Deno: {self.deno.versao_instalada} | {self.deno.caminho or 'não encontrado'} | {self.deno.origem}\n",
                f"Runtime JS ativo: {self.runtime_js_nome or 'nenhum'} | {self.runtime_js_caminho or '—'}\n",
                f"FFmpeg: {self.ffmpeg.versao_instalada} | {self.ffmpeg.caminho or 'não encontrado'} | {self.ffmpeg.origem}\n",
                "\nCONFIGURAÇÃO\n",
                f"Destino dos vídeos: {self.pasta_destino.get()}\n",
                f"Qualidade: {self.qualidade.get()}\n",
                f"Cookies do navegador habilitados: {'sim' if self.usar_cookies_browser.get() else 'não'}\n",
                f"Navegador selecionado: {self.navegador_cookies.get()}\n",
                f"Canal yt-dlp configurado: {self.canal_ytdlp.get()}\n",
                f"Fallback HLS para 403: {'sim' if self.usar_fallback_hls.get() else 'não'}\n",
                f"PO Token Provider bgutil: {self.pot_provider_estado} | {POT_PROVIDER_SERVER}\n",
                f"Fallback PO Token: {'sim' if self.usar_fallback_pot.get() else 'não'}\n",
                f"Tarefa atual: {self.tarefa_ativa or 'nenhuma'}\n",
                f"Diagnóstico atual: {self.ultimo_diagnostico.get()}\n",
                "\nOBSERVAÇÃO DE PRIVACIDADE\n",
                "Este relatório não exporta cookies, senhas ou arquivos do navegador. O trecho do log pode conter URLs usadas no programa.\n",
                "\nÚLTIMAS LINHAS DO LOG\n",
                *linhas_log,
            ]
            destino.write_text("".join(conteudo), encoding="utf-8")
            abrir_no_sistema(destino)
            messagebox.showinfo(APP_TITLE, f"Relatório criado em:\n{destino}")
        except Exception as erro:
            messagebox.showerror(APP_TITLE, f"Não foi possível gerar o diagnóstico:\n{erro}")

    # ------------------------------------------------------------------
    # Controle de tarefas
    # ------------------------------------------------------------------
    def _tentar_iniciar_tarefa(self, nome: str) -> bool:
        with self._lock_tarefa:
            if self.tarefa_ativa is not None:
                messagebox.showinfo(APP_TITLE, f"Já existe uma tarefa em andamento: {self.tarefa_ativa}.")
                return False
            self.tarefa_ativa = nome
        self._atualizar_estado_botoes()
        return True

    def _encerrar_tarefa(self) -> None:
        with self._lock_tarefa:
            self.tarefa_ativa = None
        self.cancelar_recursos_solicitado.clear()
        self._atualizar_estado_botoes()

    def _cancelar_manutencao(self) -> None:
        if not self.tarefa_ativa or self.tarefa_ativa == "download de vídeo":
            return
        if messagebox.askyesno(APP_TITLE, "Deseja cancelar a tarefa de manutenção/verificação atual?"):
            self.cancelar_recursos_solicitado.set()
            if self.processo_recurso and self.processo_recurso.poll() is None:
                self._cancelar_processo_recurso(silencioso=True)
            self.recurso_tarefa.set("Cancelamento solicitado. Finalizando a etapa atual...")
            self._log_sistema("• Cancelamento da manutenção solicitado pelo usuário.\n")
            self.botao_cancelar_recursos.config(state="disabled")

    def _atualizar_estado_botoes(self) -> None:
        ocupado = self.tarefa_ativa is not None
        pronto = self._dependencias_prontas()
        self.botao_baixar.config(state="normal" if (pronto and not ocupado) else "disabled")
        self.botao_repetir.config(
            state="normal" if (pronto and not ocupado and self.ultima_url.get()) else "disabled"
        )
        self.botao_cancelar.config(state="normal" if self.tarefa_ativa == "download de vídeo" else "disabled")
        manutencao_ativa = bool(self.tarefa_ativa and self.tarefa_ativa.startswith("instalação"))
        self.botao_cancelar_recursos.config(state="normal" if manutencao_ativa else "disabled")
        self.botao_abrir_video.config(
            state="normal" if self.ultimo_arquivo.get() and Path(self.ultimo_arquivo.get()).is_file() else "disabled"
        )

        estado_recurso = "disabled" if ocupado else "normal"
        for nome in ("ytdlp", "deno", "ffmpeg"):
            getattr(self, f"botao_recurso_{nome}").config(state=estado_recurso)
        self.botao_verificar_updates.config(state=estado_recurso)
        if hasattr(self, "botao_app"):
            self.botao_app.config(state=estado_recurso)
        self.botao_atualizar_tudo.config(state=estado_recurso)
        if hasattr(self, "botao_instalar_pot"):
            self.botao_instalar_pot.config(state=estado_recurso)
        if hasattr(self, "botao_testar_pot"):
            self.botao_testar_pot.config(
                state="normal" if (not ocupado and self.pot_provider_instalado) else "disabled"
            )

    # ------------------------------------------------------------------
    # Componentes / recursos
    # ------------------------------------------------------------------
    def _dependencias_prontas(self) -> bool:
        return bool(self.ytdlp.caminho and self.ffmpeg.caminho and self.runtime_js_caminho)

    def _verificar_componentes_assincrono(self) -> None:
        if not self._tentar_iniciar_tarefa("verificação de recursos"):
            return
        self.status_resumo.set("Verificando recursos...")
        self.status_detalhe.set("Aguarde enquanto os executáveis instalados são testados.")
        self.recurso_tarefa.set("Verificando recursos instalados...")
        threading.Thread(target=self._worker_verificar_componentes, daemon=True).start()

    def _verificar_componentes_pos_tarefa(self) -> None:
        """Revalida recursos depois de manutenção sem disputar com uma nova ação do usuário."""
        if self.fechando or self.tarefa_ativa is not None:
            return
        self._verificar_componentes_assincrono()

    def _worker_verificar_componentes(self) -> None:
        try:
            self._coletar_componentes_locais()
            self._after_ui(self._aplicar_componentes_na_ui)
        except Exception as erro:
            self._log_sistema(f"✘ Falha ao verificar recursos: {erro}\n")
            self._after_ui(lambda erro=erro: self._mostrar_erro_tarefa("Falha ao verificar recursos", erro))

    def _coletar_componentes_locais(self, registrar_log: bool = True) -> None:
        """Testa todos os candidatos e usa o primeiro realmente funcional."""
        self.ytdlp = self._testar_candidatos_programa(
            "yt-dlp", "yt-dlp", ["--version"], registrar_log=registrar_log
        )
        self.ffmpeg = self._testar_candidatos_programa(
            "ffmpeg", "FFmpeg", ["-version"], registrar_log=registrar_log
        )
        self.deno = self._testar_candidatos_programa(
            "deno",
            "Deno",
            ["--version"],
            registrar_log=registrar_log,
            versao_minima=DENO_MIN,
        )

        self.runtime_js_caminho = None
        self.runtime_js_nome = None

        if self.deno.caminho:
            numero = versao_numerica(self.deno.versao_instalada)
            if numero is not None and numero >= DENO_MIN:
                self.runtime_js_caminho = self.deno.caminho
                self.runtime_js_nome = "deno"

        if not self.runtime_js_caminho:
            node = self._testar_candidatos_programa(
                "node",
                "Node",
                ["--version"],
                registrar_log=False,
                versao_minima=NODE_MIN,
            )
            if node.caminho:
                self.runtime_js_caminho = node.caminho
                self.runtime_js_nome = "node"
                if registrar_log:
                    self._log_sistema(
                        f"✓ Node usado como fallback JS: {node.versao_instalada} | {node.caminho}\n"
                    )

        self._coletar_pot_provider_local(registrar_log=registrar_log)

    def _coletar_pot_provider_local(self, registrar_log: bool = True) -> None:
        plugin_ok = POT_PROVIDER_PLUGIN_PATH.is_file()
        script_ok = (POT_PROVIDER_SERVER / "src" / "generate_once.ts").is_file()
        deps_ok = (POT_PROVIDER_SERVER / "node_modules").is_dir()
        versao = "—"
        try:
            dados = json.loads(POT_PROVIDER_VERSION_FILE.read_text(encoding="utf-8"))
            versao = str(dados.get("version") or "—")
        except Exception:
            pass
        self.pot_provider_instalado = bool(plugin_ok and script_ok and deps_ok)
        # Arquivos presentes não significam que o yt-dlp conseguiu carregar o plugin.
        # O estado operacional só é confirmado por um teste real do yt-dlp.
        self.pot_provider_operacional = False
        self.pot_provider_versao = versao
        if self.pot_provider_instalado:
            self.pot_provider_estado = f"INSTALADO — bgutil {versao} (teste pendente)"
            if registrar_log:
                self._log_sistema(
                    f"✓ Arquivos do PO Token Provider encontrados: bgutil {versao} | {POT_PROVIDER_SERVER}\n"
                )
        elif plugin_ok or script_ok or deps_ok:
            self.pot_provider_estado = "INCOMPLETO — reinstale"
        else:
            self.pot_provider_estado = "Opcional — não instalado"

    def _testar_candidatos_programa(
        self,
        nome_exe: str,
        nome_exibicao: str,
        args: list[str],
        registrar_log: bool = True,
        versao_minima: tuple[int, int, int] | None = None,
    ) -> ComponenteInfo:
        candidatos = candidatos_programa(nome_exe)
        if not candidatos:
            return ComponenteInfo(nome=nome_exibicao, estado="FALTANDO", origem="Não encontrado")

        ultimo_erro = ""
        encontrou_antigo = False
        for caminho, origem in candidatos:
            info = self._testar_executavel(nome_exibicao, caminho, origem, args, registrar_log=False)
            if not info.caminho:
                ultimo_erro = info.estado
                if registrar_log:
                    self._log_sistema(
                        f"AVISO: {nome_exibicao} inválido ignorado ({origem}): {caminho}\n"
                    )
                continue

            if versao_minima is not None:
                numero = versao_numerica(info.versao_instalada)
                if numero is None:
                    ultimo_erro = "ERRO — versão não identificada"
                    if registrar_log:
                        self._log_sistema(
                            f"AVISO: {nome_exibicao} ignorado porque a versão não pôde ser identificada: {caminho}\n"
                        )
                    continue
                if numero < versao_minima:
                    encontrou_antigo = True
                    ultimo_erro = f"DESATUALIZADO — necessário {'.'.join(map(str, versao_minima))}+"
                    if registrar_log:
                        self._log_sistema(
                            f"AVISO: {nome_exibicao} antigo ignorado ({info.versao_instalada}): {caminho}\n"
                        )
                    continue

            info.estado = "OK"
            if registrar_log:
                self._log_sistema(f"✓ {nome_exibicao}: {info.versao_instalada} | {caminho}\n")
            return info

        estado = ultimo_erro or ("DESATUALIZADO" if encontrou_antigo else "ERRO — nenhum executável funcional")
        return ComponenteInfo(nome=nome_exibicao, estado=estado, origem="Candidatos rejeitados")

    def _testar_executavel(
        self, nome: str, caminho: str | None, origem: str, args: list[str], registrar_log: bool = True
    ) -> ComponenteInfo:
        info = ComponenteInfo(nome=nome, caminho=caminho, origem=origem)
        if not caminho:
            info.estado = "FALTANDO"
            return info

        ok, saida = executar_curto([caminho, *args])
        if ok:
            info.versao_instalada = saida
            info.estado = "OK"
            if registrar_log:
                self._log_sistema(f"✓ {nome}: {saida} | {caminho}\n")
        else:
            info.caminho = None
            info.versao_instalada = "—"
            info.estado = "ERRO — executável não iniciou"
            if registrar_log:
                self._log_sistema(f"✘ {nome} encontrado, mas falhou ao executar: {saida} | {caminho}\n")
        return info

    def _aplicar_componentes_na_ui(self) -> None:
        self._atualizar_vars_componente("ytdlp", self.ytdlp)
        self._atualizar_vars_componente("deno", self.deno)
        self._atualizar_vars_componente("ffmpeg", self.ffmpeg)

        if self.runtime_js_nome == "deno":
            self.status_runtime.set(f"OK — Deno {self.deno.versao_instalada}")
        elif self.runtime_js_nome == "node":
            self.status_runtime.set("OK — Node 22+ como alternativa (Deno recomendado)")
        else:
            self.status_runtime.set("FALTANDO — instale Deno 2.3.0+")
        self.status_pot_provider.set(self.pot_provider_estado)

        if self._dependencias_prontas():
            self.status_resumo.set("Pronto para baixar")
            if self.runtime_js_nome == "node":
                self.status_detalhe.set("Tudo pronto. Node está sendo usado como runtime JavaScript alternativo.")
            else:
                self.status_detalhe.set("Todos os componentes necessários foram encontrados e testados.")
            if not self._preservar_diagnostico:
                self.ultimo_diagnostico.set("Nenhum problema detectado. O programa está pronto para uso.")
        else:
            faltando: list[str] = []
            if not self.ytdlp.caminho:
                faltando.append("yt-dlp")
            if not self.runtime_js_caminho:
                faltando.append("Deno/runtime JS")
            if not self.ffmpeg.caminho:
                faltando.append("FFmpeg")
            self.status_resumo.set("Configuração incompleta")
            self.status_detalhe.set("Falta ou está com problema: " + ", ".join(faltando) + ".")
            self.ultimo_diagnostico.set(
                "Abra a aba Recursos e clique em 'Instalar / Atualizar tudo' ou corrija apenas o item marcado."
            )

        self._preservar_diagnostico = False
        self.recurso_tarefa.set("Verificação local concluída.")
        self._encerrar_tarefa()

    def _atualizar_vars_componente(self, chave: str, info: ComponenteInfo) -> None:
        self.vars_componentes[chave]["estado"].set(info.estado)
        # Só a exibição é encurtada ("ffmpeg version 9.0.2-essentials_build-www.gyan.dev
        # Copyright (c) ..." -> "9.0.2-essentials_build"); a comparação usa o texto original.
        exibicao = re.sub(r"\s+Copyright.*$", "", info.versao_instalada or "")
        exibicao = re.sub(r"^(ffmpeg|deno)\s+(version\s+)?", "", exibicao, flags=re.IGNORECASE)
        exibicao = re.sub(r"-www\.gyan\.dev$", "", exibicao)
        self.vars_componentes[chave]["instalada"].set(exibicao or "—")
        self.vars_componentes[chave]["caminho"].set(info.caminho or "—")

    def _verificar_atualizacoes(self) -> None:
        if not self._tentar_iniciar_tarefa("verificação de atualizações"):
            return
        self.abas.select(self.aba_recursos)
        canal_ytdlp = self.canal_ytdlp.get()
        repo_ytdlp = self._repo_ytdlp(canal_ytdlp)
        self.recurso_tarefa.set(f"Consultando versões mais recentes — yt-dlp: {canal_ytdlp}...")
        self.barra_recursos.config(mode="indeterminate")
        self.barra_recursos.start(12)
        threading.Thread(
            target=self._worker_verificar_atualizacoes,
            args=(repo_ytdlp, canal_ytdlp),
            daemon=True,
        ).start()

    def _worker_verificar_atualizacoes(self, repo_ytdlp: str, canal_ytdlp: str) -> None:
        erros: list[str] = []
        try:
            # Revalida o que está instalado antes de comparar versões, sem duplicar o log de inicialização.
            self._coletar_componentes_locais(registrar_log=False)

            try:
                latest = github_latest(repo_ytdlp)
                self.ytdlp.versao_latest = latest
                self._log_sistema(f"• yt-dlp {canal_ytdlp} mais recente: {latest}\n")
            except Exception as erro:
                erros.append(f"yt-dlp: {erro}")

            try:
                latest = github_latest("denoland/deno")
                self.deno.versao_latest = latest
                self._log_sistema(f"• Deno mais recente: {latest}\n")
            except Exception as erro:
                erros.append(f"Deno: {erro}")

            try:
                latest = baixar_texto("https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip.ver").strip()
                if not latest:
                    raise RuntimeError("resposta vazia")
                self.ffmpeg.versao_latest = latest
                self._log_sistema(f"• FFmpeg build mais recente: {latest}\n")
            except Exception as erro:
                erros.append(f"FFmpeg: {erro}")

            self._after_ui(lambda: self._aplicar_latest_na_ui(erros))
        except Exception as erro:
            self._after_ui(lambda erro=erro: self._mostrar_erro_tarefa("Falha ao verificar atualizações", erro))

    def _aplicar_latest_na_ui(self, erros: list[str]) -> None:
        self.barra_recursos.stop()
        self.barra_recursos.config(mode="determinate", value=0)

        self._atualizar_vars_componente("ytdlp", self.ytdlp)
        self._atualizar_vars_componente("deno", self.deno)
        self._atualizar_vars_componente("ffmpeg", self.ffmpeg)
        if self.runtime_js_nome == "deno":
            self.status_runtime.set(f"OK — Deno {self.deno.versao_instalada}")
        elif self.runtime_js_nome == "node":
            self.status_runtime.set("OK — Node 22+ como alternativa (Deno recomendado)")
        else:
            self.status_runtime.set("FALTANDO — instale Deno 2.3.0+")
        self.status_pot_provider.set(self.pot_provider_estado)

        for chave, info in (("ytdlp", self.ytdlp), ("deno", self.deno), ("ffmpeg", self.ffmpeg)):
            self.vars_componentes[chave]["latest"].set(info.versao_latest)
            if info.caminho and info.versao_latest not in ("Não verificada", "—"):
                if chave == "ffmpeg" and info.origem != "Gerenciado pelo programa":
                    # Builds Git/full externos não seguem necessariamente a mesma numeração
                    # do pacote Essentials. Não comparar datas (2026-08-17) com 9.0.1.
                    info.estado = "OK — build externo preservado"
                else:
                    cmp = (
                        comparar_versoes_ytdlp(info.versao_instalada, info.versao_latest)
                        if chave == "ytdlp"
                        else comparar_versoes(info.versao_instalada, info.versao_latest)
                    )
                    if cmp == -1:
                        info.estado = "ATUALIZAÇÃO DISPONÍVEL"
                    elif cmp in (0, 1):
                        # Não sobrescrever erros importantes do runtime
                        if not info.estado.startswith(("ERRO", "DESATUALIZADO")):
                            info.estado = "OK — atualizado"
                self.vars_componentes[chave]["estado"].set(info.estado)

        if erros:
            self.recurso_tarefa.set("Verificação concluída com falhas de rede. Veja o Log técnico.")
            for item in erros:
                self._log_sistema(f"AVISO ao verificar atualização: {item}\n")
        else:
            self.recurso_tarefa.set("Versões mais recentes verificadas.")
        self._encerrar_tarefa()

    def _instalar_atualizar_pot_provider(self) -> None:
        if os.name != "nt":
            messagebox.showinfo(APP_TITLE, "A preparação automática do PO Token Provider está preparada para Windows.")
            return
        if not self._tentar_iniciar_tarefa("instalação de PO Token Provider"):
            return
        self.abas.select(self.aba_recursos)
        self.status_pot_provider.set("INSTALANDO / ATUALIZANDO...")
        self.recurso_tarefa.set("Preparando compatibilidade PO Token...")
        self._recurso_progresso(0)
        self._log_sistema("\n--- Instalação/atualização: PO Token Provider (bgutil) ---\n")
        threading.Thread(target=self._worker_instalar_pot_provider, daemon=True).start()

    def _worker_instalar_pot_provider(self) -> None:
        try:
            versao = self._instalar_pot_provider_sync()
            self._after_ui(lambda versao=versao: self._pot_provider_concluido(versao))
        except Exception as erro:
            self._after_ui(lambda erro=erro: self._pot_provider_falhou(erro))

    def _instalar_pot_provider_sync(self) -> str:
        self._coletar_componentes_locais(registrar_log=False)
        if not self.deno.caminho:
            raise RuntimeError("Deno 2.3.0+ é necessário. Instale/atualize o Deno primeiro.")

        versao, plugin_url, plugin_hash = github_asset_latest(POT_PROVIDER_REPO, POT_PROVIDER_PLUGIN_ASSET)
        commit = github_tag_commit(POT_PROVIDER_REPO, versao)
        self._log_sistema(f"• bgutil selecionado: {versao} | commit {commit[:12]}\n")

        plugin_temp = self._baixar_arquivo(plugin_url, "Plugin PO Token")
        fonte_temp = ""
        extracao_temp: Path | None = None
        nova_home: Path | None = None
        try:
            self._validar_hash(plugin_temp, plugin_hash, "Plugin PO Token")
            with zipfile.ZipFile(plugin_temp, "r") as z:
                if not any(n.startswith("yt_dlp_plugins/") for n in z.namelist()):
                    raise RuntimeError("O plugin PO Token não contém a estrutura esperada do yt-dlp.")

            self._verificar_cancelamento_recursos()
            fonte_temp = self._baixar_arquivo(
                f"https://github.com/{POT_PROVIDER_REPO}/archive/{commit}.zip",
                "Código do provedor PO Token",
            )
            extracao_temp = Path(tempfile.mkdtemp(prefix="pot_provider_src_", dir=str(PASTA_DADOS)))
            extrair_zip_seguro(fonte_temp, extracao_temp)
            raizes = [x for x in extracao_temp.iterdir() if x.is_dir()]
            repo_raiz = next((x for x in raizes if (x / "server" / "src" / "generate_once.ts").is_file()), None)
            if repo_raiz is None:
                raise RuntimeError("O código oficial do provedor não contém server/src/generate_once.ts.")

            nova_home = PASTA_DADOS / f"pot-provider.novo.{os.getpid()}.{int(time.time())}"
            if nova_home.exists():
                shutil.rmtree(nova_home, ignore_errors=True)
            shutil.copytree(repo_raiz, nova_home)
            servidor = nova_home / "server"

            self._ui_set(self.recurso_tarefa, "Preparando dependências do PO Token Provider com Deno...")
            self._executar_processo_recurso(
                [self.deno.caminho, "install", "--allow-scripts=npm:canvas", "--frozen"],
                servidor,
                "Preparação do PO Token Provider com Deno",
            )
            if not (servidor / "node_modules").is_dir():
                raise RuntimeError("A preparação terminou sem criar node_modules.")

            cache = nova_home / "cache-teste"
            cache.mkdir(parents=True, exist_ok=True)
            ok, saida = executar_curto([
                self.deno.caminho, "run", "--allow-env", "--allow-net",
                f"--allow-ffi={servidor / 'node_modules'}",
                f"--allow-write={cache}",
                f"--allow-read={cache},{servidor / 'node_modules'}",
                str(servidor / "src" / "generate_once.ts"), "--version",
            ], timeout=180)  # 1ª execução compila TypeScript + deps npm; 30 s não bastava.
            shutil.rmtree(cache, ignore_errors=True)
            if not ok:
                raise RuntimeError(f"O gerador de PO Token não passou no teste: {saida}")

            (nova_home / "version.json").write_text(
                json.dumps({"version": versao, "commit": commit, "installed_at": time.strftime("%Y-%m-%d %H:%M:%S")}, indent=2),
                encoding="utf-8",
            )
            self._verificar_cancelamento_recursos()
            self._substituir_diretorio_atomico(nova_home, POT_PROVIDER_HOME)
            nova_home = None

            PASTA_YTDLP_PLUGINS.mkdir(parents=True, exist_ok=True)
            self._substituir_atomico(plugin_temp, POT_PROVIDER_PLUGIN_PATH)
            plugin_temp = ""
            self._coletar_pot_provider_local(registrar_log=True)
            if not self.pot_provider_instalado:
                raise RuntimeError("A instalação terminou, mas a verificação local do PO Token Provider falhou.")
            return versao
        finally:
            self._remover_se_existe(plugin_temp)
            self._remover_se_existe(fonte_temp)
            if extracao_temp is not None:
                shutil.rmtree(extracao_temp, ignore_errors=True)
            if nova_home is not None:
                shutil.rmtree(nova_home, ignore_errors=True)

    def _executar_processo_recurso(self, comando: list[str], cwd: str | Path, rotulo: str) -> None:
        self._verificar_cancelamento_recursos()
        env = os.environ.copy()
        env.update({"DENO_NO_PROMPT": "1", "DENO_NO_UPDATE_CHECK": "1", "FORCE_COLOR": "0", "NO_COLOR": "1"})
        processo = subprocess.Popen(
            comando, cwd=str(cwd), stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
            text=True, errors="replace", bufsize=1, env=env, **kwargs_sem_janela(novo_grupo=True),
        )
        self.processo_recurso = processo
        ultimas: list[str] = []
        assert processo.stdout is not None
        try:
            for linha in processo.stdout:
                ultimas.append(linha)
                if len(ultimas) > 80:
                    ultimas.pop(0)
                self._log_sistema(linha)
                if self.cancelar_recursos_solicitado.is_set():
                    self._cancelar_processo_recurso(silencioso=True)
                    break
            codigo = processo.wait()
        finally:
            self.processo_recurso = None
        self._verificar_cancelamento_recursos()
        if codigo != 0:
            raise RuntimeError(f"{rotulo} falhou (código {codigo}).\n{''.join(ultimas[-12:]).strip()}")

    def _cancelar_processo_recurso(self, silencioso: bool) -> None:
        processo = self.processo_recurso
        if not processo or processo.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(processo.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5, **kwargs_sem_janela(),
                )
            else:
                processo.terminate()
        except Exception as erro:
            try:
                processo.kill()
            except Exception:
                pass
            if not silencioso:
                self._log_sistema(f"AVISO ao cancelar processo de recurso: {erro}\n")

    def _substituir_diretorio_atomico(self, origem: Path, destino: Path) -> None:
        self._verificar_cancelamento_recursos()
        destino.parent.mkdir(parents=True, exist_ok=True)
        backup = destino.with_name(destino.name + ".bak")
        if backup.exists():
            shutil.rmtree(backup, ignore_errors=True)
        moveu = False
        try:
            if destino.exists():
                os.replace(destino, backup)
                moveu = True
            os.replace(origem, destino)
        except Exception:
            if moveu and not destino.exists() and backup.exists():
                os.replace(backup, destino)
            raise
        else:
            shutil.rmtree(backup, ignore_errors=True)

    @staticmethod
    def _avaliar_saida_pot_provider(texto: str) -> tuple[bool, str]:
        t = (texto or "").lower()
        if "script path doesn't exist" in t or "script path does not exist" in t:
            return False, "O plugin foi carregado, mas não encontrou o gerador bgutil."
        if "error fetching po token" in t or "potokenprovidererror" in t:
            return False, "O bgutil foi carregado, mas falhou ao gerar o PO Token."
        if "po token providers:" in t and "bgutil" in t:
            if "generating a gvs po token" in t or "pot:bgutil:script" in t:
                return True, "bgutil carregado e gerador de PO Token acionado pelo yt-dlp."
            return True, "bgutil carregado pelo yt-dlp; geração será acionada quando a rota exigir token."
        if "bgutil" in t and "yt_dlp_plugins" in t:
            return True, "Plugin bgutil localizado pelo yt-dlp."
        return False, "O yt-dlp não confirmou o carregamento do plugin bgutil."

    def _comando_teste_pot_provider(
        self,
        ytdlp_path: str,
        url: str,
        usar_cookies: bool,
        navegador_cookies: str,
    ) -> list[str]:
        runtime_arg = f"{self.runtime_js_nome}:{self.runtime_js_caminho}"
        comando = [
            ytdlp_path,
            "--ignore-config",
            "--no-colors",
            "-v",
            "-F",
            "--no-playlist",
            "--js-runtimes", runtime_arg,
            "--ffmpeg-location", self.ffmpeg.caminho,
            "--extractor-args", "youtube:player_client=mweb",
            "--extractor-args", f"youtubepot-bgutilscript:server_home={POT_PROVIDER_SERVER}",
        ]
        if usar_cookies and navegador_cookies in NAVEGADORES_COOKIES:
            comando += ["--cookies-from-browser", navegador_cookies]
        comando.append(url)
        return comando

    def _testar_pot_provider(self) -> None:
        if not self.pot_provider_instalado:
            messagebox.showinfo(APP_TITLE, "Instale a compatibilidade PO Token antes de testar.")
            return
        url = self.entrada_url.get().strip() or self.ultima_url.get().strip()
        if not url:
            messagebox.showinfo(APP_TITLE, "Cole um link do YouTube para testar a compatibilidade PO Token.")
            return
        if not self._tentar_iniciar_tarefa("teste de PO Token Provider"):
            return
        self.abas.select(self.aba_recursos)
        self.status_pot_provider.set("TESTANDO COM YT-DLP...")
        self.recurso_tarefa.set("Testando se o yt-dlp consegue carregar e usar o bgutil...")
        self._log_sistema("\n--- Teste real do PO Token Provider ---\n")
        usar_cookies = bool(self.usar_cookies_browser.get())
        navegador = self.navegador_cookies.get().strip().lower()
        threading.Thread(
            target=self._worker_testar_pot_provider,
            args=(url, usar_cookies, navegador),
            daemon=True,
        ).start()

    def _worker_testar_pot_provider(self, url: str, usar_cookies: bool, navegador: str) -> None:
        try:
            ytdlp_path = self.ytdlp.caminho or ""
            if not ytdlp_path:
                raise RuntimeError("yt-dlp não está disponível para o teste.")
            comando = self._comando_teste_pot_provider(ytdlp_path, url, usar_cookies, navegador)
            resultado = subprocess.run(
                comando,
                stdout=subprocess.PIPE,
                stderr=subprocess.STDOUT,
                text=True,
                errors="replace",
                timeout=75,
                **kwargs_sem_janela(),
            )
            texto = resultado.stdout or ""
            self._log_sistema(texto)
            ok, detalhe = self._avaliar_saida_pot_provider(texto)
            self.pot_provider_operacional = ok
            self._after_ui(lambda ok=ok, detalhe=detalhe: self._concluir_teste_pot_provider(ok, detalhe))
        except Exception as erro:
            self.pot_provider_operacional = False
            self._log_sistema(f"✘ Teste do PO Token Provider falhou: {erro}\n")
            self._after_ui(
                lambda erro=erro: self._concluir_teste_pot_provider(
                    False, f"Falha ao executar o teste: {erro}"
                )
            )

    def _concluir_teste_pot_provider(self, ok: bool, detalhe: str) -> None:
        if ok:
            self.pot_provider_estado = f"OK — bgutil {self.pot_provider_versao} operacional"
            self.status_pot_provider.set(self.pot_provider_estado)
            self.recurso_tarefa.set("Teste concluído: PO Token Provider carregado corretamente.")
            self.ultimo_diagnostico.set(
                "Compatibilidade PO Token operacional. Ela será usada automaticamente se o HTTP 403 persistir."
            )
            self._log_sistema(f"✓ Teste PO Token: {detalhe}\n")
        else:
            self.pot_provider_estado = "FALHA NO TESTE — reinstale/verifique log"
            self.status_pot_provider.set(self.pot_provider_estado)
            self.recurso_tarefa.set("O PO Token Provider está instalado, mas não passou no teste real.")
            self.ultimo_diagnostico.set(detalhe)
            self._log_sistema(f"✘ Teste PO Token: {detalhe}\n")
            self.abas.select(self.aba_log)
        self._encerrar_tarefa()

    def _pot_provider_concluido(self, versao: str) -> None:
        self.pot_provider_operacional = False
        self.status_pot_provider.set(f"INSTALADO — bgutil {versao} (teste pendente)")
        self.recurso_tarefa.set(
            f"bgutil {versao} instalado. Use 'Testar PO Token' ou tente o vídeo novamente."
        )
        self._recurso_progresso(100)
        self._encerrar_tarefa()
        self._after_ui(self._verificar_componentes_pos_tarefa, 100)

    def _pot_provider_falhou(self, erro: Exception) -> None:
        cancelado = self.cancelar_recursos_solicitado.is_set() or "cancelada pelo usuário" in str(erro).lower()
        self.status_pot_provider.set("Instalação cancelada" if cancelado else "FALHA — veja Log técnico")
        if cancelado:
            self.recurso_tarefa.set("Instalação do PO Token Provider cancelada.")
        else:
            self.recurso_tarefa.set("Falha ao preparar PO Token Provider. Veja o Log técnico.")
            self.ultimo_diagnostico.set(f"Falha ao preparar PO Token Provider: {erro}")
            self._log_sistema(f"✘ Falha ao preparar PO Token Provider: {erro}\n")
            self.abas.select(self.aba_log)
            messagebox.showerror(APP_TITLE, f"Não foi possível preparar a compatibilidade PO Token.\n\n{erro}\n\nVeja o Log técnico.")
        self._recurso_progresso(0)
        self._encerrar_tarefa()

    # ------------------------------------------------------------------
    # Downloads/instalações de recursos
    # ------------------------------------------------------------------
    def _baixar_ou_atualizar_ytdlp(self) -> None:
        canal = self.canal_ytdlp.get()
        repo = self._repo_ytdlp(canal)
        self._iniciar_instalacao_recurso("yt-dlp", lambda: self._worker_instalar_ytdlp(repo, canal))

    def _baixar_ou_atualizar_deno(self) -> None:
        self._iniciar_instalacao_recurso("Deno", self._worker_instalar_deno)

    def _baixar_ou_atualizar_ffmpeg(self) -> None:
        self._iniciar_instalacao_recurso("FFmpeg", self._worker_instalar_ffmpeg)

    def _iniciar_instalacao_recurso(self, nome: str, worker: Callable[[], None]) -> None:
        if os.name != "nt":
            messagebox.showinfo(APP_TITLE, "A instalação automática de executáveis está preparada para Windows.")
            return
        if not self._tentar_iniciar_tarefa(f"instalação de {nome}"):
            return
        self.abas.select(self.aba_recursos)
        chave = {"yt-dlp": "ytdlp", "Deno": "deno", "FFmpeg": "ffmpeg"}.get(nome)
        if chave:
            self.vars_componentes[chave]["estado"].set("BAIXANDO / ATUALIZANDO...")
        self.recurso_tarefa.set(f"Preparando {nome}...")
        self._recurso_progresso(0)
        self._log_sistema(f"\n--- Instalação/atualização: {nome} ---\n")
        threading.Thread(target=worker, daemon=True).start()

    # Os workers abaixo só embrulham as versões síncronas (usadas também pelo
    # "Instalar tudo"), para existir uma única implementação de cada instalação.
    def _worker_instalar_ytdlp(self, repo_ytdlp: str, canal_ytdlp: str) -> None:
        try:
            versao = self._instalar_ytdlp_sync(repo_ytdlp, canal_ytdlp)
            self._after_ui(lambda: self._instalacao_concluida("yt-dlp", versao))
        except Exception as erro:
            self._after_ui(lambda erro=erro: self._instalacao_falhou("yt-dlp", erro))

    def _worker_instalar_deno(self) -> None:
        try:
            versao = self._instalar_deno_sync()
            self._after_ui(lambda: self._instalacao_concluida("Deno", versao))
        except Exception as erro:
            self._after_ui(lambda erro=erro: self._instalacao_falhou("Deno", erro))

    def _worker_instalar_ffmpeg(self) -> None:
        """Usa o build Essentials da gyan.dev, um dos builds Windows indicados por ffmpeg.org."""
        try:
            versao = self._instalar_ffmpeg_sync()
            self._after_ui(lambda: self._instalacao_concluida("FFmpeg", versao))
        except Exception as erro:
            self._after_ui(lambda erro=erro: self._instalacao_falhou("FFmpeg", erro))

    def _instalar_atualizar_tudo(self) -> None:
        if os.name != "nt":
            messagebox.showinfo(APP_TITLE, "A instalação automática está preparada para Windows.")
            return
        if not self._tentar_iniciar_tarefa("instalação de todos os recursos"):
            return
        self.abas.select(self.aba_recursos)
        canal_ytdlp = self.canal_ytdlp.get()
        repo_ytdlp = self._repo_ytdlp(canal_ytdlp)
        self.recurso_tarefa.set(f"Instalando/atualizando recursos — yt-dlp: {canal_ytdlp}...")
        self._recurso_progresso(0)
        self._log_sistema(f"\n--- Instalação/atualização de todos os recursos | yt-dlp: {canal_ytdlp} ---\n")
        threading.Thread(
            target=self._worker_instalar_tudo,
            args=(repo_ytdlp, canal_ytdlp),
            daemon=True,
        ).start()

    def _worker_instalar_tudo(self, repo_ytdlp: str, canal_ytdlp: str) -> None:
        """Atualiza o que for necessário sem deixar uma consulta de versão derrubar todo o fluxo."""
        try:
            self._coletar_componentes_locais(registrar_log=False)
            avisos: list[str] = []

            latest_ytdlp: str | None = None
            latest_deno: str | None = None
            latest_ffmpeg: str | None = None

            try:
                latest_ytdlp = github_latest(repo_ytdlp)
                self.ytdlp.versao_latest = latest_ytdlp
                self._ui_set(self.vars_componentes["ytdlp"]["latest"], latest_ytdlp)
            except Exception as erro:
                avisos.append(f"yt-dlp: não foi possível verificar a versão mais recente ({erro})")
                self._ui_set(self.vars_componentes["ytdlp"]["latest"], "Não foi possível verificar")

            try:
                latest_deno = github_latest("denoland/deno")
                self.deno.versao_latest = latest_deno
                self._ui_set(self.vars_componentes["deno"]["latest"], latest_deno)
            except Exception as erro:
                avisos.append(f"Deno: não foi possível verificar a versão mais recente ({erro})")
                self._ui_set(self.vars_componentes["deno"]["latest"], "Não foi possível verificar")

            try:
                latest_ffmpeg = baixar_texto(
                    "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip.ver"
                ).strip()
                if not latest_ffmpeg:
                    raise RuntimeError("resposta vazia")
                self.ffmpeg.versao_latest = latest_ffmpeg
                self._ui_set(self.vars_componentes["ffmpeg"]["latest"], latest_ffmpeg)
            except Exception as erro:
                avisos.append(f"FFmpeg: não foi possível verificar a versão mais recente ({erro})")
                self._ui_set(self.vars_componentes["ffmpeg"]["latest"], "Não foi possível verificar")

            etapas: list[tuple[str, str, ComponenteInfo, str | None, Callable[[], None]]] = [
                ("yt-dlp", "ytdlp", self.ytdlp, latest_ytdlp, lambda: self._instalar_ytdlp_sync(repo_ytdlp, canal_ytdlp)),
                ("Deno", "deno", self.deno, latest_deno, self._instalar_deno_sync),
                ("FFmpeg", "ffmpeg", self.ffmpeg, latest_ffmpeg, self._instalar_ffmpeg_sync),
            ]
            executar: list[tuple[str, str, Callable[[], None]]] = []

            for nome, chave, info, latest, funcao in etapas:
                if chave == "ffmpeg" and info.caminho and info.origem != "Gerenciado pelo programa":
                    self._log_sistema(
                        f"✓ FFmpeg externo preservado ({info.origem}); atualização automática dispensada.\n"
                    )
                    self._ui_set(self.vars_componentes[chave]["estado"], "OK — build externo preservado")
                    continue

                # Recurso faltando/inválido deve ser reparado mesmo se a consulta
                # da versão mais recente tiver falhado; o instalador fará sua própria
                # consulta à fonte oficial e reportará o erro específico se necessário.
                if not info.caminho:
                    executar.append((nome, chave, funcao))
                    continue

                if latest is None:
                    self._ui_set(self.vars_componentes[chave]["estado"], "OK — atualização não verificada")
                    self._log_sistema(f"AVISO: {nome} está funcional, mas a atualização não pôde ser verificada.\n")
                    continue

                cmp = (
                    comparar_versoes_ytdlp(info.versao_instalada, latest)
                    if chave == "ytdlp"
                    else comparar_versoes(info.versao_instalada, latest)
                )
                if cmp is None or cmp < 0:
                    executar.append((nome, chave, funcao))
                else:
                    self._log_sistema(f"✓ {nome} já está atualizado; download dispensado.\n")
                    self._ui_set(self.vars_componentes[chave]["estado"], "OK — atualizado")

            if not executar:
                if avisos:
                    self._after_ui(lambda avisos=avisos: self._tudo_concluido_com_avisos([], avisos))
                else:
                    self._after_ui(self._tudo_ja_atualizado)
                return

            total = len(executar)
            falhas: list[str] = []
            sucessos: list[str] = []
            for indice, (nome, chave, funcao) in enumerate(executar, start=1):
                if self.cancelar_recursos_solicitado.is_set():
                    raise RuntimeError("Manutenção cancelada pelo usuário.")
                self._ui_set(self.vars_componentes[chave]["estado"], "BAIXANDO / ATUALIZANDO...")
                self._ui_set(self.recurso_tarefa, f"Etapa {indice}/{total}: instalando {nome}...")
                try:
                    funcao()
                    sucessos.append(nome)
                    self._ui_set(self.vars_componentes[chave]["estado"], "INSTALADO — validando...")
                    self._log_sistema(f"✓ Etapa concluída: {nome}.\n")
                except Exception as erro:
                    if self.cancelar_recursos_solicitado.is_set():
                        raise
                    falhas.append(f"{nome}: {erro}")
                    self._ui_set(self.vars_componentes[chave]["estado"], "FALHA — veja Log técnico")
                    self._log_sistema(f"✘ Falha em {nome}; os demais recursos continuarão: {erro}\n")

            # Revalidação real após as trocas, ainda fora da thread gráfica.
            self._coletar_componentes_locais(registrar_log=False)
            self._after_ui(
                lambda sucessos=sucessos, falhas=falhas, avisos=avisos: self._tudo_concluido_com_resultado(
                    sucessos, falhas, avisos
                )
            )
        except Exception as erro:
            self._after_ui(lambda erro=erro: self._instalacao_falhou("recursos", erro))

    # versões síncronas reutilizadas pelo instalar tudo
    def _instalar_ytdlp_sync(self, repo_ytdlp: str, canal_ytdlp: str) -> str:
        arquitetura = detectar_arquitetura_windows()
        asset = "yt-dlp_arm64.exe" if arquitetura == "arm64" else "yt-dlp.exe"
        versao_release, url, esperado = github_asset_latest(repo_ytdlp, asset)
        self._log_sistema(f"• yt-dlp {canal_ytdlp} selecionado: {versao_release}\n")
        temp = self._baixar_arquivo(url, "yt-dlp")
        try:
            self._validar_hash(temp, esperado, "yt-dlp")
            ok_novo, versao_nova = executar_curto([temp, "--version"], timeout=12)
            if not ok_novo or versao_ytdlp(versao_nova) is None:
                raise RuntimeError(f"O novo yt-dlp não passou no teste antes da instalação: {versao_nova}")
            self._log_sistema(f"✓ Novo yt-dlp testado antes da substituição: {versao_nova}\n")
            self._substituir_atomico(temp, PASTA_COMPONENTES / "yt-dlp.exe")
        finally:
            self._remover_se_existe(temp)
        ok, versao = executar_curto([str(PASTA_COMPONENTES / "yt-dlp.exe"), "--version"])
        if not ok or versao_ytdlp(versao) is None:
            raise RuntimeError(f"yt-dlp falhou no teste após instalação: {versao}")
        self._log_sistema(f"✓ yt-dlp instalado: {versao}\n")
        return versao

    def _instalar_deno_sync(self) -> str:
        arquitetura = detectar_arquitetura_windows()
        asset = "deno-aarch64-pc-windows-msvc.zip" if arquitetura == "arm64" else "deno-x86_64-pc-windows-msvc.zip"
        versao_release, url, esperado = github_asset_latest("denoland/deno", asset)
        self._log_sistema(f"• Deno release selecionada: {versao_release}\n")
        temp = self._baixar_arquivo(url, "Deno")
        try:
            self._validar_hash(temp, esperado, "Deno")
            with zipfile.ZipFile(temp, "r") as z:
                nome = next((n for n in z.namelist() if Path(n).name.lower() == "deno.exe"), None)
                if not nome:
                    raise RuntimeError("deno.exe não encontrado dentro do ZIP.")
                dados = z.read(nome)
            novo = PASTA_COMPONENTES / "deno_novo.exe"
            novo.write_bytes(dados)
            ok_novo, versao_nova = executar_curto([str(novo), "--version"], timeout=12)
            numero_novo = versao_numerica(versao_nova)
            if not ok_novo or numero_novo is None or numero_novo < DENO_MIN:
                self._remover_se_existe(novo)
                raise RuntimeError(f"O novo Deno não passou no teste antes da instalação: {versao_nova}")
            self._log_sistema(f"✓ Novo Deno testado antes da substituição: {versao_nova}\n")
            self._substituir_atomico(str(novo), PASTA_COMPONENTES / "deno.exe")
        finally:
            self._remover_se_existe(temp)
        ok, versao = executar_curto([str(PASTA_COMPONENTES / "deno.exe"), "--version"])
        numero = versao_numerica(versao)
        if not ok or numero is None or numero < DENO_MIN:
            raise RuntimeError(f"Deno incompatível após instalação: {versao}")
        self._log_sistema(f"✓ Deno instalado: {versao}\n")
        return versao

    def _instalar_ffmpeg_sync(self) -> str:
        if detectar_arquitetura_windows() != "x64":
            raise RuntimeError("FFmpeg automático disponível apenas para Windows x64.")
        url = "https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip"
        temp = self._baixar_arquivo(url, "FFmpeg")
        try:
            esperado = extrair_hash(baixar_texto(url + ".sha256"))
            if not esperado:
                raise RuntimeError("SHA-256 do FFmpeg não encontrado.")
            self._validar_hash(temp, esperado, "FFmpeg")
            with zipfile.ZipFile(temp, "r") as z:
                nomes = z.namelist()
                ffn = next((n for n in nomes if n.lower().endswith("/bin/ffmpeg.exe")), None)
                fpn = next((n for n in nomes if n.lower().endswith("/bin/ffprobe.exe")), None)
                if not ffn:
                    raise RuntimeError("ffmpeg.exe não encontrado no ZIP.")
                novo = PASTA_COMPONENTES / "ffmpeg_novo.exe"
                novo.write_bytes(z.read(ffn))
                ok_novo, versao_nova = executar_curto([str(novo), "-version"], timeout=15)
                if not ok_novo or versao_numerica(versao_nova) is None:
                    self._remover_se_existe(novo)
                    raise RuntimeError(f"O novo FFmpeg não passou no teste antes da instalação: {versao_nova}")
                self._log_sistema(f"✓ Novo FFmpeg testado antes da substituição: {versao_nova}\n")
                self._substituir_atomico(str(novo), PASTA_COMPONENTES / "ffmpeg.exe")
                if fpn:
                    probe = PASTA_COMPONENTES / "ffprobe_novo.exe"
                    probe.write_bytes(z.read(fpn))
                    self._substituir_atomico(str(probe), PASTA_COMPONENTES / "ffprobe.exe")
        finally:
            self._remover_se_existe(temp)
        ok, versao = executar_curto([str(PASTA_COMPONENTES / "ffmpeg.exe"), "-version"], timeout=12)
        if not ok or versao_numerica(versao) is None:
            raise RuntimeError(f"FFmpeg falhou no teste após instalação: {versao}")
        self._log_sistema(f"✓ FFmpeg instalado: {versao}\n")
        return versao

    def _baixar_arquivo(self, url: str, rotulo: str) -> str:
        caminho_temp = ""
        try:
            if self.cancelar_recursos_solicitado.is_set():
                raise RuntimeError("Manutenção cancelada pelo usuário.")
            with urllib.request.urlopen(requisicao(url), timeout=45) as resposta:
                total = int(resposta.headers.get("Content-Length") or 0)
                sufixo = Path(urllib.parse.urlparse(url).path).suffix
                if not sufixo:
                    sufixo = Path(urllib.parse.urlparse(resposta.geturl()).path).suffix
                sufixo = sufixo or ".tmp"
                fd, caminho_temp = tempfile.mkstemp(prefix="baixador_recurso_", suffix=sufixo)
                os.close(fd)

                baixado = 0
                inicio = time.monotonic()
                with open(caminho_temp, "wb") as destino:
                    while True:
                        if self.cancelar_recursos_solicitado.is_set():
                            raise RuntimeError("Manutenção cancelada pelo usuário.")
                        bloco = resposta.read(1024 * 512)
                        if not bloco:
                            break
                        destino.write(bloco)
                        baixado += len(bloco)
                        decorrido = max(time.monotonic() - inicio, 0.001)
                        velocidade = (baixado / decorrido) / (1024 * 1024)
                        mb = baixado / (1024 * 1024)
                        if total:
                            pct = min(100.0, baixado * 100.0 / total)
                            self._recurso_progresso(pct)
                            total_mb = total / (1024 * 1024)
                            self._ui_set(
                                self.recurso_tarefa,
                                f"Baixando {rotulo}: {pct:.1f}% — {mb:.1f}/{total_mb:.1f} MB — {velocidade:.1f} MB/s",
                            )
                        else:
                            self._ui_set(
                                self.recurso_tarefa,
                                f"Baixando {rotulo}: {mb:.1f} MB — {velocidade:.1f} MB/s",
                            )
            return caminho_temp
        except Exception:
            self._remover_se_existe(caminho_temp)
            raise

    def _verificar_cancelamento_recursos(self) -> None:
        if self.cancelar_recursos_solicitado.is_set():
            raise RuntimeError("Manutenção cancelada pelo usuário.")

    def _validar_hash(self, caminho: str, esperado: str, rotulo: str) -> None:
        self._verificar_cancelamento_recursos()
        self._ui_set(self.recurso_tarefa, f"Verificando integridade de {rotulo}...")
        obtido = sha256_arquivo(caminho)
        if obtido != esperado.lower():
            raise RuntimeError(f"Falha de integridade SHA-256 em {rotulo}. O arquivo foi descartado.")
        self._verificar_cancelamento_recursos()
        self._log_sistema(f"✓ SHA-256 de {rotulo} conferido.\n")

    def _substituir_atomico(self, origem: str, destino: Path) -> None:
        self._verificar_cancelamento_recursos()
        destino.parent.mkdir(parents=True, exist_ok=True)
        backup = destino.with_suffix(destino.suffix + ".bak")
        if backup.exists():
            try:
                backup.unlink()
            except OSError:
                backup = destino.with_name(f"{destino.name}.{int(time.time())}.bak")

        moveu_antigo = False
        try:
            if destino.exists():
                os.replace(destino, backup)
                moveu_antigo = True
            os.replace(origem, destino)
        except Exception:
            if moveu_antigo and not destino.exists() and backup.exists():
                os.replace(backup, destino)
            raise
        else:
            if backup.exists():
                try:
                    backup.unlink()
                except OSError:
                    # O executável novo já está instalado e testado. Um backup
                    # remanescente é preferível a declarar falsamente uma falha.
                    self._log_sistema(f"AVISO: não foi possível remover o backup antigo: {backup}\n")

    @staticmethod
    def _remover_se_existe(caminho: str | Path) -> None:
        if caminho:
            try:
                Path(caminho).unlink(missing_ok=True)
            except OSError:
                pass

    def _instalacao_concluida(self, componente: str, versao: str) -> None:
        self._recurso_progresso(100)
        self.recurso_tarefa.set(f"{componente} instalado/atualizado com sucesso: {versao}")
        self._encerrar_tarefa()
        self._after_ui(self._verificar_componentes_pos_tarefa, 100)

    def _instalacao_falhou(self, componente: str, erro: Exception) -> None:
        cancelado = self.cancelar_recursos_solicitado.is_set() or "cancelada pelo usuário" in str(erro).lower()
        if cancelado:
            self._log_sistema(f"• Manutenção de {componente} cancelada.\n")
            self.recurso_tarefa.set("Manutenção cancelada pelo usuário.")
            self.ultimo_diagnostico.set("A manutenção foi cancelada. Nenhum recurso parcialmente baixado foi instalado.")
            self._recurso_progresso(0)
            self._encerrar_tarefa()
            return

        self._log_sistema(f"✘ Falha ao instalar/atualizar {componente}: {erro}\n")
        self.recurso_tarefa.set(f"Falha em {componente}. Veja o Log técnico.")
        self.ultimo_diagnostico.set(f"Falha ao preparar {componente}: {erro}")
        self._recurso_progresso(0)
        self._encerrar_tarefa()
        self.abas.select(self.aba_log)
        messagebox.showerror(APP_TITLE, f"Não foi possível preparar {componente}.\n\n{erro}\n\nVeja o Log técnico.")

    def _tudo_concluido(self) -> None:
        self._recurso_progresso(100)
        self.recurso_tarefa.set("Todos os recursos necessários foram atualizados.")
        self._encerrar_tarefa()
        self._after_ui(self._verificar_componentes_pos_tarefa, 100)

    def _tudo_concluido_com_resultado(
        self, sucessos: list[str], falhas: list[str], avisos: list[str] | None = None
    ) -> None:
        avisos = avisos or []
        self._atualizar_vars_componente("ytdlp", self.ytdlp)
        self._atualizar_vars_componente("deno", self.deno)
        self._atualizar_vars_componente("ffmpeg", self.ffmpeg)
        if self.runtime_js_nome == "deno":
            self.status_runtime.set(f"OK — Deno {self.deno.versao_instalada}")
        elif self.runtime_js_nome == "node":
            self.status_runtime.set("OK — Node 22+ como alternativa (Deno recomendado)")
        else:
            self.status_runtime.set("FALTANDO — instale Deno 2.3.0+")

        if falhas:
            self._recurso_progresso(100 if sucessos else 0)
            if sucessos:
                self.recurso_tarefa.set(
                    f"Manutenção parcial: {len(sucessos)} recurso(s) concluído(s), {len(falhas)} com falha."
                )
            else:
                self.recurso_tarefa.set("Não foi possível atualizar os recursos selecionados. Veja o Log técnico.")
            self.ultimo_diagnostico.set("Falha na manutenção: " + " | ".join(falhas))
            self._preservar_diagnostico = True
            self._log_sistema("\nRESUMO DA MANUTENÇÃO:\n")
            for nome in sucessos:
                self._log_sistema(f"  ✓ {nome}\n")
            for item in falhas:
                self._log_sistema(f"  ✘ {item}\n")
            self._encerrar_tarefa()
            self._after_ui(self._verificar_componentes_pos_tarefa, 100)
            messagebox.showwarning(
                APP_TITLE,
                "A manutenção terminou com algumas falhas.\n\n" + "\n".join(falhas) + "\n\nVeja o Log técnico.",
            )
            return

        if avisos:
            self._tudo_concluido_com_avisos(sucessos, avisos)
            return
        self._tudo_concluido()

    def _tudo_concluido_com_avisos(self, sucessos: list[str], avisos: list[str]) -> None:
        self._recurso_progresso(100)
        self.recurso_tarefa.set("Manutenção concluída, mas algumas atualizações não puderam ser verificadas.")
        self.ultimo_diagnostico.set(
            "Os recursos continuam utilizáveis. Algumas consultas de versão falharam; veja o Log técnico."
        )
        self._log_sistema("\nAVISOS DA MANUTENÇÃO:\n")
        for item in avisos:
            self._log_sistema(f"  • {item}\n")
        self._encerrar_tarefa()
        messagebox.showwarning(
            APP_TITLE,
            "A manutenção terminou com avisos de rede/verificação.\n\n"
            + "\n".join(avisos)
            + "\n\nOs recursos funcionais foram preservados.",
        )

    def _tudo_ja_atualizado(self) -> None:
        self._recurso_progresso(100)
        self.recurso_tarefa.set("Tudo já estava atualizado. Nenhum download foi necessário.")
        self._encerrar_tarefa()
        self._after_ui(self._verificar_componentes_pos_tarefa, 100)

    # ------------------------------------------------------------------
    # Atualização do próprio programa
    # ------------------------------------------------------------------
    @staticmethod
    def _resumo_notas(notas: str, limite: int = 420) -> str:
        """Notas da release em texto corrido curto (sem marcação Markdown)."""
        texto = re.sub(r"(?m)^\s*(?:#+|>)\s*", "", notas or "")
        texto = re.sub(r"[*`]+", "", texto)
        texto = re.sub(r"\[([^\]]+)\]\([^)]+\)", r"\1", texto)
        linhas = [l.strip(" -\t") for l in texto.splitlines() if l.strip(" -\t")]
        texto = " · ".join(linhas)
        return texto if len(texto) <= limite else texto[: limite - 1].rstrip() + "…"

    def _mostrar_versao_nova(self, versao: str, notas: str) -> None:
        self._app_versao_disponivel = versao
        self.app_estado.set("ATUALIZAÇÃO DISPONÍVEL")
        self.app_latest.set(versao)
        if notas and not notas.lower().startswith("novidades"):
            notas = f"Novidades: {notas}"
        self.app_notas.set(notas)
        self.botao_app.config(text=f"Atualizar para v{versao}")
        self.aviso_versao_nova.config(text=f"● Nova versão {versao}")
        self.aviso_versao_nova.pack(fill="x", padx=22, pady=(0, 18), before=self._itens_nav["status"][0])

    def _esconder_versao_nova(self) -> None:
        self._app_versao_disponivel = ""
        self.app_notas.set("")
        self.botao_app.config(text="Verificar atualização")
        self.aviso_versao_nova.pack_forget()

    def _acao_botao_programa(self) -> None:
        if self._app_versao_disponivel:
            self._atualizar_programa()
        else:
            self._verificar_programa(manual=True)

    def _verificar_programa_silencioso(self) -> None:
        """Ao abrir: consulta o GitHub no máximo uma vez por dia e só avisa, nunca baixa."""
        if self.fechando:
            return
        decorrido = time.time() - self._ultima_verificacao_app
        if 0 <= decorrido < APP_VERIFICACAO_INTERVALO:
            return
        self._verificar_programa(manual=False)

    def _verificar_programa(self, manual: bool) -> None:
        if manual:
            if not self._tentar_iniciar_tarefa("verificação do programa"):
                return
            self.app_estado.set("Verificando...")
            self.recurso_tarefa.set("Consultando a versão mais recente do programa...")
            self.barra_recursos.config(mode="indeterminate")
            self.barra_recursos.start(12)
        threading.Thread(target=self._worker_verificar_programa, args=(manual,), daemon=True).start()

    def _worker_verificar_programa(self, manual: bool) -> None:
        try:
            release = github_release_latest(APP_REPO)
            versao = str(release.get("tag_name") or "").strip().lstrip("vV")
            notas = self._resumo_notas(str(release.get("body") or ""))
            asset = asset_atualizacao_app()
            tem_asset = any(str(a.get("name") or "") == asset for a in release.get("assets") or [])
            self._after_ui(lambda: self._aplicar_verificacao_programa(manual, versao, notas, tem_asset, None))
        except Exception as erro:
            self._after_ui(lambda erro=erro: self._aplicar_verificacao_programa(manual, "", "", False, erro))

    def _aplicar_verificacao_programa(
        self, manual: bool, versao: str, notas: str, tem_asset: bool, erro: Exception | None
    ) -> None:
        if manual:
            self.barra_recursos.stop()
            self.barra_recursos.config(mode="determinate", value=0)
        if erro is not None:
            self._log_sistema(f"AVISO ao verificar atualização do programa: {erro}\n")
            if manual:
                self.app_estado.set("ATUALIZAÇÃO DISPONÍVEL" if self._app_versao_disponivel else "")
                self.recurso_tarefa.set("Não foi possível consultar o GitHub. Veja o Log técnico.")
                self._encerrar_tarefa()
            return

        self._ultima_verificacao_app = time.time()
        if not manual and self.tarefa_ativa == "instalação do programa":
            self._salvar_config()  # a atualização em andamento já cuida do cartão
            return
        self.app_latest.set(versao or "—")
        nova = bool(versao) and app_versao_mais_nova(versao)
        # Versão nova publicada sem o arquivo deste programa (.exe ou .py): existe,
        # mas não dá para instalar daqui. Não é "OK", nem oferece o botão.
        sem_arquivo = nova and not tem_asset
        if sem_arquivo:
            self._log_sistema(
                f"AVISO: a release {versao} não traz o arquivo {asset_atualizacao_app()}; atualização ignorada.\n"
            )
            nova = False
        if nova:
            self._log_sistema(f"• Nova versão do programa disponível: {versao} (em uso: {APP_VERSION})\n")
            self._mostrar_versao_nova(versao, notas)
        else:
            self._esconder_versao_nova()
            self.app_estado.set("AVISO — versão sem arquivo" if sem_arquivo else "OK — atualizado")
            if sem_arquivo:
                self.app_notas.set(
                    f"A versão {versao} foi publicada sem o arquivo {asset_atualizacao_app()}. "
                    "Tente de novo mais tarde ou baixe pela página de releases."
                )
        self._salvar_config()

        if not manual:
            return
        self._encerrar_tarefa()
        if sem_arquivo:
            self.recurso_tarefa.set(
                f"A versão {versao} foi publicada sem o arquivo deste programa. Você continua na {APP_VERSION}."
            )
            return
        if not nova:
            self.recurso_tarefa.set(f"Você já usa a versão mais recente ({APP_VERSION}).")
            return
        self.recurso_tarefa.set(f"Versão {versao} disponível.")
        texto = f"A versão {versao} está disponível. Você usa a {APP_VERSION}."
        if notas:
            texto += f"\n\nNovidades: {notas}"
        texto += "\n\nAtualizar agora? O programa fecha e abre de novo sozinho."
        if messagebox.askyesno(APP_TITLE, texto):
            self._atualizar_programa()

    def _atualizar_programa(self) -> None:
        atual = arquivo_programa_atual()
        pagina = f"https://github.com/{APP_REPO}/releases/latest"
        if not EMPACOTADO and (atual.parent / ".git").exists():
            messagebox.showinfo(
                APP_TITLE,
                "Esta cópia do programa está numa pasta do Git.\n\n"
                "Para não sobrescrever o código local, atualize com \"git pull\".",
            )
            return
        if not pasta_permite_escrita(atual.parent):
            if messagebox.askyesno(
                APP_TITLE,
                f"O programa não tem permissão para gravar na pasta:\n{atual.parent}\n\n"
                "Deseja abrir a página de download para atualizar manualmente?",
            ):
                abrir_no_sistema(pagina)
            return
        if not self._tentar_iniciar_tarefa("instalação do programa"):
            return
        self.abas.select(self.aba_recursos)
        self.app_estado.set("INSTALANDO / ATUALIZANDO...")
        self.recurso_tarefa.set("Preparando a atualização do programa...")
        self._recurso_progresso(0)
        threading.Thread(target=self._worker_atualizar_programa, args=(atual,), daemon=True).start()

    def _worker_atualizar_programa(self, atual: Path) -> None:
        temporario = ""
        novo = caminho_programa_novo(atual)
        try:
            asset = asset_atualizacao_app()
            versao, url, sha = github_asset_latest(APP_REPO, asset)
            if not app_versao_mais_nova(versao):
                raise SemVersaoNova(
                    f"A versão publicada ({versao}) não é mais nova que a instalada ({APP_VERSION}).", versao,
                )
            self._log_sistema(f"• Atualizando o programa: {APP_VERSION} → {versao} ({asset})\n")

            temporario = self._baixar_arquivo(url, f"Baixador {versao}")
            self._validar_hash(temporario, sha, asset)

            # Copia para a pasta do programa (mesmo disco) para a troca ser só um renomear.
            self._ui_set(self.recurso_tarefa, "Preparando o arquivo novo...")
            shutil.copyfile(temporario, novo)
            self._validar_hash(str(novo), sha, asset)

            self._ui_set(self.recurso_tarefa, f"Testando a versão {versao} antes de instalar...")
            self._verificar_cancelamento_recursos()
            processo = subprocess.Popen(
                comando_programa(novo, "--self-test", ARG_VERSAO_ESPERADA, versao, isolado=True),
                cwd=str(atual.parent), env=ambiente_programa_filho(),
                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                text=True, encoding="utf-8", errors="replace", **kwargs_sem_janela(),
            )
            self.processo_recurso = processo
            try:
                saida, _ = processo.communicate(timeout=180)
            except subprocess.TimeoutExpired:
                self._cancelar_processo_recurso(silencioso=True)
                processo.communicate()
                raise RuntimeError(f"O autoteste da versão {versao} não terminou em 3 minutos. Nada foi alterado.")
            finally:
                self.processo_recurso = None
            self._verificar_cancelamento_recursos()
            if processo.returncode == CODIGO_VERSAO_DIFERENTE:
                raise RuntimeError(
                    f"O arquivo da release {versao} se identifica com outra versão do programa. "
                    "A release parece ter sido publicada com a versão errada. Nada foi alterado."
                )
            if processo.returncode != 0:
                saida = (saida or "").strip()
                if saida:
                    self._log_sistema(f"Saída do autoteste da versão {versao}:\n{saida[-3000:]}\n")
                raise RuntimeError(
                    f"A versão {versao} falhou no autoteste (código {processo.returncode}). Nada foi alterado."
                )
            self._log_sistema(f"✓ Autoteste da versão {versao} aprovado.\n")

            with self._lock_troca_programa:
                if self.fechando:
                    raise RuntimeError("Manutenção cancelada pelo usuário.")
                self._verificar_cancelamento_recursos()
                antigo = trocar_arquivo_programa(novo, atual)
            self._log_sistema(
                f"✓ Programa atualizado para {versao}. A versão anterior ({antigo.name}) é apagada no próximo início.\n"
            )
            self._after_ui(lambda: self._concluir_atualizacao_programa(atual, versao))
        except Exception as erro:
            self._remover_se_existe(novo)
            self._after_ui(lambda erro=erro: self._falha_atualizacao_programa(erro))
        finally:
            self._remover_se_existe(temporario)

    def _falha_atualizacao_programa(self, erro: Exception) -> None:
        self._recurso_progresso(0)
        if isinstance(erro, SemVersaoNova):
            # O aviso guardado apontava para uma versão que não é mais a publicada.
            self._log_sistema(f"• {erro}\n")
            self._ultima_verificacao_app = time.time()
            self._esconder_versao_nova()
            self.app_estado.set("OK — atualizado")
            self.app_latest.set(erro.versao_publicada or "—")
            self._salvar_config()
            self.recurso_tarefa.set(f"Você já usa a versão mais recente ({APP_VERSION}).")
            self._encerrar_tarefa()
            return
        cancelado = self.cancelar_recursos_solicitado.is_set() or "cancelada pelo usuário" in str(erro).lower()
        self.app_estado.set("ATUALIZAÇÃO DISPONÍVEL" if self._app_versao_disponivel else "")
        if cancelado:
            self._log_sistema("• Atualização do programa cancelada. Nada foi alterado.\n")
            self.recurso_tarefa.set("Atualização do programa cancelada. Nada foi alterado.")
            self._encerrar_tarefa()
            return
        if not self._app_versao_disponivel:
            self.app_estado.set("ERRO — atualização falhou")
        self.recurso_tarefa.set("A atualização do programa não foi concluída. A versão atual continua instalada.")
        self._mostrar_erro_tarefa("Falha ao atualizar o programa", erro)

    def _concluir_atualizacao_programa(self, atual: Path, versao: str) -> None:
        self._recurso_progresso(100)
        self.app_estado.set("OK — atualizado")
        self.recurso_tarefa.set(f"Programa atualizado para a versão {versao}.")
        self._esconder_versao_nova()
        self._salvar_config()
        self._encerrar_tarefa()
        messagebox.showinfo(APP_TITLE, f"Programa atualizado para a versão {versao}.\n\nEle vai abrir de novo agora.")
        try:
            subprocess.Popen(
                comando_programa(atual), cwd=str(atual.parent), env=ambiente_programa_filho(),
                close_fds=True, **flags_processo_desanexado(),
            )
        except Exception as erro:
            self._log_sistema(f"AVISO: não foi possível reabrir o programa: {erro}\n")
            messagebox.showwarning(
                APP_TITLE, "A atualização foi instalada, mas o programa não abriu sozinho. Abra-o de novo.",
            )
        self.fechando = True
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def _mostrar_erro_tarefa(self, titulo: str, erro: Exception) -> None:
        self._log_sistema(f"✘ {titulo}: {erro}\n")
        self.status_resumo.set(titulo)
        self.status_detalhe.set("Veja o Log técnico.")
        self._encerrar_tarefa()
        self.abas.select(self.aba_log)

    # ------------------------------------------------------------------
    # Download de vídeo
    # ------------------------------------------------------------------
    def _iniciar_download(self) -> None:
        url = self.entrada_url.get().strip()
        if not url:
            messagebox.showwarning(APP_TITLE, "Cole o link do vídeo antes de baixar.")
            return
        if not re.match(r"^https?://", url, re.IGNORECASE):
            messagebox.showwarning(APP_TITLE, "O link parece inválido. Cole o endereço completo do vídeo.")
            return
        self.ultima_url.set(url)
        self._salvar_config()
        self._baixar(url, sobrescrever=False)

    @staticmethod
    def _escolher_url_repeticao(url_campo: str, ultima_url: str) -> str:
        """O link digitado no campo tem prioridade; senão, repete o último baixado."""
        url_campo = (url_campo or "").strip()
        if re.match(r"^https?://", url_campo, re.IGNORECASE):
            return url_campo
        return (ultima_url or "").strip()

    def _repetir_download(self) -> None:
        url = self._escolher_url_repeticao(self.entrada_url.get(), self.ultima_url.get())
        if url:
            self.ultima_url.set(url)
            self._salvar_config()
            self._baixar(url, sobrescrever=True)

    def _baixar(self, url: str, sobrescrever: bool = False) -> None:
        if not self._dependencias_prontas():
            messagebox.showerror(
                APP_TITLE,
                "O programa ainda não está pronto.\n\nAbra a aba Recursos e instale/corrija os itens necessários.",
            )
            self.abas.select(self.aba_recursos)
            return
        if not self._tentar_iniciar_tarefa("download de vídeo"):
            return

        pasta = Path(self.pasta_destino.get())
        try:
            pasta.mkdir(parents=True, exist_ok=True)
            teste = pasta / ".teste_escrita_baixador"
            teste.write_text("ok", encoding="utf-8")
            teste.unlink()
        except Exception as erro:
            self._encerrar_tarefa()
            messagebox.showerror(APP_TITLE, f"Não é possível salvar nessa pasta:\n{erro}")
            return

        self._salvar_config()
        self.cancelar_solicitado.clear()
        self._preparar_status_download()
        qualidade_nome = self.qualidade.get()
        canal_ytdlp = self.canal_ytdlp.get()
        usar_fallback_hls = bool(self.usar_fallback_hls.get())
        usar_fallback_pot = bool(self.usar_fallback_pot.get())
        self._log_sistema(
            f"\n--- Novo download ---\nURL: {url}\nDestino: {pasta}\nQualidade: {qualidade_nome}\n"
            f"Formato final: MP4 (fixo)\n"
            f"Canal yt-dlp configurado: {canal_ytdlp}\n"
        )
        legenda_nome = self.legenda.get() if self.legenda.get() in LEGENDAS else LEGENDA_PADRAO
        self._log_sistema(f"Legenda: {legenda_nome}\n")
        usar_cookies = bool(self.usar_cookies_browser.get())
        navegador_cookies = self.navegador_cookies.get().strip().lower()
        threading.Thread(
            target=self._worker_download_video,
            args=(
                url,
                qualidade_nome,
                QUALIDADES[qualidade_nome],
                str(pasta),
                sobrescrever,
                usar_cookies,
                navegador_cookies,
                usar_fallback_hls,
                usar_fallback_pot,
                canal_ytdlp,
            ),
            kwargs={
                "legenda_nome": legenda_nome,
                "manter_srt": bool(self.salvar_srt.get()),
            },
            daemon=True,
        ).start()

    def _preparar_status_download(self) -> None:
        self._atualizar_progresso(0)
        self._medidor_estado(modo="normal", reiniciar=True)
        self.status_resumo.set(f"Baixando em {self.qualidade.get()}...")
        self.status_detalhe.set("Preparando o vídeo.")
        self.arquivo_atual.set("—")
        self.velocidade_atual.set("—")
        self.eta_atual.set("—")
        self.ultimo_diagnostico.set("Download em andamento.")
        self.abas.select(self.aba_status)

    def _montar_comando_download(
        self,
        url: str,
        formato: str,
        pasta: str,
        sobrescrever: bool,
        usar_cookies: bool,
        navegador_cookies: str,
        forcar_ipv4: bool = False,
        player_client: str | None = None,
        preferir_hls: bool = False,
        ytdlp_path: str | None = None,
        extractor_args_adicionais: list[str] | None = None,
        idiomas_legenda: list[str] | None = None,
        manter_srt: bool = False,
    ) -> list[str]:
        runtime_arg = f"{self.runtime_js_nome}:{self.runtime_js_caminho}"
        executavel_ytdlp = ytdlp_path or self.ytdlp.caminho
        if not executavel_ytdlp:
            raise RuntimeError("yt-dlp não está disponível para montar o comando de download.")
        comando = [
            executavel_ytdlp,
            "--ignore-config",
            "--no-colors",
            "-f", formato,
            "--merge-output-format", "mp4",
            # Garante que o arquivo final seja MP4 mesmo quando o formato de origem
            # ou o fallback HLS vier em outro contêiner. O yt-dlp/FFmpeg só recodifica
            # quando necessário; formatos já compatíveis permanecem sem conversão extra.
            "--recode-video", "mp4",
            "--ffmpeg-location", self.ffmpeg.caminho,
            "--js-runtimes", runtime_arg,
            "--retries", "10",
            "--fragment-retries", "10",
            "--retry-sleep", "1",
            "--socket-timeout", "30",
            "--no-continue",
            "--force-overwrites" if sobrescrever else "--no-force-overwrites",
            "--no-playlist",
            "--newline",
            "--windows-filenames" if os.name == "nt" else "--no-windows-filenames",
            "--trim-filenames", "160",
            "--print", "after_move:__FINAL_FILE__:%(filepath)s",
            "--no-quiet",
            "--progress",
            "-o", os.path.join(pasta, "%(title)s.%(ext)s"),
        ]
        if player_client:
            comando += ["--extractor-args", f"youtube:player_client={player_client}"]
        for extractor_arg in extractor_args_adicionais or []:
            comando += ["--extractor-args", extractor_arg]
        if preferir_hls:
            comando += ["--format-sort", "proto:m3u8,res,fps"]
        if forcar_ipv4:
            comando.append("--force-ipv4")
        if usar_cookies and navegador_cookies in NAVEGADORES_COOKIES:
            comando += ["--cookies-from-browser", navegador_cookies]
        comando += self._args_legenda(idiomas_legenda, manter_srt)
        comando.append(url)
        return comando

    @staticmethod
    def _args_legenda(idiomas: list[str] | None, manter_srt: bool = False) -> list[str]:
        """Opções do yt-dlp para baixar e embutir legendas no MP4 (faixa que liga/desliga no VLC)."""
        if not idiomas:
            return []
        args = [
            "--write-subs",            # legenda feita pelo criador (prioridade)
            "--write-auto-subs",       # senão, automática ou traduzida pelo YouTube
            "--sub-langs", ",".join(idiomas),
            # TTML vira um SRT limpo; o VTT automático do YouTube repete linhas.
            "--sub-format", "ttml/vtt/best",
            "--convert-subs", "srt",
            "--embed-subs",
        ]
        if not manter_srt:
            # Com --write-subs + --embed-subs o yt-dlp mantém o .srt na pasta;
            # isto faz ele apagar o arquivo depois de embutir.
            args += ["--compat-options", "no-keep-subs"]
        return args

    @staticmethod
    def _texto_tem_erro_legenda(texto: str) -> bool:
        # Linha a linha: "subtitle" e o erro precisam estar na MESMA linha, para um
        # 429/403 do vídeo não ser confundido com falha da legenda.
        for linha in (texto or "").lower().splitlines():
            if "subtitle" in linha and ("error" in linha or "unable to download" in linha or "429" in linha):
                return True
        return False

    @staticmethod
    def _texto_tem_403(texto: str) -> bool:
        t = (texto or "").lower()
        return "http error 403" in t or "403: forbidden" in t

    @staticmethod
    def _texto_tem_erro_cookies(texto: str) -> bool:
        t = (texto or "").lower()
        return "cookie" in t and (
            "could not copy" in t
            or "failed to decrypt" in t
            or "could not find" in t
            or "permission denied" in t
            or "app-bound" in t
        )

    @staticmethod
    def _texto_sem_formato_video(texto: str) -> bool:
        t = (texto or "").lower()
        return (
            "only images are available" in t
            or "requested format is not available" in t
            or "no video formats found" in t
        )

    def _baixar_nightly_recuperacao(self) -> str:
        """Obtém uma Nightly oficial separada, sem substituir o yt-dlp principal."""
        if os.name != "nt":
            return self.ytdlp.caminho or ""

        versao_atual = versao_ytdlp(self.ytdlp.versao_instalada)
        if versao_atual and versao_atual[3] > 0 and self.ytdlp.caminho:
            self._log_sistema(f"• O yt-dlp atual já é Nightly ({self.ytdlp.versao_instalada}); reutilizando-o na recuperação.\n")
            return self.ytdlp.caminho

        arquitetura = detectar_arquitetura_windows()
        asset = "yt-dlp_arm64.exe" if arquitetura == "arm64" else "yt-dlp.exe"

        ok_local, versao_local = False, ""
        if YTDLP_NIGHTLY_RECOVERY.is_file():
            ok_local, versao_local = executar_curto([str(YTDLP_NIGHTLY_RECOVERY), "--version"], timeout=12)

        try:
            versao_latest, url, esperado = github_asset_latest("yt-dlp/yt-dlp-nightly-builds", asset)
        except Exception as erro:
            # Sem acesso ao GitHub: uma Nightly local funcional ainda é melhor que nenhuma.
            if ok_local:
                self._log_sistema(
                    f"• Não foi possível consultar a Nightly mais recente ({erro}); usando a local {versao_local}.\n"
                )
                return str(YTDLP_NIGHTLY_RECOVERY)
            raise

        if ok_local:
            cmp = comparar_versoes_ytdlp(versao_local, versao_latest)
            if cmp is not None and cmp >= 0:
                self._log_sistema(f"• Nightly de recuperação já disponível: {versao_local}.\n")
                return str(YTDLP_NIGHTLY_RECOVERY)

        self._ui_set(self.status_resumo, "Preparando recuperação do YouTube...")
        self._ui_set(
            self.status_detalhe,
            f"Baixando yt-dlp Nightly oficial {versao_latest} para uma tentativa temporária.",
        )
        self._log_sistema(f"• Baixando Nightly temporária oficial: {versao_latest}.\n")

        caminho_temp = ""
        try:
            with urllib.request.urlopen(requisicao(url), timeout=45) as resposta:
                total = int(resposta.headers.get("Content-Length") or 0)
                fd, caminho_temp = tempfile.mkstemp(prefix="ytdlp_nightly_recovery_", suffix=".exe")
                os.close(fd)
                baixado = 0
                inicio = time.monotonic()
                with open(caminho_temp, "wb") as destino:
                    while True:
                        if self.cancelar_solicitado.is_set():
                            raise RuntimeError("Download cancelado pelo usuário.")
                        bloco = resposta.read(1024 * 512)
                        if not bloco:
                            break
                        destino.write(bloco)
                        baixado += len(bloco)
                        if total:
                            pct = min(100.0, baixado * 100.0 / total)
                            self._atualizar_progresso(pct)
                            self._ui_set(
                                self.status_detalhe,
                                f"Preparando Nightly de recuperação: {pct:.1f}% ({baixado / 1048576:.1f} MB).",
                            )
                        elif time.monotonic() - inicio > 0.2:
                            self._ui_set(
                                self.status_detalhe,
                                f"Preparando Nightly de recuperação: {baixado / 1048576:.1f} MB baixados.",
                            )

            obtido = sha256_arquivo(caminho_temp)
            if obtido != esperado.lower():
                raise RuntimeError("Falha na verificação SHA-256 da Nightly de recuperação.")
            self._log_sistema("✓ SHA-256 da Nightly de recuperação conferido.\n")

            ok, versao_teste = executar_curto([caminho_temp, "--version"], timeout=15)
            if not ok or versao_ytdlp(versao_teste) is None:
                raise RuntimeError(f"A Nightly baixada não passou no teste de execução: {versao_teste}")

            YTDLP_NIGHTLY_RECOVERY.parent.mkdir(parents=True, exist_ok=True)
            os.replace(caminho_temp, YTDLP_NIGHTLY_RECOVERY)
            caminho_temp = ""
            self._log_sistema(f"✓ Nightly temporária pronta: {versao_teste}.\n")
            self._atualizar_progresso(0)
            return str(YTDLP_NIGHTLY_RECOVERY)
        finally:
            if caminho_temp:
                self._remover_se_existe(caminho_temp)

    def _diagnosticar_403_verbose(
        self,
        ytdlp_path: str,
        url: str,
        usar_cookies: bool,
        navegador_cookies: str,
    ) -> str:
        """Executa apenas -v -F no mweb para detectar exigência de PO Token; não baixa mídia."""
        runtime_arg = f"{self.runtime_js_nome}:{self.runtime_js_caminho}"
        comando = [
            ytdlp_path,
            "--ignore-config",
            "--no-colors",
            "-v",
            "-F",
            "--no-playlist",
            "--js-runtimes", runtime_arg,
            "--ffmpeg-location", self.ffmpeg.caminho,
            "--extractor-args", "youtube:player_client=mweb",
        ]
        if usar_cookies and navegador_cookies in NAVEGADORES_COOKIES:
            comando += ["--cookies-from-browser", navegador_cookies]
        comando.append(url)

        self._log_sistema("\n--- Diagnóstico automático do HTTP 403 (mweb / lista de formatos) ---\n")
        self._ui_set(self.status_resumo, "Diagnosticando bloqueio do YouTube...")
        self._ui_set(self.status_detalhe, "Verificando se o YouTube está exigindo PO Token; nenhum vídeo é baixado nesta etapa.")
        codigo, texto = self._rodar_ytdlp_uma_vez(comando)
        t = texto.lower()
        pot_indicado = (
            "po token providers: none" in t
            or "require a gvs po token" in t
            or "requires a gvs po token" in t
            or ("po token" in t and "http error 403" in t)
            or ("po token" in t and "will be skipped" in t)
        )
        if pot_indicado:
            self._log_sistema(
                "✓ Diagnóstico: o yt-dlp indicou ausência/exigência de PO Token para rotas de vídeo.\n"
            )
            texto += "\n__POT_REQUIRED__\n"
        else:
            self._log_sistema(
                f"• Diagnóstico concluído (código {codigo}); não houve confirmação inequívoca de PO Token nas últimas linhas.\n"
            )
        return texto

    def _worker_download_video(
        self,
        url: str,
        qualidade_nome: str,
        formato: str,
        pasta: str,
        sobrescrever: bool,
        usar_cookies: bool,
        navegador_cookies: str,
        usar_fallback_hls: bool,
        usar_fallback_pot: bool,
        canal_ytdlp: str,
        legenda_nome: str = LEGENDA_PADRAO,
        manter_srt: bool = False,
    ) -> None:
        if usar_cookies and navegador_cookies in NAVEGADORES_COOKIES:
            self._log_sistema(f"• Compatibilidade de login ativa: cookies do navegador {navegador_cookies}.\n")

        historico: list[str] = []
        estrategia_usada = "normal"
        cookies_falharam = False
        legenda_falhou = False
        traducao_falhou = False
        # A legenda escolhida vale para todas as rotas; se ela própria falhar,
        # a lista é esvaziada e o vídeo é baixado sem legenda.
        legenda = {"idiomas": list(LEGENDAS.get(legenda_nome, []))}
        self._legendas_baixadas = []
        self._legenda_indisponivel = False

        def montar(*args, **kwargs) -> list[str]:
            return self._montar_comando_download(
                *args, idiomas_legenda=legenda["idiomas"], manter_srt=manter_srt, **kwargs
            )
        ytdlp_recuperacao = self.ytdlp.caminho or ""
        pot_requerido = False

        def executar(nome: str, comando: list[str]) -> tuple[int, str]:
            self._log_sistema(f"\n--- Tentativa: {nome} ---\n")
            self._ui_set(self.status_resumo, f"Tentando: {nome}")
            self._ui_set(self.status_detalhe, "O programa está testando uma rota compatível do YouTube.")
            self._atualizar_progresso(0)
            # Tentativas além da primeira aparecem em âmbar: recuperação automática.
            self._medidor_estado(modo="normal" if nome == "download normal" else "recuperacao", reiniciar=True)
            codigo_local, texto_local = self._rodar_ytdlp_uma_vez(comando)
            historico.append(f"\n--- {nome} ---\n{texto_local}")
            return codigo_local, texto_local

        try:
            comando = montar(
                url,
                formato,
                pasta,
                sobrescrever,
                usar_cookies,
                navegador_cookies,
                forcar_ipv4=False,
            )
            codigo, texto_final = executar("download normal", comando)

            # 0) Se a leitura dos cookies do navegador falhou (banco travado pelo
            # navegador aberto ou criptografia que o yt-dlp não consegue abrir),
            # repete sem cookies. Vídeos públicos não precisam de login.
            if (
                codigo != 0
                and usar_cookies
                and self._texto_tem_erro_cookies(texto_final)
                and not self.cancelar_solicitado.is_set()
            ):
                self._log_sistema(
                    f"• Não foi possível ler os cookies do {navegador_cookies}; tentando novamente sem cookies.\n"
                )
                usar_cookies = False
                cookies_falharam = True
                comando_sem_cookies = montar(
                    url,
                    formato,
                    pasta,
                    sobrescrever,
                    False,
                    navegador_cookies,
                    forcar_ipv4=False,
                )
                codigo, texto_final = executar("download sem cookies", comando_sem_cookies)
                if codigo == 0:
                    estrategia_usada = "sem cookies (cookies do navegador indisponíveis)"

            # 0b) Se a legenda falhou (o YouTube limita com 429 sobretudo a TRADUÇÃO
            # automática), tenta em etapas antes de desistir dela:
            #   1. espera e repete com os mesmos idiomas;
            #   2. troca a tradução pela legenda original em inglês;
            #   3. baixa o vídeo sem legenda.
            # A legenda é pedida antes do vídeo, então cada etapa custa pouco.
            def legenda_falhou_agora() -> bool:
                return (
                    codigo != 0
                    and bool(legenda["idiomas"])
                    and self._texto_tem_erro_legenda(texto_final)
                    and not self.cancelar_solicitado.is_set()
                )

            if legenda_falhou_agora():
                self._log_sistema("• A legenda foi recusada pelo YouTube (limite de pedidos); tentando de novo em 15 s.\n")
                self._ui_set(self.status_detalhe, "O YouTube limitou o pedido da legenda; tentando de novo em instantes.")
                if not self.cancelar_solicitado.wait(15):
                    self._legendas_baixadas = []
                    codigo, texto_final = executar(
                        "legenda: nova tentativa",
                        montar(url, formato, pasta, sobrescrever, usar_cookies, navegador_cookies, forcar_ipv4=False),
                    )

            if legenda_falhou_agora():
                originais = self._idiomas_sem_traducao(legenda["idiomas"])
                if originais and originais != legenda["idiomas"]:
                    self._log_sistema("• Tradução automática indisponível agora; usando a legenda original do vídeo.\n")
                    legenda["idiomas"] = originais
                    traducao_falhou = True
                    self._legendas_baixadas = []
                    codigo, texto_final = executar(
                        "legenda original (sem tradução)",
                        montar(url, formato, pasta, sobrescrever, usar_cookies, navegador_cookies, forcar_ipv4=False),
                    )

            if legenda_falhou_agora():
                self._log_sistema("• Não foi possível baixar a legenda; baixando o vídeo sem ela.\n")
                legenda["idiomas"] = []
                legenda_falhou = True
                self._legendas_baixadas = []
                codigo, texto_final = executar(
                    "download sem legenda",
                    montar(url, formato, pasta, sobrescrever, usar_cookies, navegador_cookies, forcar_ipv4=False),
                )
                if codigo == 0:
                    estrategia_usada = "sem legenda (falha ao baixar a legenda)"

            iniciou_com_403 = codigo != 0 and self._texto_tem_403(texto_final)

            # 1) Em 403, prioriza uma Nightly temporária oficial. Ela fica em arquivo
            # separado e NÃO substitui o yt-dlp estável escolhido pelo usuário.
            if iniciou_com_403 and not self.cancelar_solicitado.is_set():
                try:
                    ytdlp_recuperacao = self._baixar_nightly_recuperacao() or ytdlp_recuperacao
                except Exception as erro_nightly:
                    self._log_sistema(f"AVISO: não foi possível preparar Nightly temporária: {erro_nightly}\n")

                if ytdlp_recuperacao and os.path.normcase(ytdlp_recuperacao) != os.path.normcase(self.ytdlp.caminho or ""):
                    comando_nightly = montar(
                        url,
                        formato,
                        pasta,
                        sobrescrever,
                        usar_cookies,
                        navegador_cookies,
                        ytdlp_path=ytdlp_recuperacao,
                    )
                    codigo, texto_final = executar("yt-dlp Nightly temporário", comando_nightly)
                    if codigo == 0:
                        estrategia_usada = "Nightly temporário"

            # 2) Se o PO Token Provider já foi preparado, esta é a rota preferida
            # após Nightly. O guia atual do yt-dlp recomenda mweb + provider para GVS.
            if (
                codigo != 0
                and iniciou_com_403
                and usar_fallback_pot
                and self.pot_provider_instalado
                and not self.cancelar_solicitado.is_set()
            ):
                self._log_sistema("• PO Token Provider instalado; priorizando mweb + bgutil.\n")
                comando_pot = montar(
                    url,
                    formato,
                    pasta,
                    sobrescrever,
                    usar_cookies,
                    navegador_cookies,
                    player_client="mweb",
                    ytdlp_path=ytdlp_recuperacao or None,
                    extractor_args_adicionais=[f"youtubepot-bgutilscript:server_home={POT_PROVIDER_SERVER}"],
                )
                codigo, texto_final = executar("mweb + PO Token Provider", comando_pot)
                pot_ok, pot_detalhe = self._avaliar_saida_pot_provider(texto_final)
                if pot_ok:
                    self.pot_provider_operacional = True
                    self.pot_provider_estado = f"OK — bgutil {self.pot_provider_versao} operacional"
                    self._ui_set(self.status_pot_provider, self.pot_provider_estado)
                    self._log_sistema(f"✓ PO Token Provider confirmado: {pot_detalhe}\n")
                elif "bgutil" in texto_final.lower() or "po token" in texto_final.lower():
                    self.pot_provider_operacional = False
                    self._log_sistema(f"AVISO PO Token Provider: {pot_detalhe}\n")
                if codigo == 0:
                    estrategia_usada = "mweb + PO Token Provider"

            # 3) Tenta um MP4 progressivo (vídeo+áudio no mesmo arquivo). Em
            # alguns vídeos essa URL usa uma rota diferente dos streams DASH.
            if (
                codigo != 0
                and iniciou_com_403
                and not self.cancelar_solicitado.is_set()
            ):
                comando_progressivo = montar(
                    url,
                    QUALIDADES_PROGRESSIVAS.get(qualidade_nome, formato),
                    pasta,
                    sobrescrever,
                    usar_cookies,
                    navegador_cookies,
                    ytdlp_path=ytdlp_recuperacao or None,
                )
                codigo, texto_final = executar("MP4 único / cliente padrão", comando_progressivo)
                if codigo == 0:
                    estrategia_usada = "MP4 único / cliente padrão"

            # 4) Cliente TV sem cookies. O cliente TV pode oferecer streams separados
            # mesmo quando não existe MP4 progressivo; por isso usamos a seleção normal.
            if (
                codigo != 0
                and iniciou_com_403
                and not self.cancelar_solicitado.is_set()
            ):
                comando_tv = montar(
                    url,
                    formato,
                    pasta,
                    sobrescrever,
                    False,
                    navegador_cookies,
                    player_client="tv",
                    ytdlp_path=ytdlp_recuperacao or None,
                )
                codigo, texto_final = executar("cliente TV / vídeo + áudio", comando_tv)
                if codigo == 0:
                    estrategia_usada = "cliente TV / vídeo + áudio"

            # 5) android_vr atualmente não exige GVS PO Token. O yt-dlp já pode
            # escolhê-lo automaticamente, mas a tentativa explícita com Nightly
            # permite testar o cliente atualizado sem alterar a instalação estável.
            if (
                codigo != 0
                and iniciou_com_403
                and not self.cancelar_solicitado.is_set()
            ):
                comando_vr = montar(
                    url,
                    formato,
                    pasta,
                    sobrescrever,
                    False,
                    navegador_cookies,
                    player_client="android_vr",
                    ytdlp_path=ytdlp_recuperacao or None,
                )
                codigo, texto_final = executar("cliente android_vr explícito", comando_vr)
                if codigo == 0:
                    estrategia_usada = "cliente android_vr explícito"

            # 6) web_embedded não exige PO Token, mas só funciona em vídeos
            # incorporáveis. É uma tentativa curta e sem cookies.
            if (
                codigo != 0
                and iniciou_com_403
                and not self.cancelar_solicitado.is_set()
            ):
                comando_embedded = montar(
                    url,
                    formato,
                    pasta,
                    sobrescrever,
                    False,
                    navegador_cookies,
                    player_client="web_embedded",
                    ytdlp_path=ytdlp_recuperacao or None,
                )
                codigo, texto_final = executar("cliente web_embedded", comando_embedded)
                if codigo == 0:
                    estrategia_usada = "cliente web_embedded"

            # 7) HLS/web_safari é a última rota automática sem provider. Nem todos
            # os vídeos oferecem HLS nesse cliente; ausência de formatos aqui não
            # significa que 720p/1080p esteja indisponível globalmente.
            if (
                codigo != 0
                and iniciou_com_403
                and usar_fallback_hls
                and not self.cancelar_solicitado.is_set()
            ):
                formato_hls = QUALIDADES_HLS.get(qualidade_nome, formato)
                comando_hls = montar(
                    url,
                    formato_hls,
                    pasta,
                    sobrescrever,
                    False,
                    navegador_cookies,
                    player_client="web_safari",
                    preferir_hls=True,
                    ytdlp_path=ytdlp_recuperacao or None,
                )
                codigo, texto_final = executar("web_safari / HLS", comando_hls)
                if codigo == 0:
                    estrategia_usada = "web_safari / HLS"

            if codigo != 0 and iniciou_com_403 and usar_fallback_pot and not self.pot_provider_instalado:
                self._log_sistema(
                    "• PO Token Provider ainda não está instalado. Abra Recursos e clique em "
                    "'Instalar / Atualizar compatibilidade PO Token'.\n"
                )

            # 8) Se nenhuma rota resolveu o 403 original, roda apenas uma listagem
            # verbose para confirmar se a exigência de PO Token continua presente.
            if (
                codigo != 0
                and iniciou_com_403
                and not self.cancelar_solicitado.is_set()
            ):
                diagnostico = self._diagnosticar_403_verbose(
                    ytdlp_recuperacao or self.ytdlp.caminho or "",
                    url,
                    usar_cookies,
                    navegador_cookies,
                )
                historico.append("\n--- Diagnóstico 403 ---\n" + diagnostico)
                pot_requerido = "__POT_REQUIRED__" in diagnostico
                texto_final = "\n".join(historico)


            if self.cancelar_solicitado.is_set():
                self._ui_set(self.status_resumo, "Download cancelado")
                self._ui_set(self.status_detalhe, "O download foi interrompido pelo usuário.")
                self._ui_set(self.ultimo_diagnostico, "Download cancelado. Arquivos .part podem permanecer na pasta.")
                self._log_sistema("• Download cancelado pelo usuário.\n")
                self._medidor_estado(modo="erro")
            elif codigo == 0:
                self._atualizar_progresso(100)
                self._medidor_estado(etapa=3, modo="concluido")
                ja_existia = "has already been downloaded" in texto_final.lower() or "already exists" in texto_final.lower()
                if ja_existia and not sobrescrever:
                    self._ui_set(self.status_resumo, "Vídeo já estava baixado")
                    self._ui_set(self.status_detalhe, "O arquivo existente foi preservado. Use 'Baixar novamente' para substituir.")
                    self._ui_set(self.ultimo_diagnostico, "Nenhum novo download foi necessário porque o arquivo já existia.")
                    self._log_sistema("✓ Arquivo já existente preservado.\n")
                else:
                    self._ui_set(self.status_resumo, "Download concluído")
                    detalhe = "O vídeo foi salvo em MP4."
                    if estrategia_usada != "normal":
                        detalhe += f" Recuperação automática usada: {estrategia_usada}."
                    self._ui_set(self.status_detalhe, detalhe)
                    if cookies_falharam:
                        diag = (
                            f"Download concluído, mas sem cookies: o {navegador_cookies} não deixou o yt-dlp ler a sessão. "
                            "Para vídeos públicos, desligue 'Usar cookies do meu navegador' em Recursos. "
                            "Se precisar de login, use o Firefox."
                        )
                    else:
                        diag = f"Download concluído sem erros. Estratégia: {estrategia_usada}."
                    aviso_legenda = self._resumo_legenda(legenda_nome, legenda_falhou, traducao_falhou)
                    if aviso_legenda:
                        diag += " " + aviso_legenda
                        self._log_sistema(f"• {aviso_legenda}\n")
                    self._ui_set(self.ultimo_diagnostico, diag)
                    self._log_sistema(f"✓ Download concluído com sucesso. Estratégia: {estrategia_usada}.\n")
                self._ui_set(self.eta_atual, "Concluído")
            else:
                self._log_sistema(f"✘ Todas as rotas automáticas terminaram sem sucesso (último código {codigo}).\n")
                self._explicar_erro(texto_final, canal_ytdlp)
                self._ui_set(self.status_resumo, "Falha no download")
                self._medidor_estado(modo="erro")
                self._ui_set(self.status_detalhe, "As rotas automáticas foram testadas. Veja o diagnóstico abaixo.")
        except Exception as erro:
            self._log_sistema(f"✘ Erro ao executar yt-dlp: {erro}\n")
            self._ui_set(self.status_resumo, "Erro ao executar")
            self._medidor_estado(modo="erro")
            self._ui_set(self.status_detalhe, "Veja o Log técnico.")
            self._ui_set(self.ultimo_diagnostico, f"Falha ao iniciar/executar yt-dlp: {erro}")
        finally:
            self.processo_download = None
            self._after_ui(self._encerrar_tarefa)

    @staticmethod
    def _idiomas_sem_traducao(idiomas: list[str]) -> list[str]:
        """Tira as traduções automáticas (ex.: 'pt-en') e garante a legenda original em inglês."""
        originais = [c for c in idiomas if c not in TRADUCOES_AUTOMATICAS]
        if len(originais) != len(idiomas) and "en" not in originais:
            originais.append("en")
        return originais

    def _resumo_legenda(self, legenda_nome: str, legenda_falhou: bool, traducao_falhou: bool = False) -> str:
        """Frase do Diagnóstico sobre a legenda depois de um download bem-sucedido."""
        if not LEGENDAS.get(legenda_nome):
            return ""
        if traducao_falhou and not legenda_falhou:
            nomes = sorted({nome_idioma(c) for c in self._legendas_baixadas}) or ["Inglês"]
            return (
                f"O YouTube recusou a tradução automática agora (limite de pedidos), então embuti a legenda original: "
                f"{', '.join(nomes)}. Para tentar a versão traduzida, use 'Baixar novamente' mais tarde. "
                "No VLC: menu Legenda → Faixa de legenda, ou tecla V."
            )
        if legenda_falhou:
            return (
                "A legenda não pôde ser baixada agora (o YouTube pode estar limitando as requisições), "
                "então o vídeo foi salvo sem ela. Tente 'Baixar novamente' mais tarde."
            )
        nomes: list[str] = []
        for codigo in self._legendas_baixadas:
            nome = nome_idioma(codigo)
            if nome not in nomes:
                nomes.append(nome)
        if nomes:
            return (
                f"Legenda embutida: {', '.join(nomes)}. "
                "No VLC: menu Legenda → Faixa de legenda, ou tecla V."
            )
        return (
            f"O YouTube não tem legenda em {legenda_nome.lower()} para este vídeo, nem automática; "
            "o vídeo foi salvo sem legenda."
        )

    def _rodar_ytdlp_uma_vez(self, comando: list[str]) -> tuple[int, str]:
        ultimas: list[str] = []
        sinais: list[str] = []
        processo = subprocess.Popen(
            comando,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            errors="replace",
            **kwargs_sem_janela(novo_grupo=True),
        )
        self.processo_download = processo
        assert processo.stdout is not None

        for linha in processo.stdout:
            ultimas.append(linha)
            if len(ultimas) > 160:
                ultimas.pop(0)
            linha_lower = linha.lower()
            if any(chave in linha_lower for chave in (
                "po token", "[pot]", "gvs", "player_client", "only images are available",
                "requested format is not available", "http error 403", "sign in to confirm",
                "subtitle",
            )):
                sinais.append(linha)
                if len(sinais) > 60:
                    sinais.pop(0)
            self._log_sistema(linha)
            self._interpretar_linha_download(linha)

        codigo = processo.wait()
        # Preserva sinais importantes mesmo quando o verbose gera centenas de linhas.
        combinado = sinais + [linha for linha in ultimas if linha not in sinais]
        return codigo, "".join(combinado)

    def _cancelar_download(self) -> None:
        if self.tarefa_ativa != "download de vídeo":
            return
        if messagebox.askyesno(APP_TITLE, "Deseja cancelar o download atual?"):
            self.cancelar_solicitado.set()
            self.status_detalhe.set("Cancelando download...")
            self._cancelar_processo_download(silencioso=False)

    def _cancelar_processo_download(self, silencioso: bool) -> None:
        processo = self.processo_download
        if not processo or processo.poll() is not None:
            return
        try:
            if os.name == "nt":
                subprocess.run(
                    ["taskkill", "/PID", str(processo.pid), "/T", "/F"],
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL,
                    timeout=5,
                    **kwargs_sem_janela(),
                )
            else:
                processo.terminate()
        except Exception as erro:
            try:
                processo.kill()
            except Exception:
                pass
            if not silencioso:
                self._log_sistema(f"AVISO ao cancelar processo: {erro}\n")

    def _interpretar_linha_download(self, linha: str) -> None:
        if linha.startswith("__FINAL_FILE__:"):
            caminho_final = linha.split(":", 1)[1].strip()
            if caminho_final:
                self._after_ui(lambda caminho_final=caminho_final: self._registrar_arquivo_final(caminho_final))
            return

        legenda = re.search(
            r"Writing video subtitles to: .*\.([A-Za-z]{2,3}(?:-[A-Za-z0-9]+)*)\.(?:ttml|vtt|srt|srv\d|json3)\s*$",
            linha,
        )
        if legenda:
            codigo = legenda.group(1)
            if codigo not in self._legendas_baixadas:
                self._legendas_baixadas.append(codigo)
        elif "there are no subtitles for the requested languages" in linha.lower():
            self._legenda_indisponivel = True
        elif "[EmbedSubtitle]" in linha:
            self._medidor_estado(etapa=2)
            self._ui_set(self.status_detalhe, "Embutindo a legenda no MP4.")

        if "Downloading webpage" in linha:
            self._medidor_estado(etapa=0)
            self._ui_set(self.status_resumo, "Lendo informações do vídeo...")
            self._ui_set(self.status_detalhe, "Consultando o YouTube e preparando os formatos disponíveis.")
        elif linha.startswith("[info]") and "Downloading" in linha and "format" in linha:
            self._ui_set(self.status_resumo, "Preparando vídeo e áudio...")
            self._ui_set(self.status_detalhe, "Os formatos corretos foram selecionados. Iniciando a transferência.")

        pct = re.search(r"\[download\]\s+(\d+(?:\.\d+)?)%", linha)
        if pct:
            percentual = float(pct.group(1))
            self._medidor_estado(etapa=1)
            self._atualizar_progresso(percentual)
            tamanho = re.search(r"\bof\s+([^\s]+)", linha)
            if tamanho:
                self._ui_set(self.status_detalhe, f"Baixando: {percentual:.1f}% de {tamanho.group(1)}")

        destino = re.search(r"\[download\]\s+Destination:\s+(.+)$", linha)
        if destino:
            self._medidor_estado(etapa=1)
            self._ui_set(self.arquivo_atual, os.path.basename(destino.group(1).strip()))
            self._ui_set(self.status_resumo, "Baixando arquivo...")

        velocidade = re.search(r"\bat\s+([^\s]+/s)", linha)
        if velocidade:
            self._ui_set(self.velocidade_atual, velocidade.group(1))

        eta = re.search(r"\bETA\s+([0-9:]+)", linha)
        if eta:
            self._ui_set(self.eta_atual, eta.group(1))

        if "[Merger]" in linha or "Merging formats" in linha or "[VideoConvertor]" in linha:
            self._medidor_estado(etapa=2)
            self._ui_set(self.status_resumo, "Finalizando o vídeo...")
            self._ui_set(self.status_detalhe, "Juntando vídeo e áudio em um arquivo MP4.")
            self._ui_set(self.eta_atual, "Finalizando")

    def _registrar_arquivo_final(self, caminho: str) -> None:
        self.ultimo_arquivo.set(caminho)
        self.arquivo_atual.set(Path(caminho).name)
        self.botao_abrir_video.config(state="normal" if Path(caminho).is_file() else "disabled")
        self._salvar_config()

    def _explicar_erro(self, texto: str, canal_ytdlp: str | None = None) -> None:
        t = texto.lower()
        diagnostico: str
        if "__pot_required__" in t:
            if self.pot_provider_instalado:
                diagnostico = (
                    "O diagnóstico indicou exigência de PO Token e o provedor bgutil já estava instalado/tentado, "
                    "mas o vídeo ainda não foi liberado. Isso pode ocorrer porque PO Token não garante resolver todo 403. "
                    "Mantenha cookies desligados para vídeos públicos; use cookies somente se o YouTube pedir login."
                )
            else:
                diagnostico = (
                    "O diagnóstico indicou exigência de PO Token para a rota de vídeo. Trocar 720p/1080p não corrige isso. "
                    "Abra Recursos e clique em 'Instalar / Atualizar compatibilidade PO Token'; depois tente o vídeo novamente. "
                    "O provedor usa o Deno já instalado. Cookies só são necessários se o próprio vídeo exigir conta."
                )
        elif self._texto_tem_erro_cookies(texto):
            diagnostico = (
                "Não foi possível ler os cookies do navegador, e o vídeo também não baixou sem eles. "
                "No Windows, Chrome, Edge e Brave travam e criptografam os cookies; o yt-dlp quase nunca consegue lê-los. "
                "Se o vídeo exige login, selecione Firefox em Recursos (entre na conta do YouTube no Firefox antes). "
                "Caso contrário, desligue a opção de cookies."
            )
        elif "sign in to confirm" in t or "not a bot" in t:
            diagnostico = (
                "O YouTube pediu confirmação de login/anti-robô. Se o vídeo abre normalmente no seu navegador, "
                "ative 'Usar cookies do meu navegador' em Recursos e selecione o navegador utilizado."
            )
        elif "http error 429" in t or "too many requests" in t:
            diagnostico = (
                "O YouTube limitou temporariamente as requisições deste endereço de internet (HTTP 429). "
                "Evite repetir muitas tentativas seguidas e tente novamente mais tarde."
            )
        elif "http error 403" in t or "403: forbidden" in t:
            if canal_ytdlp == "Estável":
                diagnostico = (
                    "HTTP 403 persistiu depois das rotas automáticas. O programa também tentou uma Nightly temporária "
                    "sem substituir sua versão estável. Consulte o Log técnico: se o diagnóstico mencionar PO Token, "
                    "o bloqueio está na autorização da URL de mídia e não na qualidade escolhida."
                )
            else:
                diagnostico = (
                    "HTTP 403 persistiu mesmo com Nightly e clientes alternativos. Consulte o diagnóstico verbose no Log. "
                    "Se houver indicação de GVS PO Token/PO Token Providers: none, a próxima etapa correta é um PO Token Provider."
                )
        elif "no supported javascript runtime" in t or ("javascript runtime" in t and "warning" in t):
            diagnostico = (
                "Runtime JavaScript ausente ou incompatível. Na aba Recursos, instale/atualize Deno (2.3.0+)."
            )
        elif "ffmpeg" in t and ("not found" in t or "not installed" in t):
            diagnostico = "FFmpeg não foi encontrado ou falhou. Abra Recursos e instale/atualize o FFmpeg."
        elif "only images are available" in t:
            diagnostico = (
                "O cliente alternativo do YouTube não ofereceu formatos de vídeo para este item; "
                "isso não significa que 720p esteja indisponível. Tente o canal Nightly e, se o 403 persistir, "
                "o bloqueio provavelmente exige outra estratégia de cliente/PO Token."
            )
        elif "requested format is not available" in t:
            diagnostico = (
                "O formato solicitado não foi oferecido pelo cliente usado nesta tentativa. "
                "Se isso apareceu depois de um HTTP 403, não troque a qualidade: use o diagnóstico do 403 e tente o canal Nightly."
            )
        elif "private video" in t:
            diagnostico = "O vídeo é privado. O yt-dlp só poderá acessá-lo se a conta usada tiver permissão."
        elif "age-restricted" in t or "confirm your age" in t:
            diagnostico = (
                "O vídeo exige confirmação de idade/login. Se sua conta tem acesso, ative opcionalmente os cookies do navegador."
            )
        elif "video unavailable" in t:
            diagnostico = "O vídeo está indisponível para o yt-dlp (removido, privado, restrito ou bloqueado)."
        elif "permission denied" in t or "access is denied" in t:
            diagnostico = (
                "O Windows negou acesso a um arquivo ou pasta. Verifique se o vídeo não está aberto em outro programa "
                "e se a pasta de destino permite gravação."
            )
        elif "filename too long" in t or "file name too long" in t:
            diagnostico = "O nome/caminho do arquivo ficou longo demais para o Windows. Escolha uma pasta de destino mais curta."
        elif "no space left" in t or ("disk" in t and ("full" in t or "space" in t)):
            diagnostico = "Não há espaço livre suficiente na unidade de destino."
        elif "timed out" in t or "timeout" in t:
            diagnostico = "A conexão demorou demais e expirou. Verifique a internet e tente novamente."
        elif "certificate verify failed" in t or "ssl" in t and "certificate" in t:
            diagnostico = (
                "Falha ao validar o certificado HTTPS. Verifique data/hora do Windows, antivírus/proxy e conexão de internet."
            )
        elif "unsupported url" in t:
            diagnostico = "O endereço informado não é reconhecido pelo yt-dlp. Confira se o link foi copiado por inteiro."
        else:
            diagnostico = (
                "Erro não reconhecido automaticamente. Abra o Log técnico e use 'Gerar diagnóstico' para criar um relatório."
            )

        self._ui_set(self.ultimo_diagnostico, diagnostico)
        self._log_sistema(f"\nDIAGNÓSTICO: {diagnostico}\n")
        self._after_ui(lambda: self.abas.select(self.aba_status))

    # ------------------------------------------------------------------
    # UI, progresso e log
    # ------------------------------------------------------------------
    def _after_ui(self, callback: Callable[[], None], atraso_ms: int = 0) -> None:
        """Agenda atualização de interface sem explodir se a janela estiver fechando."""
        if self.fechando:
            return
        try:
            self.root.after(atraso_ms, callback)
        except tk.TclError:
            pass

    def _atualizar_progresso(self, valor: float) -> None:
        def aplicar() -> None:
            valor_l = max(0.0, min(100.0, float(valor)))
            self.medidor.definir(valor_l)
            self.progresso_texto.set(f"{valor_l:.0f}%")
        self._after_ui(aplicar)

    def _medidor_estado(self, etapa: int | None = None, modo: str | None = None, reiniciar: bool = False) -> None:
        """Atualiza etapas/cor do medidor a partir de qualquer thread."""
        def aplicar() -> None:
            if reiniciar:
                self.medidor.reiniciar()
            if modo:
                self.medidor.modo(modo)
            if etapa is not None:
                self.medidor.etapa(etapa)
        self._after_ui(aplicar)

    def _recurso_progresso(self, valor: float) -> None:
        def aplicar() -> None:
            self.barra_recursos.config(mode="determinate")
            self.barra_recursos["value"] = max(0.0, min(100.0, float(valor)))
        self._after_ui(aplicar)

    def _ui_set(self, variavel: tk.StringVar, valor: str) -> None:
        self._after_ui(lambda: variavel.set(valor))

    def _rotacionar_log_se_preciso(self) -> None:
        try:
            if not ARQUIVO_LOG.exists() or ARQUIVO_LOG.stat().st_size < LOG_MAX_BYTES:
                return
            for indice in range(LOG_BACKUPS, 0, -1):
                atual = ARQUIVO_LOG.with_name(f"{ARQUIVO_LOG.name}.{indice}")
                anterior = ARQUIVO_LOG if indice == 1 else ARQUIVO_LOG.with_name(f"{ARQUIVO_LOG.name}.{indice - 1}")
                if atual.exists():
                    atual.unlink()
                if anterior.exists():
                    os.replace(anterior, atual)
        except OSError:
            pass

    def _log_sistema(self, texto: str) -> None:
        texto = remover_ansi(texto)
        carimbo = time.strftime("%Y-%m-%d %H:%M:%S")
        with self._lock_log:
            try:
                PASTA_DADOS.mkdir(parents=True, exist_ok=True)
                self._rotacionar_log_se_preciso()
                with open(ARQUIVO_LOG, "a", encoding="utf-8") as arquivo:
                    linhas = texto.splitlines(True) or [texto]
                    for linha in linhas:
                        arquivo.write(f"[{carimbo}] {linha}")
            except OSError:
                pass

        def escrever() -> None:
            if self.fechando or not hasattr(self, "texto_log"):
                return
            try:
                self.texto_log.config(state="normal")
                self.texto_log.insert(tk.END, texto)
                self.texto_log.see(tk.END)
                self.texto_log.config(state="disabled")
            except tk.TclError:
                pass
        if self.fechando:
            return
        try:
            self.root.after(0, escrever)
        except tk.TclError:
            pass


# ---------------------------------------------------------------------------
# Auto-teste sem abrir a interface
# ---------------------------------------------------------------------------
def self_test() -> int:
    testes: list[tuple[str, bool]] = []
    testes.append(("versao Deno", versao_numerica("deno 2.3.7") == (2, 3, 7)))
    testes.append(("versao yt-dlp estável", versao_ytdlp("2026.07.04") == (2026, 7, 4, 0)))
    testes.append(("versao yt-dlp nightly", versao_ytdlp("2026.07.23.234303") == (2026, 7, 23, 234303)))
    testes.append(("comparacao yt-dlp", comparar_versoes_ytdlp("2026.07.04", "2026.07.23.234303") == -1))
    testes.append(("comparacao", comparar_versoes("2.3.0", "2.4.1") == -1))
    hash_exemplo = "a" * 64
    testes.append(("hash simples", extrair_hash(hash_exemplo) == hash_exemplo))
    testes.append(("hash nomeado", extrair_hash(f"{hash_exemplo}  yt-dlp.exe", "yt-dlp.exe") == hash_exemplo))
    testes.append(("hash BSD", extrair_hash(f"SHA256 (deno.zip) = {hash_exemplo}", "deno.zip") == hash_exemplo))
    testes.append(("hash digest", extrair_hash(f"sha256:{hash_exemplo}") == hash_exemplo))
    testes.append(("qualidades", "HD (720p)" in QUALIDADES and "Full HD (1080p)" in QUALIDADES))
    testes.append(("qualidades HLS", "HD (720p)" in QUALIDADES_HLS and "Full HD (1080p)" in QUALIDADES_HLS))
    testes.append(("qualidades progressivas", "HD (720p)" in QUALIDADES_PROGRESSIVAS and "acodec!=none" in QUALIDADES_PROGRESSIVAS["HD (720p)"]))
    testes.append(("canais yt-dlp", "Estável" in CANAIS_YTDLP and "Nightly (compatibilidade)" in CANAIS_YTDLP))
    testes.append(("preferencia h264", "vcodec^=avc1" in QUALIDADES["Full HD (1080p)"]))
    testes.append(("navegadores cookies", "firefox" in NAVEGADORES_COOKIES and "edge" in NAVEGADORES_COOKIES))

    app_teste = BaixadorApp.__new__(BaixadorApp)
    app_teste.ytdlp = ComponenteInfo("yt-dlp", caminho="yt-dlp.exe")
    app_teste.ffmpeg = ComponenteInfo("FFmpeg", caminho="ffmpeg.exe")
    app_teste.runtime_js_nome = "deno"
    app_teste.runtime_js_caminho = "deno.exe"
    cmd = app_teste._montar_comando_download(
        "https://www.youtube.com/watch?v=teste",
        QUALIDADES["HD (720p)"],
        "C:/Videos",
        False,
        False,
        "firefox",
        False,
    )
    testes.append(("comando isolado", "--ignore-config" in cmd and "--no-force-overwrites" in cmd and cmd[-1].startswith("https://")))
    testes.append(("MP4 fixo", "--merge-output-format" in cmd and "--recode-video" in cmd and cmd[cmd.index("--recode-video") + 1] == "mp4"))
    cmd_retry = app_teste._montar_comando_download(
        "https://www.youtube.com/watch?v=teste",
        QUALIDADES["HD (720p)"],
        "C:/Videos",
        True,
        True,
        "firefox",
        True,
    )
    testes.append(("comando retry", "--force-ipv4" in cmd_retry and "--force-overwrites" in cmd_retry and "--cookies-from-browser" in cmd_retry))
    cmd_hls = app_teste._montar_comando_download(
        "https://www.youtube.com/watch?v=teste",
        QUALIDADES_HLS["HD (720p)"],
        "C:/Videos",
        False,
        False,
        "firefox",
        False,
        player_client="web_safari",
        preferir_hls=True,
    )
    testes.append(("comando HLS", "youtube:player_client=web_safari" in cmd_hls and "proto:m3u8,res,fps" in cmd_hls))
    cmd_pot = app_teste._montar_comando_download(
        "https://www.youtube.com/watch?v=teste",
        QUALIDADES["HD (720p)"],
        "C:/Videos",
        False, False, "firefox",
        player_client="mweb",
        extractor_args_adicionais=[f"youtubepot-bgutilscript:server_home={POT_PROVIDER_SERVER}"],
    )
    testes.append((
        "comando PO Token",
        "youtube:player_client=mweb" in cmd_pot
        and any("youtubepot-bgutilscript:server_home=" in x for x in cmd_pot)
        and "--recode-video" in cmd_pot,
    ))
    testes.append(("plugin PO path", POT_PROVIDER_PLUGIN_PATH.name == POT_PROVIDER_PLUGIN_ASSET))
    cmd_alt = app_teste._montar_comando_download(
        "https://www.youtube.com/watch?v=teste",
        QUALIDADES_PROGRESSIVAS["HD (720p)"],
        "C:/Videos",
        False,
        False,
        "firefox",
        player_client="tv",
        ytdlp_path="yt-dlp-nightly-recuperacao.exe",
    )
    testes.append(("executavel alternativo", cmd_alt[0] == "yt-dlp-nightly-recuperacao.exe" and "youtube:player_client=tv" in cmd_alt))
    testes.append(("detector 403", app_teste._texto_tem_403("ERROR HTTP Error 403: Forbidden")))
    testes.append(("detector sem formato", app_teste._texto_sem_formato_video("Only images are available for download")))

    ok_pot, _ = BaixadorApp._avaliar_saida_pot_provider(
        "[debug] [youtube] [pot] PO Token Providers: bgutil:script-1.3.1 (external)\n"
        "[youtube] [pot:bgutil:script] Generating a gvs PO Token for mweb client"
    )
    testes.append(("detecção PO Token Provider", ok_pot))
    bad_pot, _ = BaixadorApp._avaliar_saida_pot_provider(
        "[youtube] [pot:bgutil:script] Script path doesn't exist: C:/x/generate_once.js"
    )
    testes.append(("falha PO Token Provider", not bad_pot))

    # v4.8
    testes.append(("remove ANSI", remover_ansi("\x1b[0m\x1b[32mInitialize\x1b[0m axios") == "Initialize axios"))
    testes.append((
        "detector cookies",
        BaixadorApp._texto_tem_erro_cookies("ERROR: Could not copy Chrome cookie database. See https://x")
        and not BaixadorApp._texto_tem_erro_cookies("ERROR: HTTP Error 403: Forbidden"),
    ))
    testes.append((
        "repetir usa link do campo",
        BaixadorApp._escolher_url_repeticao(" https://youtu.be/novo ", "https://youtu.be/velho") == "https://youtu.be/novo"
        and BaixadorApp._escolher_url_repeticao("", "https://youtu.be/velho") == "https://youtu.be/velho",
    ))
    testes.append((
        "cores de estado",
        cor_do_estado("OK — atualizado") == COR["menta"]
        and cor_do_estado("FALTANDO") == COR["tijolo"]
        and cor_do_estado("ATUALIZAÇÃO DISPONÍVEL") == COR["ambar"],
    ))
    testes.append(("estado curto", estado_curto("OK — build externo preservado") == "OK"))
    testes.append((
        "estado versão sem arquivo",
        estado_curto("AVISO — versão sem arquivo") == "Aviso"
        and cor_do_estado("AVISO — versão sem arquivo") == COR["ambar"],
    ))

    # v4.9 — legendas
    cmd_leg = app_teste._montar_comando_download(
        "https://www.youtube.com/watch?v=teste", QUALIDADES["HD (720p)"], "C:/Videos",
        False, False, "firefox", idiomas_legenda=LEGENDAS["Português"],
    )
    testes.append((
        "comando com legenda",
        "--embed-subs" in cmd_leg and "--write-auto-subs" in cmd_leg
        and cmd_leg[cmd_leg.index("--sub-langs") + 1] == "pt-BR,pt,pt-en"
        and cmd_leg[cmd_leg.index("--convert-subs") + 1] == "srt"
        and "no-keep-subs" in cmd_leg and cmd_leg[-1].startswith("https://"),
    ))
    cmd_leg_srt = app_teste._montar_comando_download(
        "https://www.youtube.com/watch?v=teste", QUALIDADES["HD (720p)"], "C:/Videos",
        False, False, "firefox", idiomas_legenda=LEGENDAS["Português + Inglês"], manter_srt=True,
    )
    testes.append(("legenda mantendo .srt", "--embed-subs" in cmd_leg_srt and "no-keep-subs" not in cmd_leg_srt))
    cmd_sem_leg = app_teste._montar_comando_download(
        "https://www.youtube.com/watch?v=teste", QUALIDADES["HD (720p)"], "C:/Videos",
        False, False, "firefox", idiomas_legenda=LEGENDAS["Sem legenda"],
    )
    testes.append(("sem legenda", not any("sub" in x for x in cmd_sem_leg if x.startswith("--"))))
    testes.append((
        "detector erro de legenda",
        BaixadorApp._texto_tem_erro_legenda(
            "ERROR: Unable to download video subtitles for 'pt': HTTP Error 429: Too Many Requests")
        and not BaixadorApp._texto_tem_erro_legenda(
            "[info] Writing video subtitles to: x.pt.ttml\nERROR: HTTP Error 403: Forbidden"),
    ))
    testes.append(("nome do idioma", nome_idioma("pt-BR") == "Português" and nome_idioma("en-orig") == "Inglês"))
    testes.append((
        "troca tradução por original",
        BaixadorApp._idiomas_sem_traducao(LEGENDAS["Português"]) == ["pt-BR", "pt", "en"]
        and BaixadorApp._idiomas_sem_traducao(LEGENDAS["Português + Inglês"]) == ["pt-BR", "pt", "en", "en-US"]
        and BaixadorApp._idiomas_sem_traducao(LEGENDAS["Inglês"]) == ["en", "en-US"],
    ))

    # v5.0 — atualização do programa
    testes.append((
        "versão do programa mais nova",
        app_versao_mais_nova("4.10", "4.9") and app_versao_mais_nova("5.0", "4.9")
        and not app_versao_mais_nova("4.9", "4.9") and not app_versao_mais_nova("4.8", "4.9")
        and not app_versao_mais_nova("", "4.9") and not app_versao_mais_nova("abc", "4.9"),
    ))
    testes.append(("asset do programa", asset_atualizacao_app() in (APP_ASSET_EXE, APP_ASSET_PY)))
    testes.append((
        "nomes .novo/.old",
        caminho_programa_novo(Path("C:/x/BaixadorDeVideos.exe")).name == "BaixadorDeVideos.novo.exe"
        and caminho_programa_antigo(Path("C:/x/BaixadorDeVideos.exe")).name == "BaixadorDeVideos.exe.old",
    ))
    testes.append((
        "comando do programa",
        comando_programa(Path("C:/x/a.exe"), "--self-test") == [str(Path("C:/x/a.exe")), "--self-test"]
        and comando_programa(Path("C:/x/a.py"), isolado=True)[1] == "-I",
    ))
    env_filho = ambiente_programa_filho()
    testes.append((
        "ambiente do .exe novo",
        env_filho.get("PYINSTALLER_RESET_ENVIRONMENT") == "1"
        and not any(k.upper().startswith("_PYI_") for k in env_filho),
    ))
    testes.append((
        "resumo das notas",
        BaixadorApp._resumo_notas("## Novidades\n- **Botão** de [atualizar](https://x)\n") == "Novidades · Botão de atualizar"
        and BaixadorApp._resumo_notas("> yt_dlp `2026.10`") == "yt_dlp 2026.10"
        and len(BaixadorApp._resumo_notas("a" * 1000)) <= 420,
    ))
    try:
        with tempfile.TemporaryDirectory() as pasta_teste:
            atual_t = Path(pasta_teste) / "Programa.exe"
            novo_t = caminho_programa_novo(atual_t)
            atual_t.write_text("velho", encoding="utf-8")
            novo_t.write_text("novo", encoding="utf-8")
            antigo_t = trocar_arquivo_programa(novo_t, atual_t)
            troca_ok = (
                atual_t.read_text(encoding="utf-8") == "novo"
                and antigo_t.read_text(encoding="utf-8") == "velho"
                and not novo_t.exists()
            )
            # Falha na segunda etapa: o original precisa voltar para o lugar.
            try:
                trocar_arquivo_programa(Path(pasta_teste) / "inexistente.exe", atual_t)
                troca_ok = False
            except OSError:
                troca_ok = troca_ok and atual_t.read_text(encoding="utf-8") == "novo"
            limpar_restos_atualizacao(atual_t, tentativas=1)
            troca_ok = troca_ok and not any(p.name.endswith(".old") for p in Path(pasta_teste).iterdir())
            troca_ok = troca_ok and pasta_permite_escrita(Path(pasta_teste))
    except Exception:
        troca_ok = False
    testes.append(("troca do arquivo do programa", troca_ok))
    testes.append((
        "argumento versão esperada",
        valor_argumento(["x", "--self-test", "--versao-esperada", "5.1"], ARG_VERSAO_ESPERADA) == "5.1"
        and valor_argumento(["x", "--versao-esperada=5.2"], ARG_VERSAO_ESPERADA) == "5.2"
        and valor_argumento(["x", "--self-test"], ARG_VERSAO_ESPERADA) is None
        and valor_argumento(["x", "--versao-esperada"], ARG_VERSAO_ESPERADA) is None,
    ))
    testes.append(("erro sem versão nova", SemVersaoNova("x", "5.0").versao_publicada == "5.0"))
    try:
        with tempfile.TemporaryDirectory() as pasta_teste:
            atual_t = Path(pasta_teste) / "Programa.exe"
            novo_t = caminho_programa_novo(atual_t)
            novo_t.write_text("em teste", encoding="utf-8")
            limpar_restos_atualizacao(atual_t, tentativas=1)
            recente_ok = novo_t.exists()  # recente: outra janela pode estar usando
            antigo_tempo = time.time() - 3600
            os.utime(novo_t, (antigo_tempo, antigo_tempo))
            limpar_restos_atualizacao(atual_t, tentativas=1)
            recente_ok = recente_ok and not novo_t.exists()  # abandonado: apagado
    except Exception:
        recente_ok = False
    testes.append(("limpeza respeita atualização em andamento", recente_ok))

    falhas = [nome for nome, ok in testes if not ok]
    for nome, ok in testes:
        print(f"{'OK' if ok else 'FALHA'} - {nome}")
    if falhas:
        print("Falhas:", ", ".join(falhas))
        return 1
    print("Todos os autotestes passaram.")
    return 0


if __name__ == "__main__":
    if "--self-test" in sys.argv:
        esperada = valor_argumento(sys.argv, ARG_VERSAO_ESPERADA)
        if esperada is not None and comparar_versoes(APP_VERSION, esperada) != 0:
            print(f"FALHA - versão do arquivo é {APP_VERSION}, mas a release diz {esperada}")
            raise SystemExit(CODIGO_VERSAO_DIFERENTE)
        raise SystemExit(self_test())
    if os.name == "nt":
        # Texto nítido em telas com escala de 125%/150% (sem isso o Windows
        # amplia a janela como imagem e tudo fica borrado).
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except Exception:
            try:
                ctypes.windll.user32.SetProcessDPIAware()
            except Exception:
                pass
    janela = tk.Tk()
    app = BaixadorApp(janela)
    janela.mainloop()
