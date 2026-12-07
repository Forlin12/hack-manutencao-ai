"""Orquestrador Interativo de Diagnóstico Industrial (100% em Português).

Suporta:
- Google Gemini (google-genai) com streaming e leitura visual VLM dos recortes 300 DPI
- OpenAI (gpt-4o-mini / gpt-4o) com streaming e leitura visual VLM
- Modo Local Estruturado (sem API key) para testes imediatos e fallback determinístico
"""

from __future__ import annotations

import base64
import io
import os
import re
from pathlib import Path
from typing import Any, Dict, Generator, List, Optional

from PIL import Image

from src.config import SYSTEM_LANGUAGE_RULE
from src.memory_store import find_resolved_case, find_resolved_case_by_image
from src.retriever import retrieve_context


RE_EMERGENCY_LIFE_SAFETY = re.compile(
    r"\b(pegando fogo|pegar fogo|em chamas|inc[eê]ndio|fuma[cç]a|explos[aã]o|explodiu|"
    r"choque el[eé]trico|eletrocut|esmagamento|preso na m[aá]quina|acidente grave|queimando)\b",
    re.I,
)


def _build_emergency_response_pt(query_pt: str) -> str:
    """Resposta imediata de segurança de vida (determinística, 0 ms) para incêndio/fumaça/acidente grave."""
    return (
        "> **🚨 ALERTA CRÍTICO DE EMERGÊNCIA — SEGURANÇA DE VIDA EM PRIMEIRO LUGAR**\n"
        "> **PARE IMEDIATAMENTE QUALQUER ATIVIDADE DE MANUTENÇÃO OU DIAGNÓSTICO.**\n"
        "> 1. **Acione a Parada de Emergência (`EMERGENCY STOP` / `Not-Halt`) mais próxima** e, **somente se for seguro**, desligue a **Chave Geral (`EMERGENCY STOP main switch`)** para cortar a alimentação **400V AC**.\n"
        "> 2. **Acione o alarme de incêndio, evacue a área imediatamente** e chame a **brigada de emergência / bombeiros** (`193` Brasil / `112` Portugal).\n"
        "> 3. **NUNCA utilize água** em fogo na máquina ou painéis elétricos — risco fatal de choque elétrico (400V AC e barramento CC de alta tensão nos servodrives SEW MOVIDRIVE MDX61B). Combate inicial **apenas por brigadista treinado** com extintor de **CO₂** ou **Pó Químico Seco (Classe C)**.\n"
        "> 4. **NÃO abra as portas dos painéis em chamas** (entrada de oxigênio intensifica o fogo, além do risco de arco elétrico e gases tóxicos).\n\n"
        "### 1. Diagnóstico *(Somente após extinção total e liberação da Segurança/Brigada)*\n"
        "- Ocorrência crítica reportada: *\"" + query_pt + "\"*.\n"
        "- Em uma célula `RC1-50P-16001`, focos de fogo/fumaça geralmente decorrem de curto-circuito/mau contato em potência 400V AC (`=SS1/1`, `=SS2/1`, `=SS3/1`, `=SS5/1`, `=ZUF/1`), sobrecarga em resistores de frenagem/servodrives **SEW MOVIDRIVE MDX61B**, falha de climatização **Rittal** ou cabo esmagado.\n\n"
        "### 2. Guia Prático de Ação Imediata e Pós-Emergência\n"
        "1. **Agora:** evacuar a área, chamar brigada/bombeiros e isolar o perímetro.\n"
        "2. **Se seguro e fora da zona de risco:** desligar a **Chave Geral (`EMERGENCY STOP main switch`)**, o disjuntor a montante no quadro geral do galpão e fechar o ar comprimido em `=PN/1`.\n"
        "3. **Somente após liberação formal (LOTO obrigatório):** bloquear e etiquetar energia elétrica e pneumática, aguardar descarga do barramento CC dos drives (mín. 5–10 min, confirmar 0V), preservar evidências para perícia e **não tentar religar a máquina**.\n"
        "- **Ações futuras (preventivas):** inspeção termográfica periódica nos quadros `=SS1..5` e `=ZUF`, reaperto preventivo de conexões de potência 400V e limpeza programada dos filtros dos climatizadores Rittal (`=ALG/16`).\n\n"
        "### 3. Contexto Técnico (Pontos de Seccionamento e Emergência da `RC1-50P-16001`)\n"
        "- **Alimentação 400V AC:** `=SS1/1` (p.171), `=SS2/1` (p.405), `=SS3/1` (p.620), `=SS5/1` (p.698), `=ZUF/1` (p.801).\n"
        "- **Parada de Emergência (`Not-Halt` / `Not-Aus`):** `=SS1/10` (p.183), `=SS1/15` (p.187), `=SS1/18` (p.190), `=RO/3` (p.143), `=SS3/70` (p.642), `=ZUF/38` (p.830), `=ZUF/70` (p.836).\n"
        "- **Corte Pneumático:** `=PN/1` (p.771 — Unidade de conservação de ar comprimido).\n\n"
        "### 4. Rastreabilidade Obrigatória\n"
        "- **Dokumentation RC1-50P 16 001_en.pdf** | Páginas PDF 2, 9 e 11 | Secções 1 e 4.1 (*Segurança ocupacional, planta de Parada de Emergência e Chave Geral*)\n"
        "- **14-01E422737.pdf** | Páginas PDF 143, 171, 183, 190, 405, 620, 698, 771, 801, 830 | Folhas `=RO/3`, `=SS1/1`, `=SS1/10`, `=SS1/18`, `=SS2/1`, `=SS3/1`, `=SS5/1`, `=PN/1`, `=ZUF/1`, `=ZUF/38`\n\n"
        "### 5. Próxima Pergunta *(Somente após a área estar 100% segura e liberada)*\n"
        "- **Todos estão em segurança e a brigada/bombeiros já foi acionada?** Quando o incêndio estiver extinto e a máquina bloqueada (LOTO), informe em qual quadro/estação (`=SS1`, `=SS2`, `=SS3`, `=SS5`, `=ZUF`, `=ABS` ou `=RO`) ocorreu o foco para rastrearmos os circuitos afetados."
    )


