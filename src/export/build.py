"""Achata as extrações em dataset.csv (uma linha por questão) e gera o Parquet.

Usa só os caches que batem com `pairs.jsonl` (mesmo exam_id, mesmos sha256 dos PDFs
e da prova), do modelo e da versão de prompt configurados. Questões com status != ok
ficam fora do dataset (em review_queue.csv).

- `banca` e `cargo` são normalizados pelos dicionários de equivalência do config.yaml.
- `question_num` é inteiro nullable (Int64): peça prática fica nulo, sem virar float.
- `task_uid` duplicado não gera dataset: as linhas vão para duplicados_{modelo}.csv e
  o comando termina com código de erro (spec 5.4: falhar se houver duplicatas).
- Os arquivos são escritos em temporários e só depois substituem os finais. Se a
  escrita falha no meio, os arquivos anteriores ficam intactos.
- Parquet com esquema explícito (`criteria` é lista de structs com `pontos` double) e
  metadados de modelo e versão do prompt. Também sai um arquivo *_meta.json ao lado.
"""

from __future__ import annotations

import argparse
import csv
import json
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd
import pyarrow as pa
import pyarrow.parquet as pq
import yaml

from extraction.run import _ler_cache
from extraction.schema import task_uid

COLUNAS = [
    "exam_edition", "banca", "ano", "cargo", "num_questions", "question_num",
    "question_type", "statement", "criteria", "answer", "answer_type", "subject",
    "anulada", "task_uid", "grupo_protecao", "url_prova", "url_espelho",
]

ESQUEMA_PARQUET = pa.schema([
    ("exam_edition", pa.string()),
    ("banca", pa.string()),
    ("ano", pa.int64()),
    ("cargo", pa.string()),
    ("num_questions", pa.int64()),
    ("question_num", pa.int64()),
    ("question_type", pa.string()),
    ("statement", pa.string()),
    ("criteria", pa.list_(pa.struct([
        ("id", pa.string()),
        ("tipo", pa.string()),
        ("descricao", pa.string()),
        ("pontos", pa.float64()),
    ]))),
    ("answer", pa.string()),
    ("answer_type", pa.string()),
    ("subject", pa.string()),
    ("anulada", pa.bool_()),
    ("task_uid", pa.string()),
    ("grupo_protecao", pa.string()),
    ("url_prova", pa.string()),
    ("url_espelho", pa.string()),
])


def _mapa(equivalencias: dict | None) -> dict[str, str]:
    """Dicionário {variação: canônico} com chave normalizada (casefold, sem espaços nas pontas)."""
    return {k.strip().casefold(): v for k, v in (equivalencias or {}).items()}


def _normalizar(valor: str, mapa: dict[str, str]) -> str:
    return mapa.get(str(valor).strip().casefold(), valor)


def _linhas_de(dados: dict, equiv_banca: dict | None = None, equiv_cargo: dict | None = None) -> list[dict]:
    prova = dados["resultado"]
    prova_sha = dados["meta"]["prova_sha256"]
    mapa_banca = _mapa(equiv_banca)
    mapa_cargo = _mapa(equiv_cargo)
    linhas = []
    for q in prova["questoes"]:
        if q["status"] != "ok":
            continue
        linhas.append({
            "exam_edition": prova["exam_edition"],
            "banca": _normalizar(prova["banca"], mapa_banca),
            "ano": prova["ano"],
            "cargo": _normalizar(prova["cargo"], mapa_cargo),
            "num_questions": prova["num_questions"],
            "question_num": q["question_num"],
            "question_type": q["question_type"],
            "statement": q["statement"],
            "criteria": q["criteria"],  # lista de dicts; CSV converte para JSON string
            "answer": q["answer"],
            "answer_type": q["answer_type"],
            "subject": q["subject"],
            "anulada": q["anulada"],
            "task_uid": task_uid(prova_sha, q["question_type"], q["question_num"]),
            "grupo_protecao": q["grupo_protecao"],
            "url_prova": None,
            "url_espelho": None,
        })
    return linhas


def _linhas(caminho: Path, equiv_banca: dict | None = None, equiv_cargo: dict | None = None) -> list[dict]:
    return _linhas_de(json.loads(caminho.read_text(encoding="utf-8")), equiv_banca, equiv_cargo)


def montar_dataframe(linhas: list[dict]) -> pd.DataFrame:
    df = pd.DataFrame(linhas, columns=COLUNAS)
    df["question_num"] = df["question_num"].astype("Int64")  # nulo sem virar float
    return df


def duplicados_task_uid(df: pd.DataFrame) -> pd.DataFrame:
    """Linhas cujo task_uid aparece mais de uma vez. Vazio se o dataset é único."""
    return df[df["task_uid"].duplicated(keep=False)]


