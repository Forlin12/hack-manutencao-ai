"""Interface Web Streamlit (100% em Português) — Assistente Industrial RC1-50P-16001."""

from __future__ import annotations

from contextlib import closing
import hashlib
import os
import sqlite3
import time
from pathlib import Path
from typing import Generator

from dotenv import load_dotenv
import streamlit as st

from src.agent import stream_diagnosis, transcribe_audio_pt
from src.config import CROPS_DIR, DB_PATH
from src.eplan_cropper import render_eplan_full_page
from src.memory_store import (
    count_resolved_cases,
    delete_resolved_case,
    list_resolved_cases,
    save_resolved_case,
    update_resolved_root_cause,
)
from src.shift_tracker import (
    build_shift_handover_report,
    format_duration,
    get_historical_avg_min,
    get_recent_incidents,
    get_top_critical_problems,
    record_incident,
)

load_dotenv()

LOGO_PATH = Path(__file__).resolve().parent / "assets" / "forvia_logo.png"

st.set_page_config(
    page_title="FORVIA Faurecia — Assistente RC1-50P-16001",
    page_icon="🔧",
    layout="centered",
    initial_sidebar_state="collapsed",
)

# Estilo minimalista corporativo FORVIA Faurecia (#0025C9 Azul + #E4002B Vermelho + Branco)
st.markdown(
    """
    <style>
    .block-container {
        max-width: 880px;
        padding-top: 3.4rem;
        padding-bottom: 2.5rem;
    }
    .forvia-bar {
        height: 4px;
        border-radius: 4px;
        background: linear-gradient(90deg, #0025C9 0%, #0025C9 88%, #E4002B 88%, #E4002B 100%);
        margin: 0.5rem 0 0.85rem 0;
    }
    .status-pill {
        display: inline-block;
        padding: 0.2rem 0.65rem;
        border-radius: 999px;
        font-size: 0.78rem;
        font-weight: 600;
        background: #EEF2FF;
        color: #0025C9;
        border: 1px solid #D6E0FF;
        margin-right: 0.35rem;
        margin-bottom: 0.25rem;
    }
    .status-online {
        background: #ECFDF5;
        color: #15803D;
        border-color: #BBF7D0;
    }
    .status-offline {
        background: #FFF7ED;
        color: #C2410C;
        border-color: #FED7AA;
    }
    .status-level2 {
        background: #FFF1F2;
        color: #E4002B;
        border-color: #FECDD3;
    }
    div.stButton > button {
        border-radius: 8px;
        border: 1px solid #C7D4FF;
        color: #0025C9;
        font-weight: 600;
    }
    div.stButton > button:hover {
        border-color: #0025C9;
        background-color: #EEF2FF;
        color: #001B94;
    }
    [data-testid="stChatInput"] textarea:focus {
        border-color: #0025C9 !important;
        box-shadow: 0 0 0 1px #0025C9 !important;
    }
    </style>
    """,
    unsafe_allow_html=True,
)


@st.cache_data(ttl=300)
def get_db_stats() -> dict:
    if not DB_PATH.exists():
        return {}
    with closing(sqlite3.connect(str(DB_PATH), timeout=10.0)) as conn:
        has_wo = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='work_orders'"
        ).fetchone()
        return {
            "eplan_pages": conn.execute("SELECT count(*) FROM eplan_pages").fetchone()[0],
            "eplan_links": conn.execute("SELECT count(*) FROM eplan_links").fetchone()[0],
            "eplan_devices": conn.execute("SELECT count(*) FROM eplan_devices").fetchone()[0],
            "eplan_io": conn.execute("SELECT count(*) FROM eplan_plc_io").fetchone()[0],
            "dx200": conn.execute("SELECT count(*) FROM dx200_alarms").fetchone()[0],
            "drive_plc": conn.execute("SELECT count(*) FROM drive_plc_faults").fetchone()[0],
            "oem_chunks": conn.execute("SELECT count(*) FROM oem_chunks").fetchone()[0],
            "work_orders": conn.execute("SELECT count(*) FROM work_orders").fetchone()[0] if has_wo else 0,
        }


# Estado da sessão
if "messages" not in st.session_state:
    st.session_state.messages = []
if "retry_without_cache" not in st.session_state:
    st.session_state.retry_without_cache = None
if "incident_start_ts" not in st.session_state:
    st.session_state.incident_start_ts = None