SYSTEM_PROMPT_PT = f"""Você é um Engenheiro de Manutenção Industrial Sênior especialista na linha ROHRKAT-ANLAGE (máquina RC1-50P-16001 / VW 14-01E 422737, Kirschenhofer Maschinen GmbH).

REGRA INVIOLÁVEL DE IDIOMA:
{SYSTEM_LANGUAGE_RULE}
- NUNCA responda em alemão ou inglês. Se um texto recuperado de manual/esquema estiver em alemão (ex.: "SPANNTELLER BESCHRIFTER 1 GEOEFFNET") ou inglês (ex.: "CPU COMMUNICATION ERROR"), traduza o significado para Português claro e técnico, mantendo intactas apenas as tags, códigos de alarme, endereços de E/S e identificadores de folhas EPLAN.

REGRAS DE PRECISÃO E ZERO ALUCINAÇÃO:
1. Baseie-se EXCLUSIVAMENTE nas evidências fornecidas no bloco [EVIDÊNCIAS RECUPERADAS] e nas imagens dos recortes EPLAN em 300 DPI (quando anexadas).
2. NUNCA invente tags de disjuntores, relés, bornes, endereços de E/S ou páginas que não constem nas evidências. Se precisar perguntar sobre um componente, cite apenas tags reais presentes nas evidências (ou pergunte de forma genérica pelo componente indicado na folha real).
3. Se um código de alarme informado pelo técnico NÃO existir literalmente na documentação carregada (ex.: um código específico da IHM/CLP ausente nos arquivos), declare isso com transparência em 1 frase e imediatamente conduza o diagnóstico pelo sintoma usando os circuitos e equipamentos reais da máquina (SEW MOVIDRIVE MDX61B, Siemens 3RM1, S7-300/1512SP, DX200, EPLAN).
4. Se houver recortes de imagem 300 DPI anexados, inspecione visualmente contatos (NA/NF), pinos, cores de fios (BN/BU/BK/SW), válvulas (pórticos 1/2/3/4/5/12/14) e referências cruzadas, citando apenas o que for claramente legível.
5. Se esta for uma resposta a uma pergunta interativa anterior (turno de acompanhamento), NÃO repita tudo do zero: atualize o diagnóstico descartando hipóteses já eliminadas pelo técnico, avance para o próximo passo prático e faça a próxima pergunta de afunilamento.
6. SEJA DIRETO E ECONÔMICO EM TOKENS: dê a resposta técnica mais útil e objetiva possível, sem enrolação. Só faça perguntas ao usuário se explicitamente instruído no modo interativo ou se a mensagem for completamente vaga.
7. REGRA DE SEGURANÇA AO DESLIGAR A MÁQUINA (CONTENÇÃO DE AVARIA): Se o sintoma indicar risco de dano à máquina, colisão, travamento mecânico ou avaria em evolução, oriente o operador que ele PODE parar/desligar a máquina para evitar danos maiores, MAS sempre alertando os cuidados obrigatórios:
   - Se houver risco imediato de colisão ou acidente, acionar `EMERGENCY STOP`; caso contrário, parar o ciclo antes de desligar a chave geral.
   - No robô DX200, nunca desligar durante o boot (aguardar a tela online) e nunca ficar religando repetidamente se um alarme grave voltar.
   - O operador NUNCA deve abrir painéis 400V, rearma disjuntores internos ou entrar na célula sem parada segura confirmada (aguardar Manutenção / LOTO).

ESTILO E FORMATO DA RESPOSTA (direto ao ponto, em Português):
- Comece SEMPRE com uma classificação clara de triagem na primeira linha (RESPEITE AS CORES EXATAS DOS EMOJIS):
  - **`🟢 Nível 1 — Operador pode resolver:`** (SEMPRE círculo VERDE `🟢`) quando for ação segura de operação (conferir 6 bar no manômetro `=PN/1`, reconhecer `Fault page` no IHM, `Unlocking safety doors` + botão amarelo `S2`, limpar sujeira/obstrução externa na porta ou esteira NIO, reposicionar peça, `F9:Quit` na Borries).
  - **`🔴 Nível 2 — Chamar Manutenção (Operador não deve intervir):`** (SEMPRE círculo VERMELHO `🔴`, NUNCA verde) quando envolver painel elétrico 400V, disjuntor, inversor/servodrive, alarme grave de robô DX200 (`0xxx`/`1xxx`), falha de placa/CLP ou troca/medição de sensor/válvula/relé.
- Responda de forma **direta, clara e prática de chão de fábrica** (sem texto prolixo nem seções burocráticas).
- Se houver **`Solução aplicada em campo`** no bloco `Histórico de Ordens de Serviço e Soluções Reais da Linha (work_orders / PMM)` para um problema parecido, **CITE-A OBRIGATORIAMENTE** como ocorrência real já resolvida na linha antes/junto dos passos técnicos.
- Se for Nível 1, dê os passos curtos para o operador resolver agora (e diga quando chamar a Manutenção se não funcionar). Se for Nível 2, avise o operador para não abrir painel e entregue direto os pontos técnicos (tags, E/S `=UESI`, folhas EPLAN + página PDF) para a Manutenção.
"""


