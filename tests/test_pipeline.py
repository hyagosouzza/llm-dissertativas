import csv
from pathlib import Path

import pytest
import yaml
from pypdf import PdfWriter

from extraction import run
from extraction.schema import ProvaExtraida


def test_orquestra_amostra_e_reutiliza_cache(tmp_path, monkeypatch):
    repo = Path(__file__).resolve().parents[1]
    monkeypatch.syspath_prepend(str(repo))
    from main import main

    cfg = yaml.safe_load((repo / "config.yaml").read_text(encoding="utf-8"))
    cfg["extraction"]["prompt_path"] = str(repo / cfg["extraction"]["prompt_path"])
    caminho = tmp_path / "config.yaml"
    caminho.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    pasta = tmp_path / "data" / "amostra"
    pasta.mkdir(parents=True)
    pdf = PdfWriter()
    pdf.add_blank_page(width=200, height=200)
    pdf.write(pasta / "prova_e_espelho.pdf")

    args = ["--config", str(caminho), "--par", "amostra", "--modelo", "org/modelo"]
    def sem_cliente():
        pytest.fail("criação inesperada de cliente")

    monkeypatch.setattr(run, "build_client", sem_cliente)
    assert main(args) == 0
    assert not (tmp_path / "output").exists()

    prova = ProvaExtraida(banca="B", cargo="C", ano=2026, exam_edition="E",
        num_questions=1, secao_espelho_utilizada="S", questoes=[dict(
            question_num=1, question_type="questao", statement="Pergunta", subject="Civil",
            criteria=[dict(id="A", tipo="pontuacao", descricao="Item", pontos=None)],
            answer="Resposta", answer_type="espelho", anulada=False, grupo_protecao="g", status="ok")])
    monkeypatch.setattr(run, "build_client", object)
    monkeypatch.setattr(run, "verificar_modelos", lambda *_: None)
    monkeypatch.setattr(run, "extrair", lambda *_: (prova, {"cost": 0.0}, 1))
    assert main([*args, "--executar"]) == 0
    resultado, = tmp_path.rglob("final/dataset_*.csv")
    with resultado.open(encoding="utf-8", newline="") as arq:
        linha, = csv.DictReader(arq)
    assert linha["statement"] == "Pergunta"
    assert resultado.with_suffix(".parquet").is_file()
    assert (resultado.parent.parent / "relatorio_comparacao.html").is_file()
    monkeypatch.setattr(run, "build_client", sem_cliente)
    assert main([*args, "--executar"]) == 0