if "incident_symptom" not in st.session_state:
    st.session_state.incident_symptom = ""
if "incident_level" not in st.session_state:
    st.session_state.incident_level = "Nível 1 (Operador)"
if "incident_logged" not in st.session_state:
    st.session_state.incident_logged = False
if "last_audio_hash" not in st.session_state:
    st.session_state.last_audio_hash = ""
if "pending_photo_bytes" not in st.session_state:
    st.session_state.pending_photo_bytes = None
if "pending_voice_text" not in st.session_state:
    st.session_state.pending_voice_text = None

# =============================================================================
# BARRA LATERAL MINIMALISTA
# =============================================================================
with st.sidebar:
    if LOGO_PATH.exists():
        st.image(str(LOGO_PATH), width=170)
    st.markdown("**RC1-50P-16001** · Assistente de Manutenção")

    if st.button("🔄 Nova Conversa", use_container_width=True):
        # Grava automaticamente o tempo da parada atual antes de abrir um chat novo
        if st.session_state.incident_start_ts and not st.session_state.incident_logged:
            record_incident(
                started_ts=st.session_state.incident_start_ts,
                ended_ts=time.time(),
                symptom=st.session_state.incident_symptom,
                level=st.session_state.incident_level,
                status="Encerrado",
            )
        st.session_state.messages = []
        st.session_state.incident_start_ts = None
        st.session_state.incident_symptom = ""
        st.session_state.incident_level = "Nível 1 (Operador)"
        st.session_state.incident_logged = False
        st.rerun()

    st.divider()

    with st.expander("⚙️ Motor de IA / Chave", expanded=False):
        provider_label = st.selectbox(
            "Provedor",
            options=[
                "Ollama (100% Local — qwen3.8)",
                "Automático (.env ou Modo Local)",
                "Google Gemini",
                "OpenAI (GPT-4o / GPT-4o-mini)",
                "Modo Local Estruturado (Offline)",
            ],
            index=0,
        )
        provider_map = {
            "Ollama (100% Local — qwen3.8)": "ollama",
            "Automático (.env ou Modo Local)": "auto",
            "Google Gemini": "gemini",
            "OpenAI (GPT-4o / GPT-4o-mini)": "openai",
            "Modo Local Estruturado (Offline)": "offline",
        }
        provider = provider_map[provider_label]

        api_key_input = ""
        model_name = None
        if provider == "ollama":
            model_name = st.text_input("Modelo Ollama", value="qwen3.8")
        elif provider in ("auto", "gemini"):
            if provider == "gemini":
                api_key_input = st.text_input(
                    "Chave Gemini",
                    value=os.getenv("GEMINI_API_KEY", ""),
                    type="password",
                )
            model_name = st.selectbox(
                "Modelo Gemini",
                ["gemini-4-hydrogen", "gemini-3.5-flash-lite", "gemini-3.5-flash"],
                index=0,
            )
        elif provider == "openai":
            api_key_input = st.text_input(
                "Chave OpenAI",
                value=os.getenv("OPENAI_API_KEY", ""),
                type="password",
            )
            model_name = st.selectbox("Modelo OpenAI", ["gpt-4o-mini", "gpt-4o"], index=0)

        use_visual_vlm = st.toggle("Leitura visual EPLAN (VLM — mais lento)", value=False)
        use_web_search = st.toggle(
            "🌐 Pesquisa Online (Google Search — mais precisão em fotos)",
            value=False,
            help="Permite ao Gemini pesquisar datasheets/manuais online (IFM, Pilz, Festo, PAC3200). Se a cota de busca atingir 429, cai automaticamente para o modo normal.",
        )
        ask_followup = st.toggle("Sugerir perguntas de confirmação", value=False)
        max_crops = st.slider("Máx. anexos VLM", 1, 3, 2) if use_visual_vlm else 0

    with st.expander("🗄️ Base indexada", expanded=False):
        stats = get_db_stats()
        if stats:
            st.caption(
                f"- **EPLAN Mestre:** {stats['eplan_pages']:,} folhas\n"
                f"- **Links Cruzados:** {stats['eplan_links']:,}\n"
                f"- **Dispositivos / E-S CLP:** {stats['eplan_devices']:,} / {stats['eplan_io']:,}\n"
                f"- **Alarmes DX200:** {stats['dx200']:,}\n"
                f"- **Falhas SEW/3RM1/S7/Rittal:** {stats['drive_plc']}\n"
                f"- **Manuais OEM:** {stats['oem_chunks']:,} trechos\n"
                f"- **Ordens de Serviço:** {stats.get('work_orders', 0):,} OS\n"
                f"- **Memória Validada (0 tokens):** {count_resolved_cases()} casos"
            )
        else:
            st.error("Banco `data/maintenance.db` não encontrado.")

    with st.expander("📝 Passagem de Turno (MTTR)", expanded=False):
        incidents = get_recent_incidents(limit=25)
        hist_avg = get_historical_avg_min()
        if incidents:
            avg_sec = int(sum(i["duration_sec"] for i in incidents) / len(incidents))
            st.caption(
                f"**Paradas registradas:** {len(incidents)}  \n"
                f"**MTTR no assistente:** {format_duration(avg_sec)}  \n"
                f"**Média histórica (OS):** {hist_avg} min"
            )
            for inc in incidents[:5]:
                st.caption(
                    f"• `{inc['started_at'][11:16]}` ({format_duration(inc['duration_sec'])}) "
                    f"— {inc['symptom'][:45]}"
                )
            report_txt = build_shift_handover_report(incidents, hist_avg)
            st.download_button(
                "⬇️ Baixar Passagem de Turno (.txt)",
                data=report_txt.encode("utf-8"),
                file_name=f"passagem_turno_RC1_50P_{time.strftime('%Y%m%d_%H%M')}.txt",
                mime="text/plain",
                use_container_width=True,
                key="dl_shift_report",
            )
        else:
            st.caption("Nenhuma parada encerrada ainda. O tempo é gravado ao resolver ou abrir uma nova conversa.")

    saved_cases = list_resolved_cases(limit=30)
    with st.expander(f"🧠 Gerenciar Memória ({len(saved_cases)})", expanded=False):
        if not saved_cases:
            st.caption("Nenhum caso salvo ainda. Use '✅ Resolveu? Salvar na Memória' após uma resposta.")
        else:
            for c in saved_cases:
                has_img = " 📷" if c.get("image_path") and Path(c["image_path"]).exists() else ""
                st.markdown(f"**#{c['id']}** · `{c['question'][:45]}` *(usado {c['hit_count']}x)*{has_img}")
                new_rc = st.text_input(
                    "Causa raiz",
                    value=c.get("root_cause") or "",
                    key=f"mem_rc_{c['id']}",
                    label_visibility="collapsed",
                    placeholder="Causa raiz (opcional)",
                )
                b_save, b_del = st.columns(2)
                with b_save:
                    if st.button("💾 Atualizar", key=f"mem_upd_{c['id']}", use_container_width=True):
                        update_resolved_root_cause(c["id"], new_rc)
                        st.rerun()
                with b_del:
                    if st.button("🗑️ Apagar", key=f"mem_del_{c['id']}", use_container_width=True):
                        delete_resolved_case(c["id"])
                        st.rerun()
                st.divider()

    with st.expander("🔥 Top Problemas Mais Sérios", expanded=False):
        top_data = get_top_critical_problems(limit=6)
        by_sub = top_data.get("by_subsystem", [])
        top_ev = top_data.get("top_events", [])
        if by_sub:
            st.caption("**Horas de parada por subsistema (Pareto OS):**")
            chart_dict = {item["Subsistema"]: item["Horas"] for item in by_sub}
            st.bar_chart(chart_dict, horizontal=True, color="#0025C9")
        if top_ev:
            st.caption("**Top 5 maiores paradas individuais:**")
            for idx_e, ev in enumerate(top_ev, 1):
                hrs = round((ev["breakdown_min"] or 0) / 60.0, 1)
                st.caption(f"{idx_e}. **{ev['breakdown_min']} min** ({hrs}h) — {ev['description']}")
        if not by_sub and not top_ev:
            st.caption("Sem dados de parada em `work_orders`.")