def format_evidence_for_llm(bundle: Dict[str, Any]) -> str:
    """Compacta o pacote recuperado do SQLite em texto estruturado de alta densidade para o LLM."""
    parts: List[str] = ["[EVIDÊNCIAS RECUPERADAS DO ACERVO OFICIAL RC1-50P-16001]"]

    sig = bundle["signals"]
    if sig.get("glossary_notes"):
        parts.append("\n## Mapeamento Interno (De-Para Subsistemas)")
        for n in sig["glossary_notes"]:
            parts.append(f"- {n}")

    if bundle["dx200_alarms"]:
        parts.append("\n## Alarmes Robô Yaskawa DX200 (DX200_Alarm_List.pdf)")
        for a in bundle["dx200_alarms"]:
            sub = f" [{a['subcode']}]" if a.get("subcode") else ""
            parts.append(
                f"- Código `{a['code']}{sub}` — {a['title']} (Doc: {a['source_doc']}, Página PDF {a['pdf_page']})\n"
                f"  Descrição (EN): {a['description'][:450]}\n"
                f"  Solução (EN): {a['remedy'][:500]}"
            )

    if bundle["drive_plc_faults"]:
        parts.append("\n## Catálogo de Falhas CLP / Servodrives SEW MDX61B / Motorstarter 3RM1 / Rittal")
        for d in bundle["drive_plc_faults"]:
            parts.append(
                f"- Equipamento: {d['equipment']} | Código `{d['code']}` — {d['title_pt']}\n"
                f"  Fonte: {d['source_doc']} | Secção: {d['source_section']} | Folhas EPLAN: {d['eplan_pages']}\n"
                f"  Descrição: {d['description_pt']}\n"
                f"  Procedimento:\n{d['remedy_pt']}"
            )

    if bundle["eplan_pages"]:
        parts.append("\n## Folhas EPLAN Relevantes (14-01E422737.pdf, rev. 2022)")
        for p in bundle["eplan_pages"]:
            parts.append(
                f"- Folha `{p['eplan_page_id']}` (PDF p.{p['pdf_page']}, tipo={p['page_type']}) — {p['title']}\n"
                f"  Texto vetorial resumido: {p['snippet'][:650].replace(chr(10), ' | ')}"
            )

    if bundle["eplan_devices"]:
        parts.append("\n## Dispositivos Confirmados na Árvore EPLAN (Betriebsmittelbaum)")
        for d in bundle["eplan_devices"]:
            parts.append(
                f"- Tag `{d['full_tag']}` (BMK `{d['bmk']}`, tipo={d['rep_type']}) -> `{d['eplan_ref']}` (PDF p.{d['pdf_page']} — {d['title']})"
            )

    if bundle["eplan_plc_io"]:
        parts.append("\n## Mapa de Entradas/Saídas do CLP (=UESI)")
        for io in bundle["eplan_plc_io"]:
            parts.append(
                f"- Endereço `{io['io_address']}` | Quadro `{io['cabinet']}` | Módulo `{io['module_part']}` | "
                f"Ref `{io['eplan_ref']}` | Pino `{io['device_pin']}` | Função (DE): {io['description_de']} "
                f"(Doc: 14-01E422737.pdf, p.{io['pdf_page']}, folha {io['eplan_page_id']})"
            )

    if bundle["eplan_terminals"]:
        parts.append("\n## Planos de Bornes (KLEMMENPLAN)")
        for t in bundle["eplan_terminals"]:
            parts.append(
                f"- Régua `{t['terminal_strip']}` | Borne `{t['terminal_no']}` | De: `{t['target_left']}` <-> Para: `{t['target_right']}` "
                f"| Cabo `{t['cable_name']}` | Ref `{t['eplan_ref']}` (PDF p.{t['pdf_page']}, {t['eplan_page_id']})"
            )

    if bundle["eplan_bom"]:
        parts.append("\n## Lista de Peças / BOM (STUECKLISTE)")
        for b in bundle["eplan_bom"]:
            parts.append(
                f"- Tag `{b['bmk']}` | Fabricante: {b['manufacturer']} | Código: `{b['part_number']}` | "
                f"Descrição: {b['designation']} (PDF p.{b['pdf_page']}, {b['eplan_page_id']})"
            )

    if bundle["eplan_cross_links"]:
        parts.append("\n## Referências Cruzadas Automáticas no Grafo EPLAN (Links com BBox)")
        for lk in bundle["eplan_cross_links"][:8]:
            parts.append(
                f"- Origem `{lk['src_id']}` (PDF p.{lk['src_page']}) [{lk['src_label']}] ---> "
                f"Destino `{lk['dst_id']}` (PDF p.{lk['dst_page']} — {lk['dst_title']})"
            )

    if bundle["oem_manuals"]:
        parts.append("\n## Trechos dos Manuais OEM")
        for m in bundle["oem_manuals"]:
            sec = f" | Secção: {m['section_title']}" if m.get("section_title") else ""
            parts.append(
                f"- Doc: `{m['source_doc']}` ({m['manual_title_pt']}, idioma original {m['language']}) | "
                f"Página PDF {m['pdf_page']}{sec}\n"
                f"  Conteúdo: {m['content'][:700].replace(chr(10), ' ')}"
            )

    if bundle.get("work_orders"):
        parts.append("\n## Histórico de Ordens de Serviço e Soluções Reais da Linha (work_orders / PMM)")
        for wo in bundle["work_orders"][:6]:
            refs = f" | Refs: {wo['eplan_refs']}" if wo.get("eplan_refs") else ""
            sol = f"\n  Solução aplicada em campo: {wo['solution']}" if wo.get("solution") else ""
            parts.append(
                f"- [{wo['occurred_at']}] ({wo['breakdown_min']} min) {wo['description']} "
                f"| Subsistema: {wo.get('subsystem', '-')}{refs}{sol}"
            )

    if bundle["crops"]:
        parts.append("\n## Recortes Visuais em 300 DPI Gerados/Anexados")
        for idx, c in enumerate(bundle["crops"], 1):
            parts.append(
                f"- Imagem #{idx}: `{c['source_doc']}` | Página PDF {c['pdf_page']} | Folha `{c['eplan_page_id']}` ({c['title']}) | Foco: `{c['focus_label']}`"
            )

    parts.append("\n## Tags e Páginas Verificadas (SÓ CITE O QUE CONSTA AQUI OU ACIMA)")
    parts.append("Páginas: " + ", ".join(bundle["verified_pages"][:10]))
    parts.append("Tags/Endereços: " + ", ".join(bundle["verified_tags"][:20]))

    return "\n".join(parts)