def _carregar_pares(caminho: Path) -> dict[str, dict]:
    pares = {}
    for linha in caminho.read_text(encoding="utf-8").splitlines():
        if linha.strip():
            par = json.loads(linha)
            pares[par["exam_id"]] = par
    return pares


def _cache_confere(dados: dict, modelo: str, versao: str, par: dict | None) -> bool:
    """O cache precisa ser do modelo e da versão configurados, e bater com o pairs.jsonl atual."""
    if par is None:
        return False  # par removido ou virou inválido depois do cache
    meta = dados.get("meta", {})
    return (
        meta.get("modelo") == modelo
        and meta.get("prompt_version") == versao
        and sorted(meta.get("pdf_sha256s", [])) == sorted(p["sha256"] for p in par["pdfs"])
        and meta.get("prova_sha256") == par["prova_sha256"]
    )


def main() -> None:
    ap = argparse.ArgumentParser(description="Gera dataset.csv e dataset.parquet para um modelo.")
    ap.add_argument("--config", default="config.yaml")
    ap.add_argument("--modelo", required=True)
    args = ap.parse_args()
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    exportar(cfg, args.modelo)


def exportar(cfg: dict, modelo: str) -> None:
    exp = cfg["export"]
    versao = cfg["extraction"]["prompt_version"]
    saida = Path(cfg["paths"]["saida"])
    pasta = Path(cfg["paths"].get("cache_raiz", saida)) / "extracted" / modelo.replace("/", "__")
    final = saida / "final"
    final.mkdir(parents=True, exist_ok=True)
    slug = modelo.replace("/", "__")
    pares = _carregar_pares(Path(cfg["paths"]["pairs_jsonl"]))

    linhas: list[dict] = []
    ignorados = 0
    for arq in sorted(pasta.glob("*.json")):
        dados = _ler_cache(arq)
        if dados is None:
            print(f"[ignorado] cache ilegível: {arq.name}")
            ignorados += 1
            continue
        if not _cache_confere(dados, modelo, versao, pares.get(arq.stem)):
            ignorados += 1  # outra versão, outro modelo, par removido ou PDFs alterados
            continue
        linhas += _linhas_de(dados, exp.get("banca_equivalencias"), exp.get("cargo_equivalencias"))
    if not linhas:
        raise SystemExit(f"nenhuma linha válida em {pasta} para prompt {versao}")

    df = montar_dataframe(linhas)
    dup = duplicados_task_uid(df)
    if not dup.empty:
        caminho_dup = final / f"duplicados_{slug}.csv"
        dup.to_csv(caminho_dup, index=False, encoding="utf-8")
        # Remove o dataset antigo deste modelo, para não sobrar versão desatualizada em final/.
        base_antigo = final / f"dataset_{slug}"
        for antigo in (final / f"dataset_{slug}.csv", final / f"dataset_{slug}.parquet",
                       final / f"dataset_{slug}_meta.json"):
            antigo.unlink(missing_ok=True)
        print(f"{len(dup)} linhas com task_uid duplicado -> {caminho_dup}. Dataset NÃO gerado.")
        sys.exit(1)

    # Valores distintos depois da normalização: ajuda a completar config.yaml.
    print("bancas:", sorted(df["banca"].unique()))
    print("cargos:", sorted(df["cargo"].unique()))

    base = final / f"dataset_{slug}"
    # Nome montado como string: with_suffix quebraria nomes com ponto, como "claude-haiku-5.5".
    csv_final = final / f"dataset_{slug}.csv"
    parquet_final = final / f"dataset_{slug}.parquet"
    meta_final = base.with_name(base.name + "_meta.json")

    df_csv = df.copy()
    df_csv["criteria"] = df_csv["criteria"].map(lambda c: json.dumps(c, ensure_ascii=False))
    metadados = {
        "modelo": modelo,
        "prompt_version": versao,
        "linhas": len(df),
        "caches_ignorados": ignorados,
        "gerado_em": datetime.now(timezone.utc).isoformat(timespec="seconds"),
    }
    esquema = ESQUEMA_PARQUET.with_metadata({k: str(v) for k, v in metadados.items()})
    tabela = pa.Table.from_pandas(df, schema=esquema, preserve_index=False)

    # Escreve tudo em temporários; só troca os finais quando nada falhou.
    tmp = {f: f.with_name(f.name + ".tmp") for f in (csv_final, parquet_final, meta_final)}
    try:
        df_csv.to_csv(tmp[csv_final], index=False, quoting=csv.QUOTE_MINIMAL, encoding="utf-8")
        pq.write_table(tabela, tmp[parquet_final])
        tmp[meta_final].write_text(json.dumps(metadados, ensure_ascii=False, indent=2), encoding="utf-8")
    except Exception:
        for t in tmp.values():
            t.unlink(missing_ok=True)
        raise
    for f, t in tmp.items():
        os.replace(t, f)
    print(f"{len(df)} questões -> {csv_final} (caches ignorados: {ignorados})")


if __name__ == "__main__":
    main()
