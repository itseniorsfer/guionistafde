"""Exemplo Prático Módulo 8 (Slides 18-26 & 54): Avaliação Pairwise (Side-by-Side / SxS)
usando OFICIALMENTE o **Vertex AI Gen AI Evaluation Service** (`vertexai.preview.evaluation`:
`EvalTask`, `PairwiseMetric`, `PairwiseMetricPromptTemplate` e `AutoraterConfig`) do Google Cloud.

Executa **3 Testes** comparando **Gemini 2.5 (`gemini-2.5-pro` e `gemini-2.5-flash`) contra `gemini-3.7-flash`**
no sub-agente `arquitecto_dramatico` e gera TANTO os roteiros quanto a explicação do Juiz **100% em PORTUGUÊS**:
- Teste 1: "Pedro e o Lobo" (O pastorzinho mentiroso)
- Teste 2: "A Cigarra e a Formiga" (Crise e falta de prevenção)
- Teste 3: "A Roupa Nova do Imperador" (Mentira coletiva diante do poder)
"""

import asyncio
import json
import os
import warnings

warnings.filterwarnings("ignore")

import pandas as pd
import vertexai
from dotenv import load_dotenv
from google.adk.agents.llm_agent import LlmAgent
from google.adk.runners import InMemoryRunner
from google.genai import types
from vertexai.preview.evaluation import (
    AutoraterConfig,
    EvalTask,
    PairwiseMetric,
    PairwiseMetricPromptTemplate,
)

load_dotenv()
PROJECT_ID = os.environ.get("GOOGLE_CLOUD_PROJECT", "seu-projeto-gcp")
EVAL_LOCATION = os.environ.get("EVAL_LOCATION", "us-central1")

os.environ.setdefault("GOOGLE_GENAI_USE_VERTEXAI", "true")
os.environ.setdefault("GOOGLE_CLOUD_PROJECT", PROJECT_ID)
os.environ.setdefault("GOOGLE_CLOUD_LOCATION", "global")

from app.agent import arquitecto_dramatico  # noqa: E402

MODELO_2_5_PRO = "gemini-2.5-pro"
MODELO_2_5_FLASH = "gemini-2.5-flash"
MODELO_3_7_FLASH = "gemini-3.7-flash"

CASOS_DE_TESTE = [
    {
        "test_id": "Teste 1: Pedro e o Lobo",
        "prompt": (
            "Projete a arquitetura dramática (responda INTEIRAMENTE EM PORTUGUÊS) para um curta-metragem "
            "de no máximo 10 páginas baseado na fábula 'Pedro e o Lobo' (o pastorzinho mentiroso), "
            "aplicando rigorosamente as regras de Sorkin, McKee e Billy Wilder."
        ),
    },
    {
        "test_id": "Teste 2: A Cigarra e a Formiga",
        "prompt": (
            "Projete a arquitetura dramática (responda INTEIRAMENTE EM PORTUGUÊS) para um curta-metragem "
            "de no máximo 10 páginas baseado na fábula 'A Cigarra e a Formiga' (alguém que ignorou os avisos "
            "pede abrigo quando a crise explode), aplicando as regras de Sorkin, McKee e Billy Wilder."
        ),
    },
    {
        "test_id": "Teste 3: A Roupa Nova do Imperador",
        "prompt": (
            "Projete a arquitetura dramática (responda INTEIRAMENTE EM PORTUGUÊS) para um curta-metragem "
            "de no máximo 10 páginas baseado em 'A Roupa Nova do Imperador' (todos em uma organização fingem "
            "ver um sucesso inexistente por medo do líder, exceto uma pessoa), aplicando as regras de Sorkin, McKee e Billy Wilder."
        ),
    },
]


SEMAFORO_CONCORRENCIA = asyncio.Semaphore(2)