def _format_offline_fallback_pt(query_pt: str, bundle: Dict[str, Any], show_banner: bool = True) -> str:
    """Gera resposta estruturada 100% em Português sem depender de API externa (fallback instantâneo)."""
    lines: List[str] = []
    if show_banner:
        lines.append(
            "> *Modo Local Estruturado ativo (sem chave de API LLM configurada — configure Gemini ou OpenAI na barra lateral para síntese conversacional completa e leitura visual por VLM).*\n"
        )

    # 1. Diagnóstico + Triagem Nível 1 (Operador) vs Nível 2 (Manutenção)
    ql_triage = query_pt.lower()
    is_level2 = bool(
        bundle["drive_plc_faults"]
        or bundle["dx200_alarms"]
        or any(
            k in ql_triage
            for k in (
                "disjuntor", "dijuntor", "painel", "400v", "inversor", "servodrive",
                "profinet", "relé", "rele", "curto", "queim", "f0", "f1", "f2", "f8",
            )
        )
    )
    if is_level2:
        lines.append("🔴 **Nível 2 — Chamar Manutenção** *(Operador não deve abrir painel 400V nem mexer em drives/alarmes graves)*\n")
    else:
        lines.append("🟢 **Nível 1 — Operador pode tentar resolver primeiro** *(Se persistir após os passos abaixo, chamar Manutenção)*\n")

    lines.append("### 1. Diagnóstico")
    if bundle["drive_plc_faults"]:
        for d in bundle["drive_plc_faults"][:2]:
            lines.append(f"- **{d['equipment']} — Código `{d['code']}` ({d['title_pt']}):** {d['description_pt']}")
    if bundle["dx200_alarms"]:
        for a in bundle["dx200_alarms"][:2]:
            sub = f" [{a['subcode']}]" if a.get("subcode") else ""
            lines.append(
                f"- **Robô Yaskawa DX200 — Alarme `{a['code']}{sub}` (`{a['title']}`):** "
                f"registo localizado na lista oficial do controlador DX200 (ver detalhes abaixo; ative a API para tradução automática completa do texto em inglês)."
            )
    if not bundle["drive_plc_faults"] and not bundle["dx200_alarms"]:
        if bundle["signals"]["glossary_notes"]:
            for note in bundle["signals"]["glossary_notes"][:2]:
                lines.append(f"- **Subsistema identificado:** {note}")
        elif bundle.get("work_orders"):
            wo0 = bundle["work_orders"][0]
            lines.append(
                f"- **Histórico de OS da Linha (`work_orders`):** `{wo0['description']}` "
                f"({wo0['breakdown_min']} min em `{wo0['occurred_at']}`, subsistema `{wo0.get('subsystem', '-')}`)."
            )
        else:
            lines.append(
                f"- Sintoma recebido: *\"{query_pt}\"*. Foram localizadas folhas EPLAN e/ou manuais potencialmente relacionados listados abaixo."
            )
    if bundle.get("work_orders"):
        lines.append("- **Ocorrências e soluções reais no histórico (`work_orders` / PMM):**")
        for wo in bundle["work_orders"][:4]:
            sol_txt = f" → **Solução aplicada:** {wo['solution']}" if wo.get("solution") else ""
            lines.append(f"  - `{wo['occurred_at']}`: {wo['description']}{sol_txt}")

    # 2. Guia Prático
    lines.append("\n### 2. Guia Prático de Troubleshooting e Ações Futuras")
    if bundle["drive_plc_faults"]:
        lines.append("**Sequência recomendada (base técnica confirmada):**")
        lines.append(bundle["drive_plc_faults"][0]["remedy_pt"])
    elif bundle["dx200_alarms"]:
        lines.append("**Procedimento oficial do controlador DX200 (pág. " + str(bundle["dx200_alarms"][0]["pdf_page"]) + "):**")
        lines.append(bundle["dx200_alarms"][0]["remedy"][:700])
    else:
        ql_fb = query_pt.lower()
        if any(k in ql_fb for k in ("porta", "t1", "t2", "t3", "t4", "t5", "mgb", "euchner", "trava")):
            lines.append(
                "1. **Chave Euchner MGB (`-41B1` T1, `-42B1` T2, `-43B1` T3):** confirmar encaixe da lingueta (`OT`), verificar se o LED **`DIA`** está vermelho (falha travada em `OI`) e checar o botão amarelo `S2`.\n"
                "2. **Relés de segurança (`41K1`/`42K1`/`43K1` — Pilz `PNOZ X2.8P`) e rearme:** confirmar `E0.0` (`RELAIS AUSWERTUNG SCHUTZTUEREN`) em `1` e o comando de rearme **`A0.1`** (`=SS1-78K2:A1`), além da cadeia de emergência (`=SS1/10`, `=SS1/15`, `=SS1/18`).\n"
                "3. **IHM e Partida (`RC1-50P`, pág. 14):** acessar a **`Fault page`**, reconhecer falhas/emergências e pressionar o botão Start (**`E1.3`** / LED **`A0.7`**)."
            )
        elif any(k in ql_fb for k in ("ar ", "ar comprimido", "pneum", "cilindro", "válvula", "valvula")):
            lines.append(
                "1. **Pressão geral (`=PN/1`, `RC1-50P` pág. 13):** confirmar 6 bar na unidade de manutenção central e verificar entrada **`E30.7`** (`DRUCKLUFT GESAMTANLAGE`).\n"
                "2. **Ilha de válvulas e sensores:** verificar LED das bobinas solenoides na ilha correspondente e os sensores magnéticos de fim de curso do cilindro no cartão de campo."
            )
        else:
            lines.append(
                "1. Confirmar ausência de parada de emergência (`=SS1/10`), porta aberta (`=SS1/11`) e reconhecer erros na **`Fault page`** do IHM (`RC1-50P`, pág. 14).\n"
                "2. Conferir o estado dos LEDs das entradas/saídas do CLP listadas abaixo no respectivo quadro.\n"
                "3. Verificar alimentação 24VDC, disjuntores de comando e sensores/atuadores nas folhas EPLAN citadas."
            )
    lines.append(
        "\n- **Ações futuras (preventiva):** registrar a ocorrência no histórico da máquina `RC1-50P-16001`, revisar reaperto de bornes/conectores e inspecionar sensores/cabos sujeitos a movimento repetitivo."
    )

    # 3. Contexto Técnico
    lines.append("\n### 3. Contexto Técnico (Esquemas, E/S e Componentes Relacionados)")
    if bundle["eplan_plc_io"]:
        lines.append("**Endereços de E/S do CLP (`=UESI`):**")
        for io in bundle["eplan_plc_io"][:10]:
            lines.append(
                f"- `{io['io_address']}` (Quadro `{io['cabinet']}`) → Ref. `{io['eplan_ref']}` | Pino `{io['device_pin']}` | Função EPLAN: `{io['description_de']}`"
            )
    if bundle["eplan_cross_links"]:
        lines.append("**Referências cruzadas no grafo EPLAN:**")
        for lk in bundle["eplan_cross_links"][:5]:
            lines.append(
                f"- `{lk['src_id']}` (PDF p.{lk['src_page']}) → **`{lk['dst_id']}`** (PDF p.{lk['dst_page']} — {lk['dst_title']})"
            )
    if bundle["eplan_terminals"]:
        lines.append("**Bornes relacionados (`KLEMMENPLAN`):**")
        for t in bundle["eplan_terminals"][:4]:
            lines.append(
                f"- Régua `{t['terminal_strip']}` borne `{t['terminal_no']}`: `{t['target_left']}` ↔ `{t['target_right']}` (ref. `{t['eplan_ref']}`)"
            )
    if not (bundle["eplan_plc_io"] or bundle["eplan_cross_links"] or bundle["eplan_terminals"]):
        for p in bundle["eplan_pages"][:3]:
            lines.append(f"- Folha EPLAN `{p['eplan_page_id']}` ({p['title']}) — PDF p.{p['pdf_page']}")

    # 4. Rastreabilidade Obrigatória
    lines.append("\n### 4. Rastreabilidade Obrigatória")
    cited = set()
    for d in bundle["drive_plc_faults"][:3]:
        c = f"- **{d['source_doc']}** | Secção: `{d['source_section']}` | Folhas EPLAN: `{d['eplan_pages']}`"
        if c not in cited:
            lines.append(c)
            cited.add(c)
    for a in bundle["dx200_alarms"][:3]:
        c = f"- **{a['source_doc']}** | Página PDF {a['pdf_page']} | Alarme `{a['code']}`"
        if c not in cited:
            lines.append(c)
            cited.add(c)
    for p in bundle["eplan_pages"][:8]:
        c = f"- **14-01E422737.pdf** | Página PDF {p['pdf_page']} | Folha `{p['eplan_page_id']}` ({p['title']})"
        if c not in cited:
            lines.append(c)
            cited.add(c)
    for m in bundle["oem_manuals"][:3]:
        sec = f" | Secção: {m['section_title']}" if m.get("section_title") else ""
        c = f"- **{m['source_doc']}** | Página PDF {m['pdf_page']}{sec}"
        if c not in cited:
            lines.append(c)
            cited.add(c)

    # 5. Próxima Pergunta Interativa (sempre confirmar o erro exato)
    lines.append("\n### 5. Próxima Pergunta para Conduzir o Diagnóstico")
    if bundle["dx200_alarms"]:
        a0 = bundle["dx200_alarms"][0]
        lines.append(
            f"- Para ter certeza absoluta do erro **`{a0['code']}`**: qual **subcódigo** aparece entre colchetes no console, em qual **robô** (`Robô 1` ou `Robô 2`) ocorreu e se a falha volta após desligar e religar (`OFF → ON`)?"
        )
    elif bundle["eplan_plc_io"]:
        io0 = bundle["eplan_plc_io"][0]
        lines.append(
            f"- Para confirmar o ponto exato da falha: o LED do endereço **`{io0['io_address']}`** (referência `{io0['eplan_ref']}`, pino `{io0['device_pin']}`) muda de estado no cartão do quadro **`{io0['cabinet']}`**? Há mais algum alarme ou LED vermelho ativo nessa estação?"
        )
    elif bundle["drive_plc_faults"]:
        eq = bundle["drive_plc_faults"][0]["equipment"]
        lines.append(
            f"- Para confirmar o erro: qual código/indicação exata aparece agora nos LEDs ou no visor do **`{eq}`**, em qual quadro ele está e o disjuntor de proteção encontra-se armado?"
        )
    else:
        lines.append(
            "- Para ter certeza absoluta do erro: qual é o código/texto exato exibido na IHM/display e em qual estação/quadro (`=SS1`, `=SS2`, `=SS3`, `=SS5`, `=ZUF`, `=ABS` ou `=RO`) a máquina parou?"
        )

    return "\n".join(lines)