# =============================================================================
# CABEÇALHO LIMPO + INDICADOR DE MOTOR ATIVO
# =============================================================================
has_key = bool(api_key_input or os.getenv("GEMINI_API_KEY") or os.getenv("OPENAI_API_KEY"))
if provider == "ollama":
    engine_badge = f"<span class='status-pill status-online'>● Ollama Local ({model_name or 'qwen3.8'})</span>"
elif provider != "offline" and has_key:
    engine_badge = f"<span class='status-pill status-online'>● IA Ativa ({model_name or 'Auto'})</span>"
else:
    engine_badge = "<span class='status-pill status-offline'>● Modo Local (Offline)</span>"

hdr_l, hdr_r = st.columns([2, 3], vertical_alignment="center")
with hdr_l:
    if LOGO_PATH.exists():
        st.image(str(LOGO_PATH), width=190)
    else:
        st.markdown("### FORVIA faurecia")
with hdr_r:
    st.markdown(
        "<div style='text-align:right; color:#0025C9; font-weight:700; font-size:1.05rem;'>"
        "Assistente de Manutenção · RC1-50P-16001"
        "</div>",
        unsafe_allow_html=True,
    )

st.markdown("<div class='forvia-bar'></div>", unsafe_allow_html=True)
timer_pill = ""
if st.session_state.incident_start_ts and not st.session_state.incident_logged:
    elapsed_now = int(time.time() - st.session_state.incident_start_ts)
    timer_pill = f"<span class='status-pill'>⏱️ Parada atual: {format_duration(elapsed_now)}</span>"
