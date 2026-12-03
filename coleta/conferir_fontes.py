"""Coleta diária de fontes públicas cadastradas. Python 3, sem dependências."""
import datetime as dt
import hashlib
import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path.cwd()
OUT = ROOT / "acompanhamento"
OUT.mkdir(exist_ok=True)
DAY = dt.datetime.now(dt.timezone.utc).date().isoformat()
HOSTS = {"www2.camara.leg.br", "www.archives.gov", "www.federalreserve.gov", "www.govinfo.gov"}

def read(p, default):
    return json.loads(p.read_text("utf8")) if p.is_file() else default

def save(p, obj):
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", "utf8")
    tmp.replace(p)

def fetch(url, ext, marker):
    if urllib.parse.urlsplit(url).scheme != "https" or urllib.parse.urlsplit(url).hostname not in HOSTS:
        raise ValueError("Origem fora do cadastro")
    req = urllib.request.Request(url, headers={"User-Agent":"Pesquisa documental publica Niara-BR/1.0"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        if urllib.parse.urlsplit(resp.geturl()).hostname not in HOSTS:
            raise ValueError("Redirecionamento para outra origem")
        data = resp.read(32 * 1024 * 1024 + 1)
    if not 500 < len(data) <= 32 * 1024 * 1024:
        raise ValueError("Tamanho inesperado")
    if ext == "pdf":
        if not data.startswith(b"%PDF"): raise ValueError("PDF inválido")
    elif ext == "xml":
        ElementTree.fromstring(data)
    else:
        if not re.search(br"<html\b", data, re.I): raise ValueError("HTML inválido")
        if b'captcha challenge' in data.lower() or b'access to this page has been denied' in data.lower():
            raise ValueError("Página de bloqueio")
    if marker and marker.encode("ascii").lower() not in data.lower().replace(b".", b""):
        raise ValueError("Identificador esperado ausente")
    return data

def main():
    catalog = read(ROOT / "catalogo.json", [])
    docs = catalog["originais"] if isinstance(catalog, dict) else catalog
    sources = {}
    for row in docs:
        url = row.get("fonte") or row["url"]
        filename = row.get("original_no_zip") or row["arquivo"]
        sources[url] = (row["titulo"], filename.rsplit(".", 1)[-1], row["sha256"], None)
    for row in read(ROOT / "fontes-adicionais.json", []):
        sources.setdefault(row["url"], (row["titulo"], "html", None, row["identificador"]))
    index = read(OUT / "indice.json", {})
    errors = []
    for url, (title, ext, initial, marker) in sources.items():
        try:
            data = fetch(url, ext, marker)
            digest = hashlib.sha256(data).hexdigest()
            previous = index.get(url, {}).get("sha256", initial)
            if digest != previous:
                folder = OUT / "originais"
                folder.mkdir(exist_ok=True)
                obj = folder / (digest + "." + ext)
                if not obj.exists(): obj.write_bytes(data)
                if hashlib.sha256(obj.read_bytes()).hexdigest() != digest: raise ValueError("Hash divergente")
                index[url] = {"titulo": title, "sha256": digest, "sha256_anterior": previous,
                              "arquivo": obj.relative_to(ROOT).as_posix(), "data_observacao": DAY,
                              "situacao": "coleta técnica; redação, vigência e efeitos a conferir"}
            elif url not in index:
                index[url] = {"titulo":title, "sha256":digest,"arquivo":"consultar o manifesto do pacote inicial","data_observacao":DAY,"situacao":"bytes coincidentes com o pacote inicial"}
        except (OSError, ValueError, ElementTree.ParseError) as err:
            errors.append({"url":url,"erro":str(err)})
        time.sleep(0.35)
    save(OUT / "indice.json", index)
    save(OUT / "ultima-execucao.json", {"data":DAY,"fontes_previstas":len(sources),"conferidas":len(sources)-len(errors),"pendencias":errors})
    if errors: raise SystemExit("Fontes pendentes: " + str(len(errors)))

if __name__ == "__main__": main()