async def gerar_escaleta_com_modelo(nome_modelo: str, prompt_usuario: str) -> str:
    """Clona `arquitecto_dramatico` com o modelo indicado e gera a escaleta ao vivo em português (com controle de QPS e retry 429)."""
    instrucao_pt = (
        arquitecto_dramatico.instruction
        + "\n\nIMPORTANTE: Escreva TODA a sua resposta (Logline, Motor Sorkin, Subtexto McKee, "
        "Plant & Payoff de Wilder e Escaleta de Cenas) em PORTUGUÊS DO BRASIL."
    )
    async with SEMAFORO_CONCORRENCIA:
        for tentativa in range(4):
            try:
                agente_variante = LlmAgent(
                    name=f"arquitecto_{nome_modelo.replace('-', '_').replace('.', '_')}",
                    model=nome_modelo,
                    description=arquitecto_dramatico.description,
                    instruction=instrucao_pt,
                    output_key="escaleta_dramatica",
                )
                runner = InMemoryRunner(
                    agent=agente_variante, app_name="eval_genai_service_pt"
                )
                session = await runner.session_service.create_session(
                    app_name="eval_genai_service_pt", user_id="aluno_mod8"
                )
                texto_final = ""
                async for event in runner.run_async(
                    user_id="aluno_mod8",
                    session_id=session.id,
                    new_message=types.Content(
                        role="user", parts=[types.Part.from_text(text=prompt_usuario)]
                    ),
                ):
                    if (
                        event.is_final_response()
                        and event.content
                        and event.content.parts
                    ):
                        texto_final = "\n".join(
                            p.text
                            for p in event.content.parts
                            if getattr(p, "text", None)
                        )
                return texto_final
            except Exception as e:
                if "429" in str(e) and tentativa < 3:
                    await asyncio.sleep(4 * (tentativa + 1))
                    continue
                raise
    return ""