st.markdown(
    f"{engine_badge}"
    f"{timer_pill}"
    "<span class='status-pill'>🟢 Nível 1: Operador</span>"
    "<span class='status-pill status-level2'>🔴 Nível 2: Manutenção</span>",
    unsafe_allow_html=True,
)
st.caption("Descreva o problema ou código de erro. O assistente indica a solução e se o operador resolve ou se deve chamar a manutenção.")


def render_evidence_panel(
    bundle: dict,
    key_prefix: str,
    user_question: str = "",
    assistant_answer: str = "",
) -> None:
    """Exibe métricas compactas, memória de casos resolvidos, visualizador EPLAN e rastreabilidade."""
    tm = bundle.get("timing_ms", {})
    prov = bundle.get("provider_used", "offline").upper()
    st.caption(f"⚡ Banco: {tm.get('db_search_ms', 0)} ms · 🧠 Motor: {prov}")

    if bundle.get("resolved_case"):
        rc_img = bundle["resolved_case"].get("image_path") or ""
        if rc_img and Path(rc_img).exists():
            st.image(
                rc_img,
                caption="📷 Imagem anexada à solução na Memória Validada",
                use_container_width=True,
            )

    if bundle.get("resolved_case") and user_question:
        if st.button("🔄 Gerar nova resposta com a IA (ignorar memória)", key=f"retry_ai_{key_prefix}"):
            st.session_state.retry_without_cache = user_question
            st.rerun()
    elif user_question and assistant_answer and bundle.get("provider_used") != "guardrail_emergencia":
        saved_flag = f"saved_mem_{key_prefix}"
        if st.session_state.get(saved_flag):
            st.success("✅ Salvo na Memória Validada (próximas consultas iguais usarão 0 tokens).")
        else:
            with st.expander("✅ Resolveu? Salvar na Memória (0 tokens)", expanded=False):
                rc_in = st.text_input(
                    "O que resolveu na prática? (opcional)",
                    placeholder="Ex.: sensor da lingueta T2 obstruído, limpei e voltou",
                    key=f"rc_in_{key_prefix}",
                )
                up_img = st.file_uploader(
                    "📷 Anexar imagem da solução / sensor / ajuste (opcional)",
                    type=["png", "jpg", "jpeg", "webp"],
                    key=f"mem_img_{key_prefix}",
                )
                if st.button("💾 Salvar caso resolvido", key=f"save_mem_{key_prefix}"):
                    img_bytes = up_img.getvalue() if up_img is not None else None
                    img_ext = Path(up_img.name).suffix if up_img is not None else ".png"
                    save_resolved_case(
                        question=user_question,
                        answer=assistant_answer,
                        root_cause=rc_in,
                        image_bytes=img_bytes,
                        image_ext=img_ext,
                    )
                    if st.session_state.incident_start_ts and not st.session_state.incident_logged:
                        record_incident(
                            started_ts=st.session_state.incident_start_ts,
                            ended_ts=time.time(),
                            symptom=st.session_state.incident_symptom or user_question,
                            level=st.session_state.incident_level,
                            status="Resolvido",
                            root_cause=rc_in,
                        )
                        st.session_state.incident_logged = True
                    st.session_state[saved_flag] = True
                    st.rerun()

    pages = bundle.get("eplan_pages", [])
    if pages:
        with st.expander(f"📐 Esquema EPLAN ({len(pages)} folhas)", expanded=False):
            options = [
                f"{p['eplan_page_id']} — {p['title']} (pág. {p['pdf_page']})"
                for p in pages
            ]
            sel = st.selectbox(
                "Folha:",
                options=options,
                index=0,
                key=f"eplan_sel_{key_prefix}",
                label_visibility="collapsed",
            )
            sel_page = pages[options.index(sel)]
            pno = sel_page["pdf_page"]
            show_key = f"eplan_show_{key_prefix}_{pno}"

            if st.button("👁️ Visualizar esta folha", key=f"eplan_btn_{key_prefix}"):
                st.session_state[show_key] = True

            if st.session_state.get(show_key):
                out_path = CROPS_DIR / f"view_full_p{pno}.png"
                if not out_path.exists():
                    with st.spinner(f"Renderizando {sel_page['eplan_page_id']} (pág. {pno})..."):
                        render_eplan_full_page(pdf_page=pno, bbox=None, output_path=out_path, dpi=180)
                st.image(
                    str(out_path),
                    caption=f"{sel_page['eplan_page_id']} — {sel_page['title']} (14-01E422737.pdf, pág. {pno})",
                    use_container_width=True,
                )
                st.download_button(
                    "⬇️ Baixar imagem PNG",
                    data=out_path.read_bytes(),
                    file_name=f"EPLAN_{sel_page['eplan_page_id'].replace('/', '_').replace('=', '')}_p{pno}.png",
                    mime="image/png",
                    key=f"eplan_dl_{key_prefix}_{pno}",
                )

    has_details = any(
        bundle.get(k) for k in ("eplan_plc_io", "eplan_cross_links", "oem_manuals", "work_orders")
    )
    if has_details:
        with st.expander("📋 Detalhes técnicos e histórico", expanded=False):
            if bundle.get("eplan_plc_io"):
                st.markdown("**Entradas/Saídas CLP (`=UESI`):**")
                for io in bundle["eplan_plc_io"][:8]:
                    st.write(
                        f"`{io['io_address']}` ({io['cabinet']}) → `{io['eplan_ref']}` | `{io['device_pin']}` — {io['description_de']} (pág. {io['pdf_page']})"
                    )
            if bundle.get("eplan_cross_links"):
                st.markdown("**Referências cruzadas EPLAN:**")
                for lk in bundle["eplan_cross_links"][:5]:
                    st.write(
                        f"`{lk['src_id']}` (p.{lk['src_page']}) → **`{lk['dst_id']}`** (p.{lk['dst_page']} — {lk['dst_title']})"
                    )
            if bundle.get("oem_manuals"):
                st.markdown("**Manuais OEM:**")
                for m in bundle["oem_manuals"][:4]:
                    st.write(f"`{m['source_doc']}` — pág. {m['pdf_page']}")
            if bundle.get("work_orders"):
                st.markdown("**Histórico de OS e Soluções (`work_orders` / PMM):**")
                for wo in bundle["work_orders"][:5]:
                    sol_s = f" → **Solução:** {wo['solution']}" if wo.get("solution") else ""
                    st.write(f"`{wo['occurred_at']}` — {wo['description']}{sol_s}")


