"""Roda a extração para os pares em `output/pairs.jsonl`, por modelo, com cache.

Cache: output/extracted/{modelo}/{exam_id}.json. Chave = (modelo, prompt_version, sha256 dos PDFs, sha256 da prova).
Reexecutar não gera custo para o que já está em cache. A gravação é atômica (arquivo
temporário + os.replace) e um cache ilegível é tratado como ausente.

review_queue.csv é recalculado a cada execução a partir de TODOS os caches válidos
de todos os pares de pairs.jsonl. As falhas desta execução entram com o motivo
`schema_invalido` (retries esgotados) ou `erro_api` (rede, API, resposta vazia).
Falhas não ficam em cache: são re-tentadas na próxima execução.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import yaml

from extraction.client import ErroInfra, ExtracaoFalhou, build_client, extrair, verificar_modelos
from pydantic import ValidationError

from extraction.schema import ProvaExtraida, dumps


def _slug(modelo: str) -> str:
    return modelo.replace("/", "__")


def _caminho_cache(saida: Path, modelo: str, exam_id: str) -> Path:
    return saida / "extracted" / _slug(modelo) / f"{exam_id}.json"


def _ler_cache(caminho: Path) -> dict | None:
    """Cache ilegível (truncado, corrompido) vira None, como se não existisse."""
    try:
        dados = json.loads(caminho.read_text(encoding="utf-8"))
    except (OSError, ValueError):  # ValueError cobre JSONDecodeError e UnicodeDecodeError
        return None
    if not isinstance(dados, dict) or not isinstance(dados.get("meta"), dict):
        return None
    meta = dados["meta"]
    if not all(k in meta for k in ("modelo", "prompt_version", "pdf_sha256s", "prova_sha256")):
        return None
    try:  # estrutura e regras do schema: cache malformado vira ausente
        ProvaExtraida.model_validate(dados.get("resultado"))
    except ValidationError:
        return None
    return dados


def _gravar_atomico(caminho: Path, conteudo: dict) -> None:
    caminho.parent.mkdir(parents=True, exist_ok=True)
    tmp = caminho.with_suffix(".json.tmp")
    tmp.write_text(json.dumps(conteudo, ensure_ascii=False, indent=2), encoding="utf-8")
    os.replace(tmp, caminho)


def _cache_valido(caminho: Path, modelo: str, versao: str, shas: list[str], prova_sha: str) -> bool:
    dados = _ler_cache(caminho)
    if dados is None:
        return False
    meta = dados.get("meta", {})
    return (
        meta.get("modelo") == modelo
        and meta.get("prompt_version") == versao
        and sorted(meta.get("pdf_sha256s", [])) == sorted(shas)
        and meta.get("prova_sha256") == prova_sha
    )


def _fila_do_cache(caminho: Path, modelo: str, exam_id: str) -> list[dict]:
    """Questões com status != ok de um cache já gravado."""
    dados = _ler_cache(caminho)
    if dados is None:
        return []
    linhas = []
    for q in dados["resultado"]["questoes"]:
        if q["status"] != "ok":
            linhas.append({
                "exam_id": exam_id,
                "modelo": modelo,
                "question_num": "" if q["question_num"] is None else q["question_num"],
                "motivo": q["status"],
            })
    return linhas


def main() -> None:
    ap = argparse.ArgumentParser(description="Extração via LLM (OpenRouter) com cache.")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--modelos", nargs="*", help="sobrescreve a lista do config")
    ap.add_argument("--limite", type=int, default=None, help="máximo de pares a extrair nesta execução")
    args = ap.parse_args()

    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    executar(cfg, args.modelos, args.limite)


def executar(cfg: dict, modelos=None, limite=None) -> dict:
    ext = cfg["extraction"]
    saida = Path(cfg["paths"]["saida"])
    cache_raiz = Path(cfg["paths"].get("cache_raiz", saida))
    raiz = Path(cfg["paths"]["entrada_pdfs"]).resolve()
    modelos = modelos or ext["models"]
    versao = ext["prompt_version"]
    prompt = Path(ext["prompt_path"]).read_text(encoding="utf-8")

    pares_todos = [json.loads(l) for l in Path(cfg["paths"]["pairs_jsonl"]).read_text(encoding="utf-8").splitlines() if l.strip()]
    pares = pares_todos[:limite]

    client = None

    falhas: list[dict] = []
    resumo = {"ok": 0, "cache": 0, "falha_schema": 0, "falha_api": 0,
              "questoes": 0, "custo_total": 0.0, "custo_falhas": 0.0}

    for modelo in modelos:
        for par in pares:
            shas = [p["sha256"] for p in par["pdfs"]]
            prova_sha = par["prova_sha256"]
            cache = _caminho_cache(cache_raiz, modelo, par["exam_id"])
            if _cache_valido(cache, modelo, versao, shas, prova_sha):
                resumo["cache"] += 1
                print(f"[cache] {modelo} {par['exam_id']}")
                continue
            if client is None:
                client = build_client()
                verificar_modelos(client, modelos)
            pdfs = [raiz / p["path"] for p in par["pdfs"]]
            papeis = [p["papel"] for p in par["pdfs"]]
            t0 = time.monotonic()
            try:
                resultado, usage, tent = extrair(client, modelo, prompt, pdfs, papeis, ext["max_retries"])
            except ExtracaoFalhou as e:
                resumo["falha_schema"] += 1
                resumo["custo_falhas"] += e.usage["cost"]
                print(f"[falha schema] {modelo} {par['exam_id']}: {e}")
                falhas.append({"exam_id": par["exam_id"], "modelo": modelo, "question_num": "",
                               "motivo": f"schema_invalido: {str(e)[:200]}"})
                continue
            except ErroInfra as e:
                resumo["falha_api"] += 1
                resumo["custo_falhas"] += e.usage["cost"]
                print(f"[falha api] {modelo} {par['exam_id']}: {e}")
                falhas.append({"exam_id": par["exam_id"], "modelo": modelo, "question_num": "",
                               "motivo": f"erro_api: {str(e)[:200]}"})
                continue
            except Exception as e:  # ex.: PDF sumiu ou ficou ilegível após o pareamento
                resumo["falha_api"] += 1
                print(f"[falha inesperada] {modelo} {par['exam_id']}: {e}")
                falhas.append({"exam_id": par["exam_id"], "modelo": modelo, "question_num": "",
                               "motivo": f"erro_inesperado: {type(e).__name__}"})
                continue
            payload = ({
                "meta": {
                    "modelo": modelo,
                    "prompt_version": versao,
                    "pdf_sha256s": shas,
                    "prova_sha256": prova_sha,
                    "pdf_paginas": [p["paginas"] for p in par["pdfs"]],
                    "tentativas": tent,
                    "latencia_s": round(time.monotonic() - t0, 2),
                    "usage": usage,
                    "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
                },
                "resultado": json.loads(dumps(resultado)),
            })
            try:
                _gravar_atomico(cache, payload)
            except OSError as e:  # resposta já paga: registra a falha, não derruba o lote
                resumo["falha_api"] += 1
                resumo["custo_falhas"] += usage["cost"]
                print(f"[falha gravação] {modelo} {par['exam_id']}: {e}")
                falhas.append({"exam_id": par["exam_id"], "modelo": modelo, "question_num": "",
                               "motivo": f"erro_gravacao: {str(e)[:200]}"})
                continue
            resumo["ok"] += 1
            resumo["questoes"] += sum(1 for q in resultado.questoes if q.status == "ok")
            resumo["custo_total"] += usage["cost"]
            print(f"[ok] {modelo} {par['exam_id']} q={len(resultado.questoes)} tent={tent} custo={usage['cost']:.6f}")

    # Fila recalculada a partir de todos os caches válidos + falhas desta execução.
    fila = list(falhas)
    modelos_fila = sorted(set(ext["models"]) | set(modelos))  # todos os modelos do config
    for modelo in modelos_fila:
        for par in pares_todos:
            shas = [p["sha256"] for p in par["pdfs"]]
            cache = _caminho_cache(cache_raiz, modelo, par["exam_id"])
            if _cache_valido(cache, modelo, versao, shas, par["prova_sha256"]):
                fila += _fila_do_cache(cache, modelo, par["exam_id"])

    queue = Path(cfg["paths"]["review_queue_csv"])
    queue.parent.mkdir(parents=True, exist_ok=True)
    with queue.open("w", encoding="utf-8", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["exam_id", "modelo", "question_num", "motivo"])
        w.writeheader()
        w.writerows(fila)

    total_custo = resumo["custo_total"] + resumo["custo_falhas"]
    print("--- resumo ---")
    print(f"pares processados: {len(pares)} x modelos: {len(modelos)}")
    print(f"extraídos agora: {resumo['ok']}  do cache: {resumo['cache']}")
    print(f"questões extraídas (status ok): {resumo['questoes']}")
    print(f"falhas de schema: {resumo['falha_schema']}  falhas de API: {resumo['falha_api']}")
    print(f"custo total desta execução (inclui tentativas falhas): {total_custo:.6f}")
    print(f"fila de revisão: {len(fila)} linhas em {queue}")
    return resumo


if __name__ == "__main__":
    main()
