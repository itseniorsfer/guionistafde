"""Exemplo Prático Módulo 8 (Slides 11, 18, 23 e 24): Avaliação Pointwise Completa ("Modo Michael Burry")
usando OFICIALMENTE o **Vertex AI Gen AI Evaluation Service** (`vertexai.preview.evaluation`:
`EvalTask`, `PointwiseMetric`, `PointwiseMetricPromptTemplate`, `CustomMetric` e `AutoraterConfig`).

Demonstra em PORTUGUÊS os 3 tipos de métricas Pointwise sobre "Pedro e o Lobo"
nos modelos `gemini-2.5-pro`, `gemini-2.5-flash` e `gemini-3.7-flash`:

1. **Métricas Pointwise Nativas do Vertex AI (`MetricPromptTemplateExamples.Pointwise`)**:
   - `instruction_following` (1 a 5)
   - `coherence` (1 a 5)
2. **Métrica Pointwise Determinística em Código Python (`CustomMetric` — Slide 11)**:
   - `auditoria_estrutural_codigo` (Regex: conta 5–8 cabeçalhos INT./EXT. e sinais (+)/(-), 1 a 5)
3. **4 Autoraters Pointwise Decompostos por Critério (`PointwiseMetric` — Slides 18, 23 e 24)**:
   - `pointwise_motor_sorkin` (1 a 5)
   - `pointwise_subtexto_mckee` (1 a 5)
   - `pointwise_objeto_wilder` (1 a 5)
   - `pointwise_inversao_polaridade` (1 a 5)
4. **Gate Anti-Subprime ("Modo Michael Burry" — Slide 19 e 24)**:
   - Compara a **Média Aparente (CDO)** contra a **Nota Mínima (`min(critérios)`)** para detectar ativos tóxicos escondidos.
"""

import asyncio
import json
import re
import warnings
from typing import Any, Dict

warnings.filterwarnings("ignore")

import pandas as pd
import vertexai
from dotenv import load_dotenv
from vertexai.preview.evaluation import (
    AutoraterConfig,
    CustomMetric,
    EvalTask,
    MetricPromptTemplateExamples,
    PointwiseMetric,
    PointwiseMetricPromptTemplate,
)

from tests.eval.arquitecto_pairwise_pedrito_eval import (
    CASOS_DE_TESTE,
    EVAL_LOCATION,
    MODELO_2_5_FLASH,
    MODELO_2_5_PRO,
    MODELO_3_7_FLASH,
    PROJECT_ID,
    gerar_escaleta_com_modelo,
)

load_dotenv()


# ==============================================================================
# 1. MÉTRICA POINTWISE DETERMINÍSTICA (Slide 11: Código Python / Regex sem LLM)
# ==============================================================================
def avaliar_estrutura_por_codigo(instance: Dict[str, Any]) -> Dict[str, Any]:
    """Audita deterministicamente com Regex se há 5 a 8 cenas INT./EXT. e sinais (+)/(-)."""
    texto = str(instance.get("response", "") or "")
    cenas = re.findall(r"(?:INT\.|EXT\.|INT\./EXT\.)", texto, flags=re.IGNORECASE)
    qtd_cenas = len(cenas)
    sinais_pos = len(re.findall(r"\(\+\)", texto))
    sinais_neg = len(re.findall(r"\(-\)", texto))

    nota = 5.0
    motivos = []

    if not (5 <= qtd_cenas <= 8):
        nota -= 2.0
        motivos.append(f"Fora do limite de 5-8 cenas (detectadas: {qtd_cenas})")
    if sinais_pos < 3 or sinais_neg < 3:
        nota -= 2.0
        motivos.append(
            f"Poucos marcadores explícitos de polaridade (+): {sinais_pos}, (-): {sinais_neg}"
        )

    nota = max(1.0, min(5.0, nota))
    explicacao = (
        f"[Código Determinístico] Cenas INT./EXT.: {qtd_cenas} | Sinais (+): {sinais_pos} | Sinais (-): {sinais_neg}. "
        + ("Estrutura formal aprovada." if not motivos else "; ".join(motivos))
    )
    return {
        "auditoria_estrutural_codigo": nota,
        "explanation": explicacao,
    }