# Renderiza histórico da conversa
for idx_m, msg in enumerate(st.session_state.messages):
    with st.chat_message(msg["role"]):
        if msg.get("user_image"):
            st.image(msg["user_image"], width=280, caption="📷 Foto enviada")
        st.markdown(msg["content"])
        if msg["role"] == "assistant" and msg.get("bundle"):
            prev_q = (
                st.session_state.messages[idx_m - 1]["content"]
                if idx_m > 0 and st.session_state.messages[idx_m - 1]["role"] == "user"
                else ""
            )
            render_evidence_panel(
                msg["bundle"],
                key_prefix=f"m{idx_m}",
                user_question=prev_q,
                assistant_answer=msg["content"],
            )

# Barra compacta opcional de Foto (Tela/LED/Peça) e Voz
attached_photo_bytes = None
with st.expander("📸 Enviar Foto (Tela / LED / Peça) · 🎤 Falar por Voz", expanded=False):
    tab_photo, tab_voice = st.tabs(["📸 Foto", "🎤 Voz"])
    with tab_photo:
        use_cam = st.toggle("Usar câmera do dispositivo", value=False, key="toggle_cam")
        if use_cam:
            cam_file = st.camera_input("Tire foto da tela, LED ou peça", key="cam_input")
            if cam_file is not None:
                attached_photo_bytes = cam_file.getvalue()
        else:
            up_file = st.file_uploader(
                "Selecione foto da tela, LED, inversor ou peça",
                type=["png", "jpg", "jpeg", "webp"],
                key="chat_photo_up",
            )
            if up_file is not None:
                attached_photo_bytes = up_file.getvalue()

        if attached_photo_bytes:
            st.image(attached_photo_bytes, width=240)
            if st.button("📤 Analisar esta foto agora", key="btn_send_photo"):
                st.session_state.pending_photo_bytes = attached_photo_bytes
                st.session_state.pending_voice_text = "Analise esta foto da máquina (tela/LED/peça) e diga o problema e a solução."
                st.rerun()

    with tab_voice:
        audio_val = st.audio_input("Clique no microfone e fale o problema em Português", key="voice_in")
        if audio_val is not None:
            raw_audio = audio_val.getvalue()
            ahash = hashlib.md5(raw_audio).hexdigest()
            if ahash != st.session_state.last_audio_hash:
                st.session_state.last_audio_hash = ahash
                with st.spinner("🎤 Transcrevendo áudio..."):
                    try:
                        spoken = transcribe_audio_pt(
                            raw_audio,
                            provider=provider,
                            api_key=api_key_input or None,
                        )
                        if spoken:
                            st.session_state.pending_voice_text = spoken
                            st.rerun()
                    except Exception as exc:
                        st.error(f"Não foi possível transcrever o áudio: {exc}")

