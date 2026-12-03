"""Interface Web Streamlit (100% em Português) — Assistente de Diagnóstico Industrial RC1-50P-16001."""

from __future__ import annotations

import os
import time
from pathlib import Path
import sqlite3

from dotenv import load_dotenv
import streamlit as st

from src.agent import stream_diagnosis
from src.config import CROPS_DIR, DB_PATH
from src.decision_tree import OPERATOR_TREE
from src.eplan_cropper import render_eplan_full_page

load_dotenv()

st.set_page_config(
    page_title="Assistente de Manutenção IA — RC1-50P-16001",
    page_icon="🔧",
    layout="wide",
    initial_sidebar_state="expanded",
)

# Estilo limpo e industrial
st.markdown(
    """
    <style>
    .block-container { padding-top: 1.4rem; padding-bottom: 2rem; }
    .metric-badge {
        display: inline-block;
        padding: 0.2rem 0.55rem;
        border-radius: 0.4rem;
        font-size: 0.8rem;
        font-weight: 600;
        background-color: #1e293b;
        color: #e2e8f0;
        margin-right: 0.4rem;
        margin-bottom: 0.3rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=300)
def get_db_stats() -> dict:
    if not DB_PATH.exists():
        return {}
    conn = sqlite3.connect(str(DB_PATH))
    stats = {
        "eplan_pages": conn.execute("SELECT count(*) FROM eplan_pages").fetchone()[0],
        "eplan_links": conn.execute("SELECT count(*) FROM eplan_links").fetchone()[0],
        "eplan_devices": conn.execute("SELECT count(*) FROM eplan_devices").fetchone()[0],
        "eplan_io": conn.execute("SELECT count(*) FROM eplan_plc_io").fetchone()[0],
        "dx200": conn.execute("SELECT count(*) FROM dx200_alarms").fetchone()[0],
        "drive_plc": conn.execute("SELECT count(*) FROM drive_plc_faults").fetchone()[0],
        "oem_chunks": conn.execute("SELECT count(*) FROM oem_chunks").fetchone()[0],
    }
    conn.close()
    return stats


# Estado da sessão
if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending_prompt" not in st.session_state:
    st.session_state.pending_prompt = None
if "tree_node" not in st.session_state:
    st.session_state.tree_node = "root"
if "tree_history" not in st.session_state:
    st.session_state.tree_history = []
if "app_mode" not in st.session_state:
    st.session_state.app_mode = "🛠️ Triagem Rápida (Operador)"

# =============================================================================
# BARRA LATERAL (100% em Português)
# =============================================================================
with st.sidebar:
    st.title("🔧 Diagnóstico IA")
    st.caption("Linha **ROHRKAT-ANLAGE** (`RC1-50P-16001` / `14-01E422737`)")

    st.divider()
    st.subheader("Motor de IA")
    provider_label = st.selectbox(
        "Provedor de LLM / VLM",
        options=[
            "Automático (.env ou Modo Local)",
            "Google Gemini (Recomendado — Rápido + Visual)",
            "OpenAI (GPT-4o / GPT-4o-mini)",
            "Modo Local Estruturado (Sem API Key)",
        ],
        index=0,
    )
    provider_map = {
        "Automático (.env ou Modo Local)": "auto",
        "Google Gemini (Recomendado — Rápido + Visual)": "gemini",
        "OpenAI (GPT-4o / GPT-4o-mini)": "openai",
        "Modo Local Estruturado (Sem API Key)": "offline",
    }
    provider = provider_map[provider_label]

    api_key_input = ""
    model_name = None
    if provider == "gemini":
        api_key_input = st.text_input(
            "Chave API Gemini (`GEMINI_API_KEY`)",
            value=os.getenv("GEMINI_API_KEY", ""),
            type="password",
            help="Obtida no Google AI Studio.",
        )
        model_name = st.selectbox(
            "Modelo Gemini",
            ["gemini-4-hydrogen", "gemini-3.5-flash", "gemini-3.5-flash-lite"],
            index=0,
        )
    elif provider == "openai":
        api_key_input = st.text_input(
            "Chave API OpenAI (`OPENAI_API_KEY`)",
            value=os.getenv("OPENAI_API_KEY", ""),
            type="password",
        )
        model_name = st.selectbox("Modelo OpenAI", ["gpt-4o-mini", "gpt-4o"], index=0)

    use_visual_vlm = st.toggle(
        "Leitura Visual VLM nos recortes 300 DPI",
        value=True,
        help="Quando ligado, o modelo lê diretamente os contatos NA/NF, pinos e cores de fios nos recortes EPLAN.",
    )
    max_crops = st.slider("Máx. recortes EPLAN por resposta", 1, 3, 2)

    st.divider()
    st.subheader("Base Indexada (Offline)")
    stats = get_db_stats()
    if stats:
        st.markdown(
            f"- **EPLAN Mestre (2022):** {stats['eplan_pages']:,} folhas\n"
            f"- **Links Cruzados (Grafo):** {stats['eplan_links']:,}\n"
            f"- **Dispositivos / E-S CLP:** {stats['eplan_devices']:,} / {stats['eplan_io']:,}\n"
            f"- **Alarmes Robô DX200:** {stats['dx200']:,}\n"
            f"- **Falhas CLP / SEW / 3RM1 / Rittal:** {stats['drive_plc']}\n"
            f"- **Trechos Manuais OEM:** {stats['oem_chunks']:,}"
        )
    else:
        st.error("Banco `data/maintenance.db` não encontrado. Execute `ingest.py` e `ingest_phase2.py`.")

    st.divider()
    if st.button("🔄 Nova Sessão de Diagnóstico", use_container_width=True):
        st.session_state.messages = []
        st.session_state.pending_prompt = None
        st.rerun()

# =============================================================================
# CABEÇALHO E CENÁRIOS RÁPIDOS DE DEMONSTRAÇÃO
# =============================================================================
st.title("Assistente de Manutenção Industrial — RC1-50P-16001")
st.caption(
    "Triagem Nível 1 para Operador + Diagnóstico Técnico com Grafo EPLAN (`14-01E422737.pdf`). "
    "Comunicação 100% em Português."
)

app_mode = st.radio(
    "Modo de Atendimento",
    ["🛠️ Triagem Rápida (Operador)", "💬 Diagnóstico Técnico (IA)"],
    horizontal=True,
    key="app_mode",
)


def render_operator_tree() -> None:
    """Árvore de decisão guiada para o operador resolver problemas simples com segurança."""
    node_id = st.session_state.get("tree_node", "root")
    node = OPERATOR_TREE.get(node_id, OPERATOR_TREE["root"])

    nav_cols = st.columns([1, 1, 4])
    with nav_cols[0]:
        if st.session_state.tree_history and st.button("⬅️ Voltar", use_container_width=True):
            st.session_state.tree_node = st.session_state.tree_history.pop()
            st.rerun()
    with nav_cols[1]:
        if node_id != "root" and st.button("🔄 Reiniciar", use_container_width=True):
            st.session_state.tree_node = "root"
            st.session_state.tree_history = []
            st.rerun()

    st.subheader(node.title)
    if node.question:
        st.markdown(f"**{node.question}**")
        for idx, opt in enumerate(node.options):
            if st.button(opt.label, use_container_width=True, key=f"tree_{node.node_id}_{idx}"):
                st.session_state.tree_history.append(node.node_id)
                st.session_state.tree_node = opt.next_node_id
                st.rerun()

    if node.outcome_type:
        if node.outcome_type == "operator_ok":
            st.success("✅ **Procedimento seguro para o Operador:**")
        else:
            st.error("🚨 **Problema complexo ou elétrico — Escalar para a Manutenção:**")

        for i_step, step in enumerate(node.instructions, 1):
            st.markdown(f"{i_step}. {step}")

        if node.safety_note:
            st.warning(f"⚠️ **Segurança:** {node.safety_note}")

        st.divider()
        esc_prompt = node.escalation_prompt or f"Ocorrência na triagem ({node.title}): não resolveu com o procedimento de operador."
        if st.button("🚨 Não resolveu — Enviar para Diagnóstico Técnico (IA)", type="primary", use_container_width=True):
            st.session_state.pending_prompt = esc_prompt
            st.session_state.app_mode = "💬 Diagnóstico Técnico (IA)"
            st.rerun()


if app_mode == "🛠️ Triagem Rápida (Operador)":
    render_operator_tree()
    st.stop()

if not st.session_state.messages:
    st.markdown("**Exemplos rápidos para testar agora:**")
    ex_cols = st.columns(3)
    examples = [
        ("🚚 Transportador / F023", "O transportador para ao fim de 5 segundos e aparece o erro F023"),
        ("🤖 Robô DX200 (0116)", "O robô 1 parou com alarme 0116 no controlador DX200"),
        ("⚙️ Servodrive SEW (F08)", "O servodrive da mesa giratória do gravador 1 travou com erro F08"),
        ("💨 Pneumática Gravador", "O sensor =SS5-190BD1V do gravador 1 não confirma peça fixada"),
        ("🚪 Porta Segurança MGB", "A porta de segurança T1 Euchner MGB não libera e indica falha em E2.1"),
        ("❄️ Climatizador Rittal A2", "O climatizador do painel elétrico SS2 mostrou erro A2 no display"),
    ]
    for idx, (label, prompt_text) in enumerate(examples):
        with ex_cols[idx % 3]:
            if st.button(label, use_container_width=True, key=f"ex_{idx}"):
                st.session_state.pending_prompt = prompt_text
                st.rerun()


def render_evidence_panel(bundle: dict, key_prefix: str = "cur") -> None:
    """Exibe métricas de velocidade, visualizador EPLAN sob demanda e detalhes rastreáveis."""
    tm = bundle.get("timing_ms", {})
    prov = bundle.get("provider_used", "offline").upper()
    st.markdown(
        f"<span class='metric-badge'>⚡ Busca SQLite/Grafo: {tm.get('db_search_ms', 0)} ms</span>"
        f"<span class='metric-badge'>🧠 Motor: {prov}</span>",
        unsafe_allow_html=True,
    )

    pages = bundle.get("eplan_pages", [])
    if pages:
        with st.expander(f"📐 Abrir Esquema EPLAN ({len(pages)} folhas relacionadas)", expanded=False):
            options = [
                f"{p['eplan_page_id']} — {p['title']} (PDF p.{p['pdf_page']})"
                for p in pages
            ]
            sel = st.selectbox(
                "Escolha a folha que deseja visualizar em tela cheia:",
                options=options,
                index=0,
                key=f"eplan_sel_{key_prefix}",
            )
            sel_page = pages[options.index(sel)]
            pno = sel_page["pdf_page"]
            out_path = CROPS_DIR / f"view_full_p{pno}.png"
            if not out_path.exists():
                with st.spinner(f"Renderizando folha {sel_page['eplan_page_id']} (pág. {pno})..."):
                    render_eplan_full_page(pdf_page=pno, bbox=None, output_path=out_path, dpi=180)
            st.image(
                str(out_path),
                caption=f"{sel_page['eplan_page_id']} — {sel_page['title']} (14-01E422737.pdf, pág. {pno})",
                use_container_width=True,
            )

    with st.expander("📋 Ver dados brutos recuperados e trilha de rastreabilidade"):
        if bundle.get("eplan_plc_io"):
            st.markdown("**Entradas/Saídas CLP (`=UESI`):**")
            for io in bundle["eplan_plc_io"][:6]:
                st.write(
                    f"`{io['io_address']}` ({io['cabinet']}) → `{io['eplan_ref']}` | `{io['device_pin']}` — {io['description_de']} (PDF p.{io['pdf_page']})"
                )
        if bundle.get("eplan_cross_links"):
            st.markdown("**Saltos no Grafo EPLAN (Links Cruzados):**")
            for lk in bundle["eplan_cross_links"][:6]:
                st.write(
                    f"`{lk['src_id']}` (p.{lk['src_page']}) `{lk['src_label']}` → **`{lk['dst_id']}`** (p.{lk['dst_page']} — {lk['dst_title']})"
                )
        if bundle.get("oem_manuals"):
            st.markdown("**Manuais OEM consultados:**")
            for m in bundle["oem_manuals"][:4]:
                st.write(f"`{m['source_doc']}` — pág. {m['pdf_page']} ({m.get('section_title') or 'Secção geral'})")
        if bundle.get("work_orders"):
            st.markdown("**Histórico de Ordens de Serviço (`work_orders`):**")
            for wo in bundle["work_orders"][:5]:
                refs = f" | `{wo['eplan_refs']}`" if wo.get("eplan_refs") else ""
                st.write(
                    f"`{wo['occurred_at']}` ({wo['breakdown_min']} min) — {wo['description']} "
                    f"[{wo.get('subsystem', '-')}]" + refs
                )


# Renderiza histórico da conversa
for idx_m, msg in enumerate(st.session_state.messages):
    with st.chat_message(msg["role"]):
        st.markdown(msg["content"])
        if msg["role"] == "assistant" and msg.get("bundle"):
            render_evidence_panel(msg["bundle"], key_prefix=f"m{idx_m}")

# Entrada do técnico (via chat ou botão de exemplo)
user_input = st.chat_input("Descreva o sintoma, alarme ou tag do componente (em Português)...")
if st.session_state.pending_prompt:
    user_input = st.session_state.pending_prompt
    st.session_state.pending_prompt = None

if user_input:
    st.session_state.messages.append({"role": "user", "content": user_input})
    with st.chat_message("user"):
        st.markdown(user_input)

    with st.chat_message("assistant"):
        t_resp0 = time.perf_counter()
        with st.spinner("Consultando Grafo EPLAN, alarmes, manuais OEM e gerando recortes em 300 DPI..."):
            history_for_llm = [
                {"role": m["role"], "content": m["content"]}
                for m in st.session_state.messages[:-1]
            ]
            bundle, token_stream = stream_diagnosis(
                query_pt=user_input,
                history=history_for_llm,
                provider=provider,
                api_key=api_key_input or None,
                model_name=model_name,
                use_visual_vlm=use_visual_vlm,
                max_crops=max_crops,
            )

        # Streaming da resposta em Português
        full_response = st.write_stream(token_stream)
        elapsed_total = round(time.perf_counter() - t_resp0, 2)
        st.caption(f"⏱️ Tempo total de resposta: {elapsed_total}s")
        render_evidence_panel(bundle, key_prefix=f"m{len(st.session_state.messages)}")

    st.session_state.messages.append(
        {"role": "assistant", "content": full_response, "bundle": bundle}
    )
