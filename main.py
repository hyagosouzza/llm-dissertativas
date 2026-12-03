"""Orquestra o piloto. Sem --executar, apenas lista os pares e seus PDFs."""

import argparse
import hashlib
import json
from pathlib import Path

import yaml

from export.build import exportar
from extraction.run import executar
from model_selection.relatorio import gerar_relatorio
from pairing.pairing import Resultado, gravar, montar_pares


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--config", type=Path, default=Path(__file__).with_name("config.yaml"))
    parser.add_argument("--par", action="append", help="pasta ou exam_id; pode repetir")
    parser.add_argument("--modelo", action="append", help="ID OpenRouter; pode repetir")
    parser.add_argument("--executar", action="store_true", help="extrai os pares selecionados e exporta")
    args = parser.parse_args(argv)
    if args.executar and not (args.par and args.modelo):
        parser.error("--executar exige pelo menos um --par e um --modelo")

    config = args.config.resolve()
    cfg = yaml.safe_load(config.read_text(encoding="utf-8"))
    paths = cfg["paths"]
    entrada = config.parent / paths["entrada_pdfs"]
    if not entrada.is_dir():
        parser.error(f"diretório de PDFs ausente: {entrada}")
    pairing = cfg["pairing"]
    resultado = montar_pares(entrada, pairing["max_pdfs_por_pasta"], pairing["max_paginas_por_pdf"])
    selecionados = set(args.par or [])
    conhecidos = {valor for par in resultado.pares for valor in (par.pasta, par.exam_id)}
    if faltam := selecionados - conhecidos:
        motivos = {i.pasta: i.motivo for i in resultado.invalidas}
        parser.error(", ".join(f"{p}: {motivos.get(p, 'par desconhecido')}" for p in sorted(faltam)))
    pares = [par for par in resultado.pares
             if not selecionados or selecionados.intersection((par.exam_id, par.pasta))]
    for par in pares:
        print(f"{par.exam_id}  {par.pasta}  ({' + '.join(str(p.paginas) for p in par.pdfs)} páginas)")
    print(f"{len(pares)} pares selecionados; {len(resultado.invalidas)} pastas excluídas")
    if not args.executar:
        return 0

    modelos = sorted(set(args.modelo))
    ext = cfg["extraction"]
    prompt = config.parent / ext["prompt_path"]
    ext["prompt_path"] = str(prompt)
    ext["models"] = modelos
    raiz = config.parent / paths["saida"]
    # Reaproveita extrações entre amostras e isola versões e modos de leitura.
    assinatura = json.dumps([ext["prompt_version"], prompt.read_text(encoding="utf-8")])
    cache = raiz / hashlib.sha256(assinatura.encode()).hexdigest()[:16]
    amostra = json.dumps([[p.exam_id for p in pares], modelos])
    destino = cache / "amostras" / hashlib.sha256(amostra.encode()).hexdigest()[:16]
    paths.update(entrada_pdfs=str(entrada), saida=str(destino), cache_raiz=str(cache),
                 pairs_jsonl=str(destino / "pairs.jsonl"),
                 review_queue_csv=str(destino / "review_queue.csv"))
    gravar(Resultado(pares, resultado.invalidas), Path(paths["pairs_jsonl"]), destino / "pastas_invalidas.csv")
    print(f"Saída da amostra: {destino}")
    resumo = executar(cfg, modelos)
    gerar_relatorio(cfg)
    if resumo["falha_api"] or resumo["falha_schema"]:
        print("Extração incompleta. Veja review_queue.csv e repita para retomar do cache.")
        return 1
    for modelo in modelos:
        exportar(cfg, modelo)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
