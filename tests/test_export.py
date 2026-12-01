import json

import pandas as pd

from export.build import COLUNAS, _linhas


def _cache(tmp_path):
    q_ok = {
        "question_num": 1, "question_type": "questao", "statement": "E1",
        "criteria": [{"id": "1", "tipo": "pontuacao", "descricao": "c", "pontos": 0.5}],
        "answer": "r", "answer_type": "gerada", "subject": "Civil", "anulada": False,
        "grupo_protecao": "g1", "status": "ok",
    }
    q_peca = dict(q_ok, question_num=None, question_type="peca_pratica", statement="P", grupo_protecao="g2")
    q_ruim = dict(q_ok, question_num=2, status="espelho_nao_localizado", criteria=[])
    arq = tmp_path / "x.json"
    arq.write_text(json.dumps({
        "meta": {"modelo": "modelo/x", "prompt_version": "v1",
                 "pdf_sha256s": ["aa", "bb"], "prova_sha256": "aa"},
        "resultado": {
            "banca": "FGV", "cargo": "Juiz", "ano": 2021, "exam_edition": "Ed",
            "num_questions": 3, "secao_espelho_utilizada": "Seção",
            "questoes": [q_ok, q_peca, q_ruim],
        },
    }), encoding="utf-8")
    return arq


def test_colunas_fixas_e_status_filtrado(tmp_path):
    linhas = _linhas(_cache(tmp_path))
    assert len(linhas) == 2  # a questão não localizada fica de fora
    assert list(linhas[0].keys()) == COLUNAS


def test_peca_pratica_tem_numero_nulo_e_uid_proprio(tmp_path):
    linhas = _linhas(_cache(tmp_path))
    peca = next(l for l in linhas if l["question_type"] == "peca_pratica")
    assert peca["question_num"] is None
    assert peca["url_prova"] is None and peca["url_espelho"] is None
    assert len(peca["task_uid"]) == 24
    assert peca["criteria"][0]["id"] == "1"  # lista de dicts até o momento da escrita


def test_normalizacao_de_banca_e_cargo(tmp_path):
    arq = _cache(tmp_path)
    linhas = _linhas(
        arq,
        equiv_banca={"Fundação Getulio Vargas": "FGV"},
        equiv_cargo={"  juiz de direito ": "Juiz"},
    )
    assert linhas[0]["banca"] == "FGV"
    assert linhas[0]["cargo"] == "Juiz"


def test_sem_equivalencia_mantem_valor(tmp_path):
    linhas = _linhas(_cache(tmp_path), {"Outra": "X"}, {})
    assert linhas[0]["banca"] == "FGV" and linhas[0]["cargo"] == "Juiz"


def test_question_num_inteiro_nullable_sem_float(tmp_path):
    from export.build import montar_dataframe

    df = montar_dataframe(_linhas(_cache(tmp_path)))
    assert str(df["question_num"].dtype) == "Int64"
    assert df.loc[df["question_type"] == "questao", "question_num"].iloc[0] == 1
    assert pd.isna(df.loc[df["question_type"] == "peca_pratica", "question_num"].iloc[0])
    assert "1.0" not in df.to_csv(index=False)


def test_duplicados_task_uid_sao_detectados(tmp_path):
    from export.build import duplicados_task_uid, montar_dataframe

    linhas = _linhas(_cache(tmp_path))
    df = montar_dataframe(linhas + linhas)  # mesma prova duas vezes
    assert len(duplicados_task_uid(montar_dataframe(linhas))) == 0
    assert len(duplicados_task_uid(df)) == 4


def test_parquet_esquema_explicito_com_pontos_double(tmp_path):
    import pyarrow as pa
    import pyarrow.parquet as pq

    from export.build import ESQUEMA_PARQUET, montar_dataframe

    df = montar_dataframe(_linhas(_cache(tmp_path)))
    tabela = pa.Table.from_pandas(df, schema=ESQUEMA_PARQUET, preserve_index=False)
    arq = tmp_path / "t.parquet"
    pq.write_table(tabela, arq)
    lido = pq.read_schema(arq)
    tipo = str(lido.field("criteria").type)
    assert tipo.startswith("list<element: struct<") and "pontos: double" in tipo
    assert str(lido.field("question_num").type) == "int64"


def test_cache_ilegivel_e_tratado_como_ausente(tmp_path):
    from extraction.run import _ler_cache

    bad = tmp_path / "trunc.json"
    bad.write_text('{"meta": {"modelo"', encoding="utf-8")
    assert _ler_cache(bad) is None
    assert _ler_cache(tmp_path / "nao_existe.json") is None


def test_cache_truncado_no_meio_de_caractere_multibyte(tmp_path):
    from extraction.run import _ler_cache

    bad = tmp_path / "mb.json"
    bad.write_bytes('{"x": "ção'.encode("utf-8")[:-1])  # corta o 'o' de 'ção' no meio
    assert _ler_cache(bad) is None


def test_cache_com_meta_ou_resultado_malformados_vira_ausente(tmp_path):
    from extraction.run import _ler_cache

    sem_resultado = tmp_path / "a.json"
    sem_resultado.write_text(json.dumps({"meta": {"modelo": "m", "prompt_version": "v",
                                                  "pdf_sha256s": [], "prova_sha256": "x"}}), encoding="utf-8")
    meta_lista = tmp_path / "b.json"
    meta_lista.write_text(json.dumps({"meta": [], "resultado": {}}), encoding="utf-8")
    questao_quebrada = tmp_path / "c.json"
    questao_quebrada.write_text(json.dumps({
        "meta": {"modelo": "m", "prompt_version": "v", "pdf_sha256s": [], "prova_sha256": "x"},
        "resultado": {"banca": "B"},
    }), encoding="utf-8")
    assert _ler_cache(sem_resultado) is None
    assert _ler_cache(meta_lista) is None
    assert _ler_cache(questao_quebrada) is None


def test_cache_valido_e_aceito(tmp_path):
    from extraction.run import _ler_cache

    arq = _cache(tmp_path)
    dados = _ler_cache(arq)
    assert dados is not None and dados["meta"]["prova_sha256"] == "aa"


def test_carregar_env_nao_sobrescreve_e_ignora_comentarios(tmp_path, monkeypatch):
    import os

    from extraction.client import carregar_env

    arq = tmp_path / ".env"
    arq.write_text("# comentário\nCHAVE_TESTE_A=valor1\nCHAVE_TESTE_B=\"valor2\"\n", encoding="utf-8")
    monkeypatch.delenv("CHAVE_TESTE_A", raising=False)
    monkeypatch.setenv("CHAVE_TESTE_B", "ja_definida")
    carregar_env(arq)
    assert os.environ["CHAVE_TESTE_A"] == "valor1"
    assert os.environ["CHAVE_TESTE_B"] == "ja_definida"


def test_cache_com_json_que_nao_e_objeto(tmp_path):
    from extraction.run import _ler_cache

    lista = tmp_path / "lista.json"
    lista.write_text("[]", encoding="utf-8")
    assert _ler_cache(lista) is None


def test_fila_preserva_questoes_nao_localizadas_do_cache(tmp_path):
    from extraction.run import _fila_do_cache

    arq = _cache(tmp_path)
    fila = _fila_do_cache(arq, "modelo/x", "exame1")
    assert fila == [{"exam_id": "exame1", "modelo": "modelo/x", "question_num": 2,
                     "motivo": "espelho_nao_localizado"}]