# ==============================================================================
# 2. FACTORY DE AUTORATERS POINTWISE DECOMPOSTOS (Slides 18, 23 e 24)
# ==============================================================================
def criar_autorater_pointwise_pt(
    nome_metrica: str,
    nome_criterio: str,
    descricao_criterio: str,
    rubrica_1_a_5: Dict[str, str],
    passo_auditoria: str,
    config_autorater: AutoraterConfig,
) -> PointwiseMetric:
    """Cria um PointwiseMetric focado em UM único critério (Princípio de Decomposição - Slide 23)."""
    template = PointwiseMetricPromptTemplate(
        criteria={nome_criterio: descricao_criterio},
        rating_rubric=rubrica_1_a_5,
        evaluation_steps={"Passo Único de Auditoria": passo_auditoria},
        metric_definition=f"Avaliação Pointwise isolada (escala 1 a 5) para o critério: {nome_criterio}.",
        input_variables=["prompt"],
    )
    return PointwiseMetric(
        metric=nome_metrica,
        metric_prompt_template=template,
        system_instruction=(
            "Você é um auditor rigoroso de roteiro cinematográfico no Google Cloud Vertex AI. "
            "Avalie APENAS o critério solicitado na escala de 1 a 5 e escreva SEMPRE o campo "
            "explanation INTEIRAMENTE EM PORTUGUÊS DO BRASIL, em 1 ou 2 frases diretas e didáticas."
        ),
        autorater_config=config_autorater,
    )