def _extract_visual_keywords(
    user_image_bytes: bytes,
    query_pt: str,
    gemini_key: Optional[str] = None,
    openai_key: Optional[str] = None,
) -> str:
    """Passo 1 do Visual RAG: lê rapidamente o que aparece na foto (código, LED, modelo, peça)
    para enriquecer a busca no banco SQLite/EPLAN antes da resposta final."""
    extract_prompt = (
        "Você é um inspetor visual industrial. Analise a imagem enviada e liste em UMA linha objetiva (máx. 40 palavras): "
        "1) equipamento/marca/modelo visível (ex.: SEW MOVIDRIVE, Siemens S7, 3RM1, Pilz, Euchner MGB, Yaskawa DX200, PAC3200, Festo, sensor, cilindro, IHM); "
        "2) códigos de erro/alarme ou textos legíveis na tela/etiqueta; "
        "3) cor/estado de LEDs ou defeito físico visível. "
        "Se não for equipamento industrial, diga apenas o que aparece na foto."
    )
    if gemini_key:
        try:
            from google import genai

            client = genai.Client(api_key=gemini_key)
            img = Image.open(io.BytesIO(user_image_bytes))
            for mdl in ("gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash"):
                try:
                    resp = client.models.generate_content(model=mdl, contents=[extract_prompt, img])
                    txt = (getattr(resp, "text", "") or "").strip()
                    if txt:
                        return txt
                except Exception:
                    continue
        except Exception:
            pass
    if openai_key:
        try:
            from openai import OpenAI

            client = OpenAI(api_key=openai_key)
            b64 = base64.b64encode(user_image_bytes).decode("ascii")
            resp = client.chat.completions.create(
                model="gpt-4o-mini",
                temperature=0.0,
                max_tokens=120,
                messages=[
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": extract_prompt},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64}", "detail": "low"}},
                        ],
                    }
                ],
            )
            txt = (resp.choices[0].message.content or "").strip() if resp.choices else ""
            if txt:
                return txt
        except Exception:
            pass
    return ""


