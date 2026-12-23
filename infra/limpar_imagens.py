"""Apaga do Artifact Registry as camadas que nenhuma imagem atual usa.

Apagar uma versão não libera as camadas dela na hora, e o repositório passaria dos
0,5 GiB gratuitos. Uso: TOKEN=... python infra/limpar_imagens.py PROJETO REGIAO REPO IMAGEM
"""

import os
import sys
from urllib.parse import quote, unquote

import requests

projeto, regiao, repo, imagem = sys.argv[1:5]
API = "https://artifactregistry.googleapis.com/v1"
REPO = f"{API}/projects/{projeto}/locations/{regiao}/repositories/{repo}"
sessao = requests.Session()
sessao.headers["Authorization"] = f"Bearer {os.environ['TOKEN'].strip()}"


def listar(recurso: str, chave: str) -> list[dict]:
    itens, pagina = [], ""
    while True:
        r = sessao.get(f"{REPO}/{recurso}", params={"pageSize": 500, "pageToken": pagina})
        r.raise_for_status()
        itens += r.json().get(chave, [])
        pagina = r.json().get("nextPageToken", "")
        if not pagina:
            return itens


def digest(item: dict) -> str:
    return unquote(item["name"].rsplit("/", 1)[-1])


versoes = {digest(v) for v in listar(f"packages/{imagem}/versions", "versions")}
if not versoes:
    sys.exit("Nenhuma versão encontrada: nada foi apagado.")
em_uso = set(versoes)
for versao in versoes:
    r = sessao.get(
        f"https://{regiao}-docker.pkg.dev/v2/{projeto}/{repo}/{imagem}/manifests/{versao}",
        headers={"Accept": "application/vnd.docker.distribution.manifest.v2+json"},
    )
    r.raise_for_status()  # sem o manifesto não dá para saber o que está em uso
    manifesto = r.json()
    em_uso |= {manifesto["config"]["digest"], *(c["digest"] for c in manifesto["layers"])}

livres = 0
for arquivo in listar("files", "files"):
    nome = digest(arquivo)
    if not nome.startswith("sha256:") or nome in em_uso:
        continue
    r = sessao.delete(f"{REPO}/files/{quote(nome, safe='')}")
    r.raise_for_status()
    livres += int(arquivo.get("sizeBytes", 0))
print(f"{livres / 2**20:.0f} MiB liberados")