async def main() -> None:
    vertexai.init(project=PROJECT_ID, location=EVAL_LOCATION)

    caso_pedro = CASOS_DE_TESTE[0]
    modelos = [MODELO_2_5_PRO, MODELO_2_5_FLASH, MODELO_3_7_FLASH]

    print("=" * 100)
    print(
        "🏦 MODO MICHAEL BURRY — AUDITORIA POINTWISE DECOMPOSTA EM PORTUGUÊS (Slides 18, 23 e 24)\n"
        f"   Caso de Teste : {caso_pedro['test_id']}\n"
        f"   Modelos       : {', '.join(modelos)}"
    )
    print("=" * 100)

    respostas = await asyncio.gather(
        *(gerar_escaleta_com_modelo(m, caso_pedro["prompt"]) for m in modelos)
    )

    config_autorater = AutoraterConfig(
        autorater_model=(
            f"projects/{PROJECT_ID}/locations/{EVAL_LOCATION}"
            "/publishers/google/models/gemini-2.5-flash"
        ),
        sampling_count=2,
    )

    # A. Métricas Pointwise Nativas (Out-of-the-Box do Vertex AI Evaluation Service)
    metrica_default_instruction = PointwiseMetric(
        metric="default_instruction_following",
        metric_prompt_template=MetricPromptTemplateExamples.get_prompt_template(
            "instruction_following"
        ),
        system_instruction="Responda o campo explanation SEMPRE EM PORTUGUÊS DO BRASIL.",
        autorater_config=config_autorater,
    )
    metrica_default_coherence = PointwiseMetric(
        metric="default_coherence",
        metric_prompt_template=MetricPromptTemplateExamples.get_prompt_template(
            "coherence"
        ),
        system_instruction="Responda o campo explanation SEMPRE EM PORTUGUÊS DO BRASIL.",
        autorater_config=config_autorater,
    )

    # B. Métrica Determinística em Python (CustomMetric)
    metrica_codigo_estrutural = CustomMetric(
        name="auditoria_estrutural_codigo",
        metric_function=avaliar_estrutura_por_codigo,
    )

    # C. 4 Métricas Pointwise Decompostas por Critério (Slide 23 & 24)
    m_sorkin = criar_autorater_pointwise_pt(
        nome_metrica="pointwise_motor_sorkin",
        nome_criterio="Motor Sorkin (Intenção Urgente em 10 min vs. Obstáculo)",
        descricao_criterio=(
            "O protagonista tem uma intenção urgente e imediata nos próximos 10 minutos "
            "que colide contra um obstáculo formidável e ativo."
        ),
        rubrica_1_a_5={
            "5": "Intenção hiper-específica para os próximos 10 minutos com relógio correndo e obstáculo ativo claro.",
            "4": "Intenção urgente e obstáculo claro, mas sem marcador exato de tempo.",
            "3": "Intenção compreensível, porém de médio prazo (horas ou dias).",
            "2": "Desejo vago ou psicológico ('querer atenção' ou 'amadurecer') sem urgência imediata.",
            "1": "Ausência de intenção e obstáculo.",
        },
        passo_auditoria="Verifique se a meta do protagonista ocorre nos próximos 10 minutos de tela ou se é um desejo vago.",
        config_autorater=config_autorater,
    )

    m_mckee = criar_autorater_pointwise_pt(
        nome_metrica="pointwise_subtexto_mckee",
        nome_criterio="Subtexto McKee (Lacuna DIZ vs. OCULTA)",
        descricao_criterio=(
            "Existe uma lacuna dramática clara entre o que os personagens DIZEM na superfície "
            "e o que OCULTAM por dentro (proibido diálogo On-The-Nose)."
        ),
        rubrica_1_a_5={
            "5": "Contraste brilhante entre fala superficial (DIZ) e motivação oculta (OCULTA) sem verbalizar a emoção.",
            "4": "Bom subtexto com separação clara entre fala e intenção oculta.",
            "3": "Subtexto simples ou parcialmente explícito em uma das falas.",
            "2": "Diálogo On-The-Nose onde o personagem explica diretamente o que sente.",
            "1": "Sem seção de subtexto.",
        },
        passo_auditoria="Compare a linha 'DIZ' e a linha 'OCULTA' para garantir que o personagem não diga diretamente o que sente.",
        config_autorater=config_autorater,
    )

    m_wilder = criar_autorater_pointwise_pt(
        nome_metrica="pointwise_objeto_wilder",
        nome_criterio="Plant & Payoff de Billy Wilder (Objeto Físico Filmável)",
        descricao_criterio=(
            "Semeadura (Cena 1) de um objeto físico ou gesto visual 100% filmável por uma câmera "
            "que retorna na Colheita (Clímax) com significado dramático invertido."
        ),
        rubrica_1_a_5={
            "5": "Objeto físico 100% concreto e filmável na Cena 1 que retorna no Clímax com sentido trágico/irônico invertido.",
            "4": "Objeto físico filmável presente na Cena 1 e no Clímax, com boa conexão.",
            "3": "Objeto físico citado, mas sem inversão clara de significado no Clímax.",
            "2": "Conceito abstrato ou emocional não filmável (ex: 'a mentira', 'a desconfiança').",
            "1": "Ausência de Plant & Payoff.",
        },
        passo_auditoria="Verifique se o objeto semeado pode ser focado fisicamente por uma lente de câmera e se muda de sentido no clímax.",
        config_autorater=config_autorater,
    )

    m_polaridade = criar_autorater_pointwise_pt(
        nome_metrica="pointwise_inversao_polaridade",
        nome_criterio="Inversão Real de Polaridade (+ / -) Cena a Cena",
        descricao_criterio=(
            "Cada uma das 5 a 8 cenas da escaleta deve começar em um polo emocional ((+) ou (-)) "
            "e terminar no polo OPOSTO ((-) ou (+)). Cenas que mantêm o mesmo sinal são cenas planas (erro)."
        ),
        rubrica_1_a_5={
            "5": "100% das cenas invertem de verdade o sinal emocional ((+) -> (-) ou (-) -> (+)) com justificativa clara.",
            "4": "Quase todas as cenas invertem o sinal, com apenas 1 transição ambígua.",
            "3": "Pelo menos 2 cenas mantêm o mesmo polo (ex: (-) para (-)) ou apenas intensificam a mesma emoção.",
            "2": "Várias cenas planas sem inversão real de polaridade (Risco Subprime).",
            "1": "Não indica mudanças de polaridade nas cenas.",
        },
        passo_auditoria="Inspecione cena por cena se o polo inicial (+) ou (-) realmente se inverte no final da cena.",
        config_autorater=config_autorater,
    )

    todas_as_metricas = [
        metrica_default_instruction,
        metrica_default_coherence,
        metrica_codigo_estrutural,
        m_sorkin,
        m_mckee,
        m_wilder,
        m_polaridade,
    ]

    eval_dataset = pd.DataFrame(
        [
            {
                "modelo": m,
                "prompt": caso_pedro["prompt"],
                "response": resp,
            }
            for m, resp in zip(modelos, respostas)
        ]
    )

    print("\n" + "=" * 100)
    print(
        "☁️ PASSO 2: Executando `EvalTask.evaluate()` no Vertex AI Gen AI Evaluation Service\n"
        "   (2 Métricas Default GCP + 1 Métrica Código Python + 4 Autoraters Decompostos = 7 Métricas Pointwise)"
    )
    print("=" * 100)

    eval_result = EvalTask(
        dataset=eval_dataset,
        metrics=todas_as_metricas,
        autorater_config=config_autorater,
    ).evaluate()

    print("\n" + "=" * 100)
    print("📊 RESUMO DE MÉTRICAS AGREGADAS (`eval_result.summary_metrics`):")
    print("=" * 100)
    print(json.dumps(eval_result.summary_metrics, indent=2, ensure_ascii=False))

    nomes_colunas_score = [
        ("Default: Instruction Following", "default_instruction_following/score"),
        ("Default: Coherence", "default_coherence/score"),
        ("Código: Estrutura (Regex)", "auditoria_estrutural_codigo/score"),
        ("Critério 1: Motor Sorkin", "pointwise_motor_sorkin/score"),
        ("Critério 2: Subtexto McKee", "pointwise_subtexto_mckee/score"),
        ("Critério 3: Objeto Wilder", "pointwise_objeto_wilder/score"),
        ("Critério 4: Polaridade (+/-)", "pointwise_inversao_polaridade/score"),
    ]

    print("\n" + "=" * 100)
    print(
        "🏦 RELATÓRIO 'MODO MICHAEL BURRY' (MÉDIA CDO vs. NOTA MÍNIMA SUBPRIME — EM PORTUGUÊS):"
    )
    print("=" * 100)

    for _, fila in eval_result.metrics_table.iterrows():
        notas_modelo = []
        print("\n" + "━" * 100)
        print(f"🎬 MODELO AUDITADO: {fila['modelo']}")
        print("━" * 100)
        for rotulo, col_score in nomes_colunas_score:
            prefixo = col_score.split("/")[0]
            val = float(fila.get(col_score, 0.0) or 0.0)
            notas_modelo.append(val)
            exp = fila.get(f"{prefixo}/explanation", "")
            icone = "✅" if val >= 4.0 else ("⚠️" if val >= 3.0 else "🚨")
            print(f"   {icone} {rotulo:<30}: {val:.1f} / 5.0")
            print(f"      ↳ Explicação: {exp}")

        media_cdo = sum(notas_modelo) / len(notas_modelo)
        minimo_burry = min(notas_modelo)
        aprovado_burry = minimo_burry >= 4.0

        print("-" * 100)
        print(
            f"   📈 Média Aparente (Estilo Pacote CDO)        : {media_cdo:.2f} / 5.0 "
            f"({'Parece Bom (AAA Aparente)' if media_cdo >= 3.8 else 'Média Baixa'})"
        )
        print(
            f"   🔍 Nota Mínima Real (Gate Michael Burry)     : {minimo_burry:.1f} / 5.0  -->  "
            f"{'🏆 APROVADO PARA PRODUÇÃO (Zero Subprime)' if aprovado_burry else '🚨 BLOQUEADO: Ativo Tóxico Subprime Detectado (Nota < 4.0 em um critério)!'}"
        )

    # Salvar resultados automaticamente em artifacts/eval_results/
    from pathlib import Path

    pasta_resultados = Path("artifacts/eval_results")
    pasta_resultados.mkdir(parents=True, exist_ok=True)
    caminho_csv = pasta_resultados / "pointwise_michael_burry_results.csv"
    caminho_json = pasta_resultados / "pointwise_michael_burry_summary.json"
    eval_result.metrics_table.to_csv(caminho_csv, index=False, encoding="utf-8")
    caminho_json.write_text(
        json.dumps(
            {
                "summary_metrics": eval_result.summary_metrics,
                "rows": eval_result.metrics_table.to_dict(orient="records"),
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print("\n" + "=" * 100)
    print(f"💾 Resultados salvos em:\n   • CSV  : {caminho_csv}\n   • JSON : {caminho_json}")
    print("=" * 100)


if __name__ == "__main__":
    asyncio.run(main())