# Campo principal de chat
user_input = st.chat_input("Descreva o problema, alarme ou tag...")
use_cache_now = True
photo_for_turn = attached_photo_bytes

if st.session_state.pending_voice_text:
    user_input = st.session_state.pending_voice_text
    st.session_state.pending_voice_text = None
if st.session_state.pending_photo_bytes:
    photo_for_turn = st.session_state.pending_photo_bytes
    st.session_state.pending_photo_bytes = None
if st.session_state.retry_without_cache:
    user_input = st.session_state.retry_without_cache
    st.session_state.retry_without_cache = None
    use_cache_now = False

if user_input:
    if st.session_state.incident_start_ts is None:
        st.session_state.incident_start_ts = time.time()
        st.session_state.incident_symptom = user_input
        st.session_state.incident_logged = False
    st.session_state.messages.append(
        {"role": "user", "content": user_input, "user_image": photo_for_turn}
    )
    with st.chat_message("user"):
        if photo_for_turn:
            st.image(photo_for_turn, width=280, caption="📷 Foto enviada")
        st.markdown(user_input)

    with st.chat_message("assistant"):
        t_resp0 = time.perf_counter()
        status_box = st.empty()
        status_box.caption("⏳ Consultando banco e aguardando resposta da IA...")

        history_for_llm = [
            {"role": m["role"], "content": m["content"]}
            for m in st.session_state.messages[:-1]
        ]
        bundle, raw_stream = stream_diagnosis(
            query_pt=user_input,
            history=history_for_llm,
            provider=provider,
            api_key=api_key_input or None,
            model_name=model_name,
            use_visual_vlm=use_visual_vlm,
            max_crops=max_crops,
            use_memory_cache=use_cache_now,
            ask_followup=ask_followup,
            user_image_bytes=photo_for_turn,
            use_web_search=use_web_search,
        )

        def _stream_with_status() -> Generator[str, None, None]:
            first = True
            for chunk in raw_stream:
                if first:
                    status_box.empty()
                    first = False
                yield chunk
            if first:
                status_box.empty()

        full_response = st.write_stream(_stream_with_status())
        if "Nível 2" in full_response:
            st.session_state.incident_level = "Nível 2 (Manutenção)"
        elapsed_total = round(time.perf_counter() - t_resp0, 2)
        st.caption(f"⏱️ {elapsed_total}s")
        render_evidence_panel(
            bundle,
            key_prefix=f"m{len(st.session_state.messages)}",
            user_question=user_input,
            assistant_answer=full_response,
        )

    st.session_state.messages.append(
        {"role": "assistant", "content": full_response, "bundle": bundle}
    )
