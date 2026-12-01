"""Percorre as subpastas de entrada e monta os pares (uma entrada por pasta).

Regras (ver DECISOES.md):
- pasta com 1 PDF -> `arquivo_unico`: o PDF é prova e espelho ao mesmo tempo;
- pasta com 2 PDFs -> `dois_arquivos`: um deve começar com "prova" e o outro com
  "espelho" (sem diferenciar maiúsculas, com ou sem "_" depois). Senão, inválida;
- pasta vazia ou com mais de 2 PDFs -> inválida;
- PDF com mais de `max_paginas_por_pdf` páginas -> inválida (piloto);
- o nome do arquivo define só o papel (prova ou espelho). Banca, cargo, ano e
  edição nunca vêm de nomes; o LLM extrai do conteúdo.
- o `task_uid` usa o sha256 do PDF da prova (ver schema.task_uid).
"""

from __future__ import annotations

import argparse
import csv
import hashlib
import json
from dataclasses import asdict, dataclass, field
from pathlib import Path

import yaml
from pypdf import PdfReader


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def exam_id_from_hashes(sha256s: list[str]) -> str:
    """Identificador estável do par: depende só do conteúdo dos PDFs."""
    return hashlib.sha256("|".join(sorted(sha256s)).encode()).hexdigest()[:16]


def papel_do_nome(nome: str) -> str | None:
    """`prova` ou `espelho` pelo prefixo do nome. None se não começar com nenhum."""
    baixo = nome.lower()
    if baixo.startswith("prova"):
        return "prova"
    if baixo.startswith("espelho"):
        return "espelho"
    return None


@dataclass
class PdfInfo:
    path: str  # relativo à raiz de entrada
    sha256: str
    paginas: int
    papel: str  # prova | espelho | prova_e_espelho


@dataclass
class Par:
    pasta: str
    formato: str  # dois_arquivos | arquivo_unico
    pdfs: list[PdfInfo]  # dois_arquivos: [prova, espelho]; arquivo_unico: [único]
    prova_sha256: str
    exam_id: str


@dataclass
class PastaInvalida:
    pasta: str
    motivo: str  # vazia | mais_de_2_pdfs | paginas_excedidas | nome_fora_do_padrao
    detalhe: str = ""


@dataclass
class Resultado:
    pares: list[Par] = field(default_factory=list)
    invalidas: list[PastaInvalida] = field(default_factory=list)


def contar_paginas(path: Path) -> int:
    return len(PdfReader(str(path)).pages)


def montar_pares(raiz: Path, max_pdfs: int = 2, max_paginas: int | None = None) -> Resultado:
    raiz = raiz.resolve()
    resultado = Resultado()
    ids_vistos: set[str] = set()
    provas_vistas: set[str] = set()
    for pasta in sorted(p for p in raiz.iterdir() if p.is_dir()):
        rel_pasta = pasta.relative_to(raiz).as_posix()
        pdfs = sorted(p for p in pasta.iterdir() if p.is_file() and p.suffix.lower() == ".pdf")

        if not pdfs:
            resultado.invalidas.append(PastaInvalida(rel_pasta, "vazia", "sem PDFs diretos; subpastas não são lidas"))
            continue
        if len(pdfs) > max_pdfs:
            resultado.invalidas.append(PastaInvalida(rel_pasta, "mais_de_2_pdfs", f"{len(pdfs)} PDFs"))
            continue

        if len(pdfs) == 2:
            papeis = [papel_do_nome(p.name) for p in pdfs]
            if sorted(x or "" for x in papeis) != ["espelho", "prova"]:
                resultado.invalidas.append(PastaInvalida(
                    rel_pasta, "nome_fora_do_padrao",
                    f"papéis encontrados: {', '.join(str(x) for x in papeis)}",
                ))
                continue
            # ordena: prova primeiro, espelho depois
            pdfs = sorted(pdfs, key=lambda p: papel_do_nome(p.name) != "prova")
            papel_por_pdf = ["prova", "espelho"]
            formato = "dois_arquivos"
        else:
            papel_por_pdf = ["prova_e_espelho"]
            formato = "arquivo_unico"

        try:
            infos = [
                PdfInfo(
                    path=p.relative_to(raiz).as_posix(),
                    sha256=sha256_file(p),
                    paginas=contar_paginas(p),
                    papel=papel,
                )
                for p, papel in zip(pdfs, papel_por_pdf)
            ]
        except Exception as e:  # PDF corrompido ou criptografado: não derruba o lote
            resultado.invalidas.append(PastaInvalida(rel_pasta, "pdf_ilegivel", type(e).__name__))
            continue
        if any(i.paginas == 0 for i in infos):
            resultado.invalidas.append(PastaInvalida(rel_pasta, "pdf_sem_paginas"))
            continue

        if max_paginas is not None:
            longos = [i for i in infos if i.paginas > max_paginas]
            if longos:
                detalhe = ", ".join(f"{i.paginas} págs" for i in longos)
                resultado.invalidas.append(PastaInvalida(rel_pasta, "paginas_excedidas", detalhe))
                continue

        exam_id = exam_id_from_hashes([i.sha256 for i in infos])
        if exam_id in ids_vistos:  # mesmos PDFs em duas pastas: o cache colidiria
            resultado.invalidas.append(PastaInvalida(rel_pasta, "pdfs_duplicados", exam_id))
            continue
        ids_vistos.add(exam_id)
        # Mesma prova em outra pasta = mesmas questões. O espelho não define a questão,
        # então é erro de dados: a segunda pasta sai do pareamento para revisão.
        if infos[0].sha256 in provas_vistas:
            resultado.invalidas.append(PastaInvalida(rel_pasta, "prova_repetida", infos[0].sha256[:12]))
            continue
        provas_vistas.add(infos[0].sha256)
        resultado.pares.append(Par(
            pasta=rel_pasta,
            formato=formato,
            pdfs=infos,
            prova_sha256=infos[0].sha256,  # prova primeiro (ou o único arquivo)
            exam_id=exam_id,
        ))
    return resultado


def gravar(resultado: Resultado, pairs_jsonl: Path, invalidas_csv: Path) -> None:
    pairs_jsonl.parent.mkdir(parents=True, exist_ok=True)
    with pairs_jsonl.open("w", encoding="utf-8") as f:
        for par in resultado.pares:
            f.write(json.dumps(asdict(par), ensure_ascii=False) + "\n")
    with invalidas_csv.open("w", encoding="utf-8", newline="") as f:
        w = csv.writer(f)
        w.writerow(["pasta", "motivo", "detalhe"])
        for inv in resultado.invalidas:
            w.writerow([inv.pasta, inv.motivo, inv.detalhe])


def main() -> None:
    parser = argparse.ArgumentParser(description="Monta pairs.jsonl a partir das pastas de PDFs.")
    parser.add_argument("--config", default="config.yaml")
    args = parser.parse_args()
    cfg = yaml.safe_load(Path(args.config).read_text(encoding="utf-8"))
    raiz = Path(cfg["paths"]["entrada_pdfs"])
    p = cfg["pairing"]
    resultado = montar_pares(raiz, p["max_pdfs_por_pasta"], p["max_paginas_por_pdf"])
    gravar(resultado, Path(cfg["paths"]["pairs_jsonl"]), Path(cfg["paths"]["pastas_invalidas_csv"]))
    print(f"pares: {len(resultado.pares)}  inválidas: {len(resultado.invalidas)}")
    for inv in resultado.invalidas:
        print(f"  - {inv.pasta}: {inv.motivo} {inv.detalhe}")


if __name__ == "__main__":
    main()
