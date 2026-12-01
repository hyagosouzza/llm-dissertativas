from pathlib import Path

import pytest

from pairing.pairing import exam_id_from_hashes, montar_pares, papel_do_nome, sha256_file

FIX = Path(__file__).parent / "fixtures"


def _pdf(path: Path, paginas: int = 1) -> None:
    """Gera um PDF mínimo com N páginas, sem depender de arquivos reais."""
    from pypdf import PdfWriter

    path.parent.mkdir(parents=True, exist_ok=True)
    w = PdfWriter()
    for _ in range(paginas):
        w.add_blank_page(width=200, height=200)
    with path.open("wb") as f:
        w.write(f)


def test_papel_pelo_prefixo_com_ou_sem_underscore():
    assert papel_do_nome("prova1__x.pdf") == "prova"
    assert papel_do_nome("prova_banca.pdf") == "prova"
    assert papel_do_nome("ESPELHO_final.pdf") == "espelho"
    assert papel_do_nome("gabarito.pdf") is None


def test_dois_arquivos_prova_primeiro_e_hash_da_prova(tmp_path):
    _pdf(tmp_path / "pasta_a" / "espelho1__x.pdf", 2)
    _pdf(tmp_path / "pasta_a" / "prova1__y.pdf", 3)
    r = montar_pares(tmp_path)
    assert len(r.pares) == 1 and not r.invalidas
    par = r.pares[0]
    assert par.formato == "dois_arquivos"
    assert [p.papel for p in par.pdfs] == ["prova", "espelho"]
    assert par.prova_sha256 == par.pdfs[0].sha256
    assert par.exam_id == exam_id_from_hashes([p.sha256 for p in par.pdfs])


def test_dois_arquivos_sem_prefixo_correto_sao_invalidos(tmp_path):
    _pdf(tmp_path / "x" / "a.pdf")
    _pdf(tmp_path / "x" / "espelho_b.pdf")
    r = montar_pares(tmp_path)
    assert not r.pares
    assert r.invalidas[0].motivo == "nome_fora_do_padrao"


def test_dois_arquivos_com_duas_provas_sao_invalidos(tmp_path):
    _pdf(tmp_path / "x" / "prova1.pdf")
    _pdf(tmp_path / "x" / "prova2.pdf")
    r = montar_pares(tmp_path)
    assert r.invalidas[0].motivo == "nome_fora_do_padrao"


def test_arquivo_unico_qualquer_nome_e_prova_e_espelho(tmp_path):
    _pdf(tmp_path / "x" / "prova_e_espelho__algo.pdf", 2)
    par = montar_pares(tmp_path).pares[0]
    assert par.formato == "arquivo_unico"
    assert par.pdfs[0].papel == "prova_e_espelho"
    assert par.prova_sha256 == par.pdfs[0].sha256


def test_pasta_vazia_e_com_mais_de_dois_pdfs_sao_invalidas(tmp_path):
    (tmp_path / "vazia").mkdir()
    for n in ("a", "b", "c"):
        _pdf(tmp_path / "tres" / f"{n}.pdf")
    r = montar_pares(tmp_path)
    motivos = {i.pasta: i.motivo for i in r.invalidas}
    assert motivos == {"tres": "mais_de_2_pdfs", "vazia": "vazia"}
    assert not r.pares


def test_paginas_acima_do_limite_invalidam_o_par(tmp_path):
    _pdf(tmp_path / "par" / "prova.pdf", 4)
    _pdf(tmp_path / "par" / "espelho.pdf", 11)
    r = montar_pares(tmp_path, max_paginas=10)
    assert not r.pares
    assert r.invalidas[0].motivo == "paginas_excedidas"


def test_mesma_prova_em_outra_pasta_e_invalida_na_segunda(tmp_path):
    _pdf(tmp_path / "a" / "prova.pdf", 2)
    _pdf(tmp_path / "a" / "espelho.pdf", 2)
    _pdf(tmp_path / "b" / "prova.pdf", 2)
    _pdf(tmp_path / "b" / "espelho.pdf", 3)  # espelho diferente, mesma prova
    r = montar_pares(tmp_path)
    assert len(r.pares) == 1
    assert r.invalidas[0].pasta == "b" and r.invalidas[0].motivo == "prova_repetida"


def test_pdf_ilegivel_nao_derruba_o_lote(tmp_path):
    (tmp_path / "ruim").mkdir()
    (tmp_path / "ruim" / "prova.pdf").write_bytes(b"isto nao e um pdf")
    (tmp_path / "ruim" / "espelho.pdf").write_bytes(b"tambem nao")
    _pdf(tmp_path / "bom" / "prova.pdf", 2)
    _pdf(tmp_path / "bom" / "espelho.pdf", 2)
    r = montar_pares(tmp_path)
    assert {i.pasta: i.motivo for i in r.invalidas} == {"ruim": "pdf_ilegivel"}
    assert [p.pasta for p in r.pares] == ["bom"]


def test_mesmos_pdfs_em_duas_pastas_sao_invalidos_na_segunda(tmp_path):
    _pdf(tmp_path / "a" / "prova.pdf", 2)
    _pdf(tmp_path / "a" / "espelho.pdf", 2)
    _pdf(tmp_path / "b" / "prova.pdf", 2)
    _pdf(tmp_path / "b" / "espelho.pdf", 2)
    r = montar_pares(tmp_path)
    assert len(r.pares) == 1
    assert r.invalidas[0].motivo == "pdfs_duplicados"


def test_pdf_sem_paginas_e_invalido(tmp_path):
    _pdf(tmp_path / "x" / "prova.pdf", 0)
    _pdf(tmp_path / "x" / "espelho.pdf", 1)
    r = montar_pares(tmp_path)
    assert r.invalidas[0].motivo == "pdf_sem_paginas"


def test_sha256_estavel(tmp_path):
    f = tmp_path / "a.pdf"
    _pdf(f, 1)
    assert sha256_file(f) == sha256_file(f)


@pytest.mark.skipif(not FIX.exists(), reason="sem fixtures reais")
def test_fixtures_reais_pareamento():
    r = montar_pares(FIX, max_paginas=10)
    assert r.pares  # ao menos um par utilizável nas fixtures