async def main() -> None:
    # 1. Inicializar Vertex AI SDK para o Gen AI Evaluation Service
    vertexai.init(project=PROJECT_ID, location=EVAL_LOCATION)

    print("=" * 95)
    print(
        "🎬 PASSO 1: Gerando as escaletas dos 3 TESTES em paralelo (Saída em PORTUGUÊS):\n"
        f"   - Modelo 2.5 Pro   : {MODELO_2_5_PRO}\n"
        f"   - Modelo 2.5 Flash : {MODELO_2_5_FLASH}\n"
        f"   - Modelo 3.7 Flash : {MODELO_3_7_FLASH}"
    )
    print("=" * 95)

    tarefas = []
    for caso in CASOS_DE_TESTE:
        tarefas.append(gerar_escaleta_com_modelo(MODELO_2_5_PRO, caso["prompt"]))
        tarefas.append(gerar_escaleta_com_modelo(MODELO_2_5_FLASH, caso["prompt"]))
        tarefas.append(gerar_escaleta_com_modelo(MODELO_3_7_FLASH, caso["prompt"]))

    respostas = await asyncio.gather(*tarefas)

    # Mostrar amostra em português do Teste 1 ("Pedro e o Lobo")
    print(f"\n--- 🏛️ AMOSTRA TESTE 1 ({MODELO_2_5_PRO}) [Primeiros 450 caracteres] ---")
    print(respostas[0][:450] + "\n...")
    print(f"\n--- 🚀 AMOSTRA TESTE 1 ({MODELO_3_7_FLASH}) [Primeiros 450 caracteres] ---")
    print(respostas[2][:450] + "\n...")

    # Organizar respostas por teste
    linhas_pro_vs_37 = []
    linhas_25flash_vs_37 = []
    for i, caso in enumerate(CASOS_DE_TESTE):
        resp_25_pro = respostas[i * 3]
        resp_25_flash = respostas[i * 3 + 1]
        resp_37_flash = respostas[i * 3 + 2]

        linhas_pro_vs_37.append(
            {
                "test_id": caso["test_id"],
                "baseline_model": MODELO_2_5_PRO,
                "candidate_model": MODELO_3_7_FLASH,
                "prompt": caso["prompt"],
                "baseline_model_response": resp_25_pro,
                "response": resp_37_flash,
            }
        )
        linhas_25flash_vs_37.append(
            {
                "test_id": caso["test_id"],
                "baseline_model": MODELO_2_5_FLASH,
                "candidate_model": MODELO_3_7_FLASH,
                "prompt": caso["prompt"],
                "baseline_model_response": resp_25_flash,
                "response": resp_37_flash,
            }
        )

    # 2. Definir a métrica Pairwise no Vertex AI Gen AI Evaluation Service (100% em Português)
    criterios_dramaticos_pt = {
        "Motor Sorkin (Intenção vs. Obstáculo)": (
            "O protagonista tem um objetivo urgente e imediato nos próximos 10 minutos "
            "que colide contra um obstáculo formidável e ativo."
        ),
        "Subtexto McKee (Proibido On-The-Nose)": (
            "Existe uma lacuna clara entre o que os personagens dizem na superfície e "
            "o que ocultam de verdade; é proibido verbalizar explicitamente a própria emoção."
        ),
        "Plant & Payoff de Billy Wilder (Objeto Físico Filmável)": (
            "Define um objeto físico ou gesto visual 100% filmável por uma câmera na Cena 1 "
            "que reaparece no Clímax com significado invertido (não aceita conceitos abstratos)."
        ),
        "Escaleta e Mudanças de Polaridade (+ / -)": (
            "Apresenta de 5 a 8 cenas com cabeçalhos INT./EXT. onde cada cena inverte "
            "realmente o sinal da polaridade emocional ((+) para (-) ou (-) para (+)), sem cenas planas."
        ),
    }

    template_pairwise_pt = PairwiseMetricPromptTemplate(
        criteria=criterios_dramaticos_pt,
        rating_rubric={
            "BASELINE": "O Modelo Baseline cumpre muito melhor a arquitetura dramática do que o Candidate.",
            "CANDIDATE": "O Modelo Candidate cumpre muito melhor a arquitetura dramática do que o Baseline.",
            "TIE": "Ambos os modelos possuem qualidade dramática equivalente.",
        },
        evaluation_steps={
            "Passo 1": "Compare o Logline, o Motor Sorkin (urgência em 10 min) e o Subtexto de McKee.",
            "Passo 2": "Verifique se o Plant & Payoff de Billy Wilder é um objeto físico 100% filmável.",
            "Passo 3": "Confira cena por cena quem cumpre melhor a inversão real dos sinais (+) e (-). Escreva a explicação SEMPRE EM PORTUGUÊS SIMPLES E CLARO.",
        },
        metric_definition=(
            "Avalia qual das duas propostas de arquitetura dramática cumpre melhor os princípios "
            "de Sorkin, McKee e Billy Wilder. Escreva SEMPRE a explicação final (explanation) em PORTUGUÊS."
        ),
        input_variables=["prompt"],
    )

    config_autorater = AutoraterConfig(
        autorater_model=(
            f"projects/{PROJECT_ID}/locations/{EVAL_LOCATION}"
            "/publishers/google/models/gemini-2.5-flash"
        ),
        flip_enabled=True,
        sampling_count=2,
    )

    metrica_pairwise_dramatica = PairwiseMetric(
        metric="qualidade_arquitetura_dramatica_pairwise",
        metric_prompt_template=template_pairwise_pt,
        system_instruction=(
            "Você é um juiz especialista em dramaturgia e roteiro cinematográfico. "
            "Escreva SEMPRE o campo explanation INTEIRAMENTE EM PORTUGUÊS DO BRASIL, de forma simples, "
            "direta e didática (em 2 ou 3 frases fáceis de entender pelos alunos), explicando por que a proposta venceu. "
            "IMPORTANTE: Como o serviço usa flip_enabled=True, NÃO use os rótulos 'Modelo A' nem 'Modelo B' "
            "na sua explicação; cite diretamente o título ou elemento concreto da história vencedora "
            "(ex: o objeto de Wilder, a urgência de Sorkin ou a inversão de polaridade)."
        ),
        autorater_config=config_autorater,
    )

    # 3. Executar Torneio 1: gemini-2.5-pro (Baseline) vs gemini-3.7-flash (Candidate) [3 Testes]
    print("\n" + "=" * 95)
    print(f"☁️ TORNEIO A (3 TESTES): {MODELO_2_5_PRO} (Baseline) vs {MODELO_3_7_FLASH} (Candidate)")
    print("=" * 95)
    eval_result_pro = EvalTask(
        dataset=pd.DataFrame(linhas_pro_vs_37),
        metrics=[metrica_pairwise_dramatica],
        autorater_config=config_autorater,
    ).evaluate()

    # 4. Executar Torneio 2: gemini-2.5-flash (Baseline) vs gemini-3.7-flash (Candidate) [3 Testes]
    print("\n" + "=" * 95)
    print(f"☁️ TORNEIO B (3 TESTES): {MODELO_2_5_FLASH} (Baseline) vs {MODELO_3_7_FLASH} (Candidate)")
    print("=" * 95)
    eval_result_flash = EvalTask(
        dataset=pd.DataFrame(linhas_25flash_vs_37),
        metrics=[metrica_pairwise_dramatica],
        autorater_config=config_autorater,
    ).evaluate()

    def imprimir_resultados_em_portugues(titulo: str, eval_res) -> None:
        print("\n" + "=" * 95)
        print(f"🏆 {titulo}")
        print("=" * 95)
        print("📊 Métricas Agregadas (Win Rate no Vertex AI Gen AI Evaluation Service):")
        print(json.dumps(eval_res.summary_metrics, indent=2, ensure_ascii=False))
        print("\n🔍 Detalhe dos 3 Testes e Explicação Simples do Juiz (em Português):")
        for _, fila in eval_res.metrics_table.iterrows():
            choice = fila.get("qualidade_arquitetura_dramatica_pairwise/pairwise_choice")
            vencedor = (
                fila["baseline_model"]
                if choice == "BASELINE"
                else (
                    fila["candidate_model"]
                    if choice == "CANDIDATE"
                    else "EMPATE (TIE)"
                )
            )
            explicacao = fila.get("qualidade_arquitetura_dramatica_pairwise/explanation")
            print("-" * 95)
            print(f"📌 {fila['test_id']}")
            print(f"   • Duelo            : {fila['baseline_model']} (Baseline) vs {fila['candidate_model']} (Candidate)")
            print(f"   • Veredito Vertex  : {choice}  -->  🥇 VENCEDOR: {vencedor}")
            print(f"   • Por que venceu?  : {explicacao}")

    imprimir_resultados_em_portugues(
        f"RESULTADOS TORNEIO A: {MODELO_2_5_PRO} vs {MODELO_3_7_FLASH} (3 TESTES)",
        eval_result_pro,
    )
    imprimir_resultados_em_portugues(
        f"RESULTADOS TORNEIO B: {MODELO_2_5_FLASH} vs {MODELO_3_7_FLASH} (3 TESTES)",
        eval_result_flash,
    )

    # Salvar resultados automaticamente em artifacts/eval_results/
    from pathlib import Path

    pasta_resultados = Path("artifacts/eval_results")
    pasta_resultados.mkdir(parents=True, exist_ok=True)
    caminho_pro_csv = pasta_resultados / "pairwise_25pro_vs_37flash_results.csv"
    caminho_flash_csv = pasta_resultados / "pairwise_25flash_vs_37flash_results.csv"
    caminho_json = pasta_resultados / "pairwise_torneio_summary.json"
    eval_result_pro.metrics_table.to_csv(caminho_pro_csv, index=False, encoding="utf-8")
    eval_result_flash.metrics_table.to_csv(
        caminho_flash_csv, index=False, encoding="utf-8"
    )
    caminho_json.write_text(
        json.dumps(
            {
                "torneio_a_25pro_vs_37flash": {
                    "summary_metrics": eval_result_pro.summary_metrics,
                    "rows": eval_result_pro.metrics_table.to_dict(orient="records"),
                },
                "torneio_b_25flash_vs_37flash": {
                    "summary_metrics": eval_result_flash.summary_metrics,
                    "rows": eval_result_flash.metrics_table.to_dict(orient="records"),
                },
            },
            indent=2,
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )
    print("\n" + "=" * 95)
    print(
        f"💾 Resultados salvos em:\n"
        f"   • CSV Torneio A : {caminho_pro_csv}\n"
        f"   • CSV Torneio B : {caminho_flash_csv}\n"
        f"   • JSON Completo : {caminho_json}"
    )
    print("=" * 95)


if __name__ == "__main__":
    asyncio.run(main())