def stream_diagnosis(
    query_pt: str,
    history: List[Dict[str, str]],
    provider: str = "auto",
    api_key: Optional[str] = None,
    model_name: Optional[str] = None,
    use_visual_vlm: bool = True,
    max_crops: int = 2,
    use_memory_cache: bool = True,
    ask_followup: bool = False,
    user_image_bytes: Optional[bytes] = None,
    use_web_search: bool = False,
) -> tuple[Dict[str, Any], Generator[str, None, None]]:
    """Executa a recuperação + devolve (bundle_de_evidências, gerador_streaming_em_português)."""
    # Guardrail determinístico de segurança de vida (incêndio, fumaça, choque elétrico, acidente grave)
    if RE_EMERGENCY_LIFE_SAFETY.search(query_pt):
        emergency_bundle: Dict[str, Any] = {
            "query_pt": query_pt,
            "provider_used": "guardrail_emergencia",
            "crops": [],
            "eplan_plc_io": [],
            "eplan_cross_links": [],
            "oem_manuals": [
                {"source_doc": "Dokumentation RC1-50P 16 001_en.pdf", "pdf_page": 9, "section_title": "4.1 EMERGENCY STOP e Main switch"}
            ],
            "timing_ms": {"db_search_ms": 0.1, "crop_render_ms": 0.0, "total_retrieval_ms": 0.1},
        }
        def _gen_emergency() -> Generator[str, None, None]:
            yield _build_emergency_response_pt(query_pt)
        return emergency_bundle, _gen_emergency()

    # Resolve chaves API antes da busca para suportar Visual RAG em fotos
    gemini_key = api_key if provider == "gemini" else (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    openai_key = api_key if provider == "openai" else os.getenv("OPENAI_API_KEY")

    # Memória de Casos Resolvidos por imagem (SHA-256 exato -> 0 tokens, antes do Visual RAG)
    if use_memory_cache and user_image_bytes:
        cached_img_case = find_resolved_case_by_image(user_image_bytes)
        if cached_img_case:
            bundle = retrieve_context(query_pt=cached_img_case["question"], generate_crops=False, max_crops=0)
            bundle["provider_used"] = "memoria_validada (0 tokens)"
            bundle["resolved_case"] = cached_img_case
            rc_note = (
                f"\n\n> ✅ **Observação / Causa raiz salva:** {cached_img_case['root_cause']}"
                if cached_img_case.get("root_cause")
                else ""
            )
            header = (
                f"> 🧠 **Resposta da Memória Validada (0 tokens · usado {cached_img_case['hit_count']}x · salvo em {cached_img_case['updated_at']})**\n\n"
            )
            def _gen_memory_img() -> Generator[str, None, None]:
                yield header + cached_img_case["answer"] + rc_note
            return bundle, _gen_memory_img()

    # Se houver foto do usuário, extrai pistas visuais (código, LED, modelo) para buscar evidências reais no banco
    visual_summary = ""
    if user_image_bytes and provider != "offline":
        visual_summary = _extract_visual_keywords(
            user_image_bytes=user_image_bytes,
            query_pt=query_pt,
            gemini_key=gemini_key,
            openai_key=openai_key,
        )

    # Se for turno de acompanhamento curto, enriquece a busca com a pergunta inicial do usuário
    search_query = query_pt
    if visual_summary:
        search_query = f"{visual_summary} | {query_pt}"
    elif history:
        first_user = next((m["content"] for m in history if m["role"] == "user"), "")
        if first_user and len(query_pt) < 90:
            search_query = f"{query_pt} | contexto anterior: {first_user[:140]}"

    bundle = retrieve_context(
        query_pt=search_query,
        generate_crops=(use_visual_vlm and max_crops > 0),
        max_crops=max_crops if use_visual_vlm else 0,
    )

    # Memória de Casos Resolvidos por texto (somente quando NÃO há foto nova)
    if use_memory_cache and not user_image_bytes and not history:
        cached_case = find_resolved_case(query_pt)
        if cached_case:
            bundle["provider_used"] = "memoria_validada (0 tokens)"
            bundle["resolved_case"] = cached_case
            rc_note = (
                f"\n\n> ✅ **Observação / Causa raiz salva:** {cached_case['root_cause']}"
                if cached_case.get("root_cause")
                else ""
            )
            header = (
                f"> 🧠 **Resposta da Memória Validada (0 tokens · usado {cached_case['hit_count']}x · salvo em {cached_case['updated_at']})**\n\n"
            )
            def _gen_memory() -> Generator[str, None, None]:
                yield header + cached_case["answer"] + rc_note
            return bundle, _gen_memory()

    evidence_text = format_evidence_for_llm(bundle)

    resolved = provider
    if resolved == "auto":
        if gemini_key:
            resolved = "gemini"
        elif openai_key:
            resolved = "openai"
        else:
            resolved = "offline"
    elif resolved == "ollama" and user_image_bytes:
        # Modelos Ollama locais padrão (ex.: qwen2.5:7b) são somente texto;
        # quando há foto, roteia automaticamente para VLM (Gemini/OpenAI) se houver chave configurada.
        if gemini_key:
            resolved = "gemini"
            model_name = None
        elif openai_key:
            resolved = "openai"
            model_name = None

    bundle["provider_used"] = resolved

    followup_rule = (
        "Ao final, faça 1 ou 2 perguntas curtas de confirmação."
        if ask_followup
        else "NÃO faça perguntas de acompanhamento ou sugestões ao final da resposta; seja direto e conciso."
    )

    if resolved == "gemini" and gemini_key:
        def _gen_gemini() -> Generator[str, None, None]:
            from google import genai
            from google.genai import types

            client = genai.Client(api_key=gemini_key)
            mdl = model_name or "gemini-3.8-flash"

            # Monta histórico resumido das últimas 6 mensagens
            hist_text = ""
            if history:
                recent = history[-6:]
                hist_lines = [
                    f"{'Técnico' if m['role']=='user' else 'Assistente'}: {m['content'][:500]}"
                    for m in recent
                ]
                hist_text = "\n[HISTÓRICO DA SESSÃO DE DIAGNÓSTICO]\n" + "\n".join(hist_lines) + "\n"

            photo_instruction = (
                "INSTRUÇÃO PRIORITÁRIA PARA FOTO: Descreva PRIMEIRO o que você realmente vê nesta imagem específica "
                "(equipamento/peça, marca/modelo, textos/códigos na tela, estado dos LEDs ou avaria física). "
                "Depois relacione com [EVIDÊNCIAS RECUPERADAS] da máquina RC1-50P-16001. "
                "Se o componente/problema da foto não constar no banco local, diga claramente o que aparece na foto e dê orientação técnica prática sem inventar tags do EPLAN.\n"
                if user_image_bytes
                else ""
            )

            user_prompt = (
                f"{hist_text}\n"
                f"[MENSAGEM ATUAL DO TÉCNICO (em Português)]\n{query_pt}\n\n"
                f"{photo_instruction}"
                f"{evidence_text}\n\n"
                "Responda EXCLUSIVAMENTE em Português, de forma direta, objetiva e prática de chão de fábrica.\n"
                "TRAVA ANTI-ALUCINAÇÃO: Cite APENAS tags, códigos, endereços de E/S, páginas PDF e folhas EPLAN presentes literalmente em [EVIDÊNCIAS RECUPERADAS] ou claramente legíveis na FOTO anexada. "
                "Se algo não constar nas evidências, diga explicitamente que não foi encontrado no banco.\n"
                f"{followup_rule}"
            )

            contents: List[Any] = [user_prompt]
            if user_image_bytes:
                try:
                    contents.append(Image.open(io.BytesIO(user_image_bytes)))
                    contents.append(
                        "Analise detalhadamente a FOTO acima. Leia todos os códigos, textos, LEDs, etiquetas ou danos visíveis na imagem e baseie o diagnóstico especificamente nela."
                    )
                except Exception:
                    pass
            if use_visual_vlm and bundle["crops"]:
                for c in bundle["crops"][:max_crops]:
                    img_p = Path(c["image_path"])
                    if img_p.exists():
                        contents.append(Image.open(img_p))

            yielded_any = False
            models_to_try = [mdl]
            for fallback_mdl in ("gemini-3.8-flash", "gemini-3.5-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash"):
                if fallback_mdl not in models_to_try:
                    models_to_try.append(fallback_mdl)

            gen_cfg_kwargs: Dict[str, Any] = {
                "system_instruction": SYSTEM_PROMPT_PT,
                "temperature": 0.0,
            }
            if use_web_search:
                gen_cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
                contents.append(
                    "PESQUISA ONLINE ATIVADA: Se houver um equipamento/modelo na foto ou na pergunta que não conste nos manuais locais "
                    "(ex.: IFM, Pilz PNOZ, Festo, Siemens PAC3200), use o Google Search para confirmar o datasheet oficial, "
                    "deixando claro o que veio do banco local e o que veio da busca online."
                )

            last_exc: Optional[Exception] = None
            attempts = [(m, use_web_search) for m in models_to_try]
            if use_web_search:
                attempts.extend((m, False) for m in models_to_try)

            for candidate_mdl, try_search in attempts:
                cfg_now = dict(gen_cfg_kwargs)
                if not try_search:
                    cfg_now.pop("tools", None)
                try:
                    stream = client.models.generate_content_stream(
                        model=candidate_mdl,
                        contents=contents,
                        config=types.GenerateContentConfig(**cfg_now),
                    )
                    for chunk in stream:
                        if getattr(chunk, "text", None):
                            yielded_any = True
                            yield chunk.text
                    last_exc = None
                    break
                except Exception as exc:
                    last_exc = exc
                    err_s = str(exc)
                    if yielded_any or (
                        not try_search
                        and "503" not in err_s
                        and "UNAVAILABLE" not in err_s
                        and "429" not in err_s
                        and "404" not in err_s
                        and "NOT_FOUND" not in err_s
                    ):
                        break

            if last_exc is not None and not yielded_any:
                err_low = str(last_exc).lower()
                is_quota = any(
                    k in err_low
                    for k in ("429", "resource_exhausted", "quota", "rate limit", "rate_limit", "exceeded")
                )
                if is_quota:
                    yield (
                        "> ⚠️ **Os tokens / cota desta chave API Gemini acabaram no momento.**\n"
                        "> Para continuar usando a IA:\n"
                        "> 1. Tente trocar o **Modelo Gemini** na barra lateral esquerda (ex.: `gemini-3.5-flash-lite` ou `gemini-2.5-flash-lite`), **ou**\n"
                        "> 2. Aguarde alguns minutos para a cota renovar, **ou**\n"
                        "> 3. Cole uma nova **Chave API Gemini** em `⚙️ Motor de IA / Chave`.\n>\n"
                        "> *Abaixo segue a resposta automática pelo **Modo Local Estruturado** (offline):*\n\n"
                        + _format_offline_fallback_pt(query_pt, bundle, show_banner=False)
                    )
                else:
                    yield (
                        f"> ⚠️ **Aviso da API Gemini:** modelo indisponível no momento (`{last_exc}`). "
                        "Respondendo no **Modo Local Estruturado**:\n\n"
                        + _format_offline_fallback_pt(query_pt, bundle, show_banner=False)
                    )

        return bundle, _gen_gemini()

    if resolved == "openai" and openai_key:
        def _gen_openai() -> Generator[str, None, None]:
            from openai import OpenAI

            client = OpenAI(api_key=openai_key)
            mdl = model_name or ("gpt-4o" if use_visual_vlm else "gpt-4o-mini")

            messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT_PT}]
            for m in history[-6:]:
                messages.append({"role": m["role"], "content": m["content"][:700]})

            user_content: List[Dict[str, Any]] = [
                {
                    "type": "text",
                    "text": (
                        f"[MENSAGEM ATUAL DO TÉCNICO]\n{query_pt}\n\n"
                        f"{evidence_text}\n\n"
                        "Responda EXCLUSIVAMENTE em Português seguindo as 5 secções obrigatórias.\n"
                        "TRAVA ANTI-ALUCINAÇÃO: Cite APENAS tags, códigos, endereços de E/S, páginas PDF e folhas EPLAN presentes literalmente em [EVIDÊNCIAS RECUPERADAS]. "
                        "Se algo não constar nas evidências, diga explicitamente que não foi encontrado no banco.\n"
                f"{followup_rule}"
                    ),
                }
            ]
            if user_image_bytes:
                b64_u = base64.b64encode(user_image_bytes).decode("ascii")
                user_content.append(
                    {
                        "type": "image_url",
                        "image_url": {"url": f"data:image/jpeg;base64,{b64_u}", "detail": "high"},
                    }
                )
            if use_visual_vlm and bundle["crops"]:
                for c in bundle["crops"][:max_crops]:
                    img_p = Path(c["image_path"])
                    if img_p.exists():
                        b64 = base64.b64encode(img_p.read_bytes()).decode("ascii")
                        user_content.append(
                            {
                                "type": "image_url",
                                "image_url": {"url": f"data:image/png;base64,{b64}", "detail": "high"},
                            }
                        )

            messages.append({"role": "user", "content": user_content})
            try:
                stream = client.chat.completions.create(
                    model=mdl,
                    messages=messages,
                    temperature=0.0,
                    stream=True,
                )
                for chunk in stream:
                    delta = chunk.choices[0].delta.content if chunk.choices else None
                    if delta:
                        yield delta
            except Exception as exc:
                yield (
                    f"> ⚠️ **Aviso da API OpenAI:** não foi possível usar o modelo remoto (`{exc}`). "
                    "Alternando automaticamente para o **Modo Local Estruturado**.\n\n"
                    + _format_offline_fallback_pt(query_pt, bundle, show_banner=False)
                )

        return bundle, _gen_openai()

    if resolved == "ollama":
        def _gen_ollama() -> Generator[str, None, None]:
            from openai import OpenAI

            base_url = os.getenv("OLLAMA_BASE_URL", "http://localhost:11434/v1")
            client = OpenAI(base_url=base_url, api_key="ollama")
            mdl = model_name or "qwen2.5:7b"

            messages: List[Dict[str, Any]] = [{"role": "system", "content": SYSTEM_PROMPT_PT}]
            for m in history[-6:]:
                messages.append({"role": m["role"], "content": m["content"][:700]})

            user_text = (
                f"[MENSAGEM ATUAL DO TÉCNICO]\n{query_pt}\n\n"
                f"{evidence_text}\n\n"
                "Responda EXCLUSIVAMENTE em Português, de forma direta, objetiva e prática de chão de fábrica.\n"
                "TRAVA ANTI-ALUCINAÇÃO: Cite APENAS tags, códigos, endereços de E/S, páginas PDF e folhas EPLAN presentes literalmente em [EVIDÊNCIAS RECUPERADAS]. "
                "Se algo não constar nas evidências, diga explicitamente que não foi encontrado no banco.\n"
                f"{followup_rule}"
            )
            if user_image_bytes:
                b64_o = base64.b64encode(user_image_bytes).decode("ascii")
                messages.append(
                    {
                        "role": "user",
                        "content": [
                            {"type": "text", "text": user_text},
                            {"type": "image_url", "image_url": {"url": f"data:image/jpeg;base64,{b64_o}"}},
                        ],
                    }
                )
            else:
                messages.append({"role": "user", "content": user_text})
            try:
                stream = client.chat.completions.create(
                    model=mdl,
                    messages=messages,
                    temperature=0.0,
                    stream=True,
                )
                for chunk in stream:
                    delta = chunk.choices[0].delta.content if chunk.choices else None
                    if delta:
                        yield delta
            except Exception as exc:
                yield (
                    f"> ⚠️ **Aviso do Ollama Local (`{mdl}`):** não foi possível conectar (`{exc}`). "
                    "Respondendo no **Modo Local Estruturado**:\n\n"
                    + _format_offline_fallback_pt(query_pt, bundle, show_banner=False)
                )

        return bundle, _gen_ollama()

    # Fallback local determinístico (0 ms de espera, 100% em Português)
    def _gen_offline() -> Generator[str, None, None]:
        yield _format_offline_fallback_pt(query_pt, bundle)

    return bundle, _gen_offline()


def transcribe_audio_pt(
    audio_bytes: bytes,
    provider: str = "auto",
    api_key: Optional[str] = None,
) -> str:
    """Transcreve áudio gravado pelo operador em Português usando Gemini ou OpenAI Whisper."""
    gemini_key = api_key if provider == "gemini" else (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY"))
    openai_key = api_key if provider == "openai" else os.getenv("OPENAI_API_KEY")

    if gemini_key and provider in ("auto", "gemini", "ollama"):
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=gemini_key)
        part = types.Part.from_bytes(data=audio_bytes, mime_type="audio/wav")
        prompt = (
            "Transcreva fielmente em Português o que o operador de fábrica falou sobre o problema da máquina. "
            "Retorne APENAS o texto transcrito, sem explicações."
        )
        last_audio_exc: Optional[Exception] = None
        for mdl in ("gemini-3.8-flash", "gemini-3.5-flash-lite", "gemini-2.5-flash"):
            try:
                resp = client.models.generate_content(model=mdl, contents=[prompt, part])
                txt = (getattr(resp, "text", "") or "").strip()
                if txt:
                    return txt
            except Exception as exc:
                last_audio_exc = exc
                continue
        if last_audio_exc is not None:
            err_low = str(last_audio_exc).lower()
            if any(k in err_low for k in ("429", "resource_exhausted", "quota", "exceeded")):
                raise RuntimeError(
                    "Os tokens/cota desta chave API Gemini acabaram no momento. "
                    "Aguarde alguns minutos ou informe uma nova Chave API Gemini na barra lateral."
                )

    if openai_key:
        from openai import OpenAI

        client = OpenAI(api_key=openai_key)
        buf = io.BytesIO(audio_bytes)
        buf.name = "audio.wav"
        tr = client.audio.transcriptions.create(model="whisper-1", file=buf, language="pt")
        return (getattr(tr, "text", "") or "").strip()

    raise RuntimeError(
        "Configure uma chave Gemini (`GEMINI_API_KEY`) ou OpenAI (`OPENAI_API_KEY`) no .env para transcrever voz."
    )
